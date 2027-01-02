"""Qt settings for the GUI tests. They must be set before Qt is imported."""

from __future__ import annotations

import os
from collections.abc import Iterator

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["PYQTGRAPH_QT_LIB"] = "PySide6"

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMainWindow  # noqa: E402


@pytest.fixture(autouse=True)
def _bundled_fonts(qapp: QApplication) -> None:
    """Register the bundled font, so a test that never calls apply_theme measures it too."""
    from gcspanel_app import theme

    theme.load_fonts()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item) -> None:
    """Delete the widgets that qtbot closed, before the fixtures of the test are torn down.

    qtbot closes its widgets and calls deleteLater at the start of the teardown, but no event
    loop runs between tests, so the delete never happens by itself. Two costs follow from a
    closed widget that is still alive:

    - A fixture that puts back the application style or style sheet repolishes every widget of
      the closed window. That took longer than building the window.
    - Each leaked widget is repolished by every later style sheet change, and the run slows
      quadratically.

    This hook runs after the qtbot part and before the fixture teardowns.
    """
    if QApplication.instance() is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture(autouse=True)
def _delete_left_widgets(qapp: QApplication) -> Iterator[None]:
    """Delete every main window that is still alive after a test.

    A test that calls `main()` leaves the whole main window behind, because nothing deletes it
    when the event loop ends. A fixture teardown can also give a widget to deleteLater. Every
    window left alive is repolished by each later change of the application style or style
    sheet, so a few of them slowed every test after them.
    """
    yield
    # Only main windows: pyqtgraph owns the other top-level widgets, and deletes them itself.
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, QMainWindow):
            widget.close()
            widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
