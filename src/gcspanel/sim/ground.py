"""A stand-in for the ground station's worker service, radio driver, and adapter.

The model is written from the plan's description of system behavior (Ref G), not from the root
helper, so that running the helper against it tests the helper rather than repeating it. One
modeled state is seen from two sides:

- `backend` is what the root helper sees: it runs the state-changing commands.
- `readers` is what the unprivileged panel sees: queries, files, and links.

No process is started. The interface names are `sim0`, `sim1`, and so on.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable

from gcspanel.clock import Clock, FakeClock
from gcspanel.control.types import Launcher
from gcspanel.system.readers import CommandResult, is_allowed_command
from gcspanel.wfb.model import channel_to_freq_mhz

# The helper's three paths, as literals. A test of the helper client checks that they equal the
# helper's own constants; this module never imports the helper.
HELPER_PATH = "/usr/local/libexec/gcspanel-helper"
CONFIG_DIR = "/etc/gcspanel"
CONFIG_PATH = "/etc/gcspanel/helper.toml"

# The names the fake models. A demo configuration uses these same names.
WORKER_SERVICE = "wifibroadcast@gs"
MODULE = "88XXau_wfb"
DRIVER = "rtl88xxau_wfb"
POWER_PARAM = "rtw_tx_pwr_idx_override"
INTERFACE_GLOB = "sim*"
INTERFACE_PREFIX = "sim"

NET_DIR = "/sys/class/net"
POWER_PATH = f"/sys/module/{MODULE}/parameters/{POWER_PARAM}"

HELPER_COMMANDS = ("link-start", "link-stop", "link-restart", "set-power", "reload-driver")

SERVICE_STATES = ("active", "inactive", "failed", "activating", "deactivating")
_MAX_INDEX = 63
_MBM = re.compile(r"-?[0-9]+")
_DIGITS = re.compile(r"[0-9]+")

DEFAULT_HELPER_CONFIG = f"""\
worker_service = "{WORKER_SERVICE}"
module = "{MODULE}"
driver = "{DRIVER}"
power_param = "{POWER_PARAM}"
interface_glob = "{INTERFACE_GLOB}"
power_allowlist = [1]
reload_wait_s = 10
"""


def _launch_args(argv: tuple[str, ...]) -> tuple[str, ...]:
    """The helper's arguments from one of the two launch shapes. ValueError for anything else."""
    match argv:
        case ("pkexec", path, *rest) if path == HELPER_PATH:
            args = tuple(rest)
        case ("sudo", "-n", path, *rest) if path == HELPER_PATH:
            args = tuple(rest)
        case _:
            raise ValueError("not a helper launch command")
    match args:
        case (command,) if command in HELPER_COMMANDS and command != "set-power":
            return args
        case ("set-power", index) if _DIGITS.fullmatch(index):
            return args
    raise ValueError("not a helper launch command")


class FakeGroundSystem:
    def __init__(
        self,
        *,
        clock: Clock | None = None,
        service: str = "active",
        adapters: int = 1,
        power_index: int = 1,
        boot_power_index: int = 1,
        channel: int = 165,
    ) -> None:
        if service not in SERVICE_STATES:
            raise ValueError("unknown service state")
        self._clock = clock
        self._service = service
        self._adapters = adapters
        self._power_index = power_index
        self._boot_power_index = boot_power_index
        self._configured_channel = channel
        self._loaded = True
        self._mode: str | None = "monitor" if service == "active" and adapters > 0 else "managed"
        self._channel: int | None = channel if self._mode == "monitor" else None
        # After `modprobe`: the adapters still to appear and the polls before they do.
        self._pending: int | None = None
        self._polls_left = 0
        self._owners: dict[str, tuple[int, int]] = {
            HELPER_PATH: (0, 0o755),
            CONFIG_DIR: (0, 0o755),
            CONFIG_PATH: (0, 0o644),
        }
        self._faults: list[tuple[tuple[str, ...], int | None]] = []

        self.commands: list[tuple[str, ...]] = []
        self.launches: list[tuple[str, ...]] = []
        self.helper_config = DEFAULT_HELPER_CONFIG
        self.euid = 0
        self.adapters_after_reload = 1
        self.polls_before_adapter = 2
        self.launch_exit: int | None = None
        self._backend = FakeBackend(self)
        self._readers = FakeReaders(self)

    # Sides

    @property
    def backend(self) -> FakeBackend:
        return self._backend

    @property
    def readers(self) -> FakeReaders:
        return self._readers

    # Read-only views of the modeled state

    @property
    def service(self) -> str:
        return self._service

    @property
    def adapters(self) -> int:
        return self._adapters

    @property
    def power_index(self) -> int | None:
        """None while the module is not loaded."""
        return self._power_index if self._loaded else None

    @property
    def mode(self) -> str | None:
        return self._mode if self._adapters > 0 else None

    @property
    def channel(self) -> int | None:
        return self._channel if self._adapters > 0 else None

    # Test controls

    def set_owner(self, path: str, uid: int, mode: int) -> None:
        self._owners[path] = (uid, mode)

    def fail_next(self, *argv_prefix: str, exit_status: int = 1) -> None:
        """The next backend run whose argv starts with the prefix exits with this status."""
        self._faults.append((argv_prefix, exit_status))

    def hang_next(self, *argv_prefix: str) -> None:
        """The next backend run whose argv starts with the prefix returns None."""
        self._faults.append((argv_prefix, None))

    def launcher(self, helper_main: Callable[..., int]) -> Launcher:
        """A launcher that checks the launch shape and runs `helper_main` in this process."""

        def launch(argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
            args = _launch_args(argv)
            self.launches.append(argv)
            if self.launch_exit is not None:
                return self.launch_exit, ""
            out = io.StringIO()
            status = helper_main(list(args), backend=self._backend, stdout=out)
            return status, out.getvalue()

        return launch

    # The shared model

    def interfaces(self) -> tuple[str, ...]:
        return tuple(f"{INTERFACE_PREFIX}{n}" for n in range(self._adapters))

    def poll_adapters(self) -> None:
        """One look at the adapter directory. Adapters appear after enough polls."""
        if self._pending is None:
            return
        if self._polls_left > 0:
            self._polls_left -= 1
            return
        self._adapters = self._pending
        self._pending = None

    def read_text(self, path: str) -> str | None:
        if path == CONFIG_PATH:
            return self.helper_config
        if path == POWER_PATH and self._loaded:
            return f"{self._power_index}\n"
        return None

    def list_dir(self, path: str) -> tuple[str, ...] | None:
        if path == NET_DIR:
            self.poll_adapters()
            return tuple(sorted(("lo", *self.interfaces())))
        return None

    def read_link(self, path: str) -> str | None:
        for name in self.interfaces():
            if path == f"{NET_DIR}/{name}/device/driver":
                return f"../../../../bus/usb/drivers/{DRIVER}"
        return None

    def owner_and_mode(self, path: str) -> tuple[int, int] | None:
        return self._owners.get(path)

    def service_query(self, unit: str) -> tuple[int, str]:
        state = self._service if unit == WORKER_SERVICE else "inactive"
        return (0 if state == "active" else 3), f"{state}\n"

    def run_privileged(self, argv: tuple[str, ...]) -> tuple[int, str] | None:
        self.commands.append(argv)
        for n, (prefix, status) in enumerate(self._faults):
            if argv[: len(prefix)] == prefix:
                del self._faults[n]
                return None if status is None else (status, "")
        match argv:
            case ("systemctl", "is-active", unit):
                return self.service_query(unit)
            case ("systemctl", "start" | "restart", unit):
                return self._start(unit), ""
            case ("systemctl", "stop", unit):
                if unit != WORKER_SERVICE:
                    return 5, ""
                self._service = "inactive"
                return 0, ""
            case ("modprobe", "-r", module):
                return self._remove(module), ""
            case ("modprobe", module):
                return self._load(module), ""
            case ("iw", "dev", interface, "set", "txpower", "fixed", mbm) if _MBM.fullmatch(mbm):
                return self._set_power(interface, int(mbm)), ""
        raise ValueError("command is not modeled")

    def sleep(self, seconds: float) -> None:
        if isinstance(self._clock, FakeClock):
            self._clock.advance(seconds)

    def _start(self, unit: str) -> int:
        if unit != WORKER_SERVICE:
            return 5  # systemctl: unit not found
        if self._adapters == 0:
            self._service = "failed"
            return 1
        # The power override is left as it was (Ref G item 2).
        self._service = "active"
        self._mode = "monitor"
        self._channel = self._configured_channel
        return 0

    def _remove(self, module: str) -> int:
        if module != MODULE or not self._loaded:
            return 1
        if self._service == "active":
            return 1  # modeled as in use while the service runs (Ref G item 6)
        self._loaded = False
        self._adapters = 0
        self._pending = None
        self._mode = None
        self._channel = None
        return 0

    def _load(self, module: str) -> int:
        if module != MODULE:
            return 1
        if self._loaded:
            return 0
        self._loaded = True
        self._power_index = self._boot_power_index
        self._mode = "managed"
        self._channel = None
        self._pending = self.adapters_after_reload
        self._polls_left = self.polls_before_adapter
        if self._polls_left == 0:
            self.poll_adapters()
        return 0

    def _set_power(self, interface: str, mbm: int) -> int:
        if interface not in self.interfaces():
            return 237  # iw: no such device
        value = int(mbm / 100)  # the driver divides, truncating toward zero
        self._power_index = min(-value, _MAX_INDEX) if value < 0 else 0
        return 0


class FakeBackend:
    """Satisfies the root helper's `Backend` protocol by structure."""

    def __init__(self, system: FakeGroundSystem) -> None:
        self._system = system

    def euid(self) -> int:
        return self._system.euid

    def run(self, argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
        return self._system.run_privileged(tuple(argv))

    def read_text(self, path: str) -> str | None:
        return self._system.read_text(path)

    def list_dir(self, path: str) -> tuple[str, ...] | None:
        return self._system.list_dir(path)

    def read_link(self, path: str) -> str | None:
        return self._system.read_link(path)

    def owner_and_mode(self, path: str) -> tuple[int, int] | None:
        return self._system.owner_and_mode(path)

    def sleep(self, seconds: float) -> None:
        self._system.sleep(seconds)


class FakeReaders:
    """Satisfies `gcspanel.system.readers.Readers`. Accepts only the allowed query shapes."""

    def __init__(self, system: FakeGroundSystem) -> None:
        self._system = system

    def run(self, argv: tuple[str, ...]) -> CommandResult | None:
        if not is_allowed_command(argv):
            raise ValueError("command is not on the allowed list")
        system = self._system
        match argv:
            case ("systemctl", "is-active", unit):
                status, text = system.service_query(unit)
                return CommandResult(status, text)
            case ("systemctl", "is-enabled", unit):
                known = unit == WORKER_SERVICE
                return CommandResult(0 if known else 1, "enabled\n" if known else "")
            case ("nmcli", *_):
                lines = "".join(f"{name}:unmanaged\n" for name in system.interfaces())
                return CommandResult(0, lines)
            case ("iw", "dev", interface, "info"):
                if interface not in system.interfaces():
                    return CommandResult(237, "")
                text = f"Interface {interface}\n\tifindex 3\n\ttype {system.mode}\n"
                if system.channel is not None:
                    freq = channel_to_freq_mhz(system.channel)
                    text += f"\tchannel {system.channel} ({freq} MHz), width: 20 MHz\n"
                return CommandResult(0, text)
        return None

    def read_text(self, path: str) -> str | None:
        return self._system.read_text(path)

    def list_dir(self, path: str) -> tuple[str, ...] | None:
        return self._system.list_dir(path)

    def read_link(self, path: str) -> str | None:
        return self._system.read_link(path)

    def disk_free_mb(self, path: str) -> float | None:
        return 1000.0

    def kernel_release(self) -> str | None:
        return None
