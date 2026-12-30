from __future__ import annotations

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
from gcspanel_app.pages.preflight import PreflightPage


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
    assert "Antennas attached and tight" in texts(page)


@pytest.mark.parametrize("status", list(Status))
def test_status_value_detail_and_age(page: PreflightPage, cfg: Config, status: Status) -> None:
    page.apply(snapshot(cfg, view("kernel", status, value="1.2.3", detail="expected 1.2.4")))
    row = page.rows["kernel"]
    assert row.badge.state_text() == status.value
    assert "1.2.3" in row.body.text()
    assert "expected 1.2.4" in row.body.text()
    assert row.ran.text() == "ran 1 s ago"


def test_stale_result_is_never_shown_as_pass(page: PreflightPage, cfg: Config) -> None:
    page.apply(snapshot(cfg, view("disk")))
    assert page.rows["disk"].badge.state_text() == "PASS"
    page.apply(snapshot(cfg, view("disk", age_s=12.0, stale=True)))
    row = page.rows["disk"]
    assert row.badge.state_text() == "STALE"
    assert row.ran.text() == "ran 12 s ago"
    assert theme.TEXT_DIM in row.body.styleSheet()
    assert not any("PASS" in text for text in texts(row))
    page.apply(snapshot(cfg, view("disk")))
    assert row.badge.state_text() == "PASS"
    assert theme.TEXT_DIM not in row.body.styleSheet()


def test_missing_result(page: PreflightPage, cfg: Config) -> None:
    def assert_not_run(check_id: str) -> None:
        row = page.rows[check_id]
        assert row.badge.state_text() == "UNKNOWN"
        assert row.ran.text() == "not run yet"
        assert row.body.text() == theme.NO_VALUE

    for check_id in CHECK_IDS:
        assert_not_run(check_id)
    page.apply(snapshot(cfg, view("kernel")))
    for check_id in CHECK_IDS[1:]:
        assert_not_run(check_id)
    page.apply(snapshot(cfg))
    assert_not_run("kernel")


def test_empty_value_is_an_em_dash(page: PreflightPage, cfg: Config) -> None:
    page.apply(snapshot(cfg, view("battery", Status.UNKNOWN, value="")))
    assert page.rows["battery"].body.text() == theme.NO_VALUE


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
    assert button.text() == "Confirmed"
    page.apply(snapshot(cfg))
    assert button.text() == "Not confirmed"
    assert len(toggled) == 2


@pytest.mark.usefixtures("themed")
@pytest.mark.parametrize("shell_px", [0, 200])
def test_sizes_and_no_clipping(page: PreflightPage, cfg: Config, shell_px: int) -> None:
    """The second height leaves room for the strip, the page bar, and the footer."""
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
    size = (cfg.ui.min_width, cfg.ui.min_height - shell_px)
    page.resize(*size)
    page.show()
    QApplication.processEvents()
    assert (page.width(), page.height()) == size
    for child in page.findChildren(QWidget):
        if not child.isVisible():
            continue
        area = QRect(child.mapTo(page, QPoint(0, 0)), child.size())
        assert page.rect().contains(area)
        parent_widget = child.parentWidget()
        assert parent_widget is not None
        assert parent_widget.rect().contains(child.geometry())
        if isinstance(child, QLabel):
            assert child.font().pointSize() >= theme.BODY_PT
            if child.wordWrap():
                assert child.height() >= child.heightForWidth(child.width())
            else:
                assert child.width() >= child.sizeHint().width()
                assert child.height() >= child.sizeHint().height()
        if isinstance(child, QPushButton):
            assert min(child.width(), child.height()) >= theme.TOUCH_PX
