"""Qt settings for the GUI tests. They must be set before Qt is imported."""

from __future__ import annotations

import os
from collections.abc import Iterator

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["PYQTGRAPH_QT_LIB"] = "PySide6"

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(autouse=True)
def _bundled_fonts(qapp: QApplication) -> None:
    """Register the bundled font, so a test that never calls apply_theme measures it too."""
    from gcspanel_app import theme

    theme.load_fonts()


@pytest.fixture(autouse=True)
def _delete_closed_widgets(qapp: QApplication) -> Iterator[None]:
    """Delete the widgets that qtbot closed after a test.

    qtbot calls deleteLater, but no event loop runs between tests, so the delete never happens.
    Each leaked widget is then repolished by every later stylesheet change, and the run slows
    quadratically.
    """
    yield
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
