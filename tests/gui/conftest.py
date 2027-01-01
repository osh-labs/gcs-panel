"""Qt settings for the GUI tests. They must be set before Qt is imported."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["PYQTGRAPH_QT_LIB"] = "PySide6"

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(autouse=True)
def _bundled_fonts(qapp: QApplication) -> None:
    """Register the bundled font, so a test that never calls apply_theme measures it too."""
    from gcspanel_app import theme

    theme.load_fonts()
