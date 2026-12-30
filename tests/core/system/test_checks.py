from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest

from gcspanel.clock import FakeClock
from gcspanel.config import Config, load_config
from gcspanel.system.checks import CHECK_IDS, CheckResult, LinkFacts, Status, run_checks
from gcspanel.system.readers import CommandResult

HOME = "/fake-home"
WORKER_ACTIVE = ("systemctl", "is-active", "wifibroadcast@gs")
PARENT_ENABLED = ("systemctl", "is-enabled", "wifibroadcast")
WORKER_ENABLED = ("systemctl", "is-enabled", "wifibroadcast@gs")
NMCLI = ("nmcli", "-t", "-f", "DEVICE,STATE", "device", "status")
IW = ("iw", "dev", "sim0", "info")
NET = "/sys/class/net"
DRIVER = f"{NET}/sim0/device/driver"
POWER = "/sys/class/power_supply"
CAPACITY = f"{POWER}/BAT0/capacity"
POWER_INDEX = "/sys/module/88XXau_wfb/parameters/rtw_tx_pwr_idx_override"
SLEEP = f"{HOME}/.config/powerdevilrc"
IW_TEXT = "Interface sim0\n\tifindex 4\n\ttype {}\n\tchannel {} (5825 MHz), width: 20 MHz\n"


def ok(text: str) -> CommandResult:
    return CommandResult(0, text)


@dataclass
class FakeReaders:
    """A healthy ground station. Tests replace single entries; None means unreadable."""

    commands: dict[tuple[str, ...], CommandResult | None] = field(
        default_factory=lambda: {
            WORKER_ACTIVE: ok("active\n"),
            PARENT_ENABLED: ok("enabled\n"),
            WORKER_ENABLED: ok("enabled\n"),
            NMCLI: ok("lo:unmanaged\nsim0:unmanaged\n"),
            IW: ok(IW_TEXT.format("monitor", 165)),
        }
    )
    texts: dict[str, str | None] = field(
        default_factory=lambda: {
            POWER_INDEX: "30\n",
            CAPACITY: "80\n",
            SLEEP: "[AC][SuspendAndShutdown]\nAutoSuspendAction=0\n",
        }
    )
    dirs: dict[str, tuple[str, ...] | None] = field(
        default_factory=lambda: {NET: ("lo", "sim0"), POWER: ("AC", "BAT0")}
    )
    links: dict[str, str | None] = field(
        default_factory=lambda: {DRIVER: "../../bus/usb/drivers/rtl88xxau_wfb"}
    )
    free_mb: float | None = 1000.0
    kernel: str | None = "1.2.3-test"

    def run(self, argv: tuple[str, ...]) -> CommandResult | None:
        return self.commands.get(argv)

    def read_text(self, path: str) -> str | None:
        return self.texts.get(path)

    def list_dir(self, path: str) -> tuple[str, ...] | None:
        return self.dirs.get(path)

    def read_link(self, path: str) -> str | None:
        return self.links.get(path)

    def disk_free_mb(self, path: str) -> float | None:
        return self.free_mb

    def kernel_release(self) -> str | None:
        return self.kernel


@pytest.fixture(autouse=True)
def fake_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", HOME)


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    base = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config
    return preflight(base, interface_glob="sim*", expected_kernel="1.2.3-test")


def preflight(cfg: Config, **changes: Any) -> Config:
    return replace(cfg, preflight=replace(cfg.preflight, **changes))


HEALTHY_LINK = LinkFacts(last_record_age_s=0.5, wfb_version="1.0")


def run(
    cfg: Config, readers: FakeReaders, link: LinkFacts = HEALTHY_LINK
) -> dict[str, CheckResult]:
    results = run_checks(cfg, readers, FakeClock(), link=link, data_path="/fake-data")
    assert tuple(r.check_id for r in results) == CHECK_IDS
    for result in results:
        assert "sim0" not in result.value + result.detail
        assert HOME not in result.value + result.detail
    return {r.check_id: r for r in results}


def test_healthy_station_passes_every_check(cfg: Config) -> None:
    results = run(cfg, FakeReaders())
    assert {r.check_id: r.value for r in results.values() if r.status is Status.PASS} == {
        "kernel": "1.2.3-test",
        "worker_service": "active",
        "services_enabled": "wifibroadcast: enabled, wifibroadcast@gs: enabled",
        "adapter": "1 adapter, driver rtl88xxau_wfb",
        "network_manager": "unmanaged",
        "mode_channel": "monitor, ch 165",
        "power_index": "30",
        "stats_api": "last record 0.5 s ago",
        "wfb_version": "1.0",
        "battery": "80 %",
        "disk": "1000 MB free",
        "sleep": "automatic suspend off",
    }


def test_unreadable_system_is_unknown_everywhere(cfg: Config) -> None:
    readers = FakeReaders({}, {}, {}, {}, free_mb=None, kernel=None)
    results = run(cfg, readers, LinkFacts(None, None))
    assert {r.status for r in results.values()} == {Status.UNKNOWN}


def test_results_carry_the_time_each_check_started(cfg: Config) -> None:
    clock = FakeClock(mono=50.0, utc=5000.0)

    class SlowReaders(FakeReaders):
        def run(self, argv: tuple[str, ...]) -> CommandResult | None:
            clock.advance(1.0)
            return super().run(argv)

    results = run_checks(cfg, SlowReaders(), clock, link=HEALTHY_LINK, data_path="/fake-data")
    times = {r.check_id: (r.ran_mono, r.ran_utc) for r in results}
    assert times["worker_service"] == (50.0, 5000.0)
    assert times["services_enabled"] == (51.0, 5001.0)
    assert times["adapter"] == (53.0, 5003.0)


def test_kernel(cfg: Config) -> None:
    assert run(cfg, FakeReaders(kernel="9.9"))["kernel"].status is Status.FAIL
    result = run(preflight(cfg, expected_kernel=""), FakeReaders())["kernel"]
    assert result.status is Status.UNKNOWN
    assert result.value == "1.2.3-test"
    assert "not configured" in result.detail


@pytest.mark.parametrize(
    ("argv", "result", "check_id", "status", "value"),
    [
        (WORKER_ACTIVE, CommandResult(3, "inactive\n"), "worker_service", "FAIL", "inactive"),
        (WORKER_ACTIVE, CommandResult(1, ""), "worker_service", "FAIL", "no state reported"),
        (
            PARENT_ENABLED,
            CommandResult(1, "disabled\n"),
            "services_enabled",
            "FAIL",
            "wifibroadcast: disabled, wifibroadcast@gs: enabled",
        ),
        (WORKER_ENABLED, None, "services_enabled", "UNKNOWN", "not available"),
        (NMCLI, ok("sim0:disconnected\n"), "network_manager", "FAIL", "disconnected"),
        (NMCLI, ok("sim01:unmanaged\n"), "network_manager", "FAIL", "not listed"),
        (NMCLI, CommandResult(8, ""), "network_manager", "UNKNOWN", "not available"),
        (IW, ok(IW_TEXT.format("managed", 165)), "mode_channel", "FAIL", "managed, ch 165"),
        (IW, ok(IW_TEXT.format("monitor", 16)), "mode_channel", "FAIL", "monitor, ch 16"),
        (IW, ok("\ttype monitor\n"), "mode_channel", "FAIL", "monitor, no channel"),
        (IW, CommandResult(237, ""), "mode_channel", "UNKNOWN", "not available"),
    ],
)
def test_command_checks(
    cfg: Config,
    argv: tuple[str, ...],
    result: CommandResult | None,
    check_id: str,
    status: str,
    value: str,
) -> None:
    readers = FakeReaders()
    readers.commands[argv] = result
    found = run(cfg, readers)[check_id]
    assert (found.status.value, found.value) == (status, value)


def test_invalid_configured_unit_is_unknown(cfg: Config) -> None:
    class StrictReaders(FakeReaders):
        def run(self, argv: tuple[str, ...]) -> CommandResult | None:
            assert "bad unit" not in argv
            return super().run(argv)

    results = run(preflight(cfg, worker_service="bad unit"), StrictReaders())
    assert results["worker_service"].status is Status.UNKNOWN
    assert results["services_enabled"].status is Status.UNKNOWN


@pytest.mark.parametrize("names", [("lo",), ("sim0", "sim1")])
def test_adapter_count(cfg: Config, names: tuple[str, ...]) -> None:
    readers = FakeReaders()
    readers.dirs[NET] = names
    results = run(cfg, readers)
    count = len([n for n in names if n != "lo"])
    assert results["adapter"].status is Status.FAIL
    assert results["adapter"].value == f"{count} adapters"
    assert results["network_manager"].status is Status.UNKNOWN
    assert results["mode_channel"].status is Status.UNKNOWN


@pytest.mark.parametrize(
    ("link", "status"),
    [("../drivers/other", "FAIL"), ("../drivers/not_rtl88xxau_wfb", "FAIL"), (None, "UNKNOWN")],
)
def test_adapter_driver(cfg: Config, link: str | None, status: str) -> None:
    readers = FakeReaders()
    readers.links[DRIVER] = link
    assert run(cfg, readers)["adapter"].status.value == status


@pytest.mark.parametrize(
    ("path", "text", "check_id", "status"),
    [
        (POWER_INDEX, "0\n", "power_index", "WARN"),
        (POWER_INDEX, "junk", "power_index", "UNKNOWN"),
        (CAPACITY, "20", "battery", "PASS"),
        (CAPACITY, "19", "battery", "WARN"),
        (CAPACITY, None, "battery", "UNKNOWN"),
        (SLEEP, "[AC][SuspendAndShutdown]\nAutoSuspendAction=1\n", "sleep", "WARN"),
        (SLEEP, "[AC][SuspendAndShutdown]\nOther=0\n", "sleep", "UNKNOWN"),
        (SLEEP, "[Battery][SuspendAndShutdown]\nAutoSuspendAction=0\n", "sleep", "UNKNOWN"),
        (SLEEP, "[AC][SuspendAndShutdown]\nAutoSuspendAction=\n", "sleep", "UNKNOWN"),
    ],
)
def test_file_checks(cfg: Config, path: str, text: str | None, check_id: str, status: str) -> None:
    readers = FakeReaders()
    readers.texts[path] = text
    assert run(cfg, readers)[check_id].status.value == status


def test_no_battery_is_unknown(cfg: Config) -> None:
    readers = FakeReaders()
    readers.dirs[POWER] = ("AC",)
    assert run(cfg, readers)["battery"].status is Status.UNKNOWN


def test_lowest_of_several_batteries_counts(cfg: Config) -> None:
    readers = FakeReaders()
    readers.dirs[POWER] = ("BAT0", "BAT1")
    readers.texts[f"{POWER}/BAT1/capacity"] = "5"
    result = run(cfg, readers)["battery"]
    assert (result.status, result.value) == (Status.WARN, "5 %")


def test_low_disk_space_warns(cfg: Config) -> None:
    assert run(cfg, FakeReaders(free_mb=499.9))["disk"].status is Status.WARN
    assert run(cfg, FakeReaders(free_mb=500.0))["disk"].status is Status.PASS


def test_statistics_age(cfg: Config) -> None:
    assert run(cfg, FakeReaders(), LinkFacts(3.0, None))["stats_api"].status is Status.PASS
    assert run(cfg, FakeReaders(), LinkFacts(3.1, None))["stats_api"].status is Status.FAIL


def test_version_comparison(cfg: Config) -> None:
    expecting = replace(cfg, wfb=replace(cfg.wfb, expected_version="1.0"))
    assert run(expecting, FakeReaders())["wfb_version"].status is Status.PASS
    result = run(expecting, FakeReaders(), LinkFacts(0.5, "2.0"))["wfb_version"]
    assert (result.status, result.value) == (Status.WARN, "2.0")
