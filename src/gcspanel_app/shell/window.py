"""Main window: navigation bar, status line, pages, marker sheet, and footer."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QRect, QSize, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from gcspanel.airunit.types import BenchSnapshot
from gcspanel.config import LoadedConfig
from gcspanel.control.types import ControlsSnapshot
from gcspanel.engine import EngineSnapshot
from gcspanel.mavlink.types import ArmedState, TelemetrySnapshot
from gcspanel.monitor import StreamView
from gcspanel.thermal.types import ThermalSnapshot
from gcspanel.wfb.model import RxState
from gcspanel_app import theme
from gcspanel_app.pages.bench import BenchPage
from gcspanel_app.pages.controls import ControlsPage
from gcspanel_app.pages.link import LinkPage
from gcspanel_app.pages.preflight import PreflightPage
from gcspanel_app.pages.telemetry import TelemetryPage
from gcspanel_app.pages.thermal import ThermalPage
from gcspanel_app.session import Session
from gcspanel_app.shell.export_dialog import ExportDialog
from gcspanel_app.shell.footer import Footer
from gcspanel_app.shell.marker_sheet import SHEET_PX, MarkerSheet
from gcspanel_app.shell.settings_view import SettingsView
from gcspanel_app.shell.status_strip import StatusStrip, telemetry_of
from gcspanel_app.widgets.buttons import HoldButton, TouchButton, no_keyboard
from gcspanel_app.widgets.icons import ICONS

_FEED_CHECK_MS = 200
CLOSE_HOLD_MS = 1000
NAV_PX = 56
MARKED_MS = 1500
MARK_TEXT = "MARK FLICKER"
MARKED_TEXT = "MARKED"


@dataclass(frozen=True)
class PageSpec:
    title: str
    widget: QWidget


class MainWindow(QMainWindow):
    """Shows snapshots. When they stop coming, the values in the last one age until stale.

    `apply` draws a snapshot at once. `offer` draws at most once per `ui.render_interval_ms`,
    except for the first snapshot and a change of the armed state, which it draws at once.

    A draw updates the status line, the footer, the marker sheet, and the page in view only.
    A page gets the newest snapshot, aged, when it becomes the page in view (plan gui-cpu O2).
    """

    markRequested = Signal()  # from the navigation bar
    noteChosen = Signal(int, str)  # from the marker sheet

    def __init__(self, cfg: LoadedConfig, session: Session, pages: Sequence[PageSpec]) -> None:
        super().__init__()
        self.setWindowTitle("GCS Panel")
        ui = cfg.config.ui
        self.setMinimumSize(ui.min_width, ui.min_height)
        self._stale_after_s = cfg.config.wfb.stale_after_s
        self._check_stale_after_s = cfg.config.preflight.stale_after_s
        self._heartbeat_timeout_s = cfg.config.mavlink.heartbeat_timeout_s
        self._ground_stale_after_s = cfg.config.controls.stale_after_s
        self._last: EngineSnapshot | None = None
        self._rec_file: str | None = None  # kept when the recording ends early
        self._failed = False
        self._render_interval_ms = ui.render_interval_ms
        self.renders = 0  # number of times the window has drawn a snapshot
        self._since_render = QElapsedTimer()  # invalid until the first draw
        self._drawn_armed: ArmedState | None = None
        self._pending = False  # a kept snapshot waits for its draw

        self.strip = StatusStrip(
            stale_after_s=self._stale_after_s, show_armed=cfg.config.mavlink.enabled
        )
        self.settings_view = SettingsView(cfg)
        self.footer = Footer()
        self.export_dialog = ExportDialog(session, self)
        self.stack = QStackedWidget()
        self.page_buttons = QButtonGroup(self)

        nav = QFrame()
        nav.setObjectName("navigation")
        nav.setFixedHeight(NAV_PX)
        nav.setStyleSheet(f"QFrame#navigation {{ background: {theme.CHROME}; }}")
        bar = QHBoxLayout(nav)
        bar.setContentsMargins(theme.SPACING_PX, 0, theme.SPACING_PX, 0)
        bar.setSpacing(theme.SPACING_PX)
        for index, page in enumerate((*pages, PageSpec("Settings", self.settings_view))):
            icon = page.title.lower()
            # The one place where code changes the case of a text: titles stay in normal case.
            button = TouchButton(page.title.upper(), icon=icon if icon in ICONS else "")
            button.setFont(theme.label_font(bold=True))
            button.setCheckable(True)
            button.setChecked(index == 0)
            no_keyboard(button)
            self.page_buttons.addButton(button, index)
            bar.addWidget(button)
            self.stack.addWidget(page.widget)
        bar.addStretch(1)
        # A button only grows, so the width of the wider text stays while MARKED shows.
        self.mark_button = TouchButton(MARK_TEXT, icon="mark", tone="mark")
        self.mark_button.setFont(theme.label_font(bold=True))
        no_keyboard(self.mark_button)
        self._marked_timer = QTimer(self)
        self._marked_timer.setSingleShot(True)
        self._marked_timer.setInterval(MARKED_MS)
        self._marked_timer.timeout.connect(lambda: self.mark_button.setText(MARK_TEXT))
        self.mark_button.clicked.connect(self._on_mark)
        bar.addWidget(self.mark_button)
        # The hold keeps a missed tap on a tab harmless.
        self.close_button = HoldButton("HOLD: CLOSE", CLOSE_HOLD_MS)
        self.close_button.setFont(theme.label_font(bold=True))
        self.close_button.setMinimumSize(
            self.close_button.minimumSize().expandedTo(
                QSize(ui.touch_target_px, ui.touch_target_px)
            )
        )
        self.close_button.held.connect(self.close)
        bar.addWidget(self.close_button)
        self.page_buttons.idClicked.connect(self.stack.setCurrentIndex)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(nav)
        layout.addWidget(self.strip)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self.footer)
        self.setCentralWidget(central)

        # Over the page and outside every layout, so that showing it moves nothing.
        self.marker_sheet = MarkerSheet(ui.marker_notes, central)
        self.marker_sheet.noteChosen.connect(self.noteChosen)
        self.stack.installEventFilter(self)

        self._since_snapshot = QElapsedTimer()
        self._feed_timer = QTimer(self)
        self._feed_timer.timeout.connect(self._on_feed_timer)
        self._feed_timer.start(_FEED_CHECK_MS)
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.timeout.connect(self.check_feed)
        # Emitted in the call that switches the page, before it is painted or can take a touch.
        self.stack.currentChanged.connect(self._on_page_changed)

    def apply(self, snap: EngineSnapshot) -> None:
        """Keep the snapshot and draw it at once."""
        self._keep(snap)
        self._draw(snap)

    def offer(self, snap: EngineSnapshot) -> None:
        """Keep the snapshot and draw it when due (plan gui-cpu O1).

        It is drawn at once when nothing was drawn yet, when the interval is 0, when one
        interval has passed since the last draw, or when its armed state differs from the one
        drawn last. Otherwise the newest kept snapshot is drawn one interval after the last draw.
        """
        self._keep(snap)
        interval_ms = self._render_interval_ms
        if (
            not self._since_render.isValid()
            or interval_ms <= 0
            or self._since_render.elapsed() >= interval_ms
            or _armed_of(snap) != self._drawn_armed
        ):
            self._draw(snap)
        elif not self._pending:
            self._pending = True
            self._render_timer.start(max(0, interval_ms - self._since_render.elapsed()))

    def show_failure(self, reason: str) -> None:
        """The engine has stopped and no snapshot will follow."""
        self._failed = True
        self.footer.show_failure(reason)
        self.check_feed()

    def check_feed(self) -> None:
        """Age the last snapshot, so that a stopped or hung engine leaves no live value (rule 5)."""
        if self._last is not None:
            silent_s = self._since_snapshot.elapsed() / 1000
            self._draw(self._aged(self._last, silent_s))

    def open_export(self) -> None:
        self.export_dialog.open_for(self._rec_file)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.stack and event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            self._place_sheet()
        return super().eventFilter(watched, event)

    def _place_sheet(self) -> None:
        """The lowest part of the page, 8 px in from the sides and from the footer."""
        side = theme.SPACING_PX
        page = self.stack.geometry()
        self.marker_sheet.setGeometry(
            QRect(
                page.x() + side,
                page.bottom() + 1 - side - SHEET_PX,
                max(0, page.width() - 2 * side),
                SHEET_PX,
            )
        )
        self.marker_sheet.raise_()

    def _on_mark(self) -> None:
        self.mark_button.setText(MARKED_TEXT)
        self._marked_timer.start()
        self.markRequested.emit()

    def _keep(self, snap: EngineSnapshot) -> None:
        self._last = snap
        self._since_snapshot.start()
        self._rec_file = snap.link.rec_file or self._rec_file

    def _on_feed_timer(self) -> None:
        # A kept snapshot that waits for its draw is newer than anything aging would show.
        if not self._pending:
            self.check_feed()

    def _on_page_changed(self, _index: int) -> None:
        # The page in view was not updated while hidden. Before the first snapshot: nothing.
        self.check_feed()

    def _draw(self, snap: EngineSnapshot) -> None:
        self._render_timer.stop()
        self._pending = False
        self._show(snap)
        self.renders += 1
        self._since_render.start()
        self._drawn_armed = _armed_of(snap)
        # A test may stop the feed check; a draw does not start it again.
        if self._feed_timer.isActive():
            self._feed_timer.start(_FEED_CHECK_MS)

    def _show(self, snap: EngineSnapshot) -> None:
        self.strip.apply(snap)
        self.footer.apply(snap)
        self.marker_sheet.apply(snap.link)
        telemetry = telemetry_of(snap)
        armed = None if telemetry is None else telemetry.armed
        # Only the page in view: a hidden page is drawn when it is opened (_on_page_changed).
        page = self.stack.currentWidget()
        if isinstance(page, LinkPage | PreflightPage):
            page.apply(snap)
        elif isinstance(page, TelemetryPage):
            page.apply_telemetry(telemetry)
        elif isinstance(page, ControlsPage):
            page.apply_controls(snap.controls, armed)
        elif isinstance(page, BenchPage):
            page.apply_bench(snap.bench, armed)
        elif isinstance(page, ThermalPage):
            page.apply_thermal(snap.thermal)

    def _aged(self, snap: EngineSnapshot, silent_s: float) -> EngineSnapshot:
        """The snapshot as it looks `silent_s` later. After a failure everything is stale."""

        def expired(age_s: float | None, limit_s: float) -> bool:
            return self._failed or (age_s or 0.0) + silent_s > limit_s

        def later(age_s: float | None) -> float | None:
            return None if age_s is None else age_s + silent_s

        def aged(view: StreamView) -> StreamView:
            state = view.state
            if state != RxState.DISCONNECTED and expired(view.age_s, self._stale_after_s):
                state = RxState.STALE.value
            return replace(view, state=state, age_s=later(view.age_s))

        link = snap.link
        telemetry = telemetry_of(snap)
        return replace(
            snap,
            link=replace(
                link,
                t_mono=link.t_mono + silent_s,
                t_utc=link.t_utc + silent_s,
                primary=None if link.primary is None else aged(link.primary),
                streams=tuple(aged(view) for view in link.streams),
                last_record_age_s=later(link.last_record_age_s),
                recording=link.recording and not self._failed,
            ),
            preflight=tuple(
                replace(
                    view,
                    age_s=view.age_s + silent_s,
                    stale=view.stale or expired(view.age_s, self._check_stale_after_s),
                )
                for view in snap.preflight
            ),
            # Without snapshots, nothing is known about the vehicle.
            telemetry=None
            if telemetry is None or expired(None, self._stale_after_s)
            else self._aged_telemetry(telemetry, silent_s),
            # No control is offered on old state.
            controls=None
            if snap.controls is None or expired(None, self._stale_after_s)
            else self._aged_controls(snap.controls, silent_s),
            bench=None
            if snap.bench is None or expired(None, self._stale_after_s)
            else self._aged_bench(snap.bench, silent_s),
            thermal=None
            if snap.thermal is None or expired(None, self._stale_after_s)
            else self._aged_thermal(snap.thermal, silent_s),
        )

    def _aged_thermal(self, thermal: ThermalSnapshot, silent_s: float) -> ThermalSnapshot:
        age_s = thermal.sample_age_s
        return replace(thermal, sample_age_s=None if age_s is None else age_s + silent_s)

    def _aged_bench(self, bench: BenchSnapshot, silent_s: float) -> BenchSnapshot:
        files_age_s = None if bench.files_age_s is None else bench.files_age_s + silent_s
        connection_age_s = (
            None if bench.connection_age_s is None else bench.connection_age_s + silent_s
        )
        stale = bench.files_stale or (
            files_age_s is not None and files_age_s > self._ground_stale_after_s
        )
        return replace(
            bench,
            files_age_s=files_age_s,
            connection_age_s=connection_age_s,
            files_stale=stale,
        )

    def _aged_controls(self, controls: ControlsSnapshot, silent_s: float) -> ControlsSnapshot:
        ground = controls.ground
        if ground is None:
            return controls
        age_s = ground.age_s + silent_s
        stale = ground.stale or age_s > self._ground_stale_after_s
        return replace(controls, ground=replace(ground, age_s=age_s, stale=stale))

    def _aged_telemetry(self, telemetry: TelemetrySnapshot, silent_s: float) -> TelemetrySnapshot:
        armed, inspector = telemetry.armed, telemetry.inspector
        heartbeat_age_s = armed.heartbeat_age_s
        last_known_age_s = armed.last_known_age_s
        if heartbeat_age_s is not None:
            heartbeat_age_s += silent_s
        if last_known_age_s is not None:
            last_known_age_s += silent_s
        # The same limit as in the tracker, which cannot apply it while the engine hangs.
        lost = heartbeat_age_s is None or heartbeat_age_s > self._heartbeat_timeout_s
        radio = inspector.radio
        return replace(
            telemetry,
            armed=replace(
                armed,
                state=ArmedState.UNKNOWN if lost else armed.state,
                heartbeat_age_s=heartbeat_age_s,
                last_known_age_s=last_known_age_s,
            ),
            inspector=replace(
                inspector,
                rows=tuple(replace(row, age_s=row.age_s + silent_s) for row in inspector.rows),
                radio=None if radio is None else replace(radio, age_s=radio.age_s + silent_s),
            ),
        )


def _armed_of(snap: EngineSnapshot) -> ArmedState | None:
    """The armed state in the snapshot; None without telemetry."""
    telemetry = telemetry_of(snap)
    return None if telemetry is None else telemetry.armed.state
