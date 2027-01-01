"""Reusable touch widgets."""

from __future__ import annotations

from gcspanel_app.widgets.badge import StateBadge
from gcspanel_app.widgets.banner import Banner
from gcspanel_app.widgets.buttons import HoldButton, TouchButton, no_keyboard
from gcspanel_app.widgets.confirm import ConfirmHoldDialog
from gcspanel_app.widgets.icons import ICONS, icon_pixmap
from gcspanel_app.widgets.labels import ElidedLabel, age_text, set_dim, text_label
from gcspanel_app.widgets.meter import SegmentMeter
from gcspanel_app.widgets.pager import Pager
from gcspanel_app.widgets.panel import KeyValueRows, Panel, ValueCell
from gcspanel_app.widgets.plot import PlotPanel
from gcspanel_app.widgets.segments import Segments

__all__ = [
    "ICONS",
    "Banner",
    "ConfirmHoldDialog",
    "ElidedLabel",
    "HoldButton",
    "KeyValueRows",
    "Pager",
    "Panel",
    "PlotPanel",
    "SegmentMeter",
    "Segments",
    "StateBadge",
    "TouchButton",
    "ValueCell",
    "age_text",
    "icon_pixmap",
    "no_keyboard",
    "set_dim",
    "text_label",
]
