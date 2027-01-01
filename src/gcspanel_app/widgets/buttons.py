"""Push buttons sized for a finger."""

from __future__ import annotations

from typing import Literal

from PySide6.QtCore import (
    QAbstractAnimation,
    QEvent,
    QRect,
    QRectF,
    QSize,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QHideEvent, QIcon, QPainter, QPaintEvent
from PySide6.QtWidgets import QPushButton, QStyle, QStyleOptionButton, QWidget

from gcspanel_app import theme
from gcspanel_app.widgets.icons import icon_pixmap

type Tone = Literal["normal", "caution", "mark"]
"""caution: ORANGE border. mark: YELLOW border and text. The style sheet of `theme` draws both."""

_ICON_PX = 24


def no_keyboard(button: QPushButton) -> None:
    """Keep Enter and Space from working the button: no focus and no auto default."""
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.setAutoDefault(False)


class TouchButton(QPushButton):
    """A button that is at least TOUCH_PX in both directions and never cuts off its text.

    `icon` names a drawing in `widgets.icons.ICONS`. `tone` sets the dynamic property `tone`
    that the application style sheet reads.
    """

    def __init__(
        self,
        text: str = "",
        parent: QWidget | None = None,
        *,
        icon: str = "",
        tone: Tone = "normal",
    ) -> None:
        super().__init__(text, parent)
        self._icon_name = icon
        self.setFont(theme.body_font())
        self.setProperty("tone", tone)
        if icon:
            self._set_icon(icon)
        self.setMinimumSize(theme.TOUCH_PX, theme.TOUCH_PX)
        self._fit()

    def tone(self) -> Tone:
        value = self.property("tone")
        if value == "caution":
            return "caution"
        if value == "mark":
            return "mark"
        return "normal"

    def setText(self, text: str) -> None:
        super().setText(text)
        self._fit()

    def sizeHint(self) -> QSize:
        if self._icon_name and not self.text():
            return QSize(theme.TOUCH_PX, theme.TOUCH_PX)
        return super().sizeHint()

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() in (QEvent.Type.Polish, QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit()
        return handled

    def _set_icon(self, name: str) -> None:
        ratio = max(1.0, self.devicePixelRatioF())
        icon = QIcon()
        icon.addPixmap(icon_pixmap(name, _ICON_PX, theme.TEXT, ratio=ratio), QIcon.Mode.Normal)
        icon.addPixmap(
            icon_pixmap(name, _ICON_PX, theme.TEXT_OFF, ratio=ratio), QIcon.Mode.Disabled
        )
        self.setIcon(icon)
        self.setIconSize(QSize(_ICON_PX, _ICON_PX))

    def _fit(self) -> None:
        # Only grows, so a button does not shrink under a finger when its text changes.
        self.setMinimumSize(self.minimumSize().expandedTo(self.sizeHint()))


class HoldButton(TouchButton):
    """Acts only when it is held down for `hold_ms`. The button fills from the left to show it.

    Letting go, sliding off, or the button being disabled or hidden earlier cancels. The text
    must say that it is held.
    """

    held = Signal()

    def __init__(
        self,
        text: str,
        hold_ms: int,
        parent: QWidget | None = None,
        *,
        tone: Tone = "normal",
    ) -> None:
        super().__init__(text, parent, tone=tone)
        self.setMinimumHeight(max(self.minimumHeight(), theme.HOLD_PX))
        self._progress = QVariantAnimation(self)
        self._progress.setStartValue(0.0)
        self._progress.setEndValue(1.0)
        self._progress.setDuration(hold_ms)
        self._progress.valueChanged.connect(lambda _value: self.update())
        self._progress.finished.connect(self._on_full)  # not emitted by stop()
        self.pressed.connect(self._progress.start)
        self.released.connect(self._cancel)

    def progress(self) -> float:
        """Share of the hold time that has passed, 0 while the button is not held."""
        if self._progress.state() != QAbstractAnimation.State.Running:
            return 0.0
        return float(self._progress.currentValue())

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        share = self.progress()
        if share <= 0:
            return
        # The fill covers the text that the base class drew, so the text is drawn again on top,
        # only inside the fill, and in the rectangle the style put the base text in.
        filled = QRectF(0, 0, self.width() * share, self.height())
        painter = QPainter(self)
        painter.fillRect(filled, QColor(theme.ACTION))
        painter.setClipRect(filled)
        painter.setFont(self.font())
        painter.setPen(QColor(theme.ON_ACTION))
        painter.drawText(self._label_rect(), self._label_flags(), self.text())
        painter.end()

    def _label_rect(self) -> QRect:
        """The rectangle the style draws the label in, as in QCommonStyle's CE_PushButton."""
        option = QStyleOptionButton()
        self.initStyleOption(option)
        style = self.style()
        rect = style.subElementRect(QStyle.SubElement.SE_PushButtonContents, option, self)
        if option.state & (QStyle.StateFlag.State_On | QStyle.StateFlag.State_Sunken):
            rect.translate(
                style.pixelMetric(QStyle.PixelMetric.PM_ButtonShiftHorizontal, option, self),
                style.pixelMetric(QStyle.PixelMetric.PM_ButtonShiftVertical, option, self),
            )
        return rect

    def _label_flags(self) -> int:
        flags = int(Qt.AlignmentFlag.AlignCenter) | int(Qt.TextFlag.TextShowMnemonic)
        if not self.style().styleHint(QStyle.StyleHint.SH_UnderlineShortcut, None, self):
            flags |= int(Qt.TextFlag.TextHideMnemonic)
        return flags

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self._cancel()

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self._cancel()

    def _cancel(self) -> None:
        self._progress.stop()
        self.update()

    def _on_full(self) -> None:
        self.update()
        # Disabling or hiding the button lifts it without a release.
        if self.isDown() and self.isVisible():
            self.held.emit()
