from __future__ import annotations

import re
import tomllib
from typing import Any, TextIO

import pytest

from gcspanel.clock import FakeClock
from gcspanel.sim.ground import (
    CONFIG_DIR,
    CONFIG_PATH,
    DRIVER,
    HELPER_PATH,
    INTERFACE_GLOB,
    MODULE,
    NET_DIR,
    POWER_PARAM,
    POWER_PATH,
    WORKER_SERVICE,
    FakeGroundSystem,
)
from gcspanel.system.readers import CommandResult

UNIT = WORKER_SERVICE


def service_read(system: FakeGroundSystem) -> str | None:
    result = system.readers.run(("systemctl", "is-active", UNIT))
    return None if result is None else result.stdout.strip()


def power_read(system: FakeGroundSystem) -> str | None:
    text = system.readers.read_text(POWER_PATH)
    return None if text is None else text.strip()


def adapters_read(system: FakeGroundSystem) -> list[str]:
    names = system.readers.list_dir(NET_DIR) or ()
    found = []
    for name in names:
        link = system.readers.read_link(f"{NET_DIR}/{name}/device/driver")
        if link is not None and link.endswith(f"/{DRIVER}"):
            found.append(name)
    return found


def run(system: FakeGroundSystem, *argv: str) -> tuple[int, str] | None:
    return system.backend.run(argv, 10.0)


def test_default_state_is_one_active_adapter_in_monitor_mode() -> None:
    system = FakeGroundSystem()
    assert (system.service, system.adapters, system.power_index) == ("active", 1, 1)
    assert (system.mode, system.channel) == ("monitor", 165)
    assert adapters_read(system) == ["sim0"]
    assert service_read(system) == "active"
    assert power_read(system) == "1"


def test_helper_config_is_served_with_the_sim_glob() -> None:
    system = FakeGroundSystem()
    text = system.backend.read_text(CONFIG_PATH)
    assert text is not None
    data = tomllib.loads(text)
    assert data["interface_glob"] == INTERFACE_GLOB == "sim*"
    assert data["module"] == MODULE and data["power_param"] == POWER_PARAM
    assert set(data) == {
        "worker_service",
        "module",
        "driver",
        "power_param",
        "interface_glob",
        "power_allowlist",
        "reload_wait_s",
    }
    system.helper_config = "changed"
    assert system.backend.read_text(CONFIG_PATH) == "changed"


def test_owner_and_mode_of_the_three_paths() -> None:
    system = FakeGroundSystem()
    backend = system.backend
    assert backend.owner_and_mode(HELPER_PATH) == (0, 0o755)
    assert backend.owner_and_mode(CONFIG_DIR) == (0, 0o755)
    assert backend.owner_and_mode(CONFIG_PATH) == (0, 0o644)
    assert backend.owner_and_mode("/elsewhere") is None
    system.set_owner(CONFIG_PATH, 1000, 0o666)
    assert backend.owner_and_mode(CONFIG_PATH) == (1000, 0o666)


def test_euid_defaults_to_root_and_can_be_changed() -> None:
    system = FakeGroundSystem()
    assert system.backend.euid() == 0
    system.euid = 1000
    assert system.backend.euid() == 1000


def test_stop_through_backend_is_read_through_readers() -> None:
    system = FakeGroundSystem()
    assert run(system, "systemctl", "stop", UNIT) == (0, "")
    assert service_read(system) == "inactive"
    result = system.readers.run(("systemctl", "is-active", UNIT))
    assert result is not None and result.returncode != 0
    assert run(system, "systemctl", "start", UNIT) == (0, "")
    assert service_read(system) == "active"


def test_start_without_adapter_leaves_service_failed() -> None:
    system = FakeGroundSystem(service="inactive", adapters=0)
    status = run(system, "systemctl", "start", UNIT)
    assert status is not None and status[0] != 0
    assert system.service == "failed"
    assert service_read(system) == "failed"


def test_start_sets_monitor_mode_and_channel_and_keeps_power() -> None:
    system = FakeGroundSystem(service="inactive", power_index=7, channel=149)
    assert system.mode == "managed" and system.channel is None
    assert run(system, "systemctl", "restart", UNIT) == (0, "")
    assert (system.mode, system.channel, system.power_index) == ("monitor", 149, 7)
    info = system.readers.run(("iw", "dev", "sim0", "info"))
    assert info is not None and info.returncode == 0
    assert re.search(r"^\s*type (\S+)", info.stdout, re.M)[1] == "monitor"  # type: ignore[index]
    assert re.search(r"^\s*channel ([0-9]+)", info.stdout, re.M)[1] == "149"  # type: ignore[index]


def test_unknown_unit_is_not_started() -> None:
    system = FakeGroundSystem(service="inactive")
    status = run(system, "systemctl", "start", "other")
    assert status is not None and status[0] != 0
    assert system.service == "inactive"


@pytest.mark.parametrize(
    ("mbm", "index"), [("-500", 5), ("-6300", 63), ("-9900", 63), ("0", 0), ("300", 0)]
)
def test_set_txpower_sets_the_index(mbm: str, index: int) -> None:
    system = FakeGroundSystem()
    assert run(system, "iw", "dev", "sim0", "set", "txpower", "fixed", mbm) == (0, "")
    assert system.power_index == index
    assert power_read(system) == str(index)


def test_set_txpower_on_a_missing_interface_fails() -> None:
    system = FakeGroundSystem()
    status = run(system, "iw", "dev", "sim1", "set", "txpower", "fixed", "-500")
    assert status is not None and status[0] != 0
    assert system.power_index == 1


def test_module_removal_fails_while_service_is_active() -> None:
    system = FakeGroundSystem()
    status = run(system, "modprobe", "-r", MODULE)
    assert status is not None and status[0] != 0
    assert system.adapters == 1


def test_reload_brings_adapter_back_after_polls_at_boot_power() -> None:
    system = FakeGroundSystem(power_index=9, boot_power_index=3)
    assert run(system, "systemctl", "stop", UNIT) == (0, "")
    assert run(system, "modprobe", "-r", MODULE) == (0, "")
    assert system.adapters == 0 and system.power_index is None
    assert power_read(system) is None
    assert run(system, "modprobe", MODULE) == (0, "")
    assert power_read(system) == "3"
    # Two polls see no adapter; the third sees it.
    assert adapters_read(system) == []
    assert system.backend.list_dir(NET_DIR) == ("lo",)
    assert adapters_read(system) == ["sim0"]
    assert (system.mode, system.channel) == ("managed", None)
    info = system.readers.run(("iw", "dev", "sim0", "info"))
    assert info is not None and "channel" not in info.stdout
    assert run(system, "systemctl", "start", UNIT) == (0, "")
    assert (system.service, system.mode, system.channel) == ("active", "monitor", 165)
    assert system.power_index == 3


def test_reload_can_bring_back_other_adapter_counts() -> None:
    system = FakeGroundSystem(service="inactive")
    system.adapters_after_reload = 2
    system.polls_before_adapter = 0
    run(system, "modprobe", "-r", MODULE)
    run(system, "modprobe", MODULE)
    assert adapters_read(system) == ["sim0", "sim1"]


def test_commands_are_recorded_in_order() -> None:
    system = FakeGroundSystem()
    run(system, "systemctl", "stop", UNIT)
    run(system, "modprobe", "-r", MODULE)
    system.readers.run(("systemctl", "is-active", UNIT))
    assert system.commands == [("systemctl", "stop", UNIT), ("modprobe", "-r", MODULE)]


def test_fail_next_affects_one_matching_call() -> None:
    system = FakeGroundSystem()
    system.fail_next("systemctl", "stop", exit_status=4)
    assert run(system, "systemctl", "start", UNIT) == (0, "")
    assert run(system, "systemctl", "stop", UNIT) == (4, "")
    assert system.service == "active"
    assert run(system, "systemctl", "stop", UNIT) == (0, "")
    assert system.service == "inactive"
    assert len(system.commands) == 3


def test_hang_next_affects_one_matching_call() -> None:
    system = FakeGroundSystem(service="inactive")
    system.hang_next("modprobe")
    assert run(system, "modprobe", "-r", MODULE) is None
    assert system.adapters == 1
    assert run(system, "modprobe", "-r", MODULE) == (0, "")
    assert system.adapters == 0


def test_backend_refuses_an_unmodeled_command() -> None:
    system = FakeGroundSystem()
    with pytest.raises(ValueError):
        run(system, "reboot")


@pytest.mark.parametrize(
    "argv",
    [
        ("systemctl", "stop", UNIT),
        ("modprobe", "-r", MODULE),
        ("iw", "dev", "sim0", "set", "txpower", "fixed", "-500"),
        ("cat", "/etc/passwd"),
    ],
)
def test_readers_refuse_commands_outside_the_allowed_list(argv: tuple[str, ...]) -> None:
    system = FakeGroundSystem()
    with pytest.raises(ValueError):
        system.readers.run(argv)
    assert system.commands == []
    assert system.service == "active"


def test_readers_other_queries() -> None:
    system = FakeGroundSystem()
    readers = system.readers
    assert readers.run(("systemctl", "is-enabled", UNIT)) == CommandResult(0, "enabled\n")
    nmcli = readers.run(("nmcli", "-t", "-f", "DEVICE,STATE", "device", "status"))
    assert nmcli is not None and "sim0" in nmcli.stdout
    missing = readers.run(("iw", "dev", "sim1", "info"))
    assert missing is not None and missing.returncode != 0
    assert readers.list_dir("/elsewhere") is None
    assert readers.read_link(f"{NET_DIR}/lo/device/driver") is None


def test_sleep_advances_a_given_clock() -> None:
    clock = FakeClock()
    system = FakeGroundSystem(clock=clock)
    system.backend.sleep(0.5)
    assert clock.monotonic() == 1000.5
    FakeGroundSystem().backend.sleep(0.5)  # no clock: returns at once


class HelperStub:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], *, backend: Any, stdout: TextIO) -> int:
        self.calls.append(argv)
        stdout.write(f'{{"v": 1, "euid": {backend.euid()}}}\n')
        return 0


@pytest.mark.parametrize(
    ("argv", "args"),
    [
        (("pkexec", HELPER_PATH, "link-stop"), ["link-stop"]),
        (("sudo", "-n", HELPER_PATH, "reload-driver"), ["reload-driver"]),
        (("pkexec", HELPER_PATH, "set-power", "5"), ["set-power", "5"]),
    ],
)
def test_launcher_runs_helper_main_in_process(argv: tuple[str, ...], args: list[str]) -> None:
    system = FakeGroundSystem()
    stub = HelperStub()
    launch = system.launcher(stub)
    assert launch(argv, 90.0) == (0, '{"v": 1, "euid": 0}\n')
    assert stub.calls == [args]
    assert system.launches == [argv]


@pytest.mark.parametrize(
    "argv",
    [
        ("pkexec", "/tmp/helper", "link-stop"),
        ("sudo", HELPER_PATH, "link-stop"),
        ("sh", "-c", HELPER_PATH),
        ("pkexec", HELPER_PATH),
        ("pkexec", HELPER_PATH, "link-stop", "1"),
        ("pkexec", HELPER_PATH, "set-power"),
        ("pkexec", HELPER_PATH, "set-power", "-1"),
        ("pkexec", HELPER_PATH, "format-disk"),
    ],
)
def test_launcher_rejects_other_shapes(argv: tuple[str, ...]) -> None:
    system = FakeGroundSystem()
    stub = HelperStub()
    with pytest.raises(ValueError):
        system.launcher(stub)(argv, 90.0)
    assert stub.calls == []


def test_launch_exit_returns_status_without_reply() -> None:
    system = FakeGroundSystem()
    stub = HelperStub()
    system.launch_exit = 126
    assert system.launcher(stub)(("pkexec", HELPER_PATH, "link-start"), 90.0) == (126, "")
    assert stub.calls == []
