from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QWidget
from pytestqt.qtbot import QtBot

from gcspanel.clock import FakeClock
from gcspanel.config import LoadedConfig, load_config
from gcspanel.monitor import LinkMonitor, LinkSnapshot, Marker
from gcspanel_app.shell.marker_sheet import NOTE_ROW_S, SHEET_PX, MarkerSheet

NOTES = ("flicker", "freeze", "artifact", "other")


@pytest.fixture
def cfg(tmp_path: Path) -> LoadedConfig:
    return load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path)


@pytest.fixture
def empty(cfg: LoadedConfig) -> LinkSnapshot:
    return LinkMonitor(cfg.config, clock=FakeClock(), recorder=None).tick()


@pytest.fixture
def parent(qtbot: QtBot) -> QWidget:
    widget = QWidget()
    qtbot.addWidget(widget)
    widget.resize(1280, 200)
    return widget


@pytest.fixture
def sheet(parent: QWidget) -> MarkerSheet:
    sheet = MarkerSheet(NOTES, parent)
    sheet.setGeometry(8, 100, 1264, SHEET_PX)
    parent.show()
    return sheet


def link(
    empty: LinkSnapshot,
    number: int = 1,
    age_s: float = 0.0,
    note: str | None = None,
) -> LinkSnapshot:
    t_mono = 100.0
    return replace(
        empty,
        t_mono=t_mono,
        markers=(Marker(number, t_mono - age_s, 1_800_000_000.0, note),),
    )


def click(button: QPushButton) -> None:
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def skip_button(sheet: MarkerSheet) -> QPushButton:
    (button,) = [
        b for b in sheet.findChildren(QPushButton) if b.accessibleName() == "skip the note"
    ]
    return button


def recorder(sheet: MarkerSheet) -> list[tuple[int, str]]:
    chosen: list[tuple[int, str]] = []
    sheet.noteChosen.connect(lambda number, note: chosen.append((number, note)))
    return chosen


def test_hidden_without_a_marker(sheet: MarkerSheet, empty: LinkSnapshot) -> None:
    assert sheet.isHidden()
    sheet.apply(replace(empty, markers=()))
    assert sheet.isHidden() and sheet.number() is None


def test_shows_the_number_the_prompt_and_one_button_per_note(
    sheet: MarkerSheet, empty: LinkSnapshot
) -> None:
    sheet.apply(link(empty, 2))
    assert sheet.isVisible()
    assert sheet.number() == 2
    assert sheet.number_label.text() == "M02"
    assert sheet.prompt_label.text() == "What did you see?"
    assert [button.text() for button in sheet.note_buttons] == list(NOTES)
    assert sheet.height() == SHEET_PX
    for button in (*sheet.note_buttons, skip_button(sheet)):
        assert button.width() >= 48 and button.height() >= 48
        assert button.focusPolicy() == Qt.FocusPolicy.NoFocus


def test_a_note_is_emitted_once_and_hides_the_sheet(
    sheet: MarkerSheet, empty: LinkSnapshot
) -> None:
    chosen = recorder(sheet)
    sheet.apply(link(empty, 2))
    click(sheet.note_buttons[1])
    assert chosen == [(2, "freeze")]
    assert sheet.isHidden()
    # The snapshot may not hold the note yet. The sheet stays away for this marker.
    sheet.apply(link(empty, 2))
    assert sheet.isHidden()
    click(sheet.note_buttons[0])  # a hidden sheet has no marker to note
    assert chosen == [(2, "freeze")]


def test_skip_hides_the_sheet_and_emits_nothing(sheet: MarkerSheet, empty: LinkSnapshot) -> None:
    chosen = recorder(sheet)
    sheet.apply(link(empty, 4))
    click(skip_button(sheet))
    assert sheet.isHidden()
    sheet.apply(link(empty, 4))
    assert sheet.isHidden() and chosen == []
    # A newer marker brings it back.
    sheet.apply(link(empty, 5))
    assert sheet.isVisible() and sheet.number_label.text() == "M05"


def test_disappears_after_the_note_time(sheet: MarkerSheet, empty: LinkSnapshot) -> None:
    assert NOTE_ROW_S == 10.0
    sheet.apply(link(empty, 1, age_s=9.9))
    assert sheet.isVisible()
    sheet.apply(link(empty, 1, age_s=10.0))
    assert sheet.isHidden()


def test_hidden_for_a_marker_that_has_a_note(sheet: MarkerSheet, empty: LinkSnapshot) -> None:
    sheet.apply(link(empty, 1, note="flicker"))
    assert sheet.isHidden()


def test_showing_the_sheet_moves_nothing_in_its_parent(
    sheet: MarkerSheet, empty: LinkSnapshot
) -> None:
    parent = sheet.parentWidget()
    assert parent is not None and parent.layout() is None
    geometry = sheet.geometry()
    sheet.apply(link(empty, 1))
    assert sheet.geometry() == geometry
