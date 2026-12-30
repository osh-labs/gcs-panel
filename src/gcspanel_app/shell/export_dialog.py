"""Export dialog: one button per session, then the result."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout, QWidget

from gcspanel.recorder import ExportResult, SessionFile
from gcspanel_app import theme
from gcspanel_app.session import Session
from gcspanel_app.shell.status_strip import shorten
from gcspanel_app.widgets import TouchButton

MAX_PREVIOUS = 5
_NAME_CHARS = 40


class ExportDialog(QDialog):
    """Exports one session at a time."""

    def __init__(self, session: Session, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export to CSV")
        self._session = session
        self._busy = False
        self._recorded = False
        self._paths: list[Path] = []

        self.current_button = TouchButton("Current session")
        self.current_button.clicked.connect(lambda: self._request(None))
        self.previous_buttons = [TouchButton() for _ in range(MAX_PREVIOUS)]
        for index, button in enumerate(self.previous_buttons):
            button.clicked.connect(lambda _checked=False, at=index: self._request(self._paths[at]))
        self.result_label = QLabel()
        self.result_label.setTextFormat(Qt.TextFormat.PlainText)
        self.result_label.setFont(theme.body_font())
        self.result_label.setWordWrap(True)
        self.close_button = TouchButton("Close")
        self.close_button.clicked.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setSpacing(theme.SPACING_PX)
        for widget in (
            self.current_button,
            *self.previous_buttons,
            self.result_label,
            self.close_button,
        ):
            layout.addWidget(widget)
        session.exportFinished.connect(self._show_result)

    def open_for(self, current_file: str | None) -> None:
        """Open with the sessions that exist now. `current_file` is the name of this session."""
        previous = [item for item in self._session.sessions() if item.path.name != current_file]
        previous = previous[:MAX_PREVIOUS]
        self._recorded = current_file is not None
        self._paths = [item.path for item in previous]
        for index, button in enumerate(self.previous_buttons):
            button.setVisible(index < len(previous))
            if index < len(previous):
                button.setText(_session_text(previous[index]))
        if not self._busy:
            self.result_label.setText("Choose a session." if self._recorded or previous else "")
        self._enable()
        self.open()

    def _request(self, path: Path | None) -> None:
        self._busy = True
        self._enable()
        self.result_label.setText("Exporting...")
        self._session.request_export(path)

    def _show_result(self, result: ExportResult | str) -> None:
        self._busy = False
        self._enable()
        if isinstance(result, ExportResult):
            text = f"Exported {result.out_path.name}: {result.rows} rows, {result.markers} markers"
            if result.skipped_lines:
                text += f", {result.skipped_lines} unreadable lines skipped"
        else:
            text = result
        self.result_label.setText(text)

    def _enable(self) -> None:
        self.current_button.setEnabled(self._recorded and not self._busy)
        for button in self.previous_buttons:
            button.setEnabled(not self._busy)


def _session_text(item: SessionFile) -> str:
    if item.started_utc is None:
        name = shorten(item.path.name, _NAME_CHARS)
    else:
        name = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(item.started_utc))
    return f"{name}, {item.size_bytes / 1e6:.1f} MB"
