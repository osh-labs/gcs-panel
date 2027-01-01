"""Main window: strip, stream row, page bar, pages, and footer."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from PySide6.QtCore import QElapsedTimer, QSize, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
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
from gcspanel.wfb.model import RxState
from gcspanel_app import theme
from gcspanel_app.pages.bench import BenchPage
from gcspanel_app.pages.controls import ControlsPage
from gcspanel_app.pages.link import LinkPage
from gcspanel_app.pages.preflight import PreflightPage
from gcspanel_app.pages.telemetry import TelemetryPage
from gcspanel_app.session import Session
from gcspanel_app.shell.export_dialog import ExportDialog
from gcspanel_app.shell.footer import Footer
from gcspanel_app.shell.settings_view import SettingsView
from gcspanel_app.shell.status_strip import StatusStrip, StreamRow, telemetry_of
from gcspanel_app.widgets import HoldButton, TouchButton

_FEED_CHECK_MS = 200
CLOSE_HOLD_MS = 1000


@dataclass(frozen=True)
class PageSpec:
    title: str
    widget: QWidget


class MainWindow(QMainWindow):
    """Shows snapshots. When they stop coming, the values in the last one age until stale."""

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

        self.strip = StatusStrip(
            stale_after_s=self._stale_after_s, show_armed=cfg.config.mavlink.enabled
        )
        self.stream_row = StreamRow()
        self.settings_view = SettingsView(cfg)
        self.footer = Footer()
        self.export_dialog = ExportDialog(session, self)
        self.stack = QStackedWidget()
        self.page_buttons = QButtonGroup(self)
        bar = QHBoxLayout()
        bar.setSpacing(theme.SPACING_PX)
        for index, page in enumerate((*pages, PageSpec("Settings", self.settings_view))):
            button = TouchButton(page.title)
            button.setCheckable(True)
            button.setChecked(index == 0)
            self.page_buttons.addButton(button, index)
            bar.addWidget(button, 1)
            self.stack.addWidget(page.widget)
        # In the page bar it costs no height. The hold keeps a missed tap on a tab harmless.
        self.close_button = HoldButton("Hold to close", CLOSE_HOLD_MS)
        self.close_button.setMinimumSize(
            self.close_button.minimumSize().expandedTo(
                QSize(ui.touch_target_px, ui.touch_target_px)
            )
        )
        self.close_button.held.connect(self.close)
        bar.addSpacing(theme.SPACING_PX * 2)
        bar.addWidget(self.close_button)
        self.page_buttons.idClicked.connect(self.stack.setCurrentIndex)

        central = QWidget()
        layout = QVBoxLayout(central)
        side, end = theme.SPACING_PX, theme.SPACING_PX // 2
        layout.setContentsMargins(side, end, side, end)
        layout.setSpacing(theme.SPACING_PX)
        layout.addWidget(self.strip)
        layout.addWidget(self.stream_row)
        layout.addLayout(bar)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self.footer)
        self.setCentralWidget(central)

        self._since_snapshot = QElapsedTimer()
        self._feed_timer = QTimer(self)
        self._feed_timer.timeout.connect(self.check_feed)
        self._feed_timer.start(_FEED_CHECK_MS)

    def apply(self, snap: EngineSnapshot) -> None:
        self._last = snap
        self._since_snapshot.start()
        self._rec_file = snap.link.rec_file or self._rec_file
        self._show(snap)

    def show_failure(self, reason: str) -> None:
        """The engine has stopped and no snapshot will follow."""
        self._failed = True
        self.footer.show_failure(reason)
        self.check_feed()

    def check_feed(self) -> None:
        """Age the last snapshot, so that a stopped or hung engine leaves no live value (rule 5)."""
        if self._last is not None:
            silent_s = self._since_snapshot.elapsed() / 1000
            self._show(self._aged(self._last, silent_s))

    def open_export(self) -> None:
        self.export_dialog.open_for(self._rec_file)

    def _show(self, snap: EngineSnapshot) -> None:
        self.strip.apply(snap)
        self.stream_row.apply(snap)
        self.footer.apply(snap)
        telemetry = telemetry_of(snap)
        armed = None if telemetry is None else telemetry.armed
        for index in range(self.stack.count()):
            page = self.stack.widget(index)
            if isinstance(page, LinkPage | PreflightPage):
                page.apply(snap)
            elif isinstance(page, TelemetryPage):
                page.apply_telemetry(telemetry)
            elif isinstance(page, ControlsPage):
                page.apply_controls(snap.controls, armed)
            elif isinstance(page, BenchPage):
                page.apply_bench(snap.bench, armed)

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
        )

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
