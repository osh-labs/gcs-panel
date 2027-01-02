"""Line icons drawn for this project, on a 24 x 24 grid with a stroke of 2."""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from types import MappingProxyType

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

ICONS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        # Paging.
        "previous": ("M15 5 L8 12 L15 19",),
        "next": ("M9 5 L16 12 L9 19",),
        # Pages.
        "link": ("M12 20 L12 11", "M8 8 A5.5 5.5 0 0 1 16 8", "M5 5 A10 10 0 0 1 19 5"),
        "preflight": (
            "M4 6 L6 8 L9 4",
            "M12 6 L20 6",
            "M4 13 L6 15 L9 11",
            "M12 13 L20 13",
            "M4 19 L20 19",
        ),
        "telemetry": ("M3 12 L7 12 L10 5 L14 19 L17 12 L21 12",),
        "controls": (
            "M6 4 L6 20",
            "M12 4 L12 20",
            "M18 4 L18 20",
            "M4 9 L8 9",
            "M10 15 L14 15",
            "M16 7 L20 7",
        ),
        "bench": ("M4 20 L20 20", "M6 20 L6 12 L18 12 L18 20", "M9 12 L9 6 L15 6 L15 12"),
        "thermal": (
            "M10 14 L10 5 A2 2 0 0 1 14 5 L14 14 A4 4 0 1 1 10 14 Z",
            "M12 17 L12 9",
            "M17 6 L19 6",
            "M17 10 L19 10",
        ),
        "settings": ("M4 7 L20 7", "M4 17 L20 17", "M9 4 L9 10", "M15 14 L15 20"),
        # Actions.
        "mark": ("M6 21 L6 3", "M6 4 L18 4 L15 8 L18 12 L6 12"),
        "close": ("M6 6 L18 18", "M18 6 L6 18"),
        "pause": ("M8 5 L8 19", "M16 5 L16 19"),
        "play": ("M7 4 L19 12 L7 20 Z",),
        "export": ("M12 3 L12 15", "M7 10 L12 15 L17 10", "M4 19 L20 19"),
    }
)

_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{paths}</svg>'
)


def icon_pixmap(name: str, px: int, color: str, *, ratio: float = 1.0) -> QPixmap:
    """Draw icon `name` in `color`, `px` logical pixels square, for a device pixel ratio.

    Raises KeyError for a name that is not in ICONS. Needs a QGuiApplication.
    """
    if name not in ICONS:
        raise KeyError(name)
    return QPixmap(_render(name, px, color, ratio))


@lru_cache(maxsize=256)
def _render(name: str, px: int, color: str, ratio: float) -> QPixmap:
    paths = "".join(f'<path d="{data}"/>' for data in ICONS[name])
    renderer = QSvgRenderer(QByteArray(_SVG.format(color=color, paths=paths).encode()))
    side = max(1, round(px * ratio))
    pixmap = QPixmap(side, side)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, side, side))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap
