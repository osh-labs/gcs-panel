"""The application against the simulator, with a real engine and a fake clock."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel
from pytestqt.qtbot import QtBot

from gcspanel.clock import FakeClock
from gcspanel.config import load_config
from gcspanel.engine import EngineSnapshot, build_engine
from gcspanel.sim.scenarios import Restart, Step, scenario
from gcspanel.sim.wfb_server import SimServer
from gcspanel_app import theme
from gcspanel_app.app import build_window, main
from gcspanel_app.pages.link import LinkPage
from gcspanel_app.session import Session
from gcspanel_app.shell import MainWindow
from gcspanel_app.shell import window as window_module

GATE_S = 5.0
MAX_PUMPS = 100


class Panel:
    """The panel and a simulator that sends its records only when `play` is called.

    After a restart, the simulator again waits for `play`, so that no record is sent before the
    panel is connected.
    """

    def __init__(self, qtbot: QtBot, tmp_path: Path, name: str, cycles: int) -> None:
        self.clock = FakeClock()
        self._gates = threading.Semaphore(0)
        self.server = SimServer(0, self._steps(name, cycles), sleep=lambda _seconds: None)
        self.server.start()
        loaded = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path)
        config = replace(
            loaded.config,
            wfb=replace(loaded.config.wfb, port=self.server.port),
            paths=replace(loaded.config.paths, data_dir=str(tmp_path / "data")),
            # Each pump is checked at once; pacing has its own tests (plan gui-cpu S2).
            ui=replace(loaded.config.ui, render_interval_ms=0),
        )
        self.data = tmp_path / "data"
        self.session = Session(build_engine(config, clock=self.clock), config, threaded=False)
        self.window: MainWindow = build_window(replace(loaded, config=config), self.session)
        qtbot.addWidget(self.window)
        self.snaps: list[EngineSnapshot] = []
        self.session.snapshot.connect(self.snaps.append)
        self.window.show()

    def _steps(self, name: str, cycles: int) -> Iterator[Step]:
        self._gates.acquire(timeout=GATE_S)
        for step in scenario(name, cycles=cycles):
            yield step
            if isinstance(step, Restart):
                self._gates.acquire(timeout=GATE_S)

    def close(self) -> None:
        self._gates.release(10)
        self.server.stop()
        self.session.stop()

    def pump_until(self, done: Callable[[EngineSnapshot], bool], *, advance_s: float = 0.0) -> None:
        for _ in range(MAX_PUMPS):
            self.session.pump()
            if done(self.snaps[-1]):
                return
            self.clock.advance(advance_s)
        raise AssertionError(f"not reached; the primary state is {self.state()}")

    def play(self) -> None:
        """Connect, let the simulator send, and take in what it sent."""
        # The settings line shows that the simulator has accepted the connection.
        self.pump_until(
            lambda snap: snap.link.connected and snap.link.channel is not None, advance_s=0.5
        )
        started = self.clock.monotonic()
        self._gates.release()
        # `tunnel tx` comes last in a cycle.
        self.pump_until(
            lambda snap: any(
                view.stream_id == "tunnel tx"
                and view.age_s is not None
                and snap.link.t_mono - view.age_s >= started
                for view in snap.link.streams
            )
        )

    def state(self) -> str:
        return self.window.strip.badge.state_text()

    @property
    def page(self) -> LinkPage:
        page = self.window.stack.widget(0)
        assert isinstance(page, LinkPage)
        return page


type MakePanel = Callable[..., Panel]


@pytest.fixture
def panel(qtbot: QtBot, tmp_path: Path) -> Iterator[MakePanel]:
    made: list[Panel] = []

    def make(name: str, cycles: int = 1) -> Panel:
        made.append(Panel(qtbot, tmp_path, name, cycles))
        return made[-1]

    yield make
    for item in made:
        item.close()


def test_clean_link_is_ok(panel: MakePanel) -> None:
    app = panel("clean")
    app.play()
    assert app.state() == "OK"
    assert app.window.strip.channel_label.text() == "CH 165"
    assert app.window.footer.updated_label.text() == "updated 0 s ago"
    assert app.window.footer.rec_label.text() == "REC 0:00:00"


def test_no_signal_is_not_shown_as_zero_loss(panel: MakePanel) -> None:
    app = panel("nosignal")
    app.play()
    assert app.state() == "NO SIGNAL"
    assert not [
        label.text()
        for label in app.window.findChildren(QLabel)
        if label.isVisible() and "0 %" in label.text()
    ]


def test_a_stopped_server_is_shown_on_the_next_pump(panel: MakePanel) -> None:
    app = panel("clean")
    app.play()
    assert app.page.rssi_value.value_text() != theme.NO_VALUE
    app.server.stop()
    app.session.pump()
    assert app.state() == "DISCONNECTED"
    assert app.page.rssi_value.value_text() == theme.NO_VALUE
    assert app.window.strip.channel_label.text() == f"CH {theme.NO_VALUE}"
    assert app.page.rssi_plot.series_names()


def test_a_silent_server_is_shown_as_stale_after_3_s(panel: MakePanel) -> None:
    app = panel("clean")
    app.play()
    app.clock.advance(3.0)
    app.session.pump()
    assert app.state() == "OK"
    app.clock.advance(0.1)
    app.session.pump()
    assert app.state() == "STALE"
    assert app.snaps[-1].link.connected


def test_the_display_recovers_from_a_service_restart(panel: MakePanel) -> None:
    app = panel("restart", cycles=2)
    app.play()
    app.pump_until(lambda snap: not snap.link.connected)
    assert app.state() == "DISCONNECTED"
    app.play()
    assert app.state() == "OK"


def plot_areas(page: LinkPage) -> tuple[float, ...]:
    return tuple(
        plot._left.boundingRect().height()
        for plot in (page.rssi_plot, page.loss_plot, page.fec_plot)
    )


def test_mark_flicker_reaches_every_plot_and_the_session_file(panel: MakePanel) -> None:
    app = panel("clean")
    app.window.resize(app.window.minimumSize())
    app.play()
    QApplication.processEvents()
    before = plot_areas(app.page)
    assert before[0] >= 150 and before[1] >= 125 and before[2] >= 60, before
    # Mark Flicker is in the navigation bar, and the note comes from the marker sheet.
    assert not hasattr(app.page, "mark_button")
    QTest.mouseClick(app.window.mark_button, Qt.MouseButton.LeftButton)
    app.session.pump()
    for plot in (app.page.rssi_plot, app.page.loss_plot, app.page.fec_plot):
        assert plot.marker_numbers() == (1,)
    assert app.page.rssi_plot._flag_text(1) == "M01"
    sheet = app.window.marker_sheet
    assert sheet.isVisible() and sheet.number_label.text() == "M01"
    QApplication.processEvents()
    # The sheet lies over the page and moves nothing.
    assert plot_areas(app.page) == before
    QTest.mouseClick(sheet.note_buttons[0], Qt.MouseButton.LeftButton)
    app.session.pump()
    assert not sheet.isVisible()
    note = sheet.note_buttons[0].text()
    assert app.page.rssi_plot._flag_text(1) == f"M01 {note.upper()}"
    QTest.mouseClick(app.window.mark_button, Qt.MouseButton.LeftButton)
    app.session.pump()
    assert app.page.rssi_plot.marker_numbers() == (1, 2)
    assert app.page.fec_plot.marker_numbers() == (1, 2)
    (path,) = (app.data / "sessions").iterdir()
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    markers = [line["data"] for line in lines if line["kind"] == "marker"]
    assert [(m["number"], m["note"]) for m in markers] == [(1, None), (1, note), (2, None)]


def test_the_stream_band_shows_every_stream(panel: MakePanel) -> None:
    app = panel("clean")
    app.play()
    shown = dict(app.page.stream_texts())
    assert {view.stream_id for view in app.snaps[-1].link.streams} <= set(shown) | {
        name for name in shown if name.endswith("\N{HORIZONTAL ELLIPSIS}")
    }
    assert len(shown) == min(len(app.snaps[-1].link.streams), 5)
    app.server.stop()
    app.session.pump()
    assert {state for _, state in app.page.stream_texts()} <= {"DISCONNECTED", "STALE"}


def test_main_refuses_to_run_as_root(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    assert main(["--windowed", "--exit-after", "0"]) == 2
    assert "root" in capsys.readouterr().err


def test_main_exits_after_the_delay(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    assert main(["--windowed", "--exit-after", "0.05"]) == 0
    assert list((tmp_path / ".local/share/gcspanel/sessions").iterdir())


def test_holding_the_close_button_ends_the_session_cleanly(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    monkeypatch.setattr(window_module, "CLOSE_HOLD_MS", 50)
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    held: list[bool] = []

    def hold() -> None:
        (window,) = (
            widget
            for widget in QApplication.topLevelWidgets()
            if isinstance(widget, MainWindow) and widget.isVisible()
        )
        window.close_button.held.connect(lambda: held.append(True))
        QTest.mousePress(window.close_button, Qt.MouseButton.LeftButton)

    QTimer.singleShot(100, hold)
    # The delay only ends a failed test.
    assert main(["--windowed", "--exit-after", "10"]) == 0
    assert held == [True]
    (path,) = (tmp_path / ".local/share/gcspanel/sessions").iterdir()
    last = json.loads(path.read_text().splitlines()[-1])
    assert "session_end" in json.dumps(last)
