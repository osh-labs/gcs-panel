from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QWidget
from pytestqt.qtbot import QtBot

from gcspanel.clock import FakeClock
from gcspanel.config import LoadedConfig, config_rows, load_config, validation_status
from gcspanel.engine import Engine
from gcspanel.recorder import SessionRecorder
from gcspanel.system.readers import SystemReaders
from gcspanel.wfb.client import ClientEvent, StatsClient
from gcspanel_app import theme
from gcspanel_app.app import build_window
from gcspanel_app.pages.link import LinkPage
from gcspanel_app.session import Session
from gcspanel_app.shell import MainWindow, settings_view
from gcspanel_app.shell.settings_view import ROWS_PER_PAGE, SettingsView
from gcspanel_app.widgets import Pager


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


def pages_of(pager: Pager, read: Callable[[], None]) -> None:
    """Call `read` on every page of `pager`, in order."""
    pager.set_page(0)
    read()
    while pager.next_button.isEnabled():
        click(pager.next_button)
        read()


def shown_rows(view: SettingsView) -> list[tuple[str, str]]:
    """Every setting row, through the section buttons and the pages, as dotted key and value."""
    rows: list[list[str]] = []

    def read() -> None:
        keys = view.key_label.text().split("\n")
        values = view.value_label.text().split("\n")
        assert len(keys) == len(values)
        assert sum(1 for key in keys if key) <= ROWS_PER_PAGE
        for key, value in zip(keys, values, strict=True):
            if key:
                rows.append([f"{view.section()}.{key}", value])
            elif rows and (key or value):
                rows[-1][1] += value

    for button in view.section_buttons:
        click(button)
        assert button.isChecked()
        pages_of(view.pager, read)
    return [(key, value) for key, value in rows]


def file_lines(view: SettingsView) -> list[str]:
    lines: list[str] = []
    pages_of(view.files.pager, lambda: lines.extend(view.files.label.text().split("\n")))
    return lines


def expected_rows(cfg: LoadedConfig) -> list[tuple[str, str]]:
    return [(key, value or "(empty)") for key, value in config_rows(cfg.config)]


def shown_view(qtbot: QtBot, cfg: LoadedConfig, height: int = 676) -> SettingsView:
    view = SettingsView(cfg)
    qtbot.addWidget(view)
    view.resize(1280, height)
    view.show()
    qtbot.waitExposed(view)
    return view


def test_settings_show_every_row_and_the_validation_state(qtbot: QtBot, cfg: LoadedConfig) -> None:
    view = shown_view(qtbot, replace(cfg, warnings=("a warning",)))
    assert shown_rows(view) == expected_rows(cfg)
    lines = file_lines(view)
    assert "a warning" in lines
    assert str(cfg.sources[0]) in "".join(lines)
    status = validation_status(cfg.config)
    assert len(view.validation_rows) == len(status) == 4
    for row, item in zip(view.validation_rows, status, strict=True):
        assert row.text.full_text == item.text == "tested against simulator"
        assert row.badge.isVisibleTo(view) is item.locked
        assert row.badge.state_text() == "LOCKED"
    assert [row.name.full_text for row in view.validation_rows][0] == "Telemetry"
    assert "Telemetry: tested against simulator" in view.lines
    assert [panel.title() for panel in (view.validation_panel, view.files_panel)] == [
        "HARDWARE VALIDATION",
        "CONFIGURATION FILES",
    ]
    assert view.settings_panel.title() == "SETTINGS"


def test_the_air_unit_address_and_key_files_read_set(qtbot: QtBot, cfg: LoadedConfig) -> None:
    air = replace(
        cfg.config.air_unit,
        host="air-unit.invalid",
        identity_file="/nonexistent/identity",
        known_hosts_file="/nonexistent/known_hosts",
    )
    secret = replace(cfg, config=replace(cfg.config, air_unit=air))
    view = shown_view(qtbot, secret)
    rows = dict(shown_rows(view))
    for key in ("air_unit.host", "air_unit.identity_file", "air_unit.known_hosts_file"):
        assert rows[key] == "(set)"
    text = "".join(value for value in rows.values())
    assert "air-unit.invalid" not in text and "nonexistent" not in text


@pytest.mark.parametrize("height", [581, 676])
def test_a_path_of_300_characters_wraps_and_keeps_every_character(
    qtbot: QtBot, cfg: LoadedConfig, height: int
) -> None:
    path = "/" + "/".join(f"d{index:03d}" for index in range(75))[:299]
    assert len(path) == 300
    paths = replace(cfg.config.paths, data_dir=path)
    long = replace(
        cfg,
        config=replace(cfg.config, paths=paths),
        sources=(*cfg.sources, Path(path)),
        warnings=tuple(f"warning {index} " + "w" * 120 for index in range(6)),
    )
    view = shown_view(qtbot, long, height)
    assert dict(shown_rows(view))["paths.data_dir"] == path
    lines = file_lines(view)
    assert path in "".join(lines)
    assert view.files.pager.text().endswith(("/ 2", "/ 3", "/ 4"))
    for label in (view.value_label, view.files.label):
        metrics = label.fontMetrics()
        for line in label.text().split("\n"):
            assert metrics.horizontalAdvance(line) <= label.width()


def test_a_configuration_with_an_extra_section_shows_it(
    qtbot: QtBot, cfg: LoadedConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = (*config_rows(cfg.config), ("thermal.enabled", "true"), ("thermal.rate_hz", ""))
    monkeypatch.setattr(settings_view, "config_rows", lambda _config: extra)
    view = shown_view(qtbot, cfg)
    assert view.section_buttons[-1].text() == "thermal"
    rows = shown_rows(view)
    assert rows[-2:] == [("thermal.enabled", "true"), ("thermal.rate_hz", "(empty)")]
    assert len(rows) == len(extra)


@pytest.mark.parametrize("height", [581, 676])
def test_the_page_fits(qtbot: QtBot, cfg: LoadedConfig, height: int) -> None:
    view = shown_view(qtbot, cfg, height)
    assert view.minimumSizeHint().height() <= height
    assert view.minimumSizeHint().width() <= 1280
    sections = [button.text() for button in view.section_buttons]
    assert len(sections) == len({key.split(".")[0] for key, _ in config_rows(cfg.config)})
    for index, button in enumerate(view.section_buttons):
        click(button)
        assert view.section() == sections[index]
        for widget in view.findChildren(QWidget):
            if not widget.isVisibleTo(view):
                continue
            box = QRect(widget.mapTo(view, QPoint(0, 0)), widget.size())
            assert view.rect().contains(box), widget
        for label in (view.key_label, view.value_label):
            count = len(label.text().split("\n"))
            assert theme.lines_height(label.fontMetrics(), count) <= label.height()
    for pushed in view.findChildren(QPushButton):
        if pushed.isVisibleTo(view):
            assert pushed.width() >= 48 and pushed.height() >= 48
    # Six section buttons to a row, in one grid.
    tops = sorted({button.y() for button in view.section_buttons})
    assert len(tops) == -(-len(sections) // 6)
    # The largest section shows 14 rows, or all of them, on its first page.
    largest = max(range(len(sections)), key=lambda at: len(view.sections[sections[at]]))
    click(view.section_buttons[largest])
    view.pager.set_page(0)
    shown = [key for key in view.key_label.text().split("\n") if key]
    assert len(shown) == min(ROWS_PER_PAGE, len(view.sections[sections[largest]]))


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
    layout = dialog.layout()
    assert layout is not None
    items = [layout.itemAt(at) for at in range(layout.count())]
    widgets = [item.widget() for item in items if item is not None]
    assert [b for b in widgets if isinstance(b, QPushButton)][0] is dialog.current_button
    assert dialog.current_button.text() == "CURRENT SESSION"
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
