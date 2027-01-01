from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QWidget
from pytestqt.qtbot import QtBot

from gcspanel.clock import FakeClock
from gcspanel.config import LoadedConfig, config_rows, load_config, validation_status
from gcspanel.engine import Engine
from gcspanel.recorder import SessionRecorder
from gcspanel.system.readers import SystemReaders
from gcspanel.wfb.client import ClientEvent, StatsClient
from gcspanel_app.app import build_window
from gcspanel_app.pages.link import LinkPage
from gcspanel_app.session import Session
from gcspanel_app.shell import MainWindow
from gcspanel_app.shell.settings_view import SettingsView


class SilentClient(StatsClient):
    def poll(self, timeout_s: float = 0.1) -> list[ClientEvent]:
        return []


@pytest.fixture
def cfg(tmp_path: Path) -> LoadedConfig:
    loaded = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path)
    paths = replace(loaded.config.paths, data_dir=str(tmp_path / "data"))
    return replace(loaded, config=replace(loaded.config, paths=paths))


def click(button: QWidget) -> None:
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def shown_lines(view: SettingsView) -> list[str]:
    """The text of every page, in order."""
    view.pager.set_page(0)
    lines = view.body.text().splitlines()
    while view.pager.next_button.isEnabled():
        click(view.pager.next_button)
        lines += view.body.text().splitlines()
    return lines


def test_settings_show_every_row_and_the_validation_state(qtbot: QtBot, cfg: LoadedConfig) -> None:
    view = SettingsView(replace(cfg, warnings=("a warning",)))
    qtbot.addWidget(view)
    view.resize(1200, 580)
    view.show()
    lines = shown_lines(view)
    settings = lines[lines.index("SETTINGS, read-only") + 1 :]
    # The data directory of the test may be wrapped, so compare without line breaks.
    expected = [f"{key} = {value or '(empty)'}" for key, value in config_rows(cfg.config)]
    assert "".join(settings) == "".join(expected)
    assert "a warning" in lines
    assert str(cfg.sources[0]) in "".join(lines)
    groups = lines[1 : 1 + len(validation_status(cfg.config))]
    assert len(groups) == 4
    assert "Telemetry: tested against simulator" in groups
    assert any(line.startswith("mavlink.enabled = ") for line in settings)
    assert all("tested against simulator" in line for line in groups)
    assert view.pager.next_button.isEnabled() is False


def test_long_settings_lines_are_wrapped_and_not_cut(qtbot: QtBot, cfg: LoadedConfig) -> None:
    warning = "w" * 1000
    view = SettingsView(replace(cfg, warnings=(warning,)))
    qtbot.addWidget(view)
    view.resize(600, 400)
    view.show()
    assert warning in "".join(shown_lines(view))
    view.pager.set_page(0)
    assert view.body.sizeHint().width() <= view.body.width()


@pytest.fixture
def session(qtbot: QtBot, cfg: LoadedConfig, fake_clock: FakeClock) -> Iterator[Session]:
    directory = Path(cfg.config.paths.data_dir)
    for _ in range(7):
        SessionRecorder(directory, clock=fake_clock).close()
        fake_clock.advance(60.0)
    engine = Engine(
        cfg.config,
        clock=fake_clock,
        client=SilentClient("127.0.0.1", 18103, clock=fake_clock),
        recorder=SessionRecorder(directory, clock=fake_clock),
        readers=SystemReaders(timeout_s=1.0),
    )
    session = Session(engine, cfg.config, threaded=False)
    yield session
    session.stop()


@pytest.fixture
def window(qtbot: QtBot, cfg: LoadedConfig, session: Session) -> MainWindow:
    window = build_window(cfg, session)
    qtbot.addWidget(window)
    window.show()
    return window


def export_button(window: MainWindow) -> QPushButton:
    page = window.stack.widget(0)
    assert isinstance(page, LinkPage)
    return page.export_button


def test_export_is_enabled_by_the_first_snapshot(window: MainWindow, session: Session) -> None:
    assert not export_button(window).isEnabled()
    session.pump()
    assert export_button(window).isEnabled()


def test_export_of_the_current_session(
    window: MainWindow, session: Session, cfg: LoadedConfig
) -> None:
    session.pump()
    click(export_button(window))
    dialog = window.export_dialog
    assert dialog.isVisible()
    for button in dialog.findChildren(QPushButton):
        if button.isVisible():
            assert button.width() >= 48 and button.height() >= 48
    click(dialog.current_button)
    assert not dialog.current_button.isEnabled()
    session.pump()
    assert dialog.current_button.isEnabled()
    (exported,) = (Path(cfg.config.paths.data_dir) / "exports").iterdir()
    assert exported.name in dialog.result_label.text()
    assert exported.stem == Path(window.footer.file_label.text()).stem
    session.exportFinished.emit("Export failed: disk full")
    assert dialog.result_label.text() == "Export failed: disk full"
    click(dialog.close_button)
    assert not dialog.isVisible()


def test_export_offers_five_previous_sessions_and_reads_the_list_again(
    window: MainWindow,
    session: Session,
    cfg: LoadedConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session.pump()
    files = session.sessions()
    assert len(files) == 8
    dialog = window.export_dialog
    window.open_export()
    assert [button.isHidden() for button in dialog.previous_buttons] == [False] * 5
    click(dialog.previous_buttons[0])
    session.pump()
    assert files[1].path.stem in dialog.result_label.text()
    click(dialog.close_button)

    monkeypatch.setattr(session, "sessions", lambda: files[:2])
    window.open_export()
    assert [button.isHidden() for button in dialog.previous_buttons] == [False] + [True] * 4
