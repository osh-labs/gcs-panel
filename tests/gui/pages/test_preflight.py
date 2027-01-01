from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget
from pytestqt.qtbot import QtBot

from gcspanel.clock import FakeClock
from gcspanel.config import Config, load_config
from gcspanel.engine import CheckView, EngineSnapshot
from gcspanel.monitor import LinkMonitor
from gcspanel.system.checks import CHECK_IDS, CheckResult, LinkFacts, Status, run_checks
from gcspanel.system.readers import CommandResult
from gcspanel_app import theme
from gcspanel_app.pages.preflight import GROUPS, SUMMARY_STATES, PreflightPage, grouped_ids
from gcspanel_app.shell.footer import FOOTER_PX
from gcspanel_app.shell.status_strip import STATUS_PX
from gcspanel_app.shell.window import NAV_PX

SHELL_PX = NAV_PX + STATUS_PX + FOOTER_PX


class NoReaders:
    """Every read fails."""

    def run(self, argv: tuple[str, ...]) -> CommandResult | None:
        return None

    def read_text(self, path: str) -> str | None:
        return None

    def list_dir(self, path: str) -> tuple[str, ...] | None:
        return None

    def read_link(self, path: str) -> str | None:
        return None

    def disk_free_mb(self, path: str) -> float | None:
        return None

    def kernel_release(self) -> str | None:
        return None


@pytest.fixture
def cfg() -> Config:
    return load_config(env={}).config


@pytest.fixture
def page(qtbot: QtBot, cfg: Config) -> PreflightPage:
    page = PreflightPage(cfg)
    qtbot.addWidget(page)
    return page


@pytest.fixture
def themed(qapp: QApplication) -> Iterator[None]:
    before = qapp.style().objectName(), qapp.palette(), qapp.font(), qapp.styleSheet()
    theme.apply_theme(qapp)
    yield
    qapp.setStyle(before[0])
    qapp.setPalette(before[1])
    qapp.setFont(before[2])
    qapp.setStyleSheet(before[3])


def view(
    check_id: str,
    status: Status = Status.PASS,
    *,
    value: str = "some value",
    detail: str = "",
    age_s: float = 1.4,
    stale: bool = False,
) -> CheckView:
    return CheckView(CheckResult(check_id, check_id, status, value, detail, 0.0, 0.0), age_s, stale)


def snapshot(cfg: Config, *views: CheckView, antennas: bool = False) -> EngineSnapshot:
    link = LinkMonitor(cfg, clock=FakeClock(), recorder=None).tick()
    return EngineSnapshot(link, views, True, {"antennas": antennas}, "sim")


def texts(widget: QWidget) -> list[str]:
    return [label.text() for label in widget.findChildren(QLabel)]


def test_one_row_per_check_with_the_label_of_the_check(page: PreflightPage, cfg: Config) -> None:
    results = run_checks(
        cfg, NoReaders(), FakeClock(), link=LinkFacts(None, None), data_path="data"
    )
    assert tuple(page.rows) == CHECK_IDS
    assert [row.label.text() for row in page.rows.values()] == [r.label for r in results]
    assert "ANTENNAS" in texts(page)
    assert "attached and tight, checked by hand" in texts(page)


def test_every_check_id_is_in_exactly_one_group() -> None:
    grouped = [check_id for _, ids in GROUPS for check_id in ids]
    assert sorted(grouped) == sorted(CHECK_IDS)
    assert len(grouped) == len(set(grouped))


def test_an_unplaced_check_goes_to_the_last_panel() -> None:
    groups = grouped_ids((*CHECK_IDS, "new_check"))
    assert groups[-1][1][-1] == "new_check"
    assert sum(len(ids) for _, ids in groups) == len(CHECK_IDS) + 1


@pytest.mark.usefixtures("themed")
def test_a_long_value_wraps_to_two_lines_and_is_cut(page: PreflightPage, cfg: Config) -> None:
    long_value = " ".join(["word"] * 60)
    page.apply(snapshot(cfg, view("kernel", value=long_value, detail=long_value)))
    page.resize(cfg.ui.min_width, cfg.ui.min_height - SHELL_PX)
    page.show()
    QApplication.processEvents()
    row = page.rows["kernel"]
    for label in (row.value, row.detail):
        assert label.full_text == long_value
        assert label.text().endswith("\N{HORIZONTAL ELLIPSIS}")
        assert label.height() >= label.heightForWidth(label.width())


def test_three_panels_of_four_rows_in_a_fixed_order(page: PreflightPage, cfg: Config) -> None:
    assert [panel.title() for panel in page.panels] == ["RADIO", "WFB-NG", "GROUND STATION"]
    before = [
        [row.label.text() for row in panel.findChildren(type(page.rows["kernel"]))]
        for panel in page.panels
    ]
    assert [len(labels) for labels in before] == [4, 4, 4]
    page.apply(snapshot(cfg, view("sleep", Status.FAIL), view("adapter", Status.WARN)))
    after = [
        [row.label.text() for row in panel.findChildren(type(page.rows["kernel"]))]
        for panel in page.panels
    ]
    assert after == before


@pytest.mark.parametrize("status", list(Status))
def test_status_value_detail_and_age(page: PreflightPage, cfg: Config, status: Status) -> None:
    page.apply(snapshot(cfg, view("kernel", status, value="1.2.3", detail="expected 1.2.4")))
    row = page.rows["kernel"]
    assert row.badge.state_text() == status.value
    assert row.value.text() == "1.2.3"
    assert row.detail.text() == "expected 1.2.4"
    assert row.ran.text() == "ran 1.4 s ago"
    # The newest result and not stale: the detail keeps both lines and the age is not shown.
    assert row.ran.isHidden()
    tint = {Status.FAIL: theme.FAIL_TINT, Status.WARN: theme.WARN_TINT}.get(status)
    if tint is None:
        assert "background" not in row.styleSheet()
    else:
        assert tint in row.styleSheet()


def test_a_row_shows_its_age_when_older_than_the_newest(page: PreflightPage, cfg: Config) -> None:
    page.apply(snapshot(cfg, view("kernel", age_s=1.0), view("disk", age_s=2.5)))
    assert page.rows["kernel"].ran.isHidden()
    assert not page.rows["disk"].ran.isHidden()
    assert page.rows["disk"].ran.text() == "ran 2.5 s ago"
    page.apply(snapshot(cfg, view("kernel", age_s=1.0), view("disk", age_s=1.8)))
    assert page.rows["disk"].ran.isHidden()


def counts(page: PreflightPage) -> dict[str, int]:
    return page.summary.count_values()


def test_summary_counts_mixed_missing_and_stale(page: PreflightPage, cfg: Config) -> None:
    assert counts(page) == {**dict.fromkeys(SUMMARY_STATES, 0), "UNKNOWN": len(CHECK_IDS)}
    assert page.summary.oldest.text() == "no result yet"
    page.apply(
        snapshot(
            cfg,
            view("kernel", Status.FAIL),
            view("disk", Status.WARN),
            view("battery", Status.WARN),
            view("sleep", Status.PASS),
            view("adapter", Status.PASS, age_s=20.0, stale=True),
            view("stats_api", Status.UNKNOWN),
        )
    )
    shown = counts(page)
    assert list(shown) == list(SUMMARY_STATES) == ["FAIL", "WARN", "STALE", "UNKNOWN", "PASS"]
    # The stale PASS counts as STALE, and the six missing results as UNKNOWN.
    assert shown == {"FAIL": 1, "WARN": 2, "STALE": 1, "UNKNOWN": 7, "PASS": 1}
    assert sum(shown.values()) == len(CHECK_IDS)
    assert page.summary.oldest.text() == "oldest result 20 s ago"
    assert theme.TEXT_DIM not in page.summary.counts["FAIL"].styleSheet()
    page.apply(snapshot(cfg, view("kernel", Status.PASS)))
    assert theme.TEXT_DIM in page.summary.counts["FAIL"].styleSheet()
    assert counts(page)["PASS"] == 1


def test_no_text_says_ready_or_go(page: PreflightPage, cfg: Config) -> None:
    page.apply(snapshot(cfg, *(view(check_id) for check_id in CHECK_IDS), antennas=True))
    words = " ".join(texts(page) + [page.antennas_button.text()]).lower()
    assert re.search(r"\b(ready|go)\b", words) is None


def test_stale_result_is_never_shown_as_pass(page: PreflightPage, cfg: Config) -> None:
    page.apply(snapshot(cfg, view("disk")))
    assert page.rows["disk"].badge.state_text() == "PASS"
    page.apply(snapshot(cfg, view("disk", age_s=12.0, stale=True)))
    row = page.rows["disk"]
    assert row.badge.state_text() == "STALE"
    assert row.ran.text() == "ran 12 s ago"
    assert theme.TEXT_DIM in row.value.styleSheet()
    assert not row.ran.isHidden()
    assert not any("PASS" in text for text in texts(row))
    page.apply(snapshot(cfg, view("disk")))
    assert row.badge.state_text() == "PASS"
    assert theme.TEXT_DIM not in row.value.styleSheet()


def test_missing_result(page: PreflightPage, cfg: Config) -> None:
    def assert_not_run(check_id: str) -> None:
        row = page.rows[check_id]
        assert row.badge.state_text() == "UNKNOWN"
        assert row.ran.text() == "not run yet"
        assert row.value.text() == theme.NO_VALUE

    for check_id in CHECK_IDS:
        assert_not_run(check_id)
    page.apply(snapshot(cfg, view("kernel")))
    for check_id in CHECK_IDS[1:]:
        assert_not_run(check_id)
    page.apply(snapshot(cfg))
    assert_not_run("kernel")


def test_empty_value_is_an_em_dash(page: PreflightPage, cfg: Config) -> None:
    page.apply(snapshot(cfg, view("battery", Status.UNKNOWN, value="")))
    assert page.rows["battery"].value.text() == theme.NO_VALUE


def test_show_and_hide_emit_active(page: PreflightPage) -> None:
    active: list[bool] = []
    page.activeChanged.connect(active.append)
    page.show()
    page.hide()
    assert active == [True, False]


def test_antennas_button_follows_the_snapshot(page: PreflightPage, cfg: Config) -> None:
    toggled: list[tuple[str, bool]] = []
    page.manualToggled.connect(lambda check_id, value: toggled.append((check_id, value)))
    button = page.antennas_button
    page.show()
    for before in (False, True):
        page.apply(snapshot(cfg, antennas=before))
        assert button.isChecked() is before
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        # The request is not displayed as the state.
        assert button.isChecked() is before
    assert toggled == [("antennas", True), ("antennas", False)]
    assert button.text() == "CONFIRMED"
    page.apply(snapshot(cfg))
    assert button.text() == "TAP TO CONFIRM"
    assert len(toggled) == 2


@pytest.mark.usefixtures("themed")
@pytest.mark.parametrize("extra", [(0, 0), (320, 200)])
def test_sizes_and_no_clipping(page: PreflightPage, cfg: Config, extra: tuple[int, int]) -> None:
    """The minimum window less the shell, and a larger window."""
    preflight = cfg.preflight
    parent, worker = preflight.parent_service, preflight.worker_service
    longest = {
        "worker_service": ("not available", f"systemctl could not report on {worker}"),
        "services_enabled": (
            f"{parent}: disabled, {worker}: disabled",
            "both services must be enabled",
        ),
        "network_manager": ("disconnected", "NetworkManager must not manage the adapter"),
    }
    default = ("not available", "the driver's power parameter could not be read")
    views = []
    for check_id in CHECK_IDS:
        value, detail = longest.get(check_id, default)
        views.append(
            view(check_id, Status.UNKNOWN, value=value, detail=detail, age_s=99999.0, stale=True)
        )
    page.apply(snapshot(cfg, *views, antennas=True))
    size = (cfg.ui.min_width + extra[0], cfg.ui.min_height - SHELL_PX + extra[1])
    page.resize(*size)
    page.show()
    QApplication.processEvents()
    assert (page.width(), page.height()) == size
    for check_id, row in page.rows.items():
        # The longest texts fit: nothing is cut with an ellipsis.
        assert row.value.text() == row.value.full_text, check_id
        assert row.detail.text() == row.detail.full_text, check_id
        assert not row.ran.isHidden()
    for child in page.findChildren(QWidget):
        if not child.isVisible():
            continue
        area = QRect(child.mapTo(page, QPoint(0, 0)), child.size())
        assert page.rect().contains(area)
        parent_widget = child.parentWidget()
        assert parent_widget is not None
        assert parent_widget.rect().contains(child.geometry())
        if isinstance(child, QLabel):
            assert child.font().pixelSize() >= theme.SMALL_PX
            if child.wordWrap():
                assert child.height() >= child.heightForWidth(child.width())
            else:
                assert child.width() >= child.sizeHint().width()
                assert child.height() >= child.sizeHint().height()
        if isinstance(child, QPushButton):
            assert min(child.width(), child.height()) >= theme.TOUCH_PX
