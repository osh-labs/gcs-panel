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
def _delete_closed_widgets(qapp: QApplication) -> Iterator[None]:
    """Delete the widgets that a fixture teardown gave to deleteLater."""
    yield
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
