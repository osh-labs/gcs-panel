"""Main window: strip, stream row, page bar, pages, and footer."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from PySide6.QtCore import QElapsedTimer, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from gcspanel.config import LoadedConfig
from gcspanel.engine import EngineSnapshot
from gcspanel.monitor import StreamView
from gcspanel.wfb.model import RxState
from gcspanel_app import theme
from gcspanel_app.pages.link import LinkPage
from gcspanel_app.pages.preflight import PreflightPage
from gcspanel_app.session import Session
from gcspanel_app.shell.export_dialog import ExportDialog
from gcspanel_app.shell.footer import Footer
from gcspanel_app.shell.settings_view import SettingsView
from gcspanel_app.shell.status_strip import StatusStrip, StreamRow
from gcspanel_app.widgets import TouchButton

_FEED_CHECK_MS = 200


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
        self._last: EngineSnapshot | None = None
        self._rec_file: str | None = None  # kept when the recording ends early
        self._failed = False

        self.strip = StatusStrip()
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
        for index in range(self.stack.count()):
            page = self.stack.widget(index)
            if isinstance(page, LinkPage | PreflightPage):
                page.apply(snap)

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
            telemetry=None if expired(None, self._stale_after_s) else snap.telemetry,
        )
