# PLAN: MT, air-unit temperature and link-health run log

Status: written 2026-12-31 by the planner; revised 2027-01-01 against `main`, which now holds M1 to M4. Not yet reviewed by the owner. The defaults in section 1.3 are proposals until the owner confirms them. No code for this milestone exists.

Base: `main` at `e9b45f9`, which holds the M1 to M4 builds (`docs/plans/m1-m2/PLAN.md`, `docs/plans/m3-m4/PLAN.md`). This milestone uses the M1 and M2 code. It touches nothing that belongs to the ground controls or the bench page.

## Bottom line

- Purpose: record the air unit's processor temperature beside link health, in one CSV per test run, and graph it, so that the owner can tell whether heat causes the telemetry dropouts seen on the bench. Heat is a suspicion, not a finding; a sagging 5 V supply or the telemetry configuration could look the same, so the log carries the columns that separate the three.
- 11 slices in 4 waves, then one final integration. It adds one core package (`gcspanel.thermal`), three simulator scenarios, one page, one CLI command group, and one small script that the owner may run on the air unit by hand.
- Monitoring only. The panel still transmits nothing, starts no process, opens no connection to the air unit, and changes no setting anywhere. No warning limit is set; limits come later from measured data.
- Everything is accepted as "tested against simulator". This milestone differs from M1 to M4 in one way: its purpose is a bench measurement, so it has its own read-only hardware stage (stage T, section 7) that the owner may run before M5. That is an owner decision (OT1).
- Three findings from reading the upstream source of the air unit's telemetry forwarder change the design. They are in Ref T-B and are all [SOURCE], not observed on the owner's unit.

## 1. How to use this plan

A slice agent reads `CLAUDE.md`, its own slice in section 5, and the reference sections that slice names under "Read first". A slice that modifies an existing file also reads that file. Reference sections are the contract between slices. A slice that cannot meet a signature stops and reports blocked; it does not change the signature.

Ref A (conventions) of `docs/plans/m1-m2/PLAN.md` applies unchanged: `None` means "no value" and is never shown, stored, or exported as 0; time is a parameter; public dataclasses are frozen; evidence tags are [CONFIRMED], [SOURCE], [PROPOSED].

### 1.1 Preconditions (orchestrator, before wave 1)

| # | Step | Check |
|---|---|---|
| P0 | The integration branch is cut from `main` and contains this plan | `grep -q "bench: BenchSnapshot" src/gcspanel/engine.py && test -f docs/plans/mt-thermal/PLAN.md` |
| P1 | `apt-get update && apt-get install -y --no-install-recommends libegl1` | PySide6 imports offscreen (same as the M1 and M2 plan, P0) |
| P2 | `uv sync --locked` succeeds | Exit code 0 |
| P3 | Record the base SHA in PROGRESS.md | Decisions section |

If `main` has moved past `e9b45f9` and a signature listed in Ref T-A has changed, the orchestrator stops before wave 1 and asks for this plan to be revised.

### 1.2 Source of the requirements

The owner's handoff for this milestone is private and is not in the repository (`CLAUDE.md`, "Public repository"). Section 2 restates its requirements in general terms and is the authority for the build. Product names, board markings, firmware versions, and device file paths are deliberately absent from this file. The air unit is called "the air unit" and its MAVLink program "the forwarder".

### 1.3 Owner decisions used by this plan

All are [PROPOSED] defaults. The build may start on them; S11 records them in `docs/decisions.md` as pending.

| # | Item | Default used |
|---|---|---|
| OT1 | Milestone name and sequence | "MT". It is built after M4 and before M5. It uses M2 only and is independent of M3 and M4. Its bench stage (stage T) is read-only and may run before M5. It needs the ground-side MAVLink mirror, which is the first step of M5 stage 2, so the owner does that step first |
| OT2 | Reading temperature on the air unit itself | The panel does not use its M4 SSH transport for this. That transport is locked until M5 stage 4, needs a key set up on the air unit first, starts one `ssh` process per command, and is read on demand by decision (m3-m4 O14), not polled. The owner runs one logging script on the air unit by hand. Its output reaches the panel either live, as a file the panel reads, or after the run, by a merge command. See Ref T-E |
| OT3 | "Heartbeat" of the air unit | The forwarder sends no heartbeat of its own [SOURCE]. The log uses two substitutes: packets received on the primary WFB-ng stream per interval (the radio is alive), and the age of the newest message from the air unit's MAVLink source (the forwarder is alive and the flight controller is talking) |
| OT4 | "Seconds since the air unit came up" | Taken from the flight controller's boot time in its MAVLink messages, because the flight controller powers the air unit and both start together. Fallback: the first packet received from the air unit. The source used is logged in every row |
| OT5 | What counts as a dropout | No flight-controller heartbeat for more than 2.5 s (two missed in a row at 1 Hz). It is a configuration value, and the raw heartbeat age is logged so that another threshold can be applied afterward |
| OT6 | Run label | Preset buttons in the GUI, because the panel needs no keyboard (N-1): "still air", "fan", "heatsinks", "heatsinks + fan". The list is a configuration value. Free text is available on the command line |
| OT7 | Extra flight-controller columns | The flight controller's own IMU temperature, processor temperature, and processor supply voltage are logged when it reports them. They cost nothing and give a second view of the 5 V question |
| OT8 | Run files | Stay in the data directory, outside the repository. One becomes a test fixture only after sanitizing and owner approval, as for any capture |

### 1.4 Things a slice must not do

- Edit `pyproject.toml`, `uv.lock`, `tools/check.sh`, `src/gcspanel/defaults.toml`, `src/gcspanel/config.py`, or `tests/core/test_repo_rules.py`. Only S1 owns them here. A slice that needs a change reports it; the orchestrator files it under Deferred.
- Add a dependency. None is needed.
- Add any send path, subprocess, listening socket, or network client to `src/`, or any use of `gcspanel.airunit` or `gcspanel.control`. `tests/core/test_repo_rules.py` enforces most of this.
- Add a temperature warning, limit, color threshold, or automatic action of any kind.
- Write a real hostname, user name, home path, non-loopback address, device model, or coordinate anywhere, including test data. Temperatures and voltages in tests are synthetic.
- Change the meaning of an existing M1 or M2 column, snapshot field, or state.

## 2. Requirements

Priority: M (must), S (should), C (could).

| ID | Requirement | Pri |
|---|---|---|
| F-T01 | Read the air unit's processor temperature from the MAVLink copy that M2 already receives: `RAW_IMU.temperature` (degrees C times 100) from the air unit's source. Keep it separate from the flight controller's own `RAW_IMU`, by system and component id. Never merge the two | M |
| F-T02 | Accept a second temperature source: samples that a script on the air unit produces (processor temperature, and a raw WiFi-chip thermal value if one exists), delivered as a file. Log the WiFi value raw, as text, with no unit | S |
| F-T03 | Sample at a configured interval of 1 s or slower. A value older than a configured age is recorded as blank, never as zero and never as the last value | M |
| F-T04 | One CSV file per run, written as it happens and flushed per row, with: time; seconds since power-on and how that was determined; temperature and its source; heartbeat age and count for the flight controller, and message age and count for the air unit, separately; WFB-ng state, packets, loss before and after FEC, RSSI, SNR; the flight controller's 5 V rail and the battery voltage when reported; armed state; and the run label | M |
| F-T05 | A run has a label and explicit start and stop, from the GUI and from the CLI. A run stops by itself at a configured maximum length | M |
| F-T06 | Mark dropouts: detect them from the heartbeat age, write them in the CSV, and draw them on the same time axis as the temperature | M |
| F-T07 | Live plot of temperature against time with a linked plot of link health | M |
| F-T08 | Overlay of saved runs aligned to power-on | M |
| F-T09 | Per run: peak temperature, rate of rise over the first 60 s of temperature data, temperature at the first dropout, number and total length of dropouts, lowest 5 V reading, and flight-controller restarts | M |
| F-T10 | Merge a log collected from the air unit after a run into that run's CSV, aligned by uptime, as a new file. The original run file is never changed | S |
| F-T11 | Simulator scenarios for a temperature rise, a rise followed by dropouts, and a supply sag with a flight-controller restart | M |
| F-T12 | Monitoring only: no transmit, no subprocess, no connection to the air unit, no change of any setting, no warning limit | M |
| F-T13 | The air-unit script reads only, writes only one bounded file in RAM-backed storage, never writes to a driver file, and starts no telemetry program. The panel never runs it | M |
| F-T14 | Stale display: a sample older than 3 s is shown as stale (rule 5) | M |
| F-T15 | Buffers are bounded: live history by the plot window, a run in memory by the maximum run length | M |

### 2.1 What a run should answer

A reading aid, [PROPOSED], for the owner's bench runs. It is why the columns in F-T04 exist.

| At the first dropout | Points to |
|---|---|
| WFB-ng packets continue; flight-controller heartbeats and air-unit messages stop; 5 V steady until then | The telemetry path on the air unit (forwarder or serial link). Compare the temperature with the fan run |
| WFB-ng packets stop as well | The air unit's radio or processor: heat or power |
| The 5 V reading sags first, or the flight controller's boot time restarts | The supply |
| Same dropouts in the fan run at a clearly lower temperature | Not heat. Look at the supply and the telemetry configuration |
| No dropouts in the fan run | Heat is the likely cause |

Limit that the owner must know: temperature messages ride on flight-controller traffic (Ref T-B item 3), so the MAVLink temperature goes blank exactly when the telemetry drops. Only the on-device log (F-T02, F-T10) shows the temperature during a dropout.

## 3. Reference sections

### Ref T-A: what `main` provides

[CONFIRMED by reading `main` at `e9b45f9`.] Signatures that this plan consumes. Everything else is in the code.

```python
# gcspanel.config
load_config(...) -> LoadedConfig          # .config: Config with sections wfb, plots, preflight, ui, paths, sim, mavlink,
                                          #   controls, launch, air_unit, validation
data_dir(cfg) -> Path
# A new section needs: a frozen dataclass, a field on Config, a call in _build, and its keys in defaults.toml.
# _merge rejects unknown sections and keys with a warning. Numbers must be above zero unless listed in _ANY_NUMBER.
# Validation groups are tied to numbered M5 stages (_GROUPS, _STAGES). This milestone adds none.

# gcspanel.mavlink.types
MavMessage(t_mono, t_utc, sysid, compid, seq, msg_id, name, fields: Mapping[str, object])
ArmedView(state: ArmedState, heartbeat_age_s, last_known, last_known_age_s)

# gcspanel.monitor
LinkSnapshot: .t_mono .t_utc .connected .primary: StreamView | None ...
StreamView: .state: str  .age_s  .rx: RxRecord | None  .metrics: RxMetrics | None  .best: AntennaView | None
#   rx.interval["all"] is packets received in the interval; metrics.loss_before_fec and .loss_after_fec are fractions;
#   metrics.fec_recovered is a count; best.entry.rssi_avg and .snr_avg are integers or None.
#   The last record is kept while a stream is STALE or DISCONNECTED: a consumer must check state before using values.
LinkMonitor.record(write: Callable[[SessionRecorder], None]) -> None      # no-op when not recording

# gcspanel.engine
EngineSnapshot(link, preflight, preflight_active, manual, host, telemetry=None, controls=None, bench=None)
Command = Mark | SetNote | SetWindow | SetPreflightActive | SetManual | RunControl | SetControlsActive | LaunchApp
          | RunBench | SetBenchActive
Engine(cfg, *, clock, client, recorder, readers, listener=None, armed_store=None, controls=None, apps=None, bench=None)
                                          # .post(command) .step(timeout_s) .close(); _apply(command, posted) handles one command
build_engine(cfg, *, clock=None, record=True, demo=False) -> Engine
# Engine has a private class _Telemetry whose _handle(msg) sees every decoded MavMessage.
# Engine.step order: commands, client poll, telemetry receive, monitor tick, preflight, telemetry snapshot,
#   then armed = telemetry.armed, then the controls and bench steps. That order is a safety rule; keep it.

# gcspanel.wfb.history
Series, StreamHistory(capacity).add(name, t_mono, value) / .add_gap(t_mono) / .series(name), capacity_for(max_window_s, interval_s)
Series.window(now, window_s) -> (x relative to now, oldest first; y with None for a gap)
# A Series takes all its memory when it is created.

# gcspanel.sim.mavlink_sender
MAV_SCENARIOS, mav_scenario(name, *, vehicle=(1, 1), radio=(3, 68), cycles=None) -> Iterator[MavStep]
# One cycle is one second. _Source(ids).frame(message) encodes with its own sequence counter. _boot_ms(seconds).
# tests/core/sim/test_mavlink_sender.py parametrizes several tests over MAV_SCENARIOS.

# gcspanel_app
PlotPanel(title, y_label): set_series, remove_missing, set_markers, set_window, set_y_range, set_y_auto, link_x,
                           series_names, marker_numbers, x_range, y_range        # x is "seconds before now"
Tile, StateBadge, TouchButton, Pager, BarMeter; theme.state_style(text); theme.NO_VALUE
Session(engine, cfg, *, threaded=True): snapshot, exportFinished, failed signals; a file worker thread fed by a queue
MainWindow._show(snap) dispatches to pages by isinstance; MainWindow._aged(snap, silent_s) ages a snapshot when the engine is silent
app.build_window(cfg, session) creates pages and connects signals. Page bar today: Link, Preflight, Telemetry, Controls, Bench, Settings
# Space: a page has about 1264 x 560 logical px at the minimum window size (1280 x 800). CI fonts are wider than
#   the build container's; the M3 and M4 build needed a layout fix for that, so leave margin.
```

Rule tests in `tests/core/test_repo_rules.py`: `WRITE_ALLOWED` is `gcspanel/recorder.py`, `gcspanel/mavlink/armed.py`, `gcspanel/control/actionlog.py`, and `gcspanel/sim/`; sends only under `sim/`; processes only in `system/readers.py`, three `control/` modules, and `airunit/transport.py`; binds only under `sim/` and in `mavlink/listener.py`; the GUI package imports no `socket`, `subprocess`, or `pymavlink`.

Open on the base and not addressed here: the M1 soak criterion A4 (re-run and tracking decided by the owner, 2026-12-31).

### Ref T-B: MAVLink facts

Items 1 to 4 are [SOURCE]: the planner read the forwarder's upstream source (current default branch) on 2026-12-31. The version installed on the owner's unit is older and unverified (gap GT1). Items 5 and 6 are from the MAVLink definitions [CONFIRMED against pymavlink in the planning container].

1. With its temperature option set, the forwarder sends `RAW_IMU` with every field 0 except `temperature`, which is the processor temperature in degrees C times 100. On the processor family concerned the forwarder reads a whole number of degrees, so the resolution is 1 degree C.
2. That message has the flight controller's system id (the forwarder copies it from the traffic it forwards; 1 before any) and component id 250. The flight controller's own `RAW_IMU` has component id 1 by default. Component id separates them.
3. The forwarder sends the temperature at most once per second and only immediately after it flushes forwarded flight-controller data. If the flight controller's serial data stops, the temperature messages stop too.
4. The forwarder sends no `HEARTBEAT` of its own.
5. `RAW_IMU.temperature` 0 means "not provided" in the MAVLink definition. Treat 0 as no value for both sources.
6. Field names and units used here: `RAW_IMU.temperature` (cdegC); `POWER_STATUS.Vcc`, `.Vservo` (mV); `SYS_STATUS.voltage_battery` (mV, 65535 means unknown); `MCU_STATUS.MCU_temperature` (cdegC), `.MCU_voltage` (mV); `SYSTEM_TIME.time_boot_ms`, and `time_boot_ms` on `ATTITUDE` and many others (ms since the sender booted); `HEARTBEAT`.

### Ref T-C: core API (package `gcspanel.thermal`, Qt-free)

Signatures are binding. Private helpers are free.

#### C.1 Configuration (S1)

New section `thermal`, dataclass `ThermalConfig`, field `Config.thermal`, placed before `validation`. No validation group is added: the groups are tied to numbered M5 stages, and this milestone is read-only with nothing to lock.

| Key | Default | Note |
|---|---|---|
| `enabled` | `true` | |
| `air_sysid`, `air_compid` | `1`, `250` | Ref T-B item 2. Unverified on the installed build (GT2) |
| `sample_interval_s` | `1.0` | A value below 1.0 is refused with a warning and the default kept |
| `value_max_age_s` | `2.5` | F-T03 |
| `dropout_after_s` | `2.5` | OT5 |
| `rise_window_s` | `60.0` | F-T09 |
| `window_min` | `10` | Live plot window |
| `temp_axis_floor_c` | `60.0` | The temperature axis always shows at least 0 to this value. It is an axis setting, not a limit |
| `run_labels` | `["still air", "fan", "heatsinks", "heatsinks + fan"]` | OT6 |
| `max_run_minutes` | `60` | F-T05, F-T15 |
| `overlay_max_runs` | `4` | |
| `feed_enabled` | `true` | Read `<data_dir>/thermal/device-feed.csv` when it exists |

#### C.2 `thermal/types.py` (S1)

No import from `gcspanel.monitor`, `gcspanel.engine`, or pymavlink.

```python
T0_SOURCES: tuple[str, ...] = ("", "fc_boot", "first_packet")
TEMP_SOURCES: tuple[str, ...] = ("", "mavlink", "device")
EVENTS: tuple[str, ...] = ("t0_fc_boot", "t0_first_packet", "fc_reboot", "dropout_start", "dropout_end",
                           "run_start", "run_stop", "run_max_length")

@dataclass(frozen=True)
class DeviceSample:
    uptime_s: float | None; soc_temp_c: float | None; wifi_raw: str | None

@dataclass(frozen=True)
class LinkInput:                         # the primary WFB-ng stream as the sampler needs it
    state: str; age_s: float | None; rx_packets: int | None
    loss_before_pct: float | None; loss_after_pct: float | None; fec_rec: int | None
    rssi_dbm: float | None; snr_db: float | None

@dataclass(frozen=True)
class ThermalSample:                     # one row; field order is the CSV column order after t_utc and iso_utc
    t_utc: float
    run_s: float | None                  # seconds since the run started; None outside a run
    since_up_s: float | None; t0_source: str
    air_temp_c: float | None; air_temp_src: str
    air_temp_mav_c: float | None; air_temp_dev_c: float | None
    wifi_raw: str | None; dev_uptime_s: float | None
    fc_hb_age_s: float | None; fc_hb_count: int
    air_msg_age_s: float | None; air_msg_count: int
    fc_gap_messages: int | None
    link_state: str; link_age_s: float | None; rx_packets: int | None
    loss_before_pct: float | None; loss_after_pct: float | None; fec_rec: int | None
    rssi_dbm: float | None; snr_db: float | None
    fc_vcc_v: float | None; fc_vservo_v: float | None; batt_v: float | None
    fc_imu_temp_c: float | None; fc_mcu_temp_c: float | None; fc_mcu_v: float | None
    fc_boot_s: float | None
    armed: str                           # "ARMED", "DISARMED", "UNKNOWN", or "" when telemetry is off
    dropout: bool | None                 # None until the first flight-controller heartbeat
    events: tuple[str, ...]

@dataclass(frozen=True)
class RunStats:
    samples: int; duration_s: float | None
    peak_temp_c: float | None; peak_at_s: float | None
    rise_c_per_min: float | None; rise_from_s: float | None; rise_to_s: float | None; rise_samples: int
    first_dropout_at_s: float | None; temp_at_first_dropout_c: float | None
    dropout_count: int; dropout_total_s: float
    min_vcc_v: float | None; fc_reboots: int

@dataclass(frozen=True)
class RunFile:
    path: Path; name: str; label: str; started_utc: float | None; size_bytes: int
@dataclass(frozen=True)
class Run:
    file: RunFile; meta: Mapping[str, str]; samples: tuple[ThermalSample, ...]
    t0_utc: float | None; t0_source: str; skipped_lines: int

@dataclass(frozen=True)
class OverlaySeries:
    name: str; label: str; aligned_by: str        # "fc_boot", "first_packet", or "run_start"
    x: tuple[float, ...]; y: tuple[float | None, ...]
    first_dropout_x: float | None; stats: RunStats
@dataclass(frozen=True)
class Overlay:
    series: tuple[OverlaySeries, ...]; x_min: float; x_max: float

@dataclass(frozen=True)
class RunView:
    active: bool; label: str; file: str | None    # file name only, no directory
    elapsed_s: float | None; rows: int; stats: RunStats | None; error: str
@dataclass(frozen=True)
class ThermalPlot:
    window_s: float; data_seq: int
    series: Mapping[str, tuple[tuple[float, ...], tuple[float | None, ...]]]
    dropouts: tuple[tuple[float, float], ...]     # (start, end) as x relative to now; an open dropout ends at 0
@dataclass(frozen=True)
class ThermalSnapshot:
    sample: ThermalSample | None; sample_age_s: float | None
    plot: ThermalPlot; run: RunView
    feed_ok: bool; feed_detail: str               # feed_detail never holds a path
```

Series names in `ThermalPlot.series`, always present, empty until data arrives: `air_temp`, `fc_imu_temp`, `fc_mcu_temp` (degrees C); `fc_hb_age`, `air_msg_age` (s); `loss_after` (percent); `fc_vcc` (V).

#### C.3 `thermal/sampler.py` (S4)

```python
class ThermalSampler:
    def __init__(self, thermal: ThermalConfig, mavlink: MavlinkConfig) -> None: ...
    def on_message(self, msg: MavMessage) -> None: ...
    def on_device(self, dev: DeviceSample, t_mono: float) -> None: ...
    def begin_run(self, now_mono: float, link: LinkInput | None) -> None: ...
    def sample(self, *, now_mono: float, now_utc: float, link: LinkInput | None, armed: str,
               run_started_utc: float | None) -> ThermalSample: ...
```

Rules:

1. Two sources only. Vehicle is `(mavlink.vehicle_sysid, mavlink.vehicle_compid)`. Air is `(thermal.air_sysid, thermal.air_compid)`. A message from any other source is ignored. `RAW_IMU` from the vehicle gives `fc_imu_temp_c`; from the air source it gives `air_temp_mav_c`. If the two sources are configured with the same ids, they cannot be told apart: the reading goes to `fc_imu_temp_c` only and `air_temp_mav_c` stays `None`.
2. Scaling: temperatures divide by 100 and 0 becomes `None`. Voltages divide by 1000. `SYS_STATUS.voltage_battery` 65535 becomes `None`. A field that is missing or not a number becomes `None`. No other value is altered.
3. Freshness: a value is reported only if its message arrived within `value_max_age_s` before `now_mono`. Otherwise `None`. The last value is never repeated.
4. `fc_hb_age_s` is the time since the newest vehicle `HEARTBEAT`, or `None` if there has been none since construction or since `begin_run` cleared it. It is not subject to rule 3. `fc_hb_count` is the number of vehicle heartbeats since the previous `sample` call. `air_msg_age_s` and `air_msg_count` are the same for any message from the air source. A count of 0 is a measurement and is written as 0.
5. `fc_gap_messages` is the sum of `(seq - previous - 1) mod 256` over vehicle messages since the previous `sample` call, with the first vehicle message setting the baseline. It is `None` when no vehicle message arrived in that time.
6. `dropout` is `None` while `fc_hb_age_s` is `None`, `True` when it exceeds `dropout_after_s`, else `False`. A change to `True` adds the event `dropout_start`; a change from `True` to `False` adds `dropout_end`.
7. `fc_boot_s` is `time_boot_ms / 1000` from the newest vehicle message that has that field, subject to rule 3.
8. Power-on reference. Each vehicle message with `time_boot_ms` gives a candidate `msg.t_utc - time_boot_ms / 1000`.
   - No reference yet, or the reference came from `first_packet`: adopt the candidate, source `fc_boot`, event `t0_fc_boot`.
   - Reference from `fc_boot` and the candidate is more than 5 s later: event `fc_reboot`. Adopt the candidate only when the previous `sample` call had `run_started_utc=None`; during a run the first reference is kept, so that `since_up_s` stays continuous.
   - No reference, and `link.rx_packets` is above 0 in a `sample` call: adopt `now_utc`, source `first_packet`, event `t0_first_packet`.
   - `since_up_s` is `now_utc` minus the reference, or `None` without one.
9. `begin_run`: if the newest vehicle heartbeat is older than `dropout_after_s` or absent, and `link` is `None` or has no packets, clear the heartbeat memory, the air-source memory, the gap baseline, and the power-on reference. Otherwise change nothing. This makes a run that starts before power is applied begin from "not up yet" and not from a dropout.
10. `air_temp_c` is `air_temp_mav_c` if it has a value, else `air_temp_dev_c`; `air_temp_src` is `"mavlink"`, `"device"`, or `""`.
11. Link values: when `link` is `None` or its state is `DISCONNECTED` or `STALE`, every numeric link field is `None`; `link_state` is still the state text, or `""` for `None`.
12. Events are returned once, in the sample that follows them.

#### C.4 `thermal/runlog.py` and `thermal/stats.py` (S5)

```python
# runlog.py
FORMAT_LINE = "# gcspanel thermal run v1"
COLUMNS: tuple[str, ...]        # "t_utc", "iso_utc", then every ThermalSample field after t_utc, in order
def clean_label(label: str) -> str: ...          # control characters removed, whitespace collapsed, at most 60 characters, "unlabeled" if empty
def run_slug(label: str) -> str: ...             # lower case, runs of other characters become "-", at most 24 characters
def sample_to_row(sample: ThermalSample) -> dict[str, str]: ...
def row_to_sample(row: Mapping[str, str]) -> ThermalSample: ...       # ValueError for a row that cannot be read
class RunWriter:
    def __init__(self, directory: Path, label: str, *, started_utc: float, meta: Mapping[str, str]) -> None: ...   # OSError if it cannot create the file
    @property
    def name(self) -> str: ...
    @property
    def rows(self) -> int: ...
    def write(self, sample: ThermalSample) -> None: ...
    def close(self) -> None: ...
def list_runs(directory: Path) -> tuple[RunFile, ...]: ...            # newest first; reads header lines only
def load_run(path: Path) -> Run: ...                                   # OSError only; bad lines are counted in skipped_lines
def write_run(run: Run, out: Path) -> None: ...                        # temporary file, then replace

# stats.py
def run_stats(samples: Sequence[ThermalSample], thermal: ThermalConfig) -> RunStats: ...
def overlay(runs: Sequence[Run], thermal: ThermalConfig) -> Overlay: ...
```

File: `<directory>/run-<YYYYMMDDTHHMMSSZ>-<slug>.csv`, with `-2`, `-3` added when the name exists. UTF-8, `\n` line ends, opened for append, flushed after every row.

Layout: `FORMAT_LINE`; then `# key: value` lines for `label`, `started_utc` (ISO), and every entry of `meta`, with line breaks in values replaced by spaces; then the column line; then rows. `meta` holds `sample_interval_s`, `dropout_after_s`, `value_max_age_s`, `rise_window_s`, `air_source` (`sysid/compid`), `panel_version`. The file never holds a hostname, a user name, or a path.

Cells: `None` is the empty cell. `bool` is `1` or `0`. Floats use fixed decimals: 3 for times, ages, volts, and percent; 2 for temperatures. `iso_utc` is `YYYY-MM-DDTHH:MM:SS.sssZ`. `events` are joined with `;`. Text cells are written with the `csv` module, so a comma in `wifi_raw` or a label is safe.

`load_run`: a truncated or unreadable row is skipped and counted. Then the power-on time is normalized: `t0_utc` is `t_utc - since_up_s` from the last row whose `t0_source` is `fc_boot`, else from the last row with `first_packet`, else `None`; and `since_up_s` of every sample is recomputed from it (rows before power-on get negative values; with no `t0_utc` they stay `None`).

`run_stats`, with x as `since_up_s`, or seconds since the first sample when no sample has `since_up_s`:

- `peak_temp_c` is the highest `air_temp_c`, and `peak_at_s` its x.
- Rise: least-squares slope of `air_temp_c` against x over the samples from the first one that has a temperature to `rise_window_s` after it, times 60. `None` unless there are at least 5 such samples and they span at least half the window. `rise_from_s`, `rise_to_s`, and `rise_samples` describe what was used. The fit is used because the reading has 1 degree resolution (Ref T-B item 1).
- A dropout is a maximal run of consecutive samples with `dropout` true. `first_dropout_at_s` is the x of the first sample of the first one. `temp_at_first_dropout_c` is the newest `air_temp_c` at or before that sample and no more than `2 * value_max_age_s` earlier, else `None`.
- `dropout_total_s` sums, per dropout, the time from its first sample to the first sample after it, or to the last sample if it never ends.
- `min_vcc_v` is the lowest `fc_vcc_v`. `fc_reboots` counts `fc_reboot` events.

`overlay`: one series per run, x as above, `aligned_by` naming what x is relative to. `label` is the run label followed by the start time as `HH:MM` UTC.

#### C.5 `thermal/devicelog.py` (S6)

```python
DEVICE_FORMAT_LINE = "# gcs templog v1"
def parse_device_line(line: bytes) -> DeviceSample | None: ...        # None for a comment, a blank, or an unreadable line; never raises
class DeviceFeed:
    def __init__(self, path: Path, *, max_bytes_per_poll: int = 65536) -> None: ...
    @property
    def ok(self) -> bool: ...                    # the file exists and was readable at the last poll
    @property
    def detail(self) -> str: ...                 # "no feed file", "reading", "cannot read"; never a path
    def poll(self) -> list[DeviceSample]: ...    # complete new lines only; never raises
def merge_device_log(run: Run, device: Sequence[DeviceSample], *, offset_s: float | None = None,
                     tolerance_s: float = 0.75) -> tuple[Run, int]: ...     # the merged run and the number of rows filled
```

Line format, one sample per line: `uptime_s,soc_temp_c,wifi_raw`. Any cell may be empty. `wifi_raw` is free text with commas already removed by the script.

`DeviceFeed`: the first successful open seeks to the end, so that old lines are never treated as live. Later polls read from the remembered offset. A file that became shorter or was replaced is read from its start. A last line without a line end stays unread until it is complete. The file is opened read-only.

`merge_device_log`: a device sample belongs to the run sample whose `since_up_s` is nearest to `uptime_s + offset_s` (offset 0 when `None`) and within `tolerance_s`. It fills `air_temp_dev_c`, `wifi_raw`, and `dev_uptime_s` where they are `None`, and then `air_temp_c` and `air_temp_src` by rule C.3-10. It never overwrites a value. It raises `ValueError` when the run has no `t0_utc` and `offset_s` is `None`; with an explicit offset and no `t0_utc`, x is seconds since the first sample.

#### C.6 `thermal/service.py` and the engine (S7)

```python
# thermal/service.py
def link_input(link: LinkSnapshot) -> LinkInput | None: ...           # None when there is no primary view
class ThermalService:
    def __init__(self, cfg: Config, *, run_dir: Path | None, feed: DeviceFeed | None,
                 record: Callable[[Callable[[SessionRecorder], None]], None] | None = None) -> None: ...
    def on_message(self, msg: MavMessage) -> None: ...
    def start_run(self, label: str, now_mono: float, now_utc: float, link: LinkSnapshot) -> None: ...
    def stop_run(self, now_utc: float) -> None: ...
    def step(self, now_mono: float, now_utc: float, link: LinkSnapshot, armed: ArmedView | None) -> ThermalSnapshot: ...
    def close(self) -> None: ...

# engine.py, additive
@dataclass(frozen=True)
class StartRun:
    label: str
@dataclass(frozen=True)
class StopRun: ...
Command = <the existing members> | StartRun | StopRun
EngineSnapshot.thermal: ThermalSnapshot | None = None                 # None when thermal.enabled is false
Engine.__init__(..., run_dir: Path | None = None, device_feed: DeviceFeed | None = None)
```

`build_engine` passes `run_dir=<data_dir>/thermal` when recording is on, and a `DeviceFeed` on `<data_dir>/thermal/device-feed.csv` when `thermal.feed_enabled`, with and without `demo`.

### Ref T-D: GUI API

```python
# widgets/plot.py (S2), additive
PlotPanel.set_x_range(low: float, high: float) -> None      # absolute x for this panel and its linked group; tick text is plain seconds
PlotPanel.set_spans(spans: Sequence[tuple[float, float]]) -> None    # shaded vertical bands, replacing any earlier ones
PlotPanel.span_count() -> int                               # for tests

# pages/thermal.py (S8)
class ThermalPage(QWidget):
    startRequested = Signal(str); stopRequested = Signal()
    runsRequested = Signal(); overlayRequested = Signal(object)        # tuple[str, ...] of run file names
    def __init__(self, cfg: Config) -> None: ...
    def apply_thermal(self, thermal: ThermalSnapshot | None) -> None: ...
    def set_runs(self, runs: Sequence[RunFile]) -> None: ...
    def set_overlay(self, overlay: Overlay | str) -> None: ...         # str: an error text

# session.py (S10), additive
Session.runsListed = Signal(object)        # tuple[RunFile, ...]
Session.overlayReady = Signal(object)      # Overlay or an error string
Session.start_run(label: str) -> None; Session.stop_run() -> None
Session.request_runs() -> None; Session.request_overlay(names: Sequence[str]) -> None
```

### Ref T-E: the air-unit script and its two delivery paths

`tools/airunit/templog.sh` is a POSIX `sh` script that also runs under BusyBox. The owner copies or pipes it to the air unit and starts it by hand; nothing in the panel runs it. It is [PROPOSED] and untested on hardware until stage T.

- Settings by environment variable: `TEMP_FILE` (required; the processor temperature file), `WIFI_FILE` (optional; a driver thermal file, read with `cat` and never written), `OUT` (default `/tmp/gcs_templog.csv`; `-` for no file), `INTERVAL` (default and minimum 1), `MAX_LINES` (default 7200), `UPTIME_FILE` (default `/proc/uptime`).
- Each interval it prints one line `uptime_s,soc_temp_c,wifi_raw` to standard output and appends it to `OUT`. The first line of each is `DEVICE_FORMAT_LINE`.
- `soc_temp_c`: if the first line of `TEMP_FILE` holds the word `Temperature`, the integer after it; otherwise the first integer in the line. Empty when unreadable. The file's unit is assumed to be degrees C (GT3).
- `wifi_raw`: the first line of `WIFI_FILE` with commas and control characters replaced by spaces, cut to 40 characters.
- It refuses to start unless `OUT` is `-` or begins with `/tmp/`. It stops after `MAX_LINES` lines. It contains no write other than the append to `OUT`, and it starts no other program than `cat`, `sed`, `cut`, `tr`, and `sleep`.
- `/tmp` is RAM on the air unit. The file is lost if the unit restarts, so a collected log covers only the last boot.

Delivery, both by the owner's own SSH session with the owner's own credentials (placeholders only in tracked documents):

1. Live: the script's standard output is redirected on the ground station into `<data_dir>/thermal/device-feed.csv`. The panel reads that file (F-T02). The stream stops when the link drops.
2. After the run: the owner copies `OUT` from the air unit and runs `gcspanel thermal merge` (F-T10).

## 4. Slice map

| ID | Title | Wave | Depends on | Model | Review |
|---|---|---|---|---|---|
| S1 | Configuration, types, rule-test allowance | 1 | none | opus | R1 |
| S2 | Plot panel: absolute x range and shaded spans | 1 | none | opus | R1 |
| S3 | Simulator scenarios | 1 | none | opus | R1 |
| S4 | Sampler | 2 | S1 | opus | R2 |
| S5 | Run log and statistics | 2 | S1 | opus | R2 |
| S6 | Air-unit script, device feed, merge | 2 | S1 | opus | R1 |
| S7 | Thermal service and engine | 3 | S3 to S6 | opus | R2 |
| S8 | Thermal page | 3 | S1, S2 | opus | R1 |
| S9 | CLI | 4 | S7 | opus | R1 |
| S10 | Session and shell | 4 | S7, S8 | opus | R1 |
| S11 | Requirement, plan, and validation documents | 4 | none | sonnet | R0 |

Review tier reasons: S4 and S5 are data-integrity code (the blank-not-zero rule and the file that is the deliverable). S7 changes the shared snapshot contract. No slice requests R2-fable.

Merge order inside a wave is ascending slice ID.

## 5. Slices

### S1: Configuration, types, rule-test allowance

- Goal: the `thermal` configuration section, the shared data types, and the one new entry in the write allowlist.
- Read first: Ref T-A (configuration part), Ref T-C.1, Ref T-C.2.
- Files: create `src/gcspanel/thermal/__init__.py` (empty), `src/gcspanel/thermal/types.py`, `tests/core/thermal/test_types_contract.py`. Modify `src/gcspanel/config.py`, `src/gcspanel/defaults.toml`, `tests/core/test_config.py`, `tests/core/test_repo_rules.py`, `.gitignore`.
- Interfaces exposed: Ref T-C.1, Ref T-C.2.
- Details: `WRITE_ALLOWED` gains exactly `"gcspanel/thermal/runlog.py"` and nothing else. `_GROUPS` and `_STAGES` are not changed. `sample_interval_s` below 1.0 is refused in `_problem`. `.gitignore` gains `device-feed*.csv` and `gcs_templog*.csv`.
- Depends on: none. Wave: 1. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/test_config.py tests/core/test_repo_rules.py tests/core/thermal/test_types_contract.py -q`
- Contract tests: `tests/core/thermal/test_types_contract.py` constructs every dataclass in Ref T-C.2 with the listed field names, checks the three constant tuples, and checks that `types.py` imports nothing from `gcspanel.monitor`, `gcspanel.engine`, or `pymavlink`. `tests/core/test_config.py` gains every default in Ref T-C.1 and the 1.0 floor; its validation tests are unchanged.
- Acceptance: test targets pass; `uv run ruff check src/gcspanel tests/core && uv run ruff format --check src/gcspanel tests/core && uv run mypy src/gcspanel tests/core` exit 0; `uv run gcspanel --version` exits 0.
- Out of scope: any behavior; any file not listed.

### S2: Plot panel: absolute x range and shaded spans

- Goal: let `PlotPanel` show an absolute x axis for the overlay and shaded bands for dropouts.
- Read first: Ref T-D (`widgets/plot.py` part).
- Files: modify `src/gcspanel_app/widgets/plot.py`, `tests/gui/widgets/test_plot.py`.
- Interfaces exposed: Ref T-D `set_x_range`, `set_spans`, `span_count`.
- Details: `set_x_range` requires `low < high`, applies to the linked group, and switches the bottom axis from "ago" text to plain seconds; a later `set_window` switches back. Spans are drawn behind the series in one theme color with a fill pattern or opacity that is distinct from markers, are not interactive, and do not affect the automatic y range. `set_spans` with an unchanged count moves the existing items instead of recreating them. Existing behavior and tests are unchanged.
- Depends on: none. Wave: 1. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/widgets/test_plot.py -q`
- Contract tests: none.
- Tests: `set_x_range(0, 180)` gives that `x_range()` on the panel and a linked one; `set_window` afterward restores the relative range; a bad range raises `ValueError`; `set_spans` with two spans gives `span_count() == 2`, with none gives 0; spans do not change `y_range()`; every existing test still passes.
- Acceptance: test target passes with `QT_QPA_PLATFORM=offscreen`; lint and types pass for the two paths.
- Out of scope: `theme.py`; any page.

### S3: Simulator scenarios

- Goal: three MAVLink scenarios that carry temperature, supply, and dropout behavior, written from Ref T-B and the MAVLink definitions, not from the sampler.
- Read first: Ref T-A (simulator part), Ref T-B.
- Files: modify `src/gcspanel/sim/mavlink_sender.py`, `tests/core/sim/test_mavlink_sender.py`.
- Interfaces exposed: `MAV_SCENARIOS` gains `"thermal"`, `"thermal_dropout"`, `"brownout"`, appended. `mav_scenario(..., air: tuple[int, int] = (1, 250))`, a new keyword. `THERMAL_START_C = 40`, `THERMAL_RISE_C_PER_MIN = 20.0`, `THERMAL_MAX_C = 95`, `DROPOUT_FROM_CYCLE = 60`, `BROWNOUT_AT_CYCLE = 45`: module constants that tests of later slices import.
- Scenario content, per one-second cycle, in addition to the heartbeat, `ATTITUDE`, and `GLOBAL_POSITION_INT` that every scenario sends:
  - All three: from the vehicle, `SYSTEM_TIME` (boot time equal to the cycle time), `RAW_IMU` with temperature 35.00 C, `POWER_STATUS` with `Vcc` 5000 and `Vservo` 0, `SYS_STATUS` with `voltage_battery` 16000, `MCU_STATUS` with temperature 45.00 C and voltage 3300. From the air source, one `RAW_IMU` with all fields 0 except `temperature`, sent directly after a vehicle frame, whole degrees only: `min(THERMAL_MAX_C, THERMAL_START_C + floor(cycle * THERMAL_RISE_C_PER_MIN / 60))` times 100.
  - `thermal`: nothing else.
  - `thermal_dropout`: from `DROPOUT_FROM_CYCLE` on, the pattern repeats every 10 cycles: 6 cycles with all traffic, then 4 cycles with no vehicle and no air-source messages.
  - `brownout`: `Vcc` falls by 100 per cycle over the 5 cycles before `BROWNOUT_AT_CYCLE`; then 3 cycles with no vehicle and no air-source messages; then traffic resumes with `Vcc` 5000 and the boot time restarted from 0.
- Depends on: none. Wave: 1. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/sim/test_mavlink_sender.py -q`
- Contract tests: none.
- Tests: the existing parametrized tests pass for the new names (extend their expectation tables where they list message names per scenario); for each new scenario, decoded with `MavDecoder`, the air-source `RAW_IMU` count, its first and last temperature for a given cycle count, and the vehicle `RAW_IMU` being a separate source; `thermal_dropout` has exactly the stated silent cycles; `brownout` has the `Vcc` ramp and a boot time that restarts; a custom `air` id is honored; every position stays within 0.01 degrees of zero.
- Acceptance: test target passes; lint and types pass for the two paths; `tests/core/test_repo_rules.py` passes; `uv run gcspanel sim mavlink --scenario thermal --port 14550; echo $?` prints 2.
- Out of scope: `cli.py` (the new names reach its `--scenario` choices through `MAV_SCENARIOS`); the WFB-ng simulator.

### S4: Sampler

- Goal: turn received messages, device samples, and the link view into one row per interval, by the rules of Ref T-C.3.
- Read first: Ref T-B, Ref T-C.1, Ref T-C.2, Ref T-C.3, and `MavMessage` in Ref T-A.
- Files: create `src/gcspanel/thermal/sampler.py`, `tests/core/thermal/test_sampler.py`.
- Interfaces exposed: Ref T-C.3. Consumed: `types.py`, `ThermalConfig`, `MavlinkConfig`, `MavMessage`.
- Depends on: S1. Wave: 2. Model: opus. Review tier: R2 (data integrity).
- Test targets: `uv run pytest tests/core/thermal/test_sampler.py -q`
- Contract tests: none.
- Tests (messages are built by hand as `MavMessage` values with explicit times; no simulator, no pymavlink):
  - Rule 1: vehicle and air `RAW_IMU` with different temperatures land in different fields; a third source is ignored; equal ids.
  - Rule 2: 0 becomes `None` for both temperature sources; 65535 battery; a missing field; a text field.
  - Rule 3: a value exactly at `value_max_age_s` is kept and one just past it is `None`; no field ever repeats an expired value; a sampler that has never seen a message returns a row with every measurement `None` and both counts 0.
  - Rules 4 to 6: counts per interval; age grows across samples; `dropout` is `None`, then `False`, then `True` past the threshold and not at it, with `dropout_start` and `dropout_end` exactly once each; gap sum with wraparound and with no message.
  - Rule 8: `fc_boot` adoption; `first_packet` adoption and its later replacement by `fc_boot`; a restart during a run gives `fc_reboot` and keeps `since_up_s` continuous; a restart outside a run moves the reference; a 2 s jitter is not a restart.
  - Rule 9: `begin_run` with a silent vehicle and no link clears; with a talking vehicle it does not; with a silent vehicle and link packets it does not.
  - Rules 10 to 12: source choice; link values blank for `STALE`, `DISCONNECTED`, and `None`; events are not repeated.
- Acceptance: test target passes; lint and types pass for the two paths; `tests/core/test_repo_rules.py` passes.
- Out of scope: files, history, plots, the engine.

### S5: Run log and statistics

- Goal: the CSV file that is this milestone's deliverable, its reader, and the per-run numbers.
- Read first: Ref T-C.1, Ref T-C.2, Ref T-C.4.
- Files: create `src/gcspanel/thermal/runlog.py`, `src/gcspanel/thermal/stats.py`, `tests/core/thermal/test_runlog.py`, `tests/core/thermal/test_stats.py`, `tests/core/fixtures/thermal_run_small.csv` (hand-written, synthetic, about 30 rows).
- Interfaces exposed: Ref T-C.4. Consumed: `types.py`, `ThermalConfig`.
- Depends on: S1. Wave: 2. Model: opus. Review tier: R2 (data integrity).
- Test targets: `uv run pytest tests/core/thermal/test_runlog.py tests/core/thermal/test_stats.py -q`
- Contract tests: none.
- Tests:
  - Run log: a sample with every field set and one with every optional field `None` both survive `sample_to_row` then `row_to_sample`; `None` is an empty cell and never `0`; a count of 0 is `0`; the header and `COLUMNS` match Ref T-C.4; each row is on disk when `write` returns (read through a second handle); two runs started in the same second get different names; label cleaning and the slug, including a label with a comma, a line break, and control characters; the file holds none of: the directory name, a home path; a truncated last line is skipped and counted; `list_runs` order and labels; `load_run` normalization for `fc_boot`, for `first_packet`, for a `first_packet` run later corrected to `fc_boot`, and for none; `write_run` then `load_run` gives equal samples; an unreadable file raises `OSError`.
  - Statistics, against values computed by hand in the test: peak; rise on a stepped 1 degree series with a known slope; rise `None` with 4 samples and with a short span; first dropout and its temperature, including a temperature that is too old; two dropouts with total length; an open dropout; minimum 5 V; restart count; a run with no temperature at all gives `None` fields and no exception; overlay x for each alignment and its `aligned_by`.
- Acceptance: test targets pass; lint and types pass for the listed paths; `tests/core/test_repo_rules.py` passes.
- Out of scope: the engine; device logs.

### S6: Air-unit script, device feed, merge

- Goal: the second temperature path of Ref T-E.
- Read first: Ref T-C.2 (`DeviceSample`, `Run`), Ref T-C.5, Ref T-E.
- Files: create `tools/airunit/templog.sh`, `src/gcspanel/thermal/devicelog.py`, `tests/core/thermal/test_devicelog.py`, `tests/core/test_templog_script.py`.
- Interfaces exposed: Ref T-C.5; the script of Ref T-E. Consumed: `types.py`.
- Details: `devicelog.py` opens files for reading only and writes nothing. In `merge_device_log`, samples are rebuilt with `dataclasses.replace`. The script's header comment states what it reads, what it writes, that it must never be given a file to write other than `OUT`, and that it is untested on hardware.
- Depends on: S1. Wave: 2. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/thermal/test_devicelog.py tests/core/test_templog_script.py -q`
- Contract tests: none.
- Tests:
  - Parser: a full line; each cell empty; the format line and a comment give `None`; bytes that are not UTF-8, extra cells, and a non-number give `None` or a tolerant sample, never an exception.
  - Feed: no file; a file that exists at first poll gives nothing until a line is added; two appended lines; a partial line held back until completed; a truncated file read from its start; an unreadable path gives `ok` false; `detail` never contains the directory.
  - Merge: fills blanks by nearest uptime within tolerance; never overwrites a MAVLink temperature; `air_temp_src` becomes `device` only where it was empty; an explicit offset; no power-on time and no offset raises `ValueError`; the input run is unchanged.
  - Script, run with `sh` in a temporary directory under `/tmp` with fake `TEMP_FILE`, `WIFI_FILE`, and `UPTIME_FILE` and `MAX_LINES=3`: three data lines in both outputs with the expected cells for a `Temperature NN` file and for a bare number; a missing `TEMP_FILE` gives empty cells and no crash; an `OUT` outside `/tmp/` is refused with a nonzero exit and no file; the script text contains no `>` redirection other than the append to `OUT`, and none of the commands `reboot`, `kill`, `rm`, `mv`, `cp`, `tee`, `dd`.
- Acceptance: test targets pass; lint and types pass for the Python paths; `sh -n tools/airunit/templog.sh` exits 0; `tools/check.sh scan` exits 0; `tests/core/test_repo_rules.py` passes.
- Out of scope: running anything on a real device; SSH; the CLI.

### S7: Thermal service and engine

- Goal: run the sampler on the engine's clock, keep the live history, own the run file, and publish `EngineSnapshot.thermal`.
- Read first: Ref T-A, Ref T-C (all), and the constants in the S3 interface line.
- Files: create `src/gcspanel/thermal/service.py`, `tests/core/thermal/test_service.py`, `tests/core/test_engine_thermal.py`. Modify `src/gcspanel/engine.py`, `tests/core/test_engine_contract.py`.
- Interfaces exposed: Ref T-C.6. Consumed: S4, S5, S6 interfaces; `StreamHistory`, `capacity_for`; S3 scenarios in tests.
- Behavior:
  - `step` polls the feed and passes each sample to the sampler. When `sample_interval_s` has passed since the last sample (the first call samples at once), it takes a sample, appends the plot series to a `StreamHistory` sized by `capacity_for(window_min * 60, sample_interval_s)`, and, in a run, writes the row. A `None` value is appended as a gap.
  - `ThermalPlot` is rebuilt only when a sample was taken, and `data_seq` increments then. `dropouts` are derived from the samples in the window.
  - `start_run`: no effect when a run is active. It cleans the label, calls `begin_run`, opens a `RunWriter` with the meta of Ref T-C.4, and adds the event `run_start` to the first row. `run_dir=None` or an `OSError` leaves no run active and sets `RunView.error` to a short text without a path. `stop_run` adds `run_stop` to one last row, closes the file, and keeps the final `RunView` (inactive, with its statistics) until the next start.
  - A run that reaches `max_run_minutes` is stopped the same way with `run_max_length`. The run's samples are kept in memory for live statistics; the maximum length bounds that list.
  - Run start and stop are also written to the session log through `record` as events `thermal_run_start` and `thermal_run_stop` with the label and the file name.
  - A write error during a run stops the run, sets `RunView.error`, and never raises out of `step`.
  - Engine: `_Telemetry` gets an optional per-message callback that the engine points at `ThermalService.on_message`. `Engine.step` calls the service after the controls and bench steps, with the `ArmedView` of that step (or `None`), and puts the result in `EngineSnapshot.thermal`; the existing order of the step is not changed. With telemetry off the service still runs, on link and feed data only. `StartRun` and `StopRun` are applied in `_apply`; they are not control commands and do not expire. `Engine.close` stops an active run. In demo mode the thermal service is the real one. Every existing snapshot field and test is unchanged.
- Depends on: S3, S4, S5, S6. Wave: 3. Model: opus. Review tier: R2 (shared snapshot contract).
- Test targets: `uv run pytest tests/core/thermal/test_service.py tests/core/test_engine_thermal.py tests/core/test_engine_contract.py tests/core/test_engine.py tests/core/test_engine_telemetry.py tests/core/test_engine_controls.py tests/core/test_engine_bench.py -q`
- Contract tests: `tests/core/test_engine_contract.py`, extended: `thermal` is a `ThermalSnapshot` with the series names of Ref T-C.2 when enabled and `None` when disabled; `StartRun` and `StopRun` change `run.active`; every existing assertion is unchanged.
- Tests, with `FakeClock`, a temporary directory, and a fake listener fed from `mav_scenario`:
  - `thermal`: after 30 cycles the newest sample has the air temperature of that cycle and the vehicle IMU temperature of 35, in separate fields; `since_up_s` follows the boot time; one row per second in the file.
  - `thermal_dropout`: `dropout` rows and plot spans match the silent cycles to within one sample; the air temperature is blank in those rows and not repeated; `RunView.stats` reports the first dropout time and a temperature for it.
  - `brownout`: the minimum 5 V value, one `fc_reboot`, and a continuous `since_up_s` during the run.
  - Run started before any traffic: no dropout until the first heartbeat.
  - Feed: lines appended to the feed file appear as `air_temp_dev_c`, and as `air_temp_c` with source `device` when no MAVLink temperature is fresh.
  - `data_seq` and the plot object are unchanged between samples; history length never exceeds its capacity after 10 times capacity samples; a run stops at the maximum length; start with no run directory gives an error text and no exception; a write failure (the directory removed mid-run) stops the run without an exception; the session log holds the two run events and no directory name.
  - `thermal.enabled = false` gives `thermal=None` and no file.
- Acceptance: test targets pass; lint and types pass for the listed paths; `tests/core/test_repo_rules.py` passes.
- Out of scope: `monitor.py`, `recorder.py`, `cli.py`, `control/`, `airunit/`, any GUI file.

### S8: Thermal page

- Goal: the page that shows the live plots, the run controls, and the overlay of saved runs.
- Read first: Ref T-A (GUI part), Ref T-C.1, Ref T-C.2, Ref T-D.
- Files: create `src/gcspanel_app/pages/thermal.py`, `tests/gui/pages/test_thermal.py`.
- Interfaces exposed: Ref T-D `ThermalPage`. Consumed: `thermal/types.py`, widgets, theme, the S2 additions.
- Layout, top to bottom, to fit 1264 x 540 px with no scrolling (Ref T-A, space note):
  1. Control row of `TouchButton`s: one checkable, mutually exclusive button per `cfg.thermal.run_labels` (the first five; the first is selected); one Start run / Stop run button; a Live / Compare toggle. Beside them a run status text: "not recording", or the label, elapsed time, and row count, or the error text.
  2. Tile row: Air temperature (value, then its source as text; an em dash when there is none), Since power-on (with how it was determined), FC heartbeat (age, and the word DROPOUT with a `StateBadge` when `dropout` is true), Air-unit messages (age), 5 V rail, Battery, Link (state and loss after FEC).
  3. Live view: plot A "Temperature" with `air_temp`, `fc_imu_temp`, and `fc_mcu_temp`, y by `set_y_auto(temp_axis_floor_c)`; plot B "Link" with `fc_hb_age` and `air_msg_age` on the left axis and `loss_after` on the right. The two are linked on x, show `window_min`, and both show the dropout spans. A line under them gives the live run statistics: peak, rise per minute, temperature at the first dropout.
  4. Compare view, in place of the plots: saved runs as checkable buttons, newest first, paged with `Pager`, at most `overlay_max_runs` selected at once; one overlay plot with x from `Overlay.x_min` to `x_max` by `set_x_range`, one series per run labeled with `OverlaySeries.label`, and a marker at each `first_dropout_x` numbered by the run's position; a table with one row per selected run: label, aligned by, peak, rise per minute, temperature at first dropout, time of first dropout, dropouts, lowest 5 V. Entering the view emits `runsRequested`; a selection change emits `overlayRequested`.
- Behavior: plots redraw only when `plot.data_seq` changes. With `sample_age_s` above 3 s, or `sample` `None`, the tiles are dimmed and show the age (rule 5). `apply_thermal(None)` shows "thermal log not available". Start emits `startRequested(label)`; while `run.active` the same button reads Stop run and emits `stopRequested`; the label buttons are disabled during a run. No number is shown for a `None` value, and no value is colored or flagged by its size. Number formatting is the only computation in this file.
- Depends on: S1, S2. Wave: 3. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/pages/test_thermal.py -q`
- Contract tests: none.
- Tests (hand-built snapshots through a small factory in the test file): builds; a `None` temperature shows the em dash and never "0"; the source text for each source; DROPOUT shown only when true; spans reach both plots (`span_count`); an unchanged `data_seq` does not call `set_series` (spy); stale dimming; the `None` case; Start emits the selected label and Stop emits `stopRequested`; label buttons disabled in a run; Compare emits `runsRequested`; selecting a run emits its name; a fifth selection is refused; `set_overlay` with two series gives two plot series, the x range, and two table rows; `set_overlay("text")` shows the text; every button is at least 48 x 48; at 1264 x 540 no child geometry extends outside the page in either view.
- Acceptance: test target passes offscreen; lint and types pass for the two paths.
- Out of scope: `session.py`, the shell, `theme.py`, `widgets/`.

### S9: CLI

- Goal: the same functions from the command line.
- Read first: Ref T-C (all), Ref T-E.
- Files: modify `src/gcspanel/cli.py`. Create `tests/core/test_cli_thermal.py`.
- Interfaces exposed:
  - `gcspanel thermal log --label TEXT [--duration S]`: starts a run, prints one line per sample (UTC time, seconds since power-on, temperature and source, heartbeat age, loss after FEC, 5 V, and the word DROPOUT when true; `-` for no value), stops the run on the duration or on an interrupt, then prints the file name, the row count, and the statistics. Exit 2 with a message that names the port if the MAVLink listener cannot bind (another panel instance holds it).
  - `gcspanel thermal runs`: one line per saved run: file name, label, start, duration, peak.
  - `gcspanel thermal stats [NAME ...] [--latest]`: the Ref T-C.4 statistics per run, one block each.
  - `gcspanel thermal merge --run NAME --device-log PATH [--offset-s X] [--out PATH]`: writes `<run stem>-merged.csv` beside the run by default; prints the rows filled; exit 2 with a plain message for a missing file, for no power-on time without an offset, and for an output that already exists.
- Depends on: S7. Wave: 4. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/test_cli_thermal.py tests/core/test_cli.py -q`
- Contract tests: none.
- Tests: `thermal log --duration` against the two simulators on free loopback ports through a configuration file in a temporary directory writes a run with rows and prints the summary; `-` is printed for a blank; `runs` and `stats --latest` on a fixture directory; `merge` writes the new file and leaves the run file byte-identical; each exit 2 case; the existing CLI tests pass unchanged.
- Acceptance: test targets pass; lint and types pass for the two paths; `uv run gcspanel thermal --help` exits 0.
- Out of scope: any SSH or copy step; the GUI.

### S10: Session and shell

- Goal: put the page in the window and connect it.
- Read first: Ref T-A (GUI part), Ref T-C.2, Ref T-C.6, Ref T-D.
- Files: modify `src/gcspanel_app/session.py`, `src/gcspanel_app/app.py`, `src/gcspanel_app/shell/window.py`, `tests/gui/test_session.py`, `tests/gui/shell/test_window.py`. Create `tests/gui/test_app_e2e_thermal.py`.
- Interfaces exposed: Ref T-D session additions. Consumed: `ThermalPage`, engine commands, `list_runs`, `load_run`, `overlay`.
- Behavior: `start_run` and `stop_run` post the commands. `request_runs` and `request_overlay` are served by the existing file worker (generalize its queue; export behavior is unchanged), read from `<data_dir>/thermal`, and answer through `runsListed` and `overlayReady`; a failure answers with an error text that holds no path. `build_window` adds `PageSpec("Thermal", ThermalPage(cfg))` after Telemetry (or after Preflight when telemetry is off) and before Controls when `cfg.thermal.enabled`, and connects the four page signals and two session signals. `MainWindow._show` passes `snap.thermal` to the page. `MainWindow._aged` adds the silent time to `thermal.sample_age_s`, so that a stopped engine leaves no live value. The GUI thread never reads a file.
- Depends on: S7, S8. Wave: 4. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/test_session.py tests/gui/shell tests/gui/test_app_e2e_thermal.py tests/gui/test_app_e2e_controls.py tests/gui/test_app_e2e_bench.py -q`
- Contract tests: none.
- Tests: session methods post the commands; `request_runs` and `request_overlay` answer for a fixture directory and for a missing one; the window has the Thermal page when enabled and not when disabled; aging makes the page stale; at 1280 x 800 nothing is clipped with the page shown, in both views, with data, and the page bar with its seven buttons fits with every button at least 48 px high; `--demo` still builds. End to end, with `SimServer`, a fake listener fed from `mav_scenario("thermal_dropout")`, a real `Engine` with `FakeClock`, a temporary data directory, and `Session(threaded=False)`: the temperature tile shows a value; after the dropout cycle the page shows DROPOUT and a span on both plots; Start then Stop leaves one run file whose rows include a dropout; Compare lists that run and plots it.
- Acceptance: test targets pass offscreen; lint and types pass for the listed paths; `QT_QPA_PLATFORM=offscreen uv run gcspanel-gui --windowed --exit-after 2` exits 0.
- Out of scope: `engine.py`, `pages/thermal.py`, the status strip, the footer, the Controls and Bench pages.

### S11: Requirement, plan, and validation documents

- Goal: bring the tracked documents in line with this milestone and give the owner the two bench sheets.
- Read first: sections 1.3, 2, 7, and 8 of this plan; Ref T-B; Ref T-E; the "Public repository" section of `CLAUDE.md`.
- Files: modify `docs/prd.md`, `docs/build-plan.md`, `docs/decisions.md`, `docs/validation/README.md`, `README.md`. Create `docs/mt-acceptance.md`, `docs/validation/stageT-discovery-sheet.md`, `docs/validation/stageT-bench-sheet.md`.
- Content:
  - `docs/prd.md`: a new section after M4's and before M5's, "MT: air-unit temperature log", holding the table of section 2 and the table of 2.1 with its limit. One sentence in the goals. No other edit.
  - `docs/build-plan.md`: a milestone row for MT; the gaps of section 8 added to the register; a stage T subsection from section 7; one row in the risks table for "the installed forwarder does not send temperature".
  - `docs/decisions.md`: one appended row per item OT1 to OT8, source "coding agent (owner to confirm)", plus one row stating that MT has a read-only bench stage (stage T) that may run before M5 and carries no validation stamp. No old row is edited.
  - `docs/mt-acceptance.md`: the table of section 6.3 with blank Result and SHA columns and the sentence "Accepted against the simulator only; the bench stage is stage T."
  - `stageT-discovery-sheet.md`: a read-only checklist with a result box per step, for the owner on the air unit: list the telemetry processes and their options and confirm that exactly one forwarder runs and whether its temperature option is set; read the processor temperature file and note its text and unit; list the loaded WiFi driver and note whether it offers a thermal file, without writing to it; on the ground, open the Telemetry page and note the system and component ids of every `RAW_IMU` source and whether `POWER_STATUS`, `SYS_STATUS`, `MCU_STATUS`, and `SYSTEM_TIME` arrive. It states that nothing is changed on the air unit, that a second forwarder must never be started, and that any change to the air unit's configuration needs the owner's own decision and a backup first.
  - `stageT-bench-sheet.md`: prerequisites (panel installed, MAVLink mirror step of stage 2 done, QGroundControl still connected); safety (props off, let the unit cool fully between runs, stop early if it is too hot to touch); the runs (still air for three minutes, a fan for three minutes, then both again with heatsinks fitted), each with its label and boxes for peak, rise, first dropout time, and temperature at first dropout; the optional on-device log by both delivery paths of Ref T-E with placeholders `<air-unit-user>`, `<air-unit-ip>`, `<soc-temp-file>`, `<wifi-thermal-file>`, `<data-dir>`; the reading aid of 2.1; a sanitizing reminder before any file leaves the machine.
  - `docs/validation/README.md` and `README.md`: list the new sheets and the `gcspanel thermal` commands.
- Interfaces exposed: none.
- Depends on: none. Wave: 4. Model: sonnet. Review tier: R0.
- Test targets: none (no Python code). It runs `tools/check.sh scan` once.
- Contract tests: none.
- Acceptance: `tools/check.sh scan` exits 0; `grep -R -n -i -E "password|passwd" docs/validation/stageT-*.md` prints nothing; no product name, board marking, firmware version, device path, address, or host name appears in any file of this slice.
- Out of scope: every file under `src/`, `tests/`, and `tools/`; filling results into the acceptance document (integrator).

## 6. Orchestration and integration notes

### 6.1 Run notes for the orchestrator

- Waves: 1 (S1, S2, S3); 2 (S4, S5, S6); 3 (S7, S8); 4 (S9, S10, S11).
- Contract test runs at wave ends (testing policy 7): wave 1 `tests/core/thermal/test_types_contract.py tests/core/test_config.py tests/core/test_repo_rules.py`; wave 3 `tests/core/test_engine_contract.py`. `tests/core/test_repo_rules.py` is also part of the targeted run after every merge that adds a file under `src/`.
- Each worktree needs its own `uv sync --locked` before tests.
- S11 has no code dependency and may be moved to an earlier wave that has a free slot.

### 6.2 Cross-slice touchpoints

| # | Touchpoint | Slices | What the integrator checks |
|---|---|---|---|
| IT-1 | `config.py`, `defaults.toml`, `tests/core/test_config.py` | S1 only | No other slice changed them. Every key of Ref T-C.1 is present with its default |
| IT-2 | `tests/core/test_repo_rules.py` | S1 only | `WRITE_ALLOWED` has exactly one new entry, `gcspanel/thermal/runlog.py`. The send, bind, and process lists are as they are on `main` |
| IT-3 | `thermal/types.py` | S1; S4 to S10 | `test_types_contract.py` passes unchanged after every later wave |
| IT-4 | `sim/mavlink_sender.py` | S3; S7, S9, S10 tests | Consumers import the scenarios and constants; none re-implements a scenario. The seven earlier scenarios produce the same datagrams as before |
| IT-5 | `EngineSnapshot` and `Command` | S7; S8, S9, S10 | `thermal` defaults to `None`; the step order of Ref T-A is unchanged; every earlier assertion in `test_engine_contract.py` and the M3 and M4 engine tests pass unchanged; `tests/gui` passes without edits other than those S10 lists |
| IT-6 | `widgets/plot.py` | S2; S8 | The Link page tests pass unchanged. `PlotPanel` is still the only pyqtgraph importer |
| IT-7 | `cli.py` | S9 only | `uv run gcspanel --help` lists `thermal`; the M1 and M2 commands behave as before |
| IT-8 | `session.py`, `app.py`, `shell/window.py` | S10 only | Export still works after the file-worker change; seven page buttons fit at 1280 px under the CI fonts; the control and bench methods of `Session` are untouched |
| IT-9 | Run file format | S5; S7, S9, S10 | A file written by the engine in an end-to-end test loads with `skipped_lines == 0` and equal samples |
| IT-10 | Documents | S11 | `docs/decisions.md` has appended rows only. Nothing private: read the diff for product names, device paths, and addresses, not only the scanner's rules |

### 6.3 Acceptance

| # | Item | Evidence |
|---|---|---|
| AT1 | One row per interval, every column present, missing data blank | S5, S7 tests |
| AT2 | Air-unit and flight-controller temperatures never merged | S4, S7 tests |
| AT3 | Dropouts detected within one sample of the threshold, written, and drawn on both plots | S4, S7, S8, S10 tests |
| AT4 | Peak, rise, and temperature at first dropout equal hand-computed values | S5 tests |
| AT5 | Saved runs overlay aligned to power-on, with the alignment source shown | S5, S8 tests |
| AT6 | No state change: rule tests pass with one new write entry; no send, bind, or process added; the script writes one bounded file under `/tmp` only | S1, S6 tests |
| AT7 | Core suite passes without PySide6 | Final integration, `core` group |
| AT8 | End to end through the GUI against both simulators | S10 test |
| AT9 | Bounded buffers | S7 tests |
| AT10 | Bench runs on the owner's hardware | Stage T; open |

MT is accepted on AT1 to AT9. AT10 is the owner's.

### 6.4 Final integration (integrator, mode `final`)

1. Apply Deferred items from PROGRESS.md.
2. Full suite, once, as the two CI jobs: `FULL_SUITE_OK=1 tools/check.sh gui` in the normal environment; then `UV_PROJECT_ENVIRONMENT=.venv-core uv sync --locked --no-group gui` and `FULL_SUITE_OK=1 UV_PROJECT_ENVIRONMENT=.venv-core tools/check.sh core`. One re-run of the failing group is allowed after fixes.
3. One manual check on loopback with a temporary data directory and a configuration file that sets `wfb.port` and `mavlink.listen_port` to free ports: start `gcspanel sim wfb` and `gcspanel sim mavlink --scenario thermal_dropout`, run `gcspanel thermal log --label check --duration 90`, then `gcspanel thermal stats --latest`. Record that the run has dropout rows and a first-dropout temperature. This is "tested against simulator".
4. Fill the Result and SHA columns of `docs/mt-acceptance.md`. AT10 stays open.
5. Read `git diff --cached` for the items in the `CLAUDE.md` "Public repository" section before the final commit.
6. Stop for owner review. Open a pull request only if the owner has asked for one.

### 6.5 What this plan does not deliver

- Any hardware observation. Every statement about the air unit is [SOURCE] or [PROPOSED] until stage T.
- A temperature limit, a warning in the panel or in QGroundControl, or any automatic change of power or frame rate. These wait for measured data and an owner decision.
- Any way for the panel to reach the air unit for temperature or to start the script. A fixed read-only temperature command on the M4 transport is a possible later step, after M5 stage 4 and an owner decision.
- Anything for the M1 soak criterion. This milestone adds bounded buffers only.
- A soak run with the thermal page. `tools/soak.py` is not changed.

## 7. Stage T: bench validation (owner)

Read-only. It unlocks nothing and changes nothing on the air unit. The sheets are written by S11.

| Step | Purpose | Closes |
|---|---|---|
| T0 Discovery | Find out what the installed air unit actually sends and offers | GT1 to GT5 |
| T1 Mirror | The ground-side MAVLink mirror of M5 stage 2 step 1, with QGroundControl still connected | GT6 |
| T2 Runs | Still air, fan, then both with heatsinks; props off; full cool-down between runs; stop early if too hot to touch | AT10 |
| T3 Reading | Compare the runs in the Compare view and against the table in 2.1 | The owner's question |

If T0 shows that the installed forwarder sends no temperature, the live plot still works from the device feed (Ref T-E path 1). Turning the forwarder's temperature option on is a change to the air unit's startup configuration: it needs the owner's approval and a backup of the original first, and it is outside this plan.

## 8. Gaps

| ID | Gap | Assumption until closed | Closes at |
|---|---|---|---|
| GT1 | Whether the installed forwarder has the temperature option and whether the startup script sets it | It does, as the current upstream script does | T0 |
| GT2 | The system and component ids of the air unit's `RAW_IMU` on the installed build | 1 and 250; both are configuration values | T0 |
| GT3 | The processor temperature file on the installed build: its location, its text, and its unit | As the upstream forwarder reads it; degrees C | T0 |
| GT4 | Which WiFi chip and driver the air unit has, and whether the driver offers a thermal value | Unknown. The value is optional and logged raw | T0 |
| GT5 | Whether this flight controller reports `POWER_STATUS`, `MCU_STATUS`, and a boot time at the configured stream rates | It does. Each column is blank if not, and the power-on reference falls back to the first packet | T0 |
| GT6 | The MAVLink mirror on the ground station has never been run | It works as in the simulator | T1 |
| GT7 | How long the air unit takes from power to its first packet, which is the error of the fallback power-on reference | About 20 s (an owner's note in the research file) | T2 |
| GT8 | Whether the script runs under the air unit's shell as written | It does; it uses POSIX `sh` only | T2 |

## 9. Risks

| ID | Risk | Mitigation |
|---|---|---|
| KT1 | The MAVLink temperature is blank during the very dropouts under study | Stated in 2.1 and on the bench sheet; the on-device log covers the gap |
| KT2 | A hard restart of the air unit erases the on-device log | Stated in Ref T-E; the live feed keeps what arrived before the link dropped |
| KT3 | One degree resolution makes a short rise rate noisy | Least-squares fit with a minimum sample count; the span used is reported |
| KT4 | The mirror is misconfigured and QGroundControl loses telemetry | T1 checks QGroundControl before any run; the mirror step is the owner's and is reversible |
| KT5 | A run file or sheet with site details is committed | `CLAUDE.md` rules; run files live outside the repository; scanner; IT-10 |
| KT6 | The simulator and the sampler share a misunderstanding of the forwarder | S3 is written from Ref T-B and the MAVLink definitions; S4 tests use hand-built messages; T0 compares with the real unit |
