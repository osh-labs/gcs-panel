"""Contract of the root helper, gcspanel.control.helper (Ref D). S7 and S15 must keep it passing.

Every test drives `main` with the scripted backend below. It records every call and never starts
a program. `RealBackend.run` is tested only for the refusal of a shape that is not allowed.
"""

from __future__ import annotations

import io
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from gcspanel.control import helper
from gcspanel.control.helper import (
    COMMAND_TIMEOUT_S,
    COMMANDS,
    CONFIG_DIR,
    CONFIG_PATH,
    EXIT,
    HELPER_PATH,
    PROTOCOL,
    RealBackend,
    is_helper_command,
    main,
)

UNIT = "wfb@test"
MODULE = "simmod"
DRIVER = "simdrv"
PARAM = "sim_pwr_override"
PARAM_PATH = f"/sys/module/{MODULE}/parameters/{PARAM}"
NET = "/sys/class/net"
INTERFACES = ("sim0", "sim1")
REPLY_KEYS = {"v", "command", "ok", "code", "detail", "steps", "state"}

SETTINGS: dict[str, str] = {
    "worker_service": f'"{UNIT}"',
    "module": f'"{MODULE}"',
    "driver": f'"{DRIVER}"',
    "power_param": f'"{PARAM}"',
    "interface_glob": '"sim*"',
    "power_allowlist": "[1, 20]",
    "reload_wait_s": "2",
}


def toml(values: dict[str, str]) -> str:
    return "".join(f"{key} = {value}\n" for key, value in values.items())


Result = tuple[int, str] | None


class ScriptBackend:
    """Scripted system. Adapters are names mapped to the driver link target."""

    def __init__(self) -> None:
        self.euid_value = 0
        self.owners: dict[str, tuple[int, int] | None] = {
            HELPER_PATH: (0, 0o755),
            CONFIG_DIR: (0, 0o755),
            CONFIG_PATH: (0, 0o644),
        }
        self.files: dict[str, str] = {CONFIG_PATH: toml(SETTINGS), PARAM_PATH: "1\n"}
        self.adapters: dict[str, str] = {"sim0": f"../../../bus/usb/drivers/{DRIVER}"}
        self.net_readable = True
        self.results: dict[tuple[str, ...], Result] = {}
        self.service = "active"
        self.power_applies = True
        # After `modprobe`: the adapters that return, and the list calls before they appear.
        self.after_load: dict[str, str] | None = None
        self.appear_after = 0
        self._loaded_lists: int | None = None
        self.calls: list[tuple[str, Any]] = []
        self.runs: list[tuple[str, ...]] = []
        self.timeouts: list[float] = []
        self.sleeps: list[float] = []

    def euid(self) -> int:
        self.calls.append(("euid", None))
        return self.euid_value

    def run(self, argv: tuple[str, ...], timeout_s: float) -> Result:
        self.calls.append(("run", argv))
        assert is_helper_command(argv), argv
        self.runs.append(argv)
        self.timeouts.append(timeout_s)
        if argv[:2] == ("systemctl", "is-active"):
            return self.results.get(
                argv, (0 if self.service == "active" else 3, self.service + "\n")
            )
        result = self.results.get(argv, (0, ""))
        if result is not None and result[0] == 0:
            self._apply(argv)
        return result

    def _apply(self, argv: tuple[str, ...]) -> None:
        if argv[0] == "iw" and self.power_applies:
            self.files[PARAM_PATH] = f"{-int(argv[-1]) // 100}\n"
        elif argv == ("modprobe", "-r", MODULE):
            self.adapters = {}
        elif argv == ("modprobe", MODULE):
            self._loaded_lists = 0
        elif argv[0] == "systemctl" and argv[1] in ("start", "restart"):
            self.service = "active"
        elif argv[0] == "systemctl" and argv[1] == "stop":
            self.service = "inactive"

    def read_text(self, path: str) -> str | None:
        self.calls.append(("read_text", path))
        return self.files.get(path)

    def list_dir(self, path: str) -> tuple[str, ...] | None:
        self.calls.append(("list_dir", path))
        assert path == NET
        if self._loaded_lists is not None:
            if self.after_load is not None and self._loaded_lists >= self.appear_after:
                self.adapters = dict(self.after_load)
            self._loaded_lists += 1
        return tuple(self.adapters) if self.net_readable else None

    def read_link(self, path: str) -> str | None:
        self.calls.append(("read_link", path))
        for name, target in self.adapters.items():
            if path == f"{NET}/{name}/device/driver":
                return target
        return None

    def owner_and_mode(self, path: str) -> tuple[int, int] | None:
        self.calls.append(("owner_and_mode", path))
        return self.owners.get(path)

    def sleep(self, seconds: float) -> None:
        self.calls.append(("sleep", seconds))
        self.sleeps.append(seconds)


def call(backend: ScriptBackend, *argv: str) -> dict[str, Any]:
    out = io.StringIO()
    status = main(list(argv), backend=backend, stdout=out)
    text = out.getvalue()
    assert text.endswith("\n") and text.count("\n") == 1
    reply = json.loads(text)
    assert isinstance(reply, dict) and set(reply) == REPLY_KEYS
    assert reply["v"] == PROTOCOL
    assert status == EXIT[reply["code"]]
    assert reply["ok"] is (reply["code"] == "OK")
    assert isinstance(reply["detail"], str)
    assert reply["state"] is None or set(reply["state"]) == {"service", "adapters", "power_index"}
    # Never an interface name or a path.
    for word in (*INTERFACES, "/"):
        assert word not in text
    return reply


def backend_with(**changes: Any) -> ScriptBackend:
    backend = ScriptBackend()
    for key, value in changes.items():
        setattr(backend, key, value)
    return backend


def two_adapters() -> dict[str, str]:
    target = f"../drivers/{DRIVER}"
    return {"sim0": target, "sim1": target}


# -- Constants --------------------------------------------------------------------------------


def test_constants() -> None:
    assert HELPER_PATH == "/usr/local/libexec/gcspanel-helper"
    assert CONFIG_DIR == "/etc/gcspanel"
    assert CONFIG_PATH == "/etc/gcspanel/helper.toml"
    assert PROTOCOL == 1
    assert COMMANDS == ("link-start", "link-stop", "link-restart", "set-power", "reload-driver")
    assert dict(EXIT) == {
        "OK": 0,
        "USAGE": 2,
        "CONFIG": 3,
        "NOT_ALLOWED": 4,
        "ADAPTER": 5,
        "COMMAND_FAILED": 6,
        "TIMEOUT": 7,
    }
    assert COMMAND_TIMEOUT_S == 10.0


# -- 1. Arguments -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        (),
        ("unknown",),
        ("link-start", "extra"),
        ("link-stop", "sim0"),
        ("reload-driver", MODULE),
        ("set-power",),
        ("set-power", "high"),
        ("set-power", "1.5"),
        ("set-power", "1", "2"),
        ("set-power", "+1"),
        ("set-power", "01"),
        ("set-power", " 1"),
        ("set-power", "1\n"),
        ("set-power", "1" * 40),
        ("set-power", "-i"),
        ("--help",),
        ("-i",),
        ("link-start", "--help"),
        ("--help", "link-start"),
        ("-i", "set-power", "1"),
        ("LINK-START",),
        ("",),
    ],
)
def test_bad_arguments_give_usage_and_no_backend_call(argv: Sequence[str]) -> None:
    backend = ScriptBackend()
    reply = call(backend, *argv)
    assert reply["code"] == "USAGE"
    assert reply["steps"] == [] and reply["state"] is None
    assert backend.calls == []


def test_usage_names_only_a_known_command() -> None:
    assert call(ScriptBackend(), "set-power")["command"] == "set-power"
    assert call(ScriptBackend(), "rm -rf")["command"] is None


# -- 2 and 3. Trust ---------------------------------------------------------------------------


def assert_refused(backend: ScriptBackend, code: str, *argv: str) -> dict[str, Any]:
    reply = call(backend, *argv)
    assert reply["code"] == code
    assert backend.runs == []
    assert reply["steps"] == [] and reply["state"] is None
    return reply


@pytest.mark.parametrize("command", COMMANDS)
def test_not_root_gives_config(command: str) -> None:
    argv = (command, "1") if command == "set-power" else (command,)
    reply = assert_refused(backend_with(euid_value=1000), "CONFIG", *argv)
    assert reply["detail"] == "must run as root"


@pytest.mark.parametrize("path", [HELPER_PATH, CONFIG_DIR, CONFIG_PATH])
@pytest.mark.parametrize(
    "owner",
    [(1000, 0o755), (0, 0o775), (0, 0o757), (0, 0o777), (0, 0o666), None],
    ids=["wrong-owner", "group-writable", "other-writable", "both", "file-writable", "missing"],
)
def test_untrusted_path_gives_config(path: str, owner: tuple[int, int] | None) -> None:
    backend = ScriptBackend()
    backend.owners[path] = owner
    assert_refused(backend, "CONFIG", "link-start")
    assert ("read_text", CONFIG_PATH) not in backend.calls


# -- 4. Configuration -------------------------------------------------------------------------


def config_case(**changes: str | None) -> str:
    values = dict(SETTINGS)
    for key, value in changes.items():
        if value is None:
            del values[key]
        else:
            values[key] = value
    return toml(values)


BAD_CONFIGS: list[tuple[str, str]] = [
    *((f"missing-{key}", config_case(**{key: None})) for key in SETTINGS),
    ("unknown-key", config_case(extra='"x"')),
    ("not-toml", "worker_service = \n"),
    ("empty", ""),
    ("service-type", config_case(worker_service="1")),
    ("service-leading-dash", config_case(worker_service='"-wfb"')),
    ("service-space", config_case(worker_service='"wfb gs"')),
    ("service-empty", config_case(worker_service='""')),
    ("module-type", config_case(module="[1]")),
    ("module-dash", config_case(module='"sim-mod"')),
    ("driver-type", config_case(driver="true")),
    ("driver-slash", config_case(driver='"a/b"')),
    ("param-type", config_case(power_param="1.0")),
    ("param-dot", config_case(power_param='"a.b"')),
    ("glob-type", config_case(interface_glob="2")),
    ("glob-upper", config_case(interface_glob='"SIM*"')),
    ("glob-bracket", config_case(interface_glob='"sim[0]"')),
    ("allow-type", config_case(power_allowlist='"1"')),
    ("allow-empty", config_case(power_allowlist="[]")),
    ("allow-zero", config_case(power_allowlist="[0]")),
    ("allow-64", config_case(power_allowlist="[1, 64]")),
    ("allow-float", config_case(power_allowlist="[1.0]")),
    ("allow-bool", config_case(power_allowlist="[true]")),
    ("allow-text", config_case(power_allowlist='["1"]')),
    ("wait-type", config_case(reload_wait_s='"10"')),
    ("wait-float", config_case(reload_wait_s="10.0")),
    ("wait-bool", config_case(reload_wait_s="true")),
    ("wait-zero", config_case(reload_wait_s="0")),
    ("wait-31", config_case(reload_wait_s="31")),
]


@pytest.mark.parametrize("text", [c[1] for c in BAD_CONFIGS], ids=[c[0] for c in BAD_CONFIGS])
def test_bad_configuration_gives_config(text: str) -> None:
    backend = ScriptBackend()
    backend.files[CONFIG_PATH] = text
    assert_refused(backend, "CONFIG", "link-start")


def test_unreadable_configuration_gives_config() -> None:
    backend = ScriptBackend()
    del backend.files[CONFIG_PATH]
    assert_refused(backend, "CONFIG", "link-stop")


def test_shipped_configuration_is_accepted() -> None:
    backend = ScriptBackend()
    backend.files[CONFIG_PATH] = toml(
        {
            "worker_service": '"wifibroadcast@gs"',
            "module": '"88XXau_wfb"',
            "driver": '"rtl88xxau_wfb"',
            "power_param": '"rtw_tx_pwr_idx_override"',
            "interface_glob": '"wlx*"',
            "power_allowlist": "[1]",
            "reload_wait_s": "10",
        }
    )
    assert call(backend, "link-stop")["code"] == "OK"
    assert backend.runs[0] == ("systemctl", "stop", "wifibroadcast@gs")


# -- 5. set-power -----------------------------------------------------------------------------


@pytest.mark.parametrize("index", ["0", "64", "-1", "2", "63"])
def test_power_index_not_allowed(index: str) -> None:
    assert_refused(ScriptBackend(), "NOT_ALLOWED", "set-power", index)


def test_set_power_sends_exact_command_and_reads_back() -> None:
    backend = ScriptBackend()
    reply = call(backend, "set-power", "20")
    assert reply["code"] == "OK" and reply["ok"] is True and reply["command"] == "set-power"
    assert backend.runs == [
        ("iw", "dev", "sim0", "set", "txpower", "fixed", "-2000"),
        ("systemctl", "is-active", UNIT),
    ]
    assert ("read_text", PARAM_PATH) in backend.calls
    assert reply["steps"] == [["iw-set-txpower", 0]]
    assert reply["state"] == {"service": "active", "adapters": 1, "power_index": 20}
    assert all(t == COMMAND_TIMEOUT_S for t in backend.timeouts)


@pytest.mark.parametrize("readback", ["7\n", "", "x", None])
def test_set_power_readback_differs(readback: str | None) -> None:
    backend = backend_with(power_applies=False)
    if readback is None:
        del backend.files[PARAM_PATH]
    else:
        backend.files[PARAM_PATH] = readback
    reply = call(backend, "set-power", "20")
    assert reply["code"] == "COMMAND_FAILED"
    assert reply["steps"] == [["iw-set-txpower", 0]]


# -- 6. Adapter rule --------------------------------------------------------------------------

ADAPTER_SETS: dict[int, dict[str, str]] = {
    0: {},
    1: {"sim0": f"../drivers/{DRIVER}"},
    2: two_adapters(),
}
# Rows of the table in Ref D: the counts that pass.
ADAPTER_RULE: dict[str, set[int]] = {
    "link-start": {1},
    "link-restart": {1},
    "link-stop": {0, 1, 2},
    "set-power": {1},
    "reload-driver": {0, 1},
}


@pytest.mark.parametrize("count", [0, 1, 2])
@pytest.mark.parametrize("command", COMMANDS)
def test_adapter_rule(command: str, count: int) -> None:
    backend = backend_with(adapters=dict(ADAPTER_SETS[count]), after_load=ADAPTER_SETS[1])
    argv = (command, "1") if command == "set-power" else (command,)
    reply = call(backend, *argv)
    if count in ADAPTER_RULE[command]:
        assert reply["code"] == "OK"
    else:
        assert reply["code"] == "ADAPTER"
        assert backend.runs == [] and reply["state"] is None


@pytest.mark.parametrize("command", ["link-start", "set-power"])
def test_adapter_with_other_driver_is_not_counted(command: str) -> None:
    adapters = {"sim0": "../drivers/otherdrv", "sim1": f"../drivers/{DRIVER}"}
    backend = backend_with(adapters=adapters)
    argv = (command, "1") if command == "set-power" else (command,)
    assert call(backend, *argv)["code"] == "OK"
    if command == "set-power":
        assert backend.runs[0] == ("iw", "dev", "sim1", "set", "txpower", "fixed", "-100")


def test_adapter_rule_ignores_names_outside_the_glob_and_suffix_matches() -> None:
    target = f"../drivers/{DRIVER}"
    adapters = {
        "sim0": target,
        "eth0": target,
        "sim-x": target,
        "Sim1": target,
        "sim2": f"../drivers/x{DRIVER}",
    }
    backend = backend_with(adapters=adapters)
    reply = call(backend, "link-start")
    assert reply["code"] == "OK"
    assert reply["state"]["adapters"] == 1


@pytest.mark.parametrize("command", ["link-start", "set-power", "reload-driver"])
def test_unlisted_adapters_give_adapter(command: str) -> None:
    argv = (command, "1") if command == "set-power" else (command,)
    assert_refused(backend_with(net_readable=False), "ADAPTER", *argv)


# -- Steps ------------------------------------------------------------------------------------

SIMPLE = {
    "link-start": ("systemctl-start", ("systemctl", "start", UNIT)),
    "link-stop": ("systemctl-stop", ("systemctl", "stop", UNIT)),
    "link-restart": ("systemctl-restart", ("systemctl", "restart", UNIT)),
}


@pytest.mark.parametrize("command", list(SIMPLE))
def test_service_command_steps(command: str) -> None:
    name, argv = SIMPLE[command]
    backend = ScriptBackend()
    reply = call(backend, command)
    assert reply["code"] == "OK" and reply["command"] == command
    assert backend.runs == [argv, ("systemctl", "is-active", UNIT)]
    assert reply["steps"] == [[name, 0]]
    assert reply["state"] is not None and reply["state"]["adapters"] == 1


@pytest.mark.parametrize(("result", "code"), [((1, ""), "COMMAND_FAILED"), (None, "TIMEOUT")])
@pytest.mark.parametrize("command", list(SIMPLE))
def test_service_command_failure(command: str, result: Result, code: str) -> None:
    name, argv = SIMPLE[command]
    backend = ScriptBackend()
    backend.results[argv] = result
    reply = call(backend, command)
    assert reply["code"] == code
    assert reply["steps"] == [[name, None if result is None else 1]]
    assert backend.runs == [argv, ("systemctl", "is-active", UNIT)]


@pytest.mark.parametrize(("result", "code"), [((1, ""), "COMMAND_FAILED"), (None, "TIMEOUT")])
def test_set_power_failure(result: Result, code: str) -> None:
    backend = ScriptBackend()
    backend.results[("iw", "dev", "sim0", "set", "txpower", "fixed", "-100")] = result
    reply = call(backend, "set-power", "1")
    assert reply["code"] == code
    assert reply["steps"] == [["iw-set-txpower", None if result is None else 1]]


STOP = ("systemctl", "stop", UNIT)
REMOVE = ("modprobe", "-r", MODULE)
LOAD = ("modprobe", MODULE)
START = ("systemctl", "start", UNIT)
STATE = ("systemctl", "is-active", UNIT)


def reload_backend(**changes: Any) -> ScriptBackend:
    return backend_with(after_load=ADAPTER_SETS[1], **changes)


def test_reload_driver_steps() -> None:
    backend = reload_backend(appear_after=3)
    reply = call(backend, "reload-driver")
    assert reply["code"] == "OK"
    assert backend.runs == [STOP, REMOVE, LOAD, START, STATE]
    assert reply["steps"] == [
        ["systemctl-stop", 0],
        ["modprobe-remove", 0],
        ["modprobe-load", 0],
        ["systemctl-start", 0],
    ]
    assert backend.sleeps == [0.5, 0.5, 0.5]
    assert reply["state"] == {"service": "active", "adapters": 1, "power_index": 1}


def test_reload_driver_with_no_adapter_at_start() -> None:
    backend = reload_backend(adapters={})
    assert call(backend, "reload-driver")["code"] == "OK"
    assert backend.runs == [STOP, REMOVE, LOAD, START, STATE]


@pytest.mark.parametrize(("result", "code"), [((1, ""), "COMMAND_FAILED"), (None, "TIMEOUT")])
def test_reload_stop_failure_ends_run(result: Result, code: str) -> None:
    backend = reload_backend()
    backend.results[STOP] = result
    reply = call(backend, "reload-driver")
    assert reply["code"] == code
    assert backend.runs == [STOP, STATE]


@pytest.mark.parametrize(("result", "code"), [((1, ""), "COMMAND_FAILED"), (None, "TIMEOUT")])
def test_reload_remove_failure_restores_service(result: Result, code: str) -> None:
    backend = reload_backend()
    backend.results[REMOVE] = result
    reply = call(backend, "reload-driver")
    assert reply["code"] == code
    assert backend.runs == [STOP, REMOVE, START, STATE]
    assert reply["steps"] == [
        ["systemctl-stop", 0],
        ["modprobe-remove", None if result is None else 1],
        ["systemctl-start", 0],
    ]


@pytest.mark.parametrize(("result", "code"), [((1, ""), "COMMAND_FAILED"), (None, "TIMEOUT")])
def test_reload_load_failure_does_not_start(result: Result, code: str) -> None:
    backend = reload_backend()
    backend.results[LOAD] = result
    reply = call(backend, "reload-driver")
    assert reply["code"] == code
    assert START not in backend.runs
    assert backend.runs == [STOP, REMOVE, LOAD, STATE]


@pytest.mark.parametrize(("result", "code"), [((1, ""), "COMMAND_FAILED"), (None, "TIMEOUT")])
def test_reload_final_start_failure(result: Result, code: str) -> None:
    backend = reload_backend()
    backend.results[START] = result
    reply = call(backend, "reload-driver")
    assert reply["code"] == code
    assert reply["steps"][-1] == ["systemctl-start", None if result is None else 1]


@pytest.mark.parametrize(
    "after_load", [None, two_adapters()], ids=["adapter-does-not-return", "two-adapters"]
)
@pytest.mark.parametrize("wait", [1, 2, 30])
def test_reload_adapter_missing_gives_adapter_with_bounded_polls(
    after_load: dict[str, str] | None, wait: int
) -> None:
    backend = backend_with(after_load=after_load)
    backend.files[CONFIG_PATH] = config_case(reload_wait_s=str(wait))
    reply = call(backend, "reload-driver")
    assert reply["code"] == "ADAPTER"
    assert START not in backend.runs
    assert backend.runs == [STOP, REMOVE, LOAD, STATE]
    assert len(backend.sleeps) == wait * 2
    assert sum(backend.sleeps) <= wait
    list_calls = [c for c in backend.calls if c[0] == "list_dir"]
    # One before the steps, the polls, and one for the state.
    assert len(list_calls) == 1 + (wait * 2 + 1) + 1


def test_reload_adapter_appears_on_last_poll() -> None:
    backend = reload_backend(appear_after=4)
    backend.files[CONFIG_PATH] = config_case(reload_wait_s="2")
    assert call(backend, "reload-driver")["code"] == "OK"
    assert len(backend.sleeps) == 4


# -- Reply and state --------------------------------------------------------------------------


@pytest.mark.parametrize("word", ["inactive", "failed", "activating", "deactivating"])
def test_state_reports_service_word(word: str) -> None:
    backend = ScriptBackend()
    backend.results[STATE] = (3, word + "\n")
    assert call(backend, "link-stop")["state"]["service"] == word


@pytest.mark.parametrize("result", [None, (0, "sim0 /etc\n"), (0, "")])
def test_state_never_echoes_other_text(result: Result) -> None:
    backend = ScriptBackend()
    backend.results[STATE] = result
    assert call(backend, "link-stop")["state"]["service"] is None


def test_defect_still_gives_one_json_line() -> None:
    class Broken(ScriptBackend):
        def run(self, argv: tuple[str, ...], timeout_s: float) -> Result:
            raise RuntimeError("sim0 /dev/x")

    reply = call(Broken(), "link-start")
    assert reply["code"] == "COMMAND_FAILED"
    assert reply["detail"] == "internal error"


# -- is_helper_command and RealBackend --------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ("systemctl", "start", UNIT),
        ("systemctl", "stop", "wifibroadcast@gs"),
        ("systemctl", "restart", UNIT),
        ("systemctl", "is-active", UNIT),
        ("modprobe", "-r", "88XXau_wfb"),
        ("modprobe", "88XXau_wfb"),
        ("iw", "dev", "sim0", "set", "txpower", "fixed", "-100"),
        ("iw", "dev", "sim0", "set", "txpower", "fixed", "-6300"),
    ],
)
def test_is_helper_command_accepts(argv: tuple[str, ...]) -> None:
    assert is_helper_command(argv)


@pytest.mark.parametrize(
    "argv",
    [
        (),
        ("iw", "dev", "sim0", "set", "txpower", "fixed", "100"),
        ("iw", "dev", "sim0", "set", "txpower", "fixed", "-150"),
        ("iw", "dev", "sim0", "set", "txpower", "fixed", "-0"),
        ("iw", "dev", "sim0", "set", "txpower", "fixed", "-000"),
        ("iw", "dev", "sim-0", "set", "txpower", "fixed", "-100"),
        ("iw", "dev", "sim/0", "set", "txpower", "fixed", "-100"),
        ("iw", "dev", "sim0", "set", "txpower", "fixed", "-100", "extra"),
        ("iw", "dev", "sim0", "set", "txpower", "auto"),
        ("iw", "dev", "sim0", "info"),
        ("systemctl", "enable", UNIT),
        ("systemctl", "daemon-reload"),
        ("systemctl", "start", "-wfb"),
        ("systemctl", "start", UNIT, "extra"),
        ("systemctl", "start", "a b"),
        ("modprobe", "-r", MODULE, "extra"),
        ("modprobe", "-a", MODULE),
        ("modprobe", "sim-mod"),
        ("modprobe",),
        ("reboot",),
        ("sh", "-c", "true"),
        ("/usr/bin/systemctl", "start", UNIT),
    ],
)
def test_is_helper_command_rejects(argv: tuple[str, ...]) -> None:
    assert not is_helper_command(argv)


@pytest.mark.parametrize(
    "argv",
    [("systemctl", "enable", UNIT), ("sh", "-c", "true"), ("modprobe", "-r", MODULE, "x")],
)
def test_real_backend_refuses_other_shapes(argv: tuple[str, ...]) -> None:
    with pytest.raises(ValueError):
        RealBackend().run(argv, COMMAND_TIMEOUT_S)


def test_module_imports_nothing_from_gcspanel() -> None:
    source = Path(helper.__file__).read_text(encoding="utf-8")
    assert "import gcspanel" not in source and "from gcspanel" not in source
    assert source.rstrip().endswith(
        "sys.exit(main(sys.argv[1:], backend=RealBackend(), stdout=sys.stdout))"
    )
