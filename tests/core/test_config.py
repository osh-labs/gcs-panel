from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from gcspanel.config import (
    LoadedConfig,
    air_unit_configured,
    config_rows,
    data_dir,
    is_locked,
    load_config,
    validation_status,
)

DEFAULTS: dict[str, object] = {
    "wfb.host": "127.0.0.1",
    "wfb.port": 8103,
    "wfb.primary_stream": "video rx",
    "wfb.stale_after_s": 3.0,
    "wfb.default_log_interval_ms": 1000,
    "wfb.reconnect_max_s": 2.0,
    "wfb.connect_timeout_s": 1.0,
    "wfb.max_line_bytes": 1048576,
    "wfb.expected_version": "",
    "plots.windows_min": (1, 5, 15),
    "plots.default_window_min": 5,
    "plots.rssi_min_dbm": -90,
    "plots.rssi_max_dbm": -30,
    "plots.loss_floor_pct": 2.0,
    "plots.loss_fixed_pct": 20.0,
    "preflight.expected_kernel": "",
    "preflight.parent_service": "wifibroadcast",
    "preflight.worker_service": "wifibroadcast@gs",
    "preflight.driver": "rtl88xxau_wfb",
    "preflight.module": "88XXau_wfb",
    "preflight.power_param": "rtw_tx_pwr_idx_override",
    "preflight.interface_glob": "wlx*",
    "preflight.channel": 165,
    "preflight.battery_warn_pct": 20,
    "preflight.disk_warn_mb": 500,
    "preflight.rerun_interval_s": 2.0,
    "preflight.stale_after_s": 3.0,
    "preflight.command_timeout_s": 2.0,
    "ui.min_width": 1280,
    "ui.min_height": 800,
    "ui.touch_target_px": 48,
    "ui.marker_notes": ("flicker", "freeze", "artifact", "other"),
    "ui.render_interval_ms": 250,
    "paths.data_dir": "",
    "sim.wfb_port": 18103,
    "sim.mavlink_port": 14551,
    "mavlink.enabled": True,
    "mavlink.listen_host": "127.0.0.1",
    "mavlink.listen_port": 14551,
    "mavlink.vehicle_sysid": 1,
    "mavlink.vehicle_compid": 1,
    "mavlink.radio_sysid": 3,
    "mavlink.radio_compid": 68,
    "mavlink.heartbeat_timeout_s": 5.0,
    "mavlink.log_traffic": True,
    "mavlink.log_position": False,
    "mavlink.log_ring": 500,
    "mavlink.max_rows": 512,
    "controls.launch": "pkexec",
    "controls.power_presets": (1,),
    "controls.readback_interval_s": 2.0,
    "controls.stale_after_s": 3.0,
    "controls.helper_timeout_s": 90.0,
    "controls.confirm_timeout_s": 15.0,
    "controls.command_max_age_s": 2.0,
    "controls.hold_ms": 1000,
    "controls.override_hold_ms": 2000,
    "launch.qgc_command": (),
    "launch.viewer_command": (),
    "launch.video_port": 5600,
    "launch.settle_s": 5.0,
    "air_unit.host": "",
    "air_unit.port": 22,
    "air_unit.user": "root",
    "air_unit.identity_file": "",
    "air_unit.known_hosts_file": "",
    "air_unit.ssh_options": (),
    "air_unit.wfb_file": "/etc/wfb.conf",
    "air_unit.telemetry_file": "/etc/telemetry.conf",
    "air_unit.display_keys_wfb": ("channel", "driver_txpower_override"),
    "air_unit.display_keys_telemetry": ("router", "channels"),
    "air_unit.channel_allowlist": (165,),
    "air_unit.power_allowlist": (),
    "air_unit.connect_timeout_s": 5.0,
    "air_unit.command_timeout_s": 15.0,
    "air_unit.reboot_timeout_s": 90.0,
    "air_unit.poll_interval_s": 3.0,
    "air_unit.link_wait_s": 30.0,
    "thermal.enabled": True,
    "thermal.air_sysid": 1,
    "thermal.air_compid": 250,
    "thermal.page_url": "",
    "thermal.page_interval_s": 2.0,
    "thermal.page_timeout_s": 1.5,
    "thermal.sample_interval_s": 1.0,
    "thermal.value_max_age_s": 3.0,
    "thermal.dropout_after_s": 2.5,
    "thermal.window_min": 10,
    "thermal.temp_axis_floor_c": 60.0,
    "thermal.max_run_minutes": 60,
    "validation.link_monitor": "",
    "validation.telemetry": "",
    "validation.ground_controls": "",
    "validation.air_unit": "",
}


def value(loaded: LoadedConfig, name: str) -> object:
    section, key = name.split(".")
    result: object = getattr(getattr(loaded.config, section), key)
    return result


def load(tmp_path: Path, explicit: Path | None = None) -> LoadedConfig:
    return load_config(explicit, env={"HOME": str(tmp_path / "home")}, cwd=tmp_path)


def load_text(tmp_path: Path, text: str) -> LoadedConfig:
    path = tmp_path / "explicit.toml"
    path.write_text(text, encoding="utf-8")
    return load(tmp_path, path)


@pytest.mark.parametrize("name", DEFAULTS)
def test_default(tmp_path: Path, name: str) -> None:
    actual = value(load(tmp_path), name)
    assert actual == DEFAULTS[name]
    assert type(actual) is type(DEFAULTS[name])


def test_defaults_load_alone_without_warnings(tmp_path: Path) -> None:
    loaded = load(tmp_path)
    assert loaded.warnings == ()
    assert [path.name for path in loaded.sources] == ["defaults.toml"]


def test_config_rows_cover_every_default_once(tmp_path: Path) -> None:
    rows = config_rows(load(tmp_path).config)
    assert [name for name, _ in rows] == list(DEFAULTS)
    shown = dict(rows)
    assert shown["wfb.port"] == "8103"
    assert shown["plots.windows_min"] == "1, 5, 15"
    assert shown["mavlink.enabled"] == "true"


def test_config_is_frozen(tmp_path: Path) -> None:
    with pytest.raises(FrozenInstanceError):
        load(tmp_path).config.wfb.port = 1  # type: ignore[misc]


def test_load_order_later_files_win(tmp_path: Path) -> None:
    user = tmp_path / "xdg" / "gcspanel" / "config.toml"
    user.parent.mkdir(parents=True)
    user.write_text("[wfb]\nport = 1001\nhost = 'user'\nprimary_stream = 'user'\n")
    local = tmp_path / "gcspanel.local.toml"
    local.write_text("[wfb]\nport = 1002\nhost = 'local'\n")
    explicit = tmp_path / "explicit.toml"
    explicit.write_text("[wfb]\nport = 1003\n")

    env = {"HOME": str(tmp_path / "home"), "XDG_CONFIG_HOME": str(tmp_path / "xdg")}
    loaded = load_config(explicit, env=env, cwd=tmp_path)

    wfb = loaded.config.wfb
    assert (wfb.port, wfb.host, wfb.primary_stream) == (1003, "local", "user")
    assert wfb.stale_after_s == 3.0
    assert loaded.sources[1:] == (user, local, explicit)
    assert loaded.warnings == ()


def test_user_file_under_home_config(tmp_path: Path) -> None:
    user = tmp_path / "home" / ".config" / "gcspanel" / "config.toml"
    user.parent.mkdir(parents=True)
    user.write_text("[wfb]\nport = 1001\n")
    assert load(tmp_path).config.wfb.port == 1001


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("[wfb]\nport = '8104'", "wfb.port"),
        ("[wfb]\nport = 8104.0", "wfb.port"),
        ("[wfb]\nport = true", "wfb.port"),
        ("[wfb]\nport = 70000", "wfb.port"),
        ("[wfb]\nhost = 1", "wfb.host"),
        ("[wfb]\nstale_after_s = '3'", "wfb.stale_after_s"),
        ("[wfb]\nstale_after_s = nan", "wfb.stale_after_s"),
        ("[wfb]\nstale_after_s = 1" + "0" * 400, "wfb.stale_after_s"),
        ("[wfb]\nmax_line_bytes = 1" + "0" * 400, "wfb.max_line_bytes"),
        ("[plots]\nrssi_min_dbm = -1" + "0" * 400, "plots.rssi_min_dbm"),
        ("[preflight]\nrerun_interval_s = 0", "preflight.rerun_interval_s"),
        ("[plots]\nloss_floor_pct = 0", "plots.loss_floor_pct"),
        ("[plots]\nloss_floor_pct = -1.5", "plots.loss_floor_pct"),
        ("[plots]\nwindows_min = 5", "plots.windows_min"),
        ("[plots]\nwindows_min = []", "plots.windows_min"),
        ("[plots]\nwindows_min = [1, '5']", "plots.windows_min"),
        ("[mavlink]\nlog_position = 1", "mavlink.log_position"),
        ("[mavlink]\nlisten_host = '0.0.0.0'", "mavlink.listen_host"),
        ("[validation]\nground_controls = 'yes'", "validation.ground_controls"),
        ("[validation]\nair_unit = 'stage4:2026-13-40'", "validation.air_unit"),
    ],
)
def test_bad_value_warns_and_keeps_default(tmp_path: Path, text: str, name: str) -> None:
    loaded = load_text(tmp_path, text)
    assert value(loaded, name) == DEFAULTS[name]
    assert len(loaded.warnings) == 1
    assert name in loaded.warnings[0]


@pytest.mark.parametrize(
    ("text", "mention"),
    [
        ("[wfb]\nprot = 1", "wfb.prot"),
        ("[nothing]\nx = 1", "nothing"),
        ("wfb = 1", "wfb"),
        ("not toml", "not valid TOML"),
    ],
)
def test_bad_content_warns_and_keeps_defaults(tmp_path: Path, text: str, mention: str) -> None:
    loaded = load_text(tmp_path, text)
    assert loaded.config == load(tmp_path).config
    assert len(loaded.warnings) == 1
    assert mention in loaded.warnings[0]


def test_file_that_is_not_utf8_warns(tmp_path: Path) -> None:
    path = tmp_path / "explicit.toml"
    path.write_bytes(b"\xff\xfe")
    assert len(load(tmp_path, path).warnings) == 1


def test_missing_explicit_file_warns(tmp_path: Path) -> None:
    loaded = load(tmp_path, tmp_path / "absent.toml")
    assert "absent.toml" in loaded.warnings[0]
    assert len(loaded.sources) == 1


def test_valid_keys_beside_a_bad_one_are_kept(tmp_path: Path) -> None:
    loaded = load_text(tmp_path, "[wfb]\nport = 'x'\nstale_after_s = 4\n")
    assert loaded.config.wfb.stale_after_s == 4.0
    assert isinstance(loaded.config.wfb.stale_after_s, float)


def test_default_window_must_be_one_of_the_windows(tmp_path: Path) -> None:
    loaded = load_text(tmp_path, "[plots]\nwindows_min = [2, 4]\n")
    assert loaded.config.plots.default_window_min == 2
    assert "default_window_min" in loaded.warnings[0]


@pytest.mark.parametrize(
    "text",
    ["rssi_min_dbm = -20", "rssi_max_dbm = -120", "rssi_min_dbm = -30\nrssi_max_dbm = -90"],
)
def test_rssi_range_must_be_ascending(tmp_path: Path, text: str) -> None:
    loaded = load_text(tmp_path, f"[plots]\n{text}\n")
    plots = loaded.config.plots
    assert (plots.rssi_min_dbm, plots.rssi_max_dbm) == (-90, -30)
    assert len(loaded.warnings) == 1
    assert "plots.rssi_min_dbm" in loaded.warnings[0]


def test_rssi_range_may_be_split_over_two_files(tmp_path: Path) -> None:
    (tmp_path / "gcspanel.local.toml").write_text("[plots]\nrssi_min_dbm = -10\n")
    loaded = load_text(tmp_path, "[plots]\nrssi_max_dbm = 0\n")
    plots = loaded.config.plots
    assert (plots.rssi_min_dbm, plots.rssi_max_dbm) == (-10, 0)
    assert loaded.warnings == ()


def test_validation_locks_controls_by_default(tmp_path: Path) -> None:
    status = validation_status(load(tmp_path).config)
    assert [(entry.group, entry.locked) for entry in status] == [
        ("link_monitor", False),
        ("telemetry", False),
        ("ground_controls", True),
        ("air_unit", True),
    ]
    assert {entry.text for entry in status} == {"tested against simulator"}


def test_validation_unlocks_only_the_group_that_passed(tmp_path: Path) -> None:
    loaded = load_text(tmp_path, "[validation]\nground_controls = 'stage3:2030-01-02'\n")
    status = {entry.group: entry for entry in validation_status(loaded.config)}
    assert not status["ground_controls"].locked
    assert status["ground_controls"].text == "stage 3 passed 2030-01-02"
    assert status["air_unit"].locked


@pytest.mark.parametrize("stamp", ["done", "stage3:2030-01-02", "stage14:2030-01-02"])
def test_validation_stays_locked_on_a_bad_value(tmp_path: Path, stamp: str) -> None:
    cfg = load(tmp_path).config
    cfg = replace(cfg, validation=replace(cfg.validation, air_unit=stamp))
    status = validation_status(cfg)[3]
    assert (status.locked, status.text) == (True, "tested against simulator")


@pytest.mark.parametrize("stage", range(6))
def test_validation_accepts_only_the_stage_of_the_group(tmp_path: Path, stage: int) -> None:
    # docs/build-plan.md section 6
    stages = {"link_monitor": 1, "telemetry": 2, "ground_controls": 3, "air_unit": 4}
    stamps = "".join(f"{group} = 'stage{stage}:2030-01-02'\n" for group in stages)
    loaded = load_text(tmp_path, "[validation]\n" + stamps)
    status = {entry.group: entry for entry in validation_status(loaded.config)}
    for group, own in stages.items():
        warned = any(f"validation.{group} " in warning for warning in loaded.warnings)
        assert warned is (stage != own)
        passed = status[group].text == f"stage {own} passed 2030-01-02"
        assert passed is (stage == own)
    assert status["ground_controls"].locked is (stage != 3)
    assert status["air_unit"].locked is (stage != 4)


def test_data_dir(tmp_path: Path) -> None:
    cfg = load(tmp_path).config
    assert data_dir(cfg, {"HOME": "/h"}) == Path("/h/.local/share/gcspanel")
    assert data_dir(cfg, {"HOME": "/h", "XDG_DATA_HOME": "/x"}) == Path("/x/gcspanel")
    assert data_dir(cfg, {"HOME": "/h", "XDG_DATA_HOME": "rel"}) == Path("/h/.local/share/gcspanel")
    for configured, expected in (("/data", "/data"), ("~/logs", "/h/logs"), ("~", "/h")):
        changed = replace(cfg, paths=replace(cfg.paths, data_dir=configured))
        assert data_dir(changed, {"HOME": "/h", "XDG_DATA_HOME": "/x"}) == Path(expected)


ABOVE_ZERO = [
    "controls.readback_interval_s",
    "controls.stale_after_s",
    "controls.helper_timeout_s",
    "controls.confirm_timeout_s",
    "controls.command_max_age_s",
    "launch.settle_s",
    "air_unit.connect_timeout_s",
    "air_unit.command_timeout_s",
    "air_unit.reboot_timeout_s",
    "air_unit.poll_interval_s",
    "air_unit.link_wait_s",
    "thermal.page_timeout_s",
    "thermal.value_max_age_s",
    "thermal.dropout_after_s",
    "thermal.temp_axis_floor_c",
]
MAY_BE_EMPTY = [
    "launch.qgc_command",
    "launch.viewer_command",
    "air_unit.ssh_options",
    "air_unit.power_allowlist",
]
NEVER_EMPTY = [
    "controls.power_presets",
    "air_unit.display_keys_wfb",
    "air_unit.display_keys_telemetry",
    "air_unit.channel_allowlist",
]


def override(name: str, toml: str) -> str:
    section, key = name.split(".")
    return f"[{section}]\n{key} = {toml}\n"


@pytest.mark.parametrize(
    ("name", "toml", "expected"),
    [
        ("controls.launch", "'sudo'", "sudo"),
        ("controls.power_presets", "[1, 63]", (1, 63)),
        *((name, "0.5", 0.5) for name in ABOVE_ZERO),
        ("controls.hold_ms", "500", 500),
        ("controls.override_hold_ms", "500", 500),
        ("ui.render_interval_ms", "0", 0),
        ("ui.render_interval_ms", "500", 500),
        ("launch.qgc_command", "['/opt/qgc', '--x']", ("/opt/qgc", "--x")),
        ("launch.viewer_command", "['/opt/viewer']", ("/opt/viewer",)),
        ("launch.video_port", "65535", 65535),
        ("air_unit.host", "'127.0.0.2'", "127.0.0.2"),
        ("air_unit.host", "'::1'", "::1"),
        ("air_unit.port", "2222", 2222),
        ("air_unit.user", "'_bench-1'", "_bench-1"),
        ("air_unit.identity_file", "'~/keys/unit'", "~/keys/unit"),
        ("air_unit.known_hosts_file", "'/keys/hosts'", "/keys/hosts"),
        (
            "air_unit.ssh_options",
            "['HostKeyAlgorithms=+ssh-rsa', 'MACs=a@b.c,d']",
            ("HostKeyAlgorithms=+ssh-rsa", "MACs=a@b.c,d"),
        ),
        ("air_unit.wfb_file", "'/etc/a-b/c_1.conf'", "/etc/a-b/c_1.conf"),
        ("air_unit.telemetry_file", "'/etc/other.conf'", "/etc/other.conf"),
        ("air_unit.display_keys_wfb", "['bandwidth']", ("bandwidth",)),
        ("air_unit.display_keys_telemetry", "['serial', 'baud_2']", ("serial", "baud_2")),
        ("air_unit.channel_allowlist", "[1, 177]", (1, 177)),
        ("air_unit.power_allowlist", "[1, 63]", (1, 63)),
        ("thermal.enabled", "false", False),
        ("thermal.air_sysid", "255", 255),
        ("thermal.air_compid", "1", 1),
        ("thermal.page_interval_s", "1", 1.0),
        ("thermal.sample_interval_s", "1.0", 1.0),
        ("thermal.window_min", "1", 1),
        ("thermal.window_min", "60", 60),
        ("thermal.max_run_minutes", "1", 1),
        ("thermal.max_run_minutes", "240", 240),
        ("thermal.page_url", "'http://127.0.0.1'", "http://127.0.0.1"),
        ("thermal.page_url", "'http://127.0.0.1/'", "http://127.0.0.1/"),
        ("thermal.page_url", "'http://127.0.0.2:8080/temp'", "http://127.0.0.2:8080/temp"),
        (
            "thermal.page_url",
            "'http://127.1.2.3:65535/a/b_c-1.json'",
            "http://127.1.2.3:65535/a/b_c-1.json",
        ),
        ("thermal.page_url", "''", ""),
    ],
)
def test_control_override_is_accepted(
    tmp_path: Path, name: str, toml: str, expected: object
) -> None:
    loaded = load_text(tmp_path, override(name, toml))
    assert loaded.warnings == ()
    assert value(loaded, name) == expected


@pytest.mark.parametrize(
    ("name", "toml"),
    [
        ("controls.launch", "'doas'"),
        ("controls.launch", "''"),
        ("controls.power_presets", "[0]"),
        ("controls.power_presets", "[1, 64]"),
        ("controls.power_presets", "[1.0]"),
        ("controls.power_presets", "[true]"),
        *((name, "0") for name in ABOVE_ZERO),
        ("controls.hold_ms", "499"),
        ("controls.hold_ms", "1000.0"),
        ("controls.override_hold_ms", "499"),
        ("ui.render_interval_ms", "-1"),
        ("ui.render_interval_ms", "501"),
        ("ui.render_interval_ms", "250.0"),
        ("launch.qgc_command", "['qgc']"),
        ("launch.qgc_command", "['/opt/qgc', 1]"),
        ("launch.qgc_command", "'/opt/qgc'"),
        ("launch.viewer_command", "['./viewer']"),
        ("launch.video_port", "65536"),
        ("air_unit.host", "'air-unit'"),
        ("air_unit.host", "'::1%sim0'"),
        ("air_unit.port", "0"),
        ("air_unit.user", "'-oProxyCommand'"),
        ("air_unit.user", "''"),
        ("air_unit.user", '"root\\n"'),
        ("air_unit.identity_file", "'keys/unit'"),
        ("air_unit.identity_file", "'/keys/my unit'"),
        ("air_unit.known_hosts_file", "'~other/hosts'"),
        ("air_unit.ssh_options", "['ProxyCommand=x']"),
        ("air_unit.ssh_options", "['Ciphers=a b']"),
        ("air_unit.ssh_options", "['Ciphers']"),
        ("air_unit.ssh_options", "[1]"),
        ("air_unit.wfb_file", "'etc/wfb.conf'"),
        ("air_unit.wfb_file", "'/etc/../wfb.conf'"),
        ("air_unit.telemetry_file", "'/etc/a;b'"),
        ("air_unit.telemetry_file", "''"),
        ("air_unit.display_keys_wfb", "['Channel']"),
        ("air_unit.display_keys_wfb", "['channel', 'link_id']"),
        ("air_unit.display_keys_telemetry", "['a b']"),
        ("air_unit.display_keys_telemetry", "['wifi_password']"),
        ("air_unit.channel_allowlist", "[0]"),
        ("air_unit.channel_allowlist", "[178]"),
        ("air_unit.power_allowlist", "[0]"),
        ("air_unit.power_allowlist", "[64]"),
        ("air_unit.power_allowlist", "['1']"),
        *((name, "[]") for name in NEVER_EMPTY),
        ("thermal.enabled", "1"),
        ("thermal.air_sysid", "0"),
        ("thermal.air_sysid", "256"),
        ("thermal.air_compid", "0"),
        ("thermal.air_compid", "256"),
        ("thermal.page_interval_s", "0.5"),
        ("thermal.sample_interval_s", "0.9"),
        ("thermal.window_min", "0"),
        ("thermal.window_min", "61"),
        ("thermal.max_run_minutes", "0"),
        ("thermal.max_run_minutes", "241"),
        ("thermal.max_run_minutes", "60.0"),
        ("thermal.page_url", "'http://localhost/temp'"),
        ("thermal.page_url", "'https://127.0.0.1/temp'"),
        ("thermal.page_url", "'http://user@127.0.0.1/temp'"),
        ("thermal.page_url", "'http://127.0.0.1/temp?x=1'"),
        ("thermal.page_url", "'http://127.0.0.1/a/../b'"),
        ("thermal.page_url", "'http://127.0.0.256/temp'"),
        ("thermal.page_url", "'http://127.0.0.1:65536/temp'"),
        ("thermal.page_url", "'http://127.0.0.1:0/temp'"),
        ("thermal.page_url", "'http://127.0.0.1/a b'"),
        ("thermal.page_url", "'127.0.0.1/temp'"),
        ("thermal.page_url", "'http://[::1]/temp'"),
    ],
)
def test_control_override_is_refused(tmp_path: Path, name: str, toml: str) -> None:
    loaded = load_text(tmp_path, override(name, toml))
    assert value(loaded, name) == DEFAULTS[name]
    assert len(loaded.warnings) == 1
    assert f"{name} " in loaded.warnings[0]


@pytest.mark.parametrize(
    ("name", "filled"),
    list(zip(MAY_BE_EMPTY, ("['/a']", "['/a']", "['MACs=a']", "[2]"), strict=True)),
)
def test_list_may_be_emptied_and_filled_again(tmp_path: Path, name: str, filled: str) -> None:
    local = tmp_path / "gcspanel.local.toml"
    local.write_text(override(name, filled))
    emptied = load_text(tmp_path, override(name, "[]"))
    assert (value(emptied, name), emptied.warnings) == ((), ())

    local.write_text(override(name, "[]"))
    refilled = load_text(tmp_path, override(name, filled))
    assert value(refilled, name) != ()
    assert refilled.warnings == ()


def test_refused_value_keeps_the_earlier_file(tmp_path: Path) -> None:
    (tmp_path / "gcspanel.local.toml").write_text(override("air_unit.power_allowlist", "[2]"))
    loaded = load_text(tmp_path, override("air_unit.power_allowlist", "[99]"))
    assert loaded.config.air_unit.power_allowlist == (2,)
    assert len(loaded.warnings) == 1


@pytest.mark.parametrize(("group", "own"), [("ground_controls", 3), ("air_unit", 4)])
def test_is_locked_until_the_own_stage_passed(tmp_path: Path, group: str, own: int) -> None:
    assert is_locked(load(tmp_path).config, group)
    for stage in range(1, 6):
        text = override(f"validation.{group}", f"'stage{stage}:2030-01-02'")
        assert is_locked(load_text(tmp_path, text).config, group) is (stage != own)


def test_is_locked_rejects_an_unknown_group(tmp_path: Path) -> None:
    cfg = load(tmp_path).config
    assert not is_locked(cfg, "link_monitor")
    with pytest.raises(KeyError):
        is_locked(cfg, "nothing")


def test_air_unit_needs_all_three_values_and_never_shows_them(tmp_path: Path) -> None:
    site = {
        "host": "127.0.0.2",
        "identity_file": "/keys/unit",
        "known_hosts_file": "~/keys/hosts",
    }
    assert not air_unit_configured(load(tmp_path).config)
    assert dict(config_rows(load(tmp_path).config))["air_unit.host"] == ""
    for missing in site:
        some = "".join(f"{key} = '{text}'\n" for key, text in site.items() if key != missing)
        assert not air_unit_configured(load_text(tmp_path, f"[air_unit]\n{some}").config)

    every = "".join(f"{key} = '{text}'\n" for key, text in site.items())
    cfg = load_text(tmp_path, f"[air_unit]\n{every}").config
    assert air_unit_configured(cfg)
    rows = dict(config_rows(cfg))
    for key, text in site.items():
        assert rows[f"air_unit.{key}"] == "(set)"
        assert not any(text in shown for shown in rows.values())


def test_page_url_is_shown_only_as_set(tmp_path: Path) -> None:
    url = "http://127.0.0.2:8080/temp"
    assert dict(config_rows(load(tmp_path).config))["thermal.page_url"] == ""
    rows = dict(config_rows(load_text(tmp_path, override("thermal.page_url", f"'{url}'")).config))
    assert rows["thermal.page_url"] == "(set)"
    assert not any("127.0.0.2" in shown for shown in rows.values())
