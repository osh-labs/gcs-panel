"""Read-only settings: validation state, configuration files, warnings, and every value."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontMetrics, QResizeEvent
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from gcspanel.config import LoadedConfig, config_rows, validation_status
from gcspanel_app import theme
from gcspanel_app.widgets import Pager


class _Body(QLabel):
    resized = Signal()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.resized.emit()


class SettingsView(QWidget):
    """Shows as many lines per page as fit. Long lines are wrapped, never cut."""

    def __init__(self, cfg: LoadedConfig) -> None:
        super().__init__()
        self.lines = _content(cfg)
        self._pages: list[str] = [""]
        self.body = _Body()
        self.body.setTextFormat(Qt.TextFormat.PlainText)
        self.body.setFont(theme.body_font())
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        # The text follows the size of the label, so it must not set that size.
        self.body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.pager = Pager()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*(theme.SPACING_PX,) * 4)
        layout.setSpacing(theme.SPACING_PX)
        layout.addWidget(self.body, 1)
        layout.addWidget(self.pager, 0, Qt.AlignmentFlag.AlignRight)
        self.body.resized.connect(self._paginate)
        self.pager.pageChanged.connect(self._show_page)

    def _paginate(self) -> None:
        metrics = self.body.fontMetrics()
        lines = [part for line in self.lines for part in _wrap(line, metrics, self.body.width())]
        size = max(1, self.body.height() // theme.lines_height(metrics, 1))
        self._pages = ["\n".join(lines[at : at + size]) for at in range(0, len(lines), size)]
        self.pager.set_page_count(len(self._pages))
        self._show_page()

    def _show_page(self) -> None:
        self.body.setText(self._pages[self.pager.page()])


def _content(cfg: LoadedConfig) -> tuple[str, ...]:
    status = [
        f"{item.group.replace('_', ' ').capitalize()}: {item.text}"
        + (" (locked)" if item.locked else "")
        for item in validation_status(cfg.config)
    ]
    return (
        "HARDWARE VALIDATION",
        *status,
        "",
        "CONFIGURATION FILES, later files win",
        *(str(path) for path in cfg.sources),
        "",
        "CONFIGURATION WARNINGS",
        *(cfg.warnings or ("none",)),
        "",
        "SETTINGS, read-only",
        *(f"{key} = {value or '(empty)'}" for key, value in config_rows(cfg.config)),
    )


def _wrap(text: str, metrics: QFontMetrics, width: int) -> list[str]:
    """Break at any character, because paths have no spaces."""
    parts = []
    for line in text.splitlines() or [""]:
        start = 0
        for end in range(1, len(line) + 1):
            if end - start > 1 and metrics.size(0, line[start:end]).width() > width:
                parts.append(line[start : end - 1])
                start = end - 1
        parts.append(line[start:])
    return parts
