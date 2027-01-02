"""The `--page` option of `gcspanel-gui`: the page shown at start."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

import gcspanel_app.app as app_module
from gcspanel_app.app import main
from gcspanel_app.pages.preflight import PreflightPage
from gcspanel_app.pages.thermal import ThermalPage
from gcspanel_app.shell import MainWindow


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_the_page_option_shows_that_page_at_start(qtbot: QtBot, home: Path) -> None:
    seen: list[tuple[bool, str]] = []

    def look() -> None:
        (window,) = (
            widget
            for widget in QApplication.topLevelWidgets()
            if isinstance(widget, MainWindow) and widget.isVisible()
        )
        button = window.page_buttons.checkedButton()
        seen.append(
            (
                isinstance(window.stack.currentWidget(), PreflightPage),
                button.text() if button is not None else "",
            )
        )

    QTimer.singleShot(100, look)
    assert main(["--windowed", "--page", "PreFlight", "--exit-after", "0.2"]) == 0
    assert seen == [(True, "PREFLIGHT")]


def test_an_unknown_page_title_exits_with_2(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--windowed", "--page", "nowhere", "--exit-after", "0.2"])
    assert raised.value.code == 2
    assert "unknown page" in capsys.readouterr().err


def test_a_page_the_window_cannot_show_exits_with_2(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(app_module, "show_page", lambda window, title: False)
    with pytest.raises(SystemExit) as raised:
        main(["--windowed", "--page", "bench", "--exit-after", "0.2"])
    assert raised.value.code == 2
    assert "page 'bench' is not shown" in capsys.readouterr().err


def test_the_page_option_shows_the_thermal_page(qtbot: QtBot, home: Path) -> None:
    seen: list[bool] = []

    def look() -> None:
        seen.extend(
            isinstance(widget.stack.currentWidget(), ThermalPage)
            for widget in QApplication.topLevelWidgets()
            if isinstance(widget, MainWindow) and widget.isVisible()
        )

    QTimer.singleShot(100, look)
    assert main(["--windowed", "--page", "thermal", "--exit-after", "0.2"]) == 0
    assert seen == [True]


def test_the_thermal_page_option_with_thermal_off_exits_with_2(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / "gcspanel.local.toml").write_text("[thermal]\nenabled = false\n")
    with pytest.raises(SystemExit) as raised:
        main(["--windowed", "--page", "thermal", "--exit-after", "0.2"])
    assert raised.value.code == 2
    assert "page 'thermal' is not shown" in capsys.readouterr().err
