from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from gcspanel.config import (
    LoadedConfig,
    config_rows,
    data_dir,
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
    "plots.rssi_min_dbm": -100,
    "plots.rssi_max_dbm": -20,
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
    assert (plots.rssi_min_dbm, plots.rssi_max_dbm) == (-100, -20)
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
