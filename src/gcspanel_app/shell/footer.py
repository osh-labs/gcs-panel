"""Footer: recording state, session file, host, and the age of the last record."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from gcspanel.engine import EngineSnapshot
from gcspanel_app import theme
from gcspanel_app.shell.status_strip import shorten
from gcspanel_app.widgets.labels import set_sheet

_HOST_CHARS = 24
_FILE_CHARS = 40
_REASON_CHARS = 30
FOOTER_PX = 32


class Footer(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setMinimumWidth(1)  # a long name must not widen the window
        self.setFixedHeight(FOOTER_PX)
        self.setObjectName("footer")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"QWidget#footer {{ background: {theme.CHROME}; }}")
        self._failed = False
        self.rec_dot = _label(bold=True)
        self.rec_dot.setText("\N{BLACK CIRCLE}")
        self.rec_dot.setStyleSheet(f"color: {theme.RED};")
        self.rec_label = _label(bold=True)
        self.file_label = _label()  # the reason, after monitoring has stopped
        self.host_label = _label()
        self.updated_label = _label()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(theme.SPACING_PX, 0, theme.SPACING_PX, 0)
        layout.setSpacing(theme.SPACING_PX * 3)
        rec = QHBoxLayout()
        rec.setSpacing(theme.SPACING_PX)
        rec.addWidget(self.rec_dot)
        rec.addWidget(self.rec_label)
        layout.addLayout(rec)
        layout.addWidget(self.file_label)
        layout.addStretch(1)
        layout.addWidget(self.host_label)
        layout.addWidget(self.updated_label)
        self._show_recording(None)
        self.updated_label.setText("no data")

    def apply(self, snap: EngineSnapshot) -> None:
        link = snap.link
        self._show_recording(link.rec_elapsed_s if link.recording else None)
        if not self._failed:
            self.file_label.setText(shorten(link.rec_file or "", _FILE_CHARS))
        self.host_label.setText(shorten(snap.host, _HOST_CHARS))
        age = link.last_record_age_s
        self.updated_label.setText("no data" if age is None else f"updated {int(age)} s ago")

    def show_failure(self, reason: str) -> None:
        """Say that monitoring has ended. It stays ended until the panel is started again."""
        self._failed = True
        self._show_recording(None)
        self.file_label.setText(
            f"Monitoring stopped: {shorten(reason, _REASON_CHARS)}. Restart the panel."
        )
        self.file_label.setStyleSheet(f"color: {theme.RED};")
        self.host_label.hide()  # makes room for the reason

    def _show_recording(self, elapsed_s: float | None) -> None:
        if elapsed_s is None:
            text, color = "NOT RECORDING", theme.YELLOW
        else:
            minutes, seconds = divmod(int(elapsed_s), 60)
            hours, minutes = divmod(minutes, 60)
            text, color = f"REC {hours}:{minutes:02}:{seconds:02}", theme.RED
        self.rec_label.setText(text)
        set_sheet(self.rec_label, f"color: {color};")
        self.rec_dot.setVisible(elapsed_s is not None)


def _label(*, bold: bool = False) -> QLabel:
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setFont(theme.label_font(bold=bold))
    return label
