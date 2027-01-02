"""A snapshot updates the status line, the footer, the marker sheet, and the page in view only.

A page gets the newest snapshot, aged, when it is opened (plan gui-cpu O2).
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from gcspanel.config import LoadedConfig
from gcspanel.control.interlock import decide
from gcspanel.control.types import Action, Permit
from gcspanel.mavlink.types import ArmedState
from gcspanel.system.checks import CHECK_IDS
from gcspanel_app.pages.bench import BenchPage
from gcspanel_app.pages.controls import ControlsPage
from gcspanel_app.pages.preflight import PreflightPage
from gcspanel_app.session import Session
from gcspanel_app.shell.window import MainWindow
from tests.gui.shell.test_window import (
    MakeSnapshot,
    SilentFor,
    armed_badge,
    bench,
    bench_page,
    cfg,
    check,
    controls,
    controls_page,
    offers_controls,
    open_page,
    session,
    snap,
    telemetry,
    telemetry_page,
    themed,
    thermal,
    thermal_page,
    window,
)

# Fixtures used by name in this module.
__all__ = ["cfg", "session", "snap", "themed", "window"]


def preflight_page(window: MainWindow) -> PreflightPage:
    page = window.stack.widget(1)
    assert isinstance(page, PreflightPage)
    return page


def row_states(page: PreflightPage) -> dict[str, str]:
    return {check_id: row.badge.state_text() for check_id, row in page.rows.items()}


def armed_on(page: ControlsPage | BenchPage) -> ArmedState | None:
    """The armed state the page shows; a function, so that each read is a fresh one."""
    return None if page._armed is None else page._armed.state


def bench_offers_changes(page: BenchPage) -> bool:
    return any(button.isEnabled() for button in page._change_buttons)


def test_a_hidden_page_keeps_its_content_while_the_status_line_follows(
    window: MainWindow, snap: MakeSnapshot
) -> None:
    open_page(window, "Link")
    preflight, ctrl = preflight_page(window), controls_page(window)
    before = row_states(preflight)
    value = telemetry(ArmedState.ARMED)
    live = replace(
        snap(),
        telemetry=value,
        controls=controls(value.armed),
        preflight=tuple(check(name) for name in CHECK_IDS),
    )
    window.apply(live)
    assert armed_badge(window)[0] == "ARMED"
    assert row_states(preflight) == before
    assert "PASS" not in before.values()
    assert ctrl._controls is None and ctrl._armed is None
    assert ctrl._unavailable.isVisibleTo(ctrl)
    # Opened, the page shows the newest snapshot at once.
    open_page(window, "Preflight")
    assert set(row_states(preflight).values()) == {"PASS"}


def test_controls_opened_after_arming_offer_no_control(
    window: MainWindow, snap: MakeSnapshot
) -> None:
    """Rule 2: the page reads the armed state when it is opened, with no snapshot or wait."""
    open_page(window, "Controls")
    page = controls_page(window)
    disarmed = telemetry(ArmedState.DISARMED)
    window.apply(replace(snap(), telemetry=disarmed, controls=controls(disarmed.armed)))
    assert offers_controls(page)
    open_page(window, "Link")
    armed = telemetry(ArmedState.ARMED)
    window.apply(replace(snap(), telemetry=armed, controls=controls(armed.armed)))
    assert armed_badge(window)[0] == "ARMED"
    assert armed_on(page) is ArmedState.DISARMED  # hidden
    open_page(window, "Controls")
    assert armed_on(page) is ArmedState.ARMED
    assert not offers_controls(page)
    assert page._controls is not None
    assert all(d.permit is not Permit.ALLOWED for d in page._controls.permits.values())


def test_bench_opened_after_arming_offers_no_change(window: MainWindow, snap: MakeSnapshot) -> None:
    """Rule 2 for the Bench page."""
    open_page(window, "Bench")
    page = bench_page(window)
    disarmed = telemetry(ArmedState.DISARMED)
    window.apply(replace(snap(), telemetry=disarmed, bench=bench()))
    assert bench_offers_changes(page)
    open_page(window, "Link")
    armed = telemetry(ArmedState.ARMED)
    blocked = replace(bench(), gate=decide(Action.SET_POWER, armed.armed))
    assert blocked.gate.permit is Permit.BLOCKED
    window.apply(replace(snap(), telemetry=armed, bench=blocked))
    assert armed_on(page) is ArmedState.DISARMED  # hidden
    open_page(window, "Bench")
    assert armed_on(page) is ArmedState.ARMED
    assert page._bench is not None and page._bench.gate.permit is Permit.BLOCKED
    assert not bench_offers_changes(page)
    assert page._props_button is None or not page._props_button.isEnabled()


def test_a_page_opened_after_silence_shows_stale_values(
    window: MainWindow, snap: MakeSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 5: a hidden page opened after the stale limit shows no value of the old snapshot."""
    window._feed_timer.stop()
    silent = SilentFor(0.0)
    monkeypatch.setattr(window, "_since_snapshot", silent)
    open_page(window, "Link")
    value = telemetry(ArmedState.DISARMED)
    live = replace(
        snap(),
        telemetry=value,
        controls=controls(value.armed),
        bench=bench(),
        preflight=tuple(check(name) for name in CHECK_IDS),
    )
    window.apply(live)
    silent.seconds = 3.5  # past the stale limit of 3 s; no feed check ran
    open_page(window, "Preflight")
    assert set(row_states(preflight_page(window)).values()) == {"STALE"}
    open_page(window, "Telemetry")
    assert telemetry_page(window)._body.isHidden()
    open_page(window, "Controls")
    ctrl = controls_page(window)
    assert ctrl._controls is None and not offers_controls(ctrl)
    open_page(window, "Bench")
    page = bench_page(window)
    assert page._bench is None and page._unavailable.isVisibleTo(page)


def test_a_page_opened_after_a_failure_shows_no_live_value(
    window: MainWindow, session: Session, snap: MakeSnapshot
) -> None:
    open_page(window, "Link")
    value = telemetry(ArmedState.DISARMED)
    live = replace(
        snap(),
        telemetry=value,
        controls=controls(value.armed),
        bench=bench(),
        preflight=tuple(check(name) for name in CHECK_IDS),
    )
    window.apply(live)
    session.failed.emit("RuntimeError")
    open_page(window, "Preflight")
    assert set(row_states(preflight_page(window)).values()) == {"STALE"}
    open_page(window, "Telemetry")
    assert telemetry_page(window)._body.isHidden()
    open_page(window, "Controls")
    ctrl = controls_page(window)
    assert ctrl._controls is None and not offers_controls(ctrl)
    open_page(window, "Bench")
    page = bench_page(window)
    assert page._bench is None and page._unavailable.isVisibleTo(page)


def test_nothing_is_drawn_before_the_first_snapshot(window: MainWindow) -> None:
    open_page(window, "Preflight")
    open_page(window, "Controls")
    assert window.renders == 0
    assert controls_page(window)._controls is None


def test_opening_a_page_draws_the_newest_snapshot(
    window: MainWindow, snap: MakeSnapshot, cfg: LoadedConfig
) -> None:
    """A kept snapshot that waits for its draw is the one a newly opened page shows."""
    open_page(window, "Link")
    window.apply(replace(snap(), telemetry=telemetry(ArmedState.DISARMED)))
    older = telemetry(ArmedState.DISARMED)
    newer = replace(older, inspector=replace(older.inspector, rows=older.inspector.rows[:3]))
    window.offer(replace(snap(), telemetry=newer))
    assert window._pending or cfg.config.ui.render_interval_ms <= 0
    open_page(window, "Telemetry")
    assert not window._pending
    page = telemetry_page(window)
    assert not page._body.isHidden()
    assert page._live is not None and len(page._live.rows) == 3


def test_opening_the_thermal_page_draws_the_newest_snapshot(
    window: MainWindow, snap: MakeSnapshot, cfg: LoadedConfig
) -> None:
    open_page(window, "Link")
    window.apply(replace(snap(), thermal=thermal(50.0)))
    window.offer(replace(snap(), thermal=thermal(55.0, seq=2)))
    assert window._pending or cfg.config.ui.render_interval_ms <= 0
    page = thermal_page(window)
    assert page._unavailable.isVisibleTo(page)
    open_page(window, "Thermal")
    assert not window._pending
    assert not page._unavailable.isVisibleTo(page)
    assert page.cells["air_temp"].value_text() == "55.0 °C"
    assert page._data_seq == 2
