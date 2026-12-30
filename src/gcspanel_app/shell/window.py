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

_FEED_CHECK_MS = 1000


@dataclass(frozen=True)
class PageSpec:
    title: str
    widget: QWidget


class MainWindow(QMainWindow):
    """Shows snapshots. When they stop coming, the last one is shown as stale."""

    def __init__(self, cfg: LoadedConfig, session: Session, pages: Sequence[PageSpec]) -> None:
        super().__init__()
        self.setWindowTitle("GCS Panel")
        ui = cfg.config.ui
        self.setMinimumSize(ui.min_width, ui.min_height)
        self._stale_after_s = cfg.config.wfb.stale_after_s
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
        """Show the last snapshot as stale if the engine has stopped or hangs (rule 5)."""
        if self._last is None:
            return
        silent_s = self._since_snapshot.elapsed() / 1000
        if self._failed or silent_s > self._stale_after_s:
            self._show(_as_stale(self._last, silent_s, stopped=self._failed))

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


def _as_stale(snap: EngineSnapshot, silent_s: float, *, stopped: bool) -> EngineSnapshot:
    """The snapshot as it looks `silent_s` later, with nothing in it presented as live."""

    def later(age_s: float | None) -> float | None:
        return None if age_s is None else age_s + silent_s

    def stale(view: StreamView) -> StreamView:
        keep = view.state == RxState.DISCONNECTED
        return replace(
            view, state=view.state if keep else RxState.STALE.value, age_s=later(view.age_s)
        )

    link = snap.link
    return replace(
        snap,
        link=replace(
            link,
            t_mono=link.t_mono + silent_s,
            t_utc=link.t_utc + silent_s,
            primary=None if link.primary is None else stale(link.primary),
            streams=tuple(stale(view) for view in link.streams),
            last_record_age_s=later(link.last_record_age_s),
            recording=link.recording and not stopped,
        ),
        preflight=tuple(
            replace(view, age_s=view.age_s + silent_s, stale=True) for view in snap.preflight
        ),
        telemetry=None,  # nothing is known about the vehicle now
    )
