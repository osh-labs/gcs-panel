"""Configuration: typed values, TOML loading, and the hardware validation lock.

Every default lives in `defaults.toml`. Override files may replace single keys. A mistake in an
override file adds a warning and keeps the earlier value; it never stops the panel.
"""

from __future__ import annotations

import ipaddress
import math
import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, fields
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Any

LOCAL_FILE = "gcspanel.local.toml"

# Feature groups in display order, and whether a group without a valid stamp is locked.
_GROUPS = (
    ("link_monitor", False),
    ("telemetry", False),
    ("ground_controls", True),
    ("air_unit", True),
)

# The M5 stage that validates each group (docs/build-plan.md section 6).
_STAGES = {"link_monitor": 1, "telemetry": 2, "ground_controls": 3, "air_unit": 4}

# Numeric keys that may be zero or negative. Every other number must be above zero.
_ANY_NUMBER = {
    "plots.rssi_min_dbm",
    "plots.rssi_max_dbm",
    "preflight.battery_warn_pct",
    "preflight.disk_warn_mb",
    "ui.render_interval_ms",
}
_PORTS = {
    "wfb.port",
    "sim.wfb_port",
    "sim.mavlink_port",
    "mavlink.listen_port",
    "launch.video_port",
    "air_unit.port",
}
# Lowest and highest accepted number, for a key or for each item of a list.
_RANGES: dict[str, tuple[int, int | None]] = {
    "controls.power_presets": (1, 63),
    "controls.hold_ms": (500, None),
    "controls.override_hold_ms": (500, None),
    "air_unit.channel_allowlist": (1, 177),
    "air_unit.power_allowlist": (1, 63),
    "ui.render_interval_ms": (0, 500),
    "thermal.air_sysid": (1, 255),
    "thermal.air_compid": (1, 255),
    "thermal.page_interval_s": (1, None),
    "thermal.sample_interval_s": (1, None),
    "thermal.window_min": (1, 60),
    "thermal.max_run_minutes": (1, 240),
}
# Lists that may be empty, with a sample item that declares the item type. Any other list takes
# the item type from its first item.
_MAY_BE_EMPTY: dict[str, str | int] = {
    "launch.qgc_command": "",
    "launch.viewer_command": "",
    "air_unit.ssh_options": "",
    "air_unit.power_allowlist": 0,
}
_COMMANDS = {"launch.qgc_command", "launch.viewer_command"}

# Text keys, or the items of text lists, that must match a pattern in full.
_REMOTE_FILE = (r"(?!.*\.\.)/[A-Za-z0-9._/-]+", "must be an absolute path of plain characters")
_KEY_FILE = (r"((~?/)\S+)?", "must be empty, or an absolute or ~/ path without white space")
_DISPLAY_KEY = (r"[a-z0-9_]+", "must hold only a-z, 0-9, and _")
_PATTERNS = {
    "controls.launch": (r"pkexec|sudo", 'must be "pkexec" or "sudo"'),
    "air_unit.user": (r"[a-z_][a-z0-9_-]*", "must be a plain user name"),
    "air_unit.identity_file": _KEY_FILE,
    "air_unit.known_hosts_file": _KEY_FILE,
    "air_unit.ssh_options": (
        r"(HostKeyAlgorithms|PubkeyAcceptedAlgorithms|KexAlgorithms|Ciphers|MACs)"
        r"=[A-Za-z0-9@.,+-]+",
        "must be an algorithm option as Name=value",
    ),
    "air_unit.wfb_file": _REMOTE_FILE,
    "air_unit.telemetry_file": _REMOTE_FILE,
    "air_unit.display_keys_wfb": _DISPLAY_KEY,
    "air_unit.display_keys_telemetry": _DISPLAY_KEY,
    # Empty, or http:// with an IPv4 address, an optional port, and a path of plain characters.
    # The octets and the port are checked in _text_problem.
    "thermal.page_url": (
        r"(http://[0-9]{1,3}(\.[0-9]{1,3}){3}(:[0-9]{1,5})?(?!.*\.\.)(/[A-Za-z0-9._/-]*)?)?",
        "must be empty, or http:// with an IPv4 address, an optional port, and a plain path",
    ),
}
_DISPLAY_KEYS = {"air_unit.display_keys_wfb", "air_unit.display_keys_telemetry"}
_SECRET_NAME = re.compile(r"key|pass|secret|psk|token|ssid|link_id", re.IGNORECASE)

# Site values that must not appear on the screen.
_HIDDEN = {
    "air_unit.host",
    "air_unit.identity_file",
    "air_unit.known_hosts_file",
    "thermal.page_url",
}


@dataclass(frozen=True)
class WfbConfig:
    host: str
    port: int
    primary_stream: str
    stale_after_s: float
    default_log_interval_ms: int
    reconnect_max_s: float
    connect_timeout_s: float
    max_line_bytes: int
    expected_version: str


@dataclass(frozen=True)
class PlotConfig:
    windows_min: tuple[int, ...]
    default_window_min: int
    rssi_min_dbm: int
    rssi_max_dbm: int
    loss_floor_pct: float
    loss_fixed_pct: float


@dataclass(frozen=True)
class PreflightConfig:
    expected_kernel: str
    parent_service: str
    worker_service: str
    driver: str
    module: str
    power_param: str
    interface_glob: str
    channel: int
    battery_warn_pct: int
    disk_warn_mb: int
    rerun_interval_s: float
    stale_after_s: float
    command_timeout_s: float


@dataclass(frozen=True)
class UiConfig:
    min_width: int
    min_height: int
    touch_target_px: int
    marker_notes: tuple[str, ...]
    # Least time between two draws of a snapshot; 0 draws every snapshot.
    render_interval_ms: int


@dataclass(frozen=True)
class PathsConfig:
    data_dir: str


@dataclass(frozen=True)
class SimConfig:
    wfb_port: int
    mavlink_port: int


@dataclass(frozen=True)
class MavlinkConfig:
    enabled: bool
    listen_host: str
    listen_port: int
    vehicle_sysid: int
    vehicle_compid: int
    radio_sysid: int
    radio_compid: int
    heartbeat_timeout_s: float
    log_traffic: bool
    log_position: bool
    log_ring: int
    max_rows: int


@dataclass(frozen=True)
class ControlsConfig:
    launch: str
    power_presets: tuple[int, ...]
    readback_interval_s: float
    stale_after_s: float
    helper_timeout_s: float
    confirm_timeout_s: float
    command_max_age_s: float
    hold_ms: int
    override_hold_ms: int


@dataclass(frozen=True)
class LaunchConfig:
    qgc_command: tuple[str, ...]
    viewer_command: tuple[str, ...]
    video_port: int
    settle_s: float


@dataclass(frozen=True)
class AirUnitConfig:
    host: str
    port: int
    user: str
    identity_file: str
    known_hosts_file: str
    ssh_options: tuple[str, ...]
    wfb_file: str
    telemetry_file: str
    display_keys_wfb: tuple[str, ...]
    display_keys_telemetry: tuple[str, ...]
    channel_allowlist: tuple[int, ...]
    power_allowlist: tuple[int, ...]
    connect_timeout_s: float
    command_timeout_s: float
    reboot_timeout_s: float
    poll_interval_s: float
    link_wait_s: float


@dataclass(frozen=True)
class ThermalConfig:
    enabled: bool
    air_sysid: int
    air_compid: int
    page_url: str
    page_interval_s: float
    page_timeout_s: float
    sample_interval_s: float
    value_max_age_s: float
    dropout_after_s: float
    window_min: int
    temp_axis_floor_c: float
    max_run_minutes: int


@dataclass(frozen=True)
class ValidationConfig:
    link_monitor: str
    telemetry: str
    ground_controls: str
    air_unit: str


@dataclass(frozen=True)
class Config:
    wfb: WfbConfig
    plots: PlotConfig
    preflight: PreflightConfig
    ui: UiConfig
    paths: PathsConfig
    sim: SimConfig
    mavlink: MavlinkConfig
    controls: ControlsConfig
    launch: LaunchConfig
    air_unit: AirUnitConfig
    thermal: ThermalConfig
    validation: ValidationConfig


@dataclass(frozen=True)
class LoadedConfig:
    """`sources` lists the files that were read, packaged defaults first."""

    config: Config
    sources: tuple[Path, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class FeatureStatus:
    group: str
    locked: bool
    text: str


type _Sections = dict[str, dict[str, Any]]


def load_config(
    explicit: Path | None = None,
    *,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
) -> LoadedConfig:
    """Load the packaged defaults, then the user, local, and explicit files. Later files win."""
    env = os.environ if env is None else env
    defaults_path = Path(str(resources.files("gcspanel") / "defaults.toml"))
    values: _Sections = tomllib.loads(defaults_path.read_text(encoding="utf-8"))
    default_rssi = {key: values["plots"][key] for key in ("rssi_min_dbm", "rssi_max_dbm")}
    sources = [defaults_path]
    warnings: list[str] = []

    user_file = _xdg_dir(env, "XDG_CONFIG_HOME", ".config") / "gcspanel" / "config.toml"
    local_file = (Path.cwd() if cwd is None else cwd) / LOCAL_FILE
    for path in (user_file, local_file, explicit):
        if path is None:
            continue
        try:
            data = tomllib.loads(path.read_bytes().decode("utf-8"))
        except FileNotFoundError:
            if path is explicit:
                warnings.append(f"{path}: file not found")
            continue
        except OSError as err:
            warnings.append(f"{path}: cannot read: {err.strerror}")
            continue
        except ValueError as err:  # TOML syntax or UTF-8 error
            warnings.append(f"{path}: not valid TOML: {err}")
            continue
        sources.append(path)
        _merge(values, data, str(path), warnings)

    plots = values["plots"]
    if plots["default_window_min"] not in plots["windows_min"]:
        first = plots["windows_min"][0]
        warnings.append(f"plots.default_window_min: not in plots.windows_min, using {first}")
        plots["default_window_min"] = first
    # Checked after all files, because one file may set the minimum and another the maximum.
    if plots["rssi_min_dbm"] >= plots["rssi_max_dbm"]:
        warnings.append(
            "plots.rssi_min_dbm: must be below plots.rssi_max_dbm, using the defaults for both"
        )
        plots.update(default_rssi)

    return LoadedConfig(_build(values), tuple(sources), tuple(warnings))


def data_dir(cfg: Config, env: Mapping[str, str] | None = None) -> Path:
    """Directory for session logs and state. It is not created here."""
    env = os.environ if env is None else env
    configured = cfg.paths.data_dir
    if configured == "~" or configured.startswith("~/"):
        return _home(env) / configured[2:]
    if configured:
        return Path(configured)
    return _xdg_dir(env, "XDG_DATA_HOME", ".local/share") / "gcspanel"


def config_rows(cfg: Config) -> tuple[tuple[str, str], ...]:
    """Every setting as a dotted key and display text, in definition order.

    The address and the key files of the air unit are shown only as "(set)".
    """
    rows = []
    for section in fields(cfg):
        values = getattr(cfg, section.name)
        for key in fields(values):
            name = f"{section.name}.{key.name}"
            text = _display(getattr(values, key.name))
            rows.append((name, "(set)" if text and name in _HIDDEN else text))
    return tuple(rows)


def validation_status(cfg: Config) -> tuple[FeatureStatus, ...]:
    """Hardware validation state per feature group. A malformed value, or one that names
    the stage of another group, counts as not validated.
    """
    result = []
    for group, locks in _GROUPS:
        day = _validation_day(group, getattr(cfg.validation, group))
        if day is None:
            result.append(FeatureStatus(group, locks, "tested against simulator"))
        else:
            result.append(FeatureStatus(group, False, f"stage {_STAGES[group]} passed {day}"))
    return tuple(result)


def is_locked(cfg: Config, group: str) -> bool:
    """Whether the hardware validation lock holds `group`. KeyError for an unknown group."""
    return {status.group: status.locked for status in validation_status(cfg)}[group]


def air_unit_configured(cfg: Config) -> bool:
    """Whether the address and both key files of the air unit are set."""
    unit = cfg.air_unit
    return bool(unit.host and unit.identity_file and unit.known_hosts_file)


def _home(env: Mapping[str, str]) -> Path:
    home = env.get("HOME")
    return Path(home) if home else Path.home()


def _xdg_dir(env: Mapping[str, str], name: str, fallback: str) -> Path:
    # The XDG specification says a relative path is invalid and must be ignored.
    value = env.get(name, "")
    return Path(value) if value.startswith("/") else _home(env) / fallback


def _merge(values: _Sections, data: dict[str, Any], origin: str, warnings: list[str]) -> None:
    for section, table in data.items():
        if section not in values:
            warnings.append(f"{origin}: unknown section {section}")
            continue
        if not isinstance(table, dict):
            warnings.append(f"{origin}: {section} must be a table")
            continue
        for key, value in table.items():
            name = f"{section}.{key}"
            if key not in values[section]:
                warnings.append(f"{origin}: unknown key {name}")
                continue
            problem = _problem(name, value, values[section][key])
            if problem:
                warnings.append(f"{origin}: {name} {problem}; value ignored")
            else:
                values[section][key] = value


def _problem(name: str, value: Any, current: Any) -> str | None:
    """Why `value` cannot replace `current`, or None. `current` supplies the expected type."""
    if isinstance(current, list):
        may_be_empty = name in _MAY_BE_EMPTY
        if not isinstance(value, list) or not (value or may_be_empty):
            return "must be a list" if may_be_empty else "must be a non-empty list"
        sample = _MAY_BE_EMPTY[name] if may_be_empty else current[0]
        for item in value:
            problem = _problem(name, item, sample)
            if problem:
                return f"item {problem}"
        if name in _COMMANDS and value and not value[0].startswith("/"):
            return "must start with the absolute path of a program"
        return None
    if isinstance(current, bool):
        return None if isinstance(value, bool) else "must be true or false"
    if isinstance(current, str):
        return _text_problem(name, value) if isinstance(value, str) else "must be text"
    if isinstance(value, bool) or not isinstance(value, int | float):
        return "must be a number"
    if isinstance(current, int) and not isinstance(value, int):
        return "must be a whole number"
    if isinstance(value, float) and not math.isfinite(value):
        return "must be a finite number"
    # TOML integers are 64-bit, but the parser accepts larger ones, which float() cannot convert.
    if isinstance(value, int) and not -(2**63) <= value < 2**63:
        return "must fit in 64 bits"
    if name in _PORTS and not 1 <= value <= 65535:
        return "must be a port from 1 to 65535"
    if name in _RANGES:
        low, high = _RANGES[name]
        if value < low or (high is not None and value > high):
            return f"must be at least {low}" if high is None else f"must be from {low} to {high}"
    if name not in _ANY_NUMBER and value <= 0:
        return "must be above zero"
    return None


def _text_problem(name: str, value: str) -> str | None:
    if name == "mavlink.listen_host" and not _is_ipv4_loopback(value):
        return "must be an IPv4 loopback address"
    if name == "air_unit.host" and value and not _is_ip_address(value):
        return "must be empty or an IP address"
    if name == "thermal.page_url" and value and not _is_page_url(value):
        return _PATTERNS[name][1]
    if name in _PATTERNS:
        pattern, problem = _PATTERNS[name]
        if re.fullmatch(pattern, value) is None:
            return problem
    if name in _DISPLAY_KEYS and _SECRET_NAME.search(value):
        return "must not name a secret"
    section, _, group = name.partition(".")
    if section == "validation" and value and _validation_day(group, value) is None:
        return f'must be "stage{_STAGES[group]}:YYYY-MM-DD"'
    return None


def _is_ipv4_loopback(value: str) -> bool:
    try:
        return ipaddress.IPv4Address(value).is_loopback
    except ValueError:
        return False


def _is_ip_address(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return "%" not in value  # an IPv6 scope names an interface and may hold any character


def _is_page_url(value: str) -> bool:
    """Whether a non-empty `value` has the form of thermal.page_url, with valid octets and port."""
    match = re.fullmatch(_PATTERNS["thermal.page_url"][0], value)
    if match is None:
        return False
    address, _, port = value.removeprefix("http://").split("/", 1)[0].partition(":")
    try:
        ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return not port or 1 <= int(port) <= 65535


def _validation_day(group: str, value: str) -> str | None:
    """The day `group` passed its own stage, or None when `value` does not say so."""
    match = re.fullmatch(rf"stage{_STAGES[group]}:([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})", value)
    if match is None:
        return None
    try:
        date.fromisoformat(match[1])
    except ValueError:
        return None
    return match[1]


def _build(values: _Sections) -> Config:
    def section[T](cls: type[T], name: str) -> T:
        kwargs: dict[str, Any] = {}
        for key, value in values[name].items():
            kwargs[key] = tuple(value) if isinstance(value, list) else value
        for field in fields(cls):  # type: ignore[arg-type]
            if field.type == "float":  # TOML `2` is accepted where `2.0` is meant
                kwargs[field.name] = float(kwargs[field.name])
        return cls(**kwargs)

    return Config(
        wfb=section(WfbConfig, "wfb"),
        plots=section(PlotConfig, "plots"),
        preflight=section(PreflightConfig, "preflight"),
        ui=section(UiConfig, "ui"),
        paths=section(PathsConfig, "paths"),
        sim=section(SimConfig, "sim"),
        mavlink=section(MavlinkConfig, "mavlink"),
        controls=section(ControlsConfig, "controls"),
        launch=section(LaunchConfig, "launch"),
        air_unit=section(AirUnitConfig, "air_unit"),
        thermal=section(ThermalConfig, "thermal"),
        validation=section(ValidationConfig, "validation"),
    )


def _display(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, tuple):
        return ", ".join(str(item) for item in value)
    return str(value)
