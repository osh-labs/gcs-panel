# PLAN: MT, air-unit temperature and link-health run log

Status: written 2026-12-31 by the planner; revised 2027-01-02 against `main` after the ui-signal and gui-cpu plans, and for the owner's decisions of 2027-01-02 on OT1 to OT8 (section 1.3). No code for this milestone exists.

Base: `main` at `603d173`. This milestone uses the M1 and M2 code and the appearance and draw rules of `docs/plans/ui-signal/PLAN.md` and `docs/plans/gui-cpu/PLAN.md`. It touches nothing that belongs to the ground controls or the bench page.

## Bottom line

- Purpose: record the air unit's temperatures beside link health, in one CSV per run, and show them live, so that a later telemetry dropout can be set against heat, supply voltage, and radio state.
- 13 slices in 6 waves, then one final integration. It adds one core package (`gcspanel.thermal`), three MAVLink simulator scenarios, one simulated temperature page, one GUI page, and one CLI command group.
- The temperature comes from a script that the owner already runs on the air unit. It is not on the MAVLink stream: the script answers HTTP requests over the radio link's tunnel, and a QGroundControl panel reads it every 2 s. This panel reads the same answer (Ref T-E). Nothing new runs on the air unit, so the script, file feed, and merge command of the earlier plan are gone.
- That read is the first connection the panel opens to the air unit outside the locked bench page. It happens only when the owner sets the address in local configuration (OP1, decided (a) by the owner).
- Monitoring only: no MAVLink transmit, no process, no change of any setting, no warning limit.
- Not in this build, by owner decision: thermal test runs, the cooling comparison, its labels, and its acceptance. Accepted as "tested against simulator"; the hardware check is part of M5 stage 2.

### What the revision of 2027-01-02 changed

| Cause | Change |
|---|---|
| `main` rebuilt the widgets, shell, and draw rules | Ref T-A, Ref T-D, and the GUI slices S2, S8, S10 are new. Two existing tests break with a `thermal` section or a seventh tab, and the slices that cause it now own them |
| The existing script serves a page and sends nothing on MAVLink | S6 is a page reader with a simulated page. F-T02 is the main source; F-T10 and F-T13 are withdrawn |
| Thermal tests deferred | Run presets, rate of rise, overlay, and the comparison table are out (F-T08; OP2). Stage T is gone |
| Slices too large for one agent | The engine (S12) is split from the service (S7), and the end-to-end test (S13) from the window (S10) |

## 1. How to use this plan

A slice agent reads `CLAUDE.md`, its own slice in section 5, and the reference sections that slice names under "Read first". A slice that modifies an existing file also reads that file. Reference sections are the contract between slices. A slice that cannot meet a signature stops and reports blocked; it does not change the signature.

Ref A (conventions) of `docs/plans/m1-m2/PLAN.md` applies unchanged: `None` means "no value" and is never shown, stored, or exported as 0; time is a parameter; public dataclasses are frozen; evidence tags are [CONFIRMED], [SOURCE], [PROPOSED].

### 1.1 Preconditions (orchestrator, before wave 1)

| # | Step | Check |
|---|---|---|
| P0 | The integration branch is cut from `main` and contains this plan | `grep -q "def offer" src/gcspanel_app/shell/window.py && test -f docs/plans/mt-thermal/PLAN.md && ! test -e src/gcspanel/thermal` exits 0 |
| P1 | `apt-get update && apt-get install -y --no-install-recommends libegl1` | After P2, `QT_QPA_PLATFORM=offscreen uv run python -c "import PySide6.QtWidgets"` exits 0 |
| P2 | `uv sync --locked` succeeds | Exit code 0 |
| P3 | Record the base SHA in PROGRESS.md | Decisions section |

If `main` has moved past `603d173` and a signature listed in Ref T-A has changed, the orchestrator stops before wave 1 and asks for this plan to be revised.

Branches: the integration branch is named in PROGRESS.md. Each slice works on `<integration branch>--<ID>`, a local branch in its own worktree. Only the integration branch is pushed; slice branches are not.

### 1.2 Source of the requirements

The owner's handoff for this milestone is private and is not in the repository (`CLAUDE.md`, "Public repository"). Section 2 restates its requirements in general terms and is the authority for the build. Product names, board markings, firmware versions, addresses, and device file paths are deliberately absent from this file. The air unit is called "the air unit", its MAVLink program "the forwarder", and the answer of the owner's script "the temperature page". The script lives in another repository of the owner. Its source is not copied here.

### 1.3 Owner decisions

Decided by the owner on 2027-01-02 and recorded in `docs/decisions.md`.

| # | Item | Decision |
|---|---|---|
| OT1 | Sequence | MT is built now, while M5 is in progress and before its stage 2. There is no stage of its own: the hardware check is added to M5 stage 2 |
| OT2 | Reading temperature on the air unit | Use the owner's existing script. No new script, file feed, or merge |
| OT3 | "Heartbeat" of the air unit | The forwarder sends none [SOURCE]. Substitutes: packets received on the primary WFB-ng stream per interval, and the age of the newest message from the air unit's MAVLink source. The age of the newest temperature page answer is logged as well |
| OT4 | "Seconds since the air unit came up" | From the flight controller's boot time. Fallback: the first packet received from the air unit. The source used is logged in every row |
| OT5 | What counts as a dropout | No flight-controller heartbeat for more than 2.5 s. A configuration value; the raw heartbeat age is logged too |
| OT6 | Thermal tests | Deferred. Temperature and link-health logging is built. Comparison runs, cooling labels, and their acceptance are not in this build |
| OT7 | Extra flight-controller columns | Its IMU temperature, processor temperature, and processor supply voltage, when it reports them |
| OT8 | Run files | Stay in the data directory, outside the repository. One becomes a fixture only after sanitizing and owner approval |

### 1.4 Open points (decided)

Both points were decided by the owner on 2027-01-02 as option (a); see the OP1 and OP2 rows in `docs/decisions.md`.

| # | Question | Options | Decision |
|---|---|---|---|
| OP1 | The panel must open a connection to read the temperature page. May it, including while the vehicle is armed? | (a) Yes, one small read every 2 s, as the QGroundControl panel does, only when the address is set locally. (b) Only while DISARMED. (c) No; use the MAVLink temperature alone, if the forwarder sends it | (a), decided by the owner. The tracked default has no address, so nothing connects until the owner sets one. (b) is a small later change in S7; (c) is the state without an address |
| OP2 | Overlay and comparison of saved runs | (a) Defer with the thermal tests. (b) Build now, about three more slices | (a), decided by the owner. Run files hold every column an overlay needs, so it can be added later without losing data |

### 1.5 Things a slice must not do

- Edit `pyproject.toml`, `uv.lock`, `tools/check.sh`, `src/gcspanel/defaults.toml`, `src/gcspanel/config.py`, or `tests/core/test_repo_rules.py`. Only S1 owns the last three here. A slice that needs a change reports it; the orchestrator files it under Deferred.
- Add a dependency. None is needed.
- Add a MAVLink send path, subprocess, or listening socket to `src/` outside `sim/`, a network client outside `thermal/page.py`, or any use of `gcspanel.airunit` or `gcspanel.control`.
- Add a temperature warning, limit, color threshold, or automatic action of any kind.
- Write a real hostname, user name, home path, non-loopback address, device model, or coordinate anywhere, including test data. Use addresses of 127.0.0.0/8 in tests. Temperatures and voltages in tests are synthetic.
- Change the meaning of an existing M1 or M2 column, snapshot field, or state.
- Call `setStyleSheet` on a widget whose sheet does not change (plan gui-cpu S1). Use `set_sheet`, `set_dim`, and `ElidedLabel.set_color`, which skip an unchanged sheet.
- Define a color, font, or size outside `theme.py`, or edit `theme.py`. `StateBadge` shows UNKNOWN for a text that `theme` does not list, so the word DROPOUT is a label and not a badge.

## 2. Requirements

Priority: M (must), S (should), C (could).

| ID | Requirement | Pri |
|---|---|---|
| F-T01 | Read the air unit's processor temperature from the MAVLink copy that M2 already receives, if the forwarder sends it: `RAW_IMU.temperature` (degrees C times 100) from the air unit's source. Keep it separate from the flight controller's own `RAW_IMU`, by system and component id. Never merge the two | S |
| F-T02 | Read the temperature page: processor and radio temperature in degrees C. Read-only, one request at a time, bounded in time and size, and only when its address is set in local configuration | M |
| F-T03 | Sample at a configured interval of 1 s or slower. A value older than a configured age is recorded as blank, never as zero and never as the last value | M |
| F-T04 | One CSV file per run, written as it happens and flushed per row, with: time; seconds since power-on and how that was determined; temperatures and their source; heartbeat age and count for the flight controller, message age and count for the air unit, and the age of the page answer, separately; WFB-ng state, packets, loss before and after FEC, RSSI, SNR; the flight controller's 5 V rail and the battery voltage when reported; armed state | M |
| F-T05 | A run has an explicit start and stop, from the GUI and from the CLI. A run stops by itself at a configured maximum length. A label is optional and given on the command line only | M |
| F-T06 | Mark dropouts: detect them from the heartbeat age, write them in the CSV, and draw them on the same time axis as the temperature | M |
| F-T07 | Live plot of temperature against time with a linked plot of link health | M |
| F-T08 | Overlay of saved runs. Deferred with the thermal tests (OP2) | - |
| F-T09 | Per run: peak temperature, temperature at the first dropout, number and total length of dropouts, lowest 5 V reading, and flight-controller restarts | M |
| F-T10 | Withdrawn 2027-01-02 (merge of a log collected on the air unit) | - |
| F-T11 | Simulator: a temperature rise, a rise followed by dropouts, a supply sag with a flight-controller restart, and a temperature page | M |
| F-T12 | Monitoring only: no MAVLink transmit, no subprocess, no change of any setting, no warning limit. The one connection is the read of F-T02. In demo mode there is none | M |
| F-T13 | Withdrawn 2027-01-02 (a logging script on the air unit) | - |
| F-T14 | Stale display: a sample older than 3 s is shown as stale (rule 5) | M |
| F-T15 | Buffers are bounded: live history by the plot window, a run in memory by the maximum run length | M |

### 2.1 What a run can show

A reading aid, [PROPOSED]. It is why the columns in F-T04 exist.

| At a dropout | Points to |
|---|---|
| WFB-ng packets continue and the temperature page answers; flight-controller heartbeats and air-unit messages stop; 5 V steady until then | The telemetry path on the air unit (forwarder or serial link) |
| WFB-ng packets and the page stop as well | The air unit's radio or processor: heat or power |
| The 5 V reading sags first, or the flight controller's boot time restarts | The supply |

Limits: the MAVLink temperature rides on flight-controller traffic (Ref T-B item 3) and goes blank with it. The page keeps answering during such a dropout, but not when the radio link itself is down; nothing records the temperature then.

## 3. Reference sections

### Ref T-A: what `main` provides

[CONFIRMED by reading `main` at `603d173`.] Signatures that this plan consumes. Everything else is in the code.

#### A.1 Core

```python
# gcspanel.config
load_config(...) -> LoadedConfig          # .config: Config with sections wfb, plots, preflight, ui, paths, sim, mavlink,
                                          #   controls, launch, air_unit, validation
data_dir(cfg) -> Path
# A new section needs: a frozen dataclass, a field on Config, a call in _build, and its keys in defaults.toml.
# _merge rejects unknown sections and keys with a warning. Numbers must be above zero unless listed in _ANY_NUMBER.
# _RANGES: dict[str, tuple[int, int | None]] holds the lowest and highest number of a key. _PATTERNS holds text forms.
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
SessionRecorder.write_event(t_utc, event, **fields) -> None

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
# _apply runs before this step's LinkSnapshot exists. RunControl and RunBench are held in a list for that reason.

# gcspanel.wfb.history
Series, StreamHistory(capacity).add(name, t_mono, value) / .add_gap(t_mono) / .series(name), capacity_for(max_window_s, interval_s)
Series.window(now, window_s) -> (x relative to now, oldest first; y with None for a gap)
# A Series takes all its memory when it is created.

# gcspanel.sim.mavlink_sender
MAV_SCENARIOS, mav_scenario(name, *, vehicle=(1, 1), radio=(3, 68), cycles=None) -> Iterator[MavStep]
# One cycle is one second, in four slots. _Source(ids).frame(message) encodes with its own sequence counter.
# _vehicle_frames, _attitude, and _position take one time value, which is both the boot time and the place on the circle.
# tests/core/sim/test_mavlink_sender.py parametrizes two tests over MAV_SCENARIOS (gaps, coordinates).
```

Rule tests in `tests/core/test_repo_rules.py`: `WRITE_ALLOWED` is `gcspanel/recorder.py`, `gcspanel/mavlink/armed.py`, `gcspanel/control/actionlog.py`, and `gcspanel/sim/`; sends only under `sim/`; processes only in `system/readers.py`, three `control/` modules, and `airunit/transport.py`; binds only under `sim/` and in `mavlink/listener.py`; the GUI package imports no `socket`, `subprocess`, or `pymavlink`. An allowlist entry for a file that does not exist yet is accepted. The send rule looks for `send`, `sendall`, and `sendto` calls, so it does not see an HTTP client; S1 adds a rule for that.

#### A.2 GUI

```python
# gcspanel_app.widgets (Tile and BarMeter no longer exist)
PlotPanel(title, y_label, parent=None, *, strip=False, flags=True, time_axis=True)
    # set_series(name, x, y, *, label, style_index, right_axis=False, style=None), remove_missing(keep), set_markers([(x, number)]),
    # set_marker_labels({number: text}), set_window, set_y_range, set_y_auto, link_x, series_names, marker_numbers, x_range, y_range
    # x is "seconds before now". strip=True hides the title, the series labels, and the right axis values. An empty
    # title is allowed. The Link page uses strips; no page uses strip=False today, but its tests cover it.
ValueCell(label, *, value_font=None): set_value(text | None, *, dim=False), value_text(), label_text()   # None shows an em dash
TouchButton(text, parent=None, *, icon="", tone="normal"); no_keyboard(button)
ElidedLabel(*, dim=False, bold=False, font=None): show_text, full_text, set_color; text_label(text, *, dim, bold, font)
set_dim(label, dim); age_text(age_s); widgets.labels.set_sheet(widget, sheet)
# theme: TOUCH_PX 48, SPACING_PX 8, small_font, label_font, body_font, title_font, value_mid_font, series_pen(index), NO_VALUE, RED

# gcspanel_app.session
Session(engine, cfg, *, threaded=True): snapshot, exportFinished, failed signals; _post(command)

# gcspanel_app.shell.window.MainWindow
# offer(snap) keeps every snapshot and draws at most once per ui.render_interval_ms (250). apply(snap) draws at once.
# _show(snap) updates the status line, the footer, the marker sheet, and the page in view only, by isinstance on the page.
# A page gets the newest snapshot, aged, when it is opened (_on_page_changed). A hidden page gets nothing.
# _aged(snap, silent_s) ages the last snapshot. telemetry, controls, and bench become None after an engine failure or when no
#   snapshot came for wfb.stale_after_s.
# A tab gets the icon ICONS[title.lower()] when widgets/icons.py has one.

# gcspanel_app.app
build_window(cfg, session) creates pages and connects signals. Tabs today: Link, Preflight, Telemetry, Controls, Bench, Settings
PAGE_TITLES, show_page(window, title), and the --page option: every title a page can have must be in PAGE_TITLES
```

Space: a page is 1280 x 676 px at the minimum window size (1280 x 800), with margins of 8 px. The marker sheet of the shell can cover the lowest 82 px of a page at any time, so no control goes there. The bundled font gives the same text widths on every machine. Seven tabs with icons use 931 of the 936 px that are free [CONFIRMED by measuring offscreen], so an eighth page later needs another navigation layout.

Test patterns to reuse: `assert_fits`, `open_page`, `tab`, and the fixtures of `tests/gui/shell/test_window.py`; `FakeListener` and the gated simulator in `tests/gui/test_app_e2e_telemetry.py`; `FakeListener` and `Bench.play` in `tests/core/test_engine_telemetry.py`. A GUI test that pumps and checks at once sets `ui.render_interval_ms` to 0.

### Ref T-B: MAVLink facts

Items 1 to 4 are [SOURCE]: the planner read the forwarder's upstream source (current default branch) on 2026-12-31. The version installed on the owner's unit is older and unverified (gap GT1), so the panel must work when none of these messages arrives. Items 5 and 6 are from the MAVLink definitions [CONFIRMED against pymavlink in the planning container].

1. With its temperature option set, the forwarder sends `RAW_IMU` with every field 0 except `temperature`, which is the processor temperature in degrees C times 100. On the processor family concerned the forwarder reads a whole number of degrees, so the resolution is 1 degree C.
2. That message has the flight controller's system id (the forwarder copies it from the traffic it forwards; 1 before any) and component id 250. The flight controller's own `RAW_IMU` has component id 1 by default. Component id separates them.
3. The forwarder sends the temperature at most once per second and only immediately after it flushes forwarded flight-controller data. If the flight controller's serial data stops, the temperature messages stop too.
4. The forwarder sends no `HEARTBEAT` of its own.
5. `RAW_IMU.temperature` 0 means "not provided" in the MAVLink definition. Treat 0 as no value for both sources.
6. Field names and units used here: `RAW_IMU.temperature` (cdegC); `POWER_STATUS.Vcc`, `.Vservo` (mV); `SYS_STATUS.voltage_battery` (mV, 65535 means unknown); `MCU_STATUS.MCU_temperature` (cdegC), `.MCU_voltage` (mV); `SYSTEM_TIME.time_boot_ms`, and `time_boot_ms` on `ATTITUDE` and many others (ms since the sender booted); `HEARTBEAT`.

### Ref T-C: core API (package `gcspanel.thermal`, Qt-free)

Signatures are binding. Private helpers are free.

#### C.1 Configuration (S1)

New section `thermal`, dataclass `ThermalConfig`, field `Config.thermal`, placed before `validation`. No validation group is added: this milestone is read-only and has nothing to lock.

| Key | Default | Limits and notes |
|---|---|---|
| `enabled` | `true` | |
| `air_sysid`, `air_compid` | `1`, `250` | 1 to 255. Ref T-B item 2. Unverified on the installed build (GT2) |
| `page_url` | `""` | Empty: no connection. Otherwise `http://`, an IPv4 address, an optional port, and a path of plain characters; no name, user, query, or `..`. Shown on the Settings page as "(set)" (`_HIDDEN`) |
| `page_interval_s` | `2.0` | At least 1 |
| `page_timeout_s` | `1.5` | For a whole request |
| `sample_interval_s` | `1.0` | At least 1 |
| `value_max_age_s` | `3.0` | F-T03. Covers one page interval and an answer time of 1 s |
| `dropout_after_s` | `2.5` | OT5 |
| `window_min` | `10` | Live plot window, 1 to 60 |
| `temp_axis_floor_c` | `60.0` | The temperature axis always shows at least 0 to this value. An axis setting, not a limit |
| `max_run_minutes` | `60` | F-T05, F-T15. 1 to 240 |

The limits go in `_RANGES`, and the form of `page_url` in `_PATTERNS` with an address check in `_text_problem`. A refused value gives a warning and keeps the earlier one, as for every key.

#### C.2 `thermal/types.py` (S1)

No import from `gcspanel.monitor`, `gcspanel.engine`, or pymavlink.

```python
T0_SOURCES: tuple[str, ...] = ("", "fc_boot", "first_packet")
TEMP_SOURCES: tuple[str, ...] = ("", "page", "mavlink")
EVENTS: tuple[str, ...] = ("t0_fc_boot", "t0_first_packet", "fc_reboot", "dropout_start", "dropout_end",
                           "run_start", "run_stop", "run_max_length")
SERIES: tuple[str, ...] = ("air_temp", "radio_temp", "fc_imu_temp", "fc_mcu_temp", "fc_hb_age", "air_msg_age",
                           "loss_after", "fc_vcc")

@dataclass(frozen=True)
class PageReading:                       # one answer of the temperature page
    t_mono: float                        # when the answer was complete
    soc_temp_c: float | None; radio_temp_c: float | None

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
    air_temp_page_c: float | None; air_temp_mav_c: float | None
    radio_temp_c: float | None; page_age_s: float | None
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
class RunView:
    active: bool; label: str; file: str | None    # file name only, no directory
    elapsed_s: float | None; rows: int; stats: RunStats | None; error: str
@dataclass(frozen=True)
class ThermalPlot:
    window_s: float; data_seq: int
    series: Mapping[str, tuple[tuple[float, ...], tuple[float | None, ...]]]    # every name of SERIES, always present
    dropouts: tuple[tuple[float, float], ...]     # (start, end) as x relative to now; an open dropout ends at 0
@dataclass(frozen=True)
class ThermalSnapshot:
    sample: ThermalSample | None; sample_age_s: float | None
    plot: ThermalPlot; run: RunView
    page_ok: bool; page_detail: str               # page_detail never holds an address
```

Units of the series: temperatures in degrees C, ages in s, `loss_after` in percent, `fc_vcc` in V.

#### C.3 `thermal/sampler.py` (S4)

```python
class ThermalSampler:
    def __init__(self, thermal: ThermalConfig, mavlink: MavlinkConfig) -> None: ...
    def on_message(self, msg: MavMessage) -> None: ...
    def on_page(self, reading: PageReading) -> None: ...
    def begin_run(self, now_mono: float, link: LinkInput | None) -> None: ...
    def sample(self, *, now_mono: float, now_utc: float, link: LinkInput | None, armed: str,
               run_started_utc: float | None) -> ThermalSample: ...
```

Rules:

1. Two MAVLink sources only. Vehicle is `(mavlink.vehicle_sysid, mavlink.vehicle_compid)`. Air is `(thermal.air_sysid, thermal.air_compid)`. A message from any other source is ignored. `RAW_IMU` from the vehicle gives `fc_imu_temp_c`; from the air source it gives `air_temp_mav_c`. If the two sources are configured with the same ids, they cannot be told apart: the reading goes to `fc_imu_temp_c` only and `air_temp_mav_c` stays `None`.
2. Scaling: temperatures divide by 100 and 0 becomes `None`. Voltages divide by 1000. `SYS_STATUS.voltage_battery` 65535 becomes `None`. A field that is missing or not a number becomes `None`. No other value is altered.
3. Freshness: a value is reported only if its message or page answer arrived within `value_max_age_s` before `now_mono`. Otherwise `None`. The last value is never repeated.
4. `fc_hb_age_s` is the time since the newest vehicle `HEARTBEAT`, or `None` if there has been none since construction or since `begin_run` cleared it. It is not subject to rule 3. `fc_hb_count` is the number of vehicle heartbeats since the previous `sample` call. `air_msg_age_s` and `air_msg_count` are the same for any message from the air source. A count of 0 is a measurement and is written as 0. `page_age_s` is the time since the newest page answer, or `None` before the first; like the other ages it is not subject to rule 3.
5. `fc_gap_messages` is the sum of `(seq - previous - 1) mod 256` over vehicle messages since the previous `sample` call, with the first vehicle message setting the baseline. It is `None` when no vehicle message arrived in that time.
6. `dropout` is `None` while `fc_hb_age_s` is `None`, `True` when it exceeds `dropout_after_s`, else `False`. A change to `True` adds the event `dropout_start`; a change from `True` to `False` adds `dropout_end`.
7. `fc_boot_s` is `time_boot_ms / 1000` from the newest vehicle message that has that field, subject to rule 3.
8. Power-on reference. Each vehicle message with `time_boot_ms` gives a candidate `msg.t_utc - time_boot_ms / 1000`.
   - No reference yet, or the reference came from `first_packet`: adopt the candidate, source `fc_boot`, event `t0_fc_boot`.
   - Reference from `fc_boot` and the candidate is more than 5 s later: event `fc_reboot`. Adopt the candidate only when the previous `sample` call had `run_started_utc=None`; during a run the first reference is kept, so that `since_up_s` stays continuous.
   - No reference, and `link.rx_packets` is above 0 in a `sample` call: adopt `now_utc`, source `first_packet`, event `t0_first_packet`.
   - `since_up_s` is `now_utc` minus the reference, or `None` without one.
9. `begin_run`: if the newest vehicle heartbeat is older than `dropout_after_s` or absent, and `link` is `None` or has no packets, clear the heartbeat memory, the air-source memory, the page memory, the gap baseline, and the power-on reference. Otherwise change nothing. This makes a run that starts before power is applied begin from "not up yet" and not from a dropout.
10. `air_temp_page_c` is the processor temperature of the newest page answer and `radio_temp_c` its radio temperature. `air_temp_c` is `air_temp_page_c` if it has a value, else `air_temp_mav_c`; `air_temp_src` is `"page"`, `"mavlink"`, or `""`.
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

# stats.py
def run_stats(samples: Sequence[ThermalSample], thermal: ThermalConfig) -> RunStats: ...
```

File: `<directory>/run-<YYYYMMDDTHHMMSSZ>-<slug>.csv`, with `-2`, `-3` added when the name exists. UTF-8, `\n` line ends, opened for append, flushed after every row.

Layout: `FORMAT_LINE`; then `# key: value` lines for `label`, `started_utc` (ISO), and every entry of `meta`, with line breaks in values replaced by spaces; then the column line; then rows. `meta` holds `sample_interval_s`, `dropout_after_s`, `value_max_age_s`, `air_source` (`sysid/compid`), `panel_version`. The file never holds a hostname, an address, a user name, or a path.

Cells: `None` is the empty cell. `bool` is `1` or `0`. Floats use fixed decimals: 3 for times, ages, volts, and percent; 2 for temperatures. `iso_utc` is `YYYY-MM-DDTHH:MM:SS.sssZ`. `events` are joined with `;`. Text cells are written with the `csv` module, so a comma in a label is safe.

`load_run`: a truncated or unreadable row is skipped and counted. Then the power-on time is normalized: `t0_utc` is `t_utc - since_up_s` from the last row whose `t0_source` is `fc_boot`, else from the last row with `first_packet`, else `None`; and `since_up_s` of every sample is recomputed from it (rows before power-on get negative values; with no `t0_utc` they stay `None`).

`run_stats`, with x as `since_up_s`, or seconds since the first sample when no sample has `since_up_s`:

- `peak_temp_c` is the highest `air_temp_c`, and `peak_at_s` its x.
- A dropout is a maximal run of consecutive samples with `dropout` true. `first_dropout_at_s` is the x of the first sample of the first one. `temp_at_first_dropout_c` is the newest `air_temp_c` at or before that sample and no more than `2 * value_max_age_s` earlier, else `None`.
- `dropout_total_s` sums, per dropout, the time from its first sample to the first sample after it, or to the last sample if it never ends.
- `min_vcc_v` is the lowest `fc_vcc_v`. `fc_reboots` counts `fc_reboot` events.

#### C.5 `thermal/page.py` (S6)

```python
def parse_page(body: bytes, t_mono: float) -> PageReading | None: ...   # None for an answer of another form; never raises
class TemperaturePage:
    def __init__(self, url: str, *, clock: Clock, interval_s: float, timeout_s: float,
                 fetch: Callable[[str, float], bytes] | None = None, threaded: bool = True) -> None: ...
    @property
    def ok(self) -> bool: ...                    # the last request gave a reading
    @property
    def detail(self) -> str: ...                 # "waiting", "answering", "no answer", "unreadable answer"; never an address
    def poll(self) -> list[PageReading]: ...     # answers since the last call; never raises, never waits with threaded=True
    def close(self) -> None: ...                 # no request starts afterwards; does not wait for one in progress
```

- `parse_page`: a JSON object as in Ref T-E. Each value is a number above -40 and below 200, or it becomes `None`. 0 becomes `None` too, because the script's own number conversion gives 0 for a text it cannot read [SOURCE]. `true` and `false` are not numbers. With neither value, the result is a reading with two `None` fields.
- `fetch` default: one GET with the standard library's `http.client`, which follows no redirect and uses no proxy. It needs status 200, reads at most 1024 bytes, closes the connection, and raises `OSError` for everything else.
- One daemon thread makes the requests. The first starts at the first `poll`. The next starts `interval_s` after the start of the last one, or at once when that one took longer; requests never overlap, and a failure changes nothing in the pace. The timeout covers the whole request, not each socket operation alone. With `threaded=False`, `poll` makes a due request itself.
- At most 16 unread readings are kept. When there are more, the oldest is dropped.

#### C.6 `thermal/service.py` (S7) and the engine (S12)

```python
# thermal/service.py (S7)
def link_input(link: LinkSnapshot) -> LinkInput | None: ...           # None when there is no primary view
class ThermalService:
    def __init__(self, cfg: Config, *, run_dir: Path | None, page: TemperaturePage | None,
                 record: Callable[[Callable[[SessionRecorder], None]], None] | None = None) -> None: ...
    def on_message(self, msg: MavMessage) -> None: ...
    def start_run(self, label: str, now_mono: float, now_utc: float, link: LinkSnapshot) -> None: ...
    def stop_run(self, now_utc: float) -> None: ...
    def step(self, now_mono: float, now_utc: float, link: LinkSnapshot, armed: ArmedView | None) -> ThermalSnapshot: ...
    def close(self) -> None: ...                                      # stops an active run and closes the page

# engine.py (S12), additive
@dataclass(frozen=True)
class StartRun:
    label: str = ""
@dataclass(frozen=True)
class StopRun: ...
Command = <the existing members> | StartRun | StopRun
EngineSnapshot.thermal: ThermalSnapshot | None = None                 # None when thermal.enabled is false
Engine.__init__(..., run_dir: Path | None = None, temperature_page: TemperaturePage | None = None)
```

The `Engine` builds the `ThermalService` itself when `cfg.thermal.enabled`, with `record=self._monitor.record`. `build_engine` passes `run_dir=<data_dir>/thermal` when recording is on, and a `TemperaturePage` when `thermal.enabled` and `thermal.page_url` is set and `demo` is false.

### Ref T-D: GUI API

```python
# widgets/plot.py (S2), additive
PlotPanel.set_spans(spans: Sequence[tuple[float, float]]) -> None    # shaded vertical bands, replacing any earlier ones
PlotPanel.span_count() -> int                                        # number of bands shown, for tests
# widgets/icons.py (S2): ICONS["thermal"]

# pages/thermal.py (S8)
class ThermalPage(QWidget):
    startRequested = Signal(); stopRequested = Signal()
    def __init__(self, cfg: Config) -> None: ...
    def apply_thermal(self, thermal: ThermalSnapshot | None) -> None: ...

# session.py (S10), additive
Session.start_run() -> None; Session.stop_run() -> None
```

### Ref T-E: the temperature page

[SOURCE: the planner read the owner's script and its reader on 2027-01-02. Not observed running by this project.]

- The script runs on the air unit, starts with it, and answers HTTP GET on one fixed port and path of the air unit's address on the WFB-ng tunnel. It answers only when asked. It sends nothing on MAVLink, so the M2 mirror does not carry these values.
- The answer is one JSON object, for example `{"soc":46,"radio":39}`: processor temperature and the hottest radio path, in degrees C. A sensor that cannot be read gives `null`. No time or uptime is included.
- The QGroundControl panel asks every 2 s, gives up after about 4 s, shows the hotter value, and blanks it after 5 s without an answer. This panel keeps the two values apart.
- A request crosses the radio link in both directions. The size is well under 2 kB [PROPOSED estimate]. The page has no password and accepts no command.
- The address, port, and path go in the owner's local configuration only. Tracked files write `<temperature-page-url>`.

## 4. Slice map

| ID | Title | Wave | Depends on | Model | Review | Turns (estimate) |
|---|---|---|---|---|---|---|
| S1 | Configuration, types, rule tests | 1 | none | opus | R2 | 30 |
| S2 | Plot panel: shaded spans; page icon | 1 | none | opus | R2 | 20 |
| S3 | MAVLink simulator scenarios | 1 | none | opus | R1 | 25 |
| S4 | Sampler | 2 | S1 | opus | R2 | 25 |
| S5 | Run log and statistics | 2 | S1 | opus | R2 | 30 |
| S6 | Temperature page reader and simulated page | 2 | S1 | opus | R2 | 30 |
| S7 | Thermal service | 3 | S3 to S6 | opus | R2 | 35 |
| S8 | Thermal page | 3 | S1, S2 | opus | R1 | 40 |
| S11 | Requirement, plan, and validation documents | 3 | none | sonnet | R0 | 30 |
| S12 | Engine | 4 | S7 | opus | R2 | 30 |
| S9 | CLI | 5 | S6, S12 | opus | R1 | 30 |
| S10 | Window and session | 5 | S8, S12 | opus | R1 | 35 |
| S13 | End-to-end GUI test | 6 | S10 | opus | R1 | 30 |

The implementer limit is 60 turns; a slice is planned for 40 or fewer. The estimates are the planner's judgment, not measurements.

Review tier reasons: S1 adds the rule that confines network clients and the check of the one address (security). S2 changes a shared widget that the Link page uses. S4, S5, and S7 are data-integrity code (the blank-not-zero rule and the file that is the deliverable). S6 is the one network client and parses outside data. S12 changes the shared snapshot contract. No slice requests R2-fable.

Merge order inside a wave is ascending slice ID.

## 5. Slices

### S1: Configuration, types, rule tests

- Goal: the `thermal` configuration section, the shared data types, and the rule-test entries for the two new kinds of access.
- Read first: Ref T-A.1 (configuration part and rule tests), Ref T-C.1, Ref T-C.2.
- Files: create `src/gcspanel/thermal/__init__.py` (empty), `src/gcspanel/thermal/types.py`, `tests/core/thermal/test_types_contract.py`. Modify `src/gcspanel/config.py`, `src/gcspanel/defaults.toml`, `tests/core/test_config.py`, `tests/core/test_repo_rules.py`, `tests/gui/shell/test_settings_export.py`, `.gitignore`.
- Interfaces exposed: Ref T-C.1, Ref T-C.2.
- Details:
  - `WRITE_ALLOWED` gains exactly `"gcspanel/thermal/runlog.py"`. A new rule finds an import, in any form, of `http.client`, `http.server`, `urllib.request`, or `socketserver`, with the allowlist `gcspanel/thermal/page.py` and `gcspanel/sim/`; cases for it go in `test_rule_catches` and `test_rule_passes`. No other list changes.
  - `_GROUPS` and `_STAGES` are not changed. `defaults.toml` says beside `page_url` that it belongs in local configuration only.
  - The `DEFAULTS` table of `tests/core/test_config.py` is compared in order, so the new keys go between `air_unit` and `validation`.
  - `test_settings_export.py::test_a_configuration_with_an_extra_section_shows_it` adds a made-up section named `thermal` and fails once the real one exists [CONFIRMED by trying it]. Rename the made-up section to `extra` and change nothing else in that file. The Settings page shows the new section without a code change.
  - `.gitignore` gains `run-[0-9]*T[0-9]*Z-*.csv`.
- Depends on: none. Wave: 1. Model: opus. Review tier: R2.
- Test targets: `QT_QPA_PLATFORM=offscreen uv run pytest tests/core/test_config.py tests/core/test_repo_rules.py tests/core/thermal/test_types_contract.py tests/gui/shell/test_settings_export.py -q`
- Contract tests: `tests/core/thermal/test_types_contract.py` constructs every dataclass in Ref T-C.2 with the listed field names, checks the four constant tuples, and checks that `types.py` imports nothing from `gcspanel.monitor`, `gcspanel.engine`, or `pymavlink`. `tests/core/test_config.py` gains every default in Ref T-C.1, a refused value for each limit, accepted and refused forms of `page_url` (a name, `https`, a user, a query, `..`, an octet above 255, a port above 65535), and `config_rows` showing it as "(set)". Accepted forms use loopback addresses.
- Acceptance: test targets pass; `uv run ruff check src/gcspanel tests && uv run ruff format --check src/gcspanel tests && uv run mypy src/gcspanel tests/core tests/gui/shell/test_settings_export.py` exit 0; `uv run gcspanel --version` exits 0.
- Out of scope: any behavior; any file not listed.

### S2: Plot panel: shaded spans; page icon

- Goal: let `PlotPanel` show shaded bands for dropouts, and add the icon of the new tab.
- Read first: Ref T-A.2, Ref T-D (the `widgets/` part).
- Files: modify `src/gcspanel_app/widgets/plot.py`, `src/gcspanel_app/widgets/icons.py`, `tests/gui/widgets/test_plot.py`.
- Interfaces exposed: Ref T-D `set_spans`, `span_count`, `ICONS["thermal"]`.
- Details:
  - Spans are drawn behind the series in one existing theme color, with a hatch or a low opacity that is distinct from marker lines. They are not interactive and do not affect the automatic y range. They work with and without `strip`. A span needs `start <= end`, else `ValueError`.
  - Reuse span items as `set_markers` reuses marker lines: a pool whose unused items are hidden and never removed. The comment at `_marker_pool` gives the reason (a crash while the scene painted). `span_count` counts shown spans only.
  - The icon is a thermometer in the style of the others: original line paths on the 24 x 24 grid.
  - The existing behavior, signatures, and tests are unchanged.
- Depends on: none. Wave: 1. Model: opus. Review tier: R2 (shared widget).
- Test targets: `QT_QPA_PLATFORM=offscreen uv run pytest tests/gui/widgets/test_plot.py tests/gui/widgets/test_controls_kit.py tests/gui/pages/test_link.py -q`
- Contract tests: `tests/gui/widgets/test_plot.py`.
- Tests: `set_spans` with two spans gives `span_count() == 2`, with none gives 0; a bad span; spans replaced 100 times with a changing count, with a paint between, create no more items than the largest count; spans do not change `y_range()` or `x_range()`; every existing test passes unchanged. `test_controls_kit.py` covers the icon through its parametrization over `ICONS`.
- Acceptance: test targets pass; lint and types pass for the three files.
- Out of scope: `theme.py`; any page.

### S3: Simulator scenarios

- Goal: three MAVLink scenarios that carry temperature, supply, and dropout behavior, written from Ref T-B and the MAVLink definitions, not from the sampler.
- Read first: Ref T-A.1 (simulator part), Ref T-B.
- Files: modify `src/gcspanel/sim/mavlink_sender.py`, `tests/core/sim/test_mavlink_sender.py`.
- Interfaces exposed: `MAV_SCENARIOS` gains `"thermal"`, `"thermal_dropout"`, `"brownout"`, appended. `mav_scenario(..., air: tuple[int, int] = (1, 250))`, a new keyword. `THERMAL_START_C = 40`, `THERMAL_RISE_C_PER_MIN = 20.0`, `THERMAL_MAX_C = 95`, `DROPOUT_FROM_CYCLE = 60`, `BROWNOUT_AT_CYCLE = 45`: module constants that tests of later slices import.
- Scenario content, per one-second cycle, in addition to the heartbeat, `ATTITUDE`, and `GLOBAL_POSITION_INT` that every scenario sends:
  - All three: from the vehicle, `SYSTEM_TIME` (boot time equal to the cycle time), `RAW_IMU` with temperature 35.00 C, `POWER_STATUS` with `Vcc` 5000 and `Vservo` 0, `SYS_STATUS` with `voltage_battery` 16000, `MCU_STATUS` with temperature 45.00 C and voltage 3300. From the air source, one `RAW_IMU` with all fields 0 except `temperature`, sent directly after a vehicle frame, whole degrees only: `min(THERMAL_MAX_C, THERMAL_START_C + floor(cycle * THERMAL_RISE_C_PER_MIN / 60))` times 100.
  - `thermal`: nothing else.
  - `thermal_dropout`: from `DROPOUT_FROM_CYCLE` on, the pattern repeats every 10 cycles: 6 cycles with all traffic, then 4 cycles with no vehicle and no air-source messages.
  - `brownout`: `Vcc` falls by 100 per cycle over the 5 cycles before `BROWNOUT_AT_CYCLE`; then 3 cycles with no vehicle and no air-source messages; then traffic resumes with `Vcc` 5000 and the boot time restarted from 0. The boot time of `ATTITUDE` and `GLOBAL_POSITION_INT` restarts with it, so those helpers need the boot time apart from the time that sets the position. Sequence numbers go on without a gap.
- Depends on: none. Wave: 1. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/sim/test_mavlink_sender.py -q`
- Contract tests: none.
- Tests: the existing parametrized tests pass for the new names (extend their expectation tables where they list message names per scenario); for each new scenario, decoded with `MavDecoder`, the air-source `RAW_IMU` count, its first and last temperature for a given cycle count, and the vehicle `RAW_IMU` being a separate source; `thermal_dropout` has exactly the stated silent cycles; `brownout` has the `Vcc` ramp and a boot time that restarts; a custom `air` id is honored; every position stays within 0.01 degrees of zero.
- Acceptance: test target passes; lint and types pass for the two paths; `tests/core/test_repo_rules.py` passes; `uv run gcspanel sim mavlink --scenario thermal --port 14550; echo $?` prints 2.
- Out of scope: `cli.py` (the new names reach its `--scenario` choices through `MAV_SCENARIOS`; S9 passes the configured `air` ids); the WFB-ng simulator.

### S4: Sampler

- Goal: turn received messages, page answers, and the link view into one row per interval, by the rules of Ref T-C.3.
- Read first: Ref T-B, Ref T-C.1, Ref T-C.2, Ref T-C.3, and `MavMessage` in Ref T-A.1.
- Files: create `src/gcspanel/thermal/sampler.py`, `tests/core/thermal/test_sampler.py`.
- Interfaces exposed: Ref T-C.3. Consumed: `types.py`, `ThermalConfig`, `MavlinkConfig`, `MavMessage`.
- Depends on: S1. Wave: 2. Model: opus. Review tier: R2 (data integrity).
- Test targets: `uv run pytest tests/core/thermal/test_sampler.py -q`
- Contract tests: none.
- Tests (messages are built by hand as `MavMessage` values with explicit times; no simulator, no pymavlink):
  - Rule 1: vehicle and air `RAW_IMU` with different temperatures land in different fields; a third source is ignored; equal ids.
  - Rule 2: 0 becomes `None` for both temperature sources; 65535 battery; a missing field; a text field.
  - Rule 3: a value exactly at `value_max_age_s` is kept and one just past it is `None`; no field ever repeats an expired value; a sampler that has never seen a message returns a row with every measurement `None` and both counts 0.
  - Rules 4 to 6: counts per interval; age grows across samples, for the page too; `dropout` is `None`, then `False`, then `True` past the threshold and not at it, with `dropout_start` and `dropout_end` exactly once each; gap sum with wraparound and with no message.
  - Rule 8: `fc_boot` adoption; `first_packet` adoption and its later replacement by `fc_boot`; a restart during a run gives `fc_reboot` and keeps `since_up_s` continuous; a restart outside a run moves the reference; a 2 s jitter is not a restart.
  - Rule 9: `begin_run` with a silent vehicle and no link clears; with a talking vehicle it does not; with a silent vehicle and link packets it does not.
  - Rules 10 to 12: source choice, with the page before MAVLink and MAVLink when the page is too old; the radio temperature; a reading with a `None` processor value; link values blank for `STALE`, `DISCONNECTED`, and `None`; events are not repeated.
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
  - Run log: a sample with every field set and one with every optional field `None` both survive `sample_to_row` then `row_to_sample`; `None` is an empty cell and never `0`; a count of 0 is `0`; the header and `COLUMNS` match Ref T-C.4; each row is on disk when `write` returns (read through a second handle); two runs started in the same second get different names; label cleaning and the slug, including a label with a comma, a line break, and control characters; the file holds none of: the directory name, a home path; a truncated last line is skipped and counted; `list_runs` order and labels; `load_run` normalization for `fc_boot`, for `first_packet`, for a `first_packet` run later corrected to `fc_boot`, and for none; an unreadable file raises `OSError`.
  - Statistics, against values computed by hand in the test: peak; first dropout and its temperature, including a temperature that is too old; two dropouts with total length; an open dropout; minimum 5 V; restart count; a run with no temperature at all gives `None` fields and no exception.
- Acceptance: test targets pass; lint and types pass for the listed paths; `tests/core/test_repo_rules.py` passes.
- Out of scope: the engine; the temperature page.

### S6: Temperature page reader and simulated page

- Goal: read the temperature page without holding up the engine, and a loopback stand-in for it.
- Read first: Ref T-C.2 (`PageReading`), Ref T-C.5, Ref T-E.
- Files: create `src/gcspanel/thermal/page.py`, `src/gcspanel/sim/temperature_page.py`, `tests/core/thermal/test_page.py`, `tests/core/sim/test_temperature_page.py`.
- Interfaces exposed: Ref T-C.5, and in `sim/temperature_page.py`:
  - `page_body(soc: int | None, radio: int | None) -> bytes`: the answer of Ref T-E.
  - `ramp(elapsed_s: float) -> bytes`: processor 40 degrees rising 20 per minute to 95 at most, whole degrees, radio 7 lower.
  - `TemperaturePageServer(port: int, answer: Callable[[], bytes | None])` with `start()`, `stop()`, `.url`: binds 127.0.0.1 only, port 0 picks a free one, answers every GET with status 200 and the body, or status 503 for `None`.
- Details: both files are written from Ref T-E. The owner's script is not copied, and no agent runs it. No log line, error text, or `detail` holds the address.
- Depends on: S1. Wave: 2. Model: opus. Review tier: R2 (network client, outside data).
- Test targets: `uv run pytest tests/core/thermal/test_page.py tests/core/sim/test_temperature_page.py tests/core/test_repo_rules.py -q`
- Contract tests: none.
- Tests:
  - Parser: both values; each `null`; 0; out of range; a text, a boolean, a list, missing keys, extra keys; bytes that are not JSON or not UTF-8; no exception for any.
  - Reader with `threaded=False`, a `FakeClock`, and a fake `fetch`: one request per interval and none in between; a failure gives no reading, `ok` false, and the same pace; the reading carries the time at which the answer was complete; nothing after `close`; `detail` never holds the address.
  - Reader with the real `fetch` against the simulated page on a free loopback port: a reading; status 503; a redirect is not followed; a body over 1024 bytes is refused; a server that accepts and stays silent, and one that sends a byte at a time, both end within the timeout plus 0.5 s; a closed port; `poll` returns within 50 ms while a request hangs; at most 16 readings are kept.
  - Simulator: it binds loopback only, and `ramp` at 0 s, 60 s, and 600 s.
- Acceptance: test targets pass; lint and types pass for the four files.
- Out of scope: the CLI, the sampler, the engine; any address other than loopback.

### S7: Thermal service

- Goal: run the sampler on a schedule, keep the live history, and own the run file.
- Read first: Ref T-A.1, Ref T-C (all), and the constants in the S3 interface line.
- Files: create `src/gcspanel/thermal/service.py`, `tests/core/thermal/test_service.py`.
- Interfaces exposed: Ref T-C.6, the `thermal/service.py` part. Consumed: S4, S5, S6 interfaces; `StreamHistory`, `capacity_for`; S3 scenarios in tests.
- Behavior:
  - `step` polls the page and passes each reading to the sampler. When a sample is due it takes one, appends the plot series to a `StreamHistory` sized by `capacity_for(window_min * 60, sample_interval_s)`, and, in a run, writes the row. A `None` value is appended as a gap. The first call samples at once; after that, the next due time is the earlier due time plus `sample_interval_s`, so that the step time of the engine does not add up. Missed times are skipped, not made up.
  - `ThermalPlot` and the run statistics are rebuilt only when a sample was taken, and `data_seq` increments then. Between samples the same `ThermalPlot` object is returned. `dropouts` are derived from the samples in the window.
  - `start_run`: no effect when a run is active. It cleans the label, calls `begin_run`, opens a `RunWriter` with the meta of Ref T-C.4, makes a sample due at once, and adds the event `run_start` to the first row. `run_dir=None` or an `OSError` leaves no run active and sets `RunView.error` to a short text without a path. `stop_run` adds `run_stop` to one last row, closes the file, and keeps the final `RunView` (inactive, with its statistics) until the next start.
  - A run that reaches `max_run_minutes` is stopped the same way with `run_max_length`. The run's samples are kept in memory for live statistics; the maximum length bounds that list.
  - Run start and stop are also written to the session log through `record` as events `thermal_run_start` and `thermal_run_stop` with the label and the file name.
  - A write error during a run stops the run, sets `RunView.error`, and never raises out of `step`.
  - Without a page, `page_ok` is false and `page_detail` is "not configured".
- Depends on: S3, S4, S5, S6. Wave: 3. Model: opus. Review tier: R2 (data integrity).
- Test targets: `uv run pytest tests/core/thermal/test_service.py tests/core/test_repo_rules.py -q`
- Contract tests: none.
- Tests, with `FakeClock`, a temporary directory, hand-built `LinkSnapshot` values, a `TemperaturePage` with a fake `fetch` and `threaded=False`, and messages decoded by `MavDecoder` from `mav_scenario`:
  - `thermal`: after 30 cycles the newest sample has the page temperature, the MAVLink temperature of that cycle, and the vehicle IMU temperature of 35, in separate fields; `since_up_s` follows the boot time; one row per second in the file, also when `step` is called every 0.3 s.
  - `thermal_dropout` without a page: `dropout` rows and plot spans match the silent cycles to within one sample of the threshold; the air temperature is blank in those rows once it is older than `value_max_age_s`, and not repeated; `RunView.stats` reports the first dropout time and a temperature for it. With a page that answers, the temperature goes on during the dropout with source `page`.
  - `brownout`: the minimum 5 V value, one `fc_reboot`, and a continuous `since_up_s` during the run.
  - A run started before any traffic: no dropout until the first heartbeat.
  - `data_seq` and the plot object are unchanged between samples; history length never exceeds its capacity after 10 times capacity samples; a run stops at the maximum length; start with no run directory gives an error text and no exception; a write failure (a writer whose `write` raises `OSError`) stops the run without an exception; `record` got the two run events and no directory name; `close` during a run leaves a complete file.
- Acceptance: test targets pass; lint and types pass for the two paths.
- Out of scope: `engine.py`, `monitor.py`, `recorder.py`, `cli.py`, any GUI file.

### S8: Thermal page

- Goal: the page with the newest sample, the two live plots, and the run control.
- Read first: Ref T-A.2, Ref T-C.1, Ref T-C.2, Ref T-D.
- Files: create `src/gcspanel_app/pages/thermal.py`, `tests/gui/pages/test_thermal.py`.
- Interfaces exposed: Ref T-D `ThermalPage`. Consumed: `thermal/types.py`, widgets, theme, the S2 additions.
- Layout, top to bottom, to fit 1280 x 676 px with margins of 8 px and no scrolling:
  1. Toolbar, 56 px: one START RUN / STOP RUN `TouchButton`, then the run status as an `ElidedLabel`: "not recording", or the elapsed time and row count, or the error text. At the right, the page state ("temperature page: " and `page_detail`).
  2. Value row, 96 px, in one bordered frame: eight equal columns, each a `ValueCell` with `theme.value_mid_font()` over a dim `ElidedLabel` of 14 px for the detail. At 30 px a character is 18 px wide, so a value has at most 8 characters. AIR TEMP (detail: the source as text), RADIO TEMP, POWER-ON (time since; detail: how it was determined), FC HEARTBEAT (age; the detail reads DROPOUT in `theme.RED` when `dropout` is true), AIR-UNIT MSG (age), 5 V RAIL, BATTERY, LINK LOSS (after FEC; detail: the link state).
  3. Plot A, temperature: `air_temp`, `radio_temp`, `fc_imu_temp`, and `fc_mcu_temp`, y by `set_y_auto(temp_axis_floor_c)`, `time_axis=False`. Plot B, link health: `fc_hb_age` and `air_msg_age` on the left axis and `loss_after` on the right. Both are `PlotPanel` with `strip=False`, because a strip shows no right axis and no series names, and with `flags=False`. They are linked on x, show `window_min`, and both show the dropout spans. They share the remaining height, about 225 px each.
  4. A band of 34 px: the statistics of the run in progress or the last one: peak, temperature at the first dropout, number and length of dropouts, lowest 5 V.
- Behavior: plots redraw only when `plot.data_seq` changes. With `sample_age_s` above 3 s, or `sample` `None`, the values are dimmed and the details show the age (rule 5). `apply_thermal(None)` shows "thermal log not available" in place of the content and offers no button, as the other pages do. The button text follows `run.active` in the snapshot, never the tap (rule 4). No number is shown for a `None` value, and no value is colored or flagged by its size. Number formatting is the only computation in this file.
- Depends on: S1, S2. Wave: 3. Model: opus. Review tier: R1.
- Test targets: `QT_QPA_PLATFORM=offscreen uv run pytest tests/gui/pages/test_thermal.py -q`
- Contract tests: none.
- Tests (hand-built snapshots through a small factory in the test file): builds; a `None` temperature shows the em dash and never "0"; the source text for each source; DROPOUT shown only when true; spans reach both plots (`span_count`); an unchanged `data_seq` does not call `set_series` (spy); stale dimming; the `None` case, and a snapshot after it; each run status; Start emits `startRequested`, Stop emits `stopRequested`, and the text follows the snapshot; a second snapshot where only ages grew calls `setStyleSheet` on no widget (pattern: `tests/gui/test_restyle.py`); the button is at least 48 x 48; at 1280 x 676 no child geometry extends outside the page and no value is cut, with the widest values: temperature 105.0, power-on time 99:59:59, heartbeat age 999.9 s.
- Acceptance: test target passes; lint and types pass for the two paths.
- Out of scope: `session.py`, the shell, `theme.py`, `widgets/`.

### S9: CLI

- Goal: the same functions from the command line, and the simulated page.
- Read first: Ref T-C (all), the S6 interface lines.
- Files: modify `src/gcspanel/cli.py`. Create `tests/core/test_cli_thermal.py`.
- Interfaces exposed:
  - `gcspanel thermal log [--label TEXT] [--duration S]`: starts a run, prints one line per sample (UTC time, seconds since power-on, air temperature and source, radio temperature, heartbeat age, loss after FEC, 5 V, and the word DROPOUT when true; `-` for no value), stops the run on the duration or on an interrupt, then prints the file name, the row count, and the statistics. Exit 2 with a message that names the port if the MAVLink listener cannot bind (another panel instance holds it: `snapshot.telemetry.listener_ok` is false), when `thermal.enabled` is false, and when `RunView.error` is set. With MAVLink disabled in the configuration it runs, with a notice.
  - `gcspanel thermal runs`: one line per saved run: file name, label, start, duration, peak.
  - `gcspanel thermal stats [NAME ...] [--latest]`: the Ref T-C.4 statistics per run, one block each. A name is a plain file name of the run directory. Exit 2 for a missing file or no run.
  - `gcspanel sim temperature [--port N]`: serves `ramp` on loopback until interrupted and prints the URL to put in `thermal.page_url`.
- Also: `_sim_mavlink` passes `air=(cfg.thermal.air_sysid, cfg.thermal.air_compid)` to `mav_scenario`, as it does for the other ids. `_preflight` turns `thermal.enabled` off in its copy of the configuration, as it does for MAVLink, so that a preflight run makes no request to the page. `gcspanel monitor` does the same, because it shows no thermal value. The module docstring lists the new command.
- Depends on: S6, S12. Wave: 5. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/test_cli_thermal.py tests/core/test_cli.py -q`
- Contract tests: none.
- Tests: `thermal log --duration` against the two simulators and the simulated page on free loopback ports, through a configuration file in a temporary directory, writes a run with rows and prints the summary; `-` is printed for a blank; `runs` and `stats --latest` on a fixture directory; each exit 2 case; `preflight` and `monitor` with a `page_url` set make no request; `sim temperature` serves until interrupted; the existing CLI tests pass unchanged.
- Acceptance: test targets pass; lint and types pass for the two paths; `uv run gcspanel thermal --help` exits 0.
- Out of scope: the GUI; `engine.py`.

### S10: Window and session

- Goal: put the page in the window and connect it.
- Read first: Ref T-A.2, Ref T-C.2, the `engine.py` part of Ref T-C.6, Ref T-D.
- Files: modify `src/gcspanel_app/app.py`, `src/gcspanel_app/shell/window.py`, `src/gcspanel_app/session.py`, `tests/gui/test_session.py`, `tests/gui/shell/test_window.py`, `tests/gui/shell/test_window_visible.py`, `tests/gui/test_restyle.py`, `tests/gui/test_app_page_option.py`.
- Interfaces exposed: Ref T-D `start_run` and `stop_run`. Consumed: `ThermalPage`, `StartRun`, `StopRun`.
- Behavior:
  - `start_run` and `stop_run` post the commands.
  - `build_window` adds `PageSpec("Thermal", ThermalPage(cfg.config))` after Telemetry (or after Preflight when telemetry is off) and before Controls when `cfg.config.thermal.enabled`, and connects the two page signals. `PAGE_TITLES` gains "Thermal" in the same place, so that `--page thermal` works; with the page disabled the existing "is not shown in this window" error applies.
  - `MainWindow._show` passes `snap.thermal` to the page when it is the page in view.
  - `MainWindow._aged` follows the pattern of controls and bench: `thermal` becomes `None` after a failure or when no snapshot came for `wfb.stale_after_s`; before that, the silent time is added to `sample_age_s`.
- Changes to existing tests, all caused by the seventh tab [CONFIRMED by adding a blank page]: in `test_window.py`, `TITLES`, the title list and the count 6 in `test_builds_with_five_pages_and_settings` (rename it), and the title list and the count 5 in `test_no_telemetry_page_or_badge_when_mavlink_is_disabled`; in `test_restyle.py`, `range(6)` becomes `range(7)` twice. Telemetry keeps index 2 in the stack. No other assertion is removed or weakened.
- Depends on: S8, S12. Wave: 5. Model: opus. Review tier: R1.
- Test targets: `QT_QPA_PLATFORM=offscreen uv run pytest tests/gui/test_session.py tests/gui/shell tests/gui/test_restyle.py tests/gui/test_app_page_option.py tests/gui/test_app_e2e.py tests/gui/test_app_e2e_controls.py tests/gui/test_app_e2e_bench.py tests/gui/test_app_e2e_telemetry.py -q` (about 3 minutes in the planning container: give the command a timeout of 10 minutes)
- Contract tests: none.
- New tests: the two session methods post the commands; the window has the Thermal page when enabled and not when disabled; each page signal reaches the session; a snapshot updates the page only while it is in view, and opening it shows the newest one; silence of 2 s ages the sample, and 3.5 s or a failure leaves no live value; at 1280 x 800 `assert_fits` passes with thermal data, and the last tab ends left of Mark Flicker; an unchanged thermal snapshot does no style work; `--page thermal`, through `main` with `os.geteuid` patched as in `test_app_page_option.py`; `--demo` still builds.
- Acceptance: test targets pass; lint and types pass for the listed paths.
- Out of scope: `engine.py`, `pages/`, `widgets/`, `theme.py`, the status strip, the footer.

### S11: Requirement, plan, and validation documents

- Goal: bring the tracked documents in line with this milestone and add its hardware check to M5 stage 2.
- Read first: sections 1.3, 1.4, 2, 6.3, 7, 8, and 9 of this plan; Ref T-E; the "Public repository" section of `CLAUDE.md`.
- Files: modify `docs/prd.md`, `docs/build-plan.md`, `docs/validation/stage2-operator-sheet.md`, `docs/validation/README.md`, `README.md`. Create `docs/mt-acceptance.md`.
- Content:
  - `docs/prd.md`: a new section 6.10 after 6.9, "MT: air-unit temperature log", holding the table of section 2 without the withdrawn rows, and the table of 2.1 with its limits. One sentence in the goals. No other edit.
  - `docs/build-plan.md`: a milestone row for MT; the gaps of section 8 and the risks of section 9 added with their IDs; the steps of section 7 added to 6.3 (stage 2).
  - `stage2-operator-sheet.md`: the steps of section 7 as rows 10 to 13 of its table, with a result box for each gap, and a line that says stage 2 can pass for telemetry when only these rows fail. The existing rows do not change.
  - `docs/mt-acceptance.md`: the table of section 6.3 with blank Result and SHA columns and the sentence "Accepted against the simulator only; the hardware check is part of M5 stage 2."
  - `docs/validation/README.md` and `README.md`: the Thermal page, the `gcspanel thermal` and `gcspanel sim temperature` commands, and how to set `thermal.page_url` in local configuration, with `<temperature-page-url>` as the value.
- `docs/decisions.md` already holds the owner's decisions OT1 to OT8 and is not edited.
- Interfaces exposed: none.
- Depends on: none. Wave: 3. Model: sonnet. Review tier: R0.
- Test targets: none (no Python code). It runs `tools/check.sh scan` once.
- Contract tests: none.
- Acceptance: `tools/check.sh scan` exits 0; no product name, board marking, firmware version, device path, address, or host name is added by this slice.
- Out of scope: every file under `src/`, `tests/`, and `tools/`; filling results into the acceptance document (integrator).

### S12: Engine

- Goal: publish `EngineSnapshot.thermal` and accept the run commands.
- Read first: Ref T-A.1, Ref T-C.2, Ref T-C.5 (signatures), Ref T-C.6.
- Files: modify `src/gcspanel/engine.py`, `tests/core/test_engine_contract.py`. Create `tests/core/test_engine_thermal.py`.
- Interfaces exposed: Ref T-C.6, the `engine.py` part. Consumed: `ThermalService`, `TemperaturePage`.
- Behavior:
  - `_Telemetry` gets an optional per-message callback, which the engine points at `ThermalService.on_message`.
  - `StartRun` and `StopRun` need this step's `LinkSnapshot`, so `_apply` holds them in one list, in order, as it does for `RunControl`. They are not control commands and do not expire.
  - `Engine.step` calls the service after the controls and bench steps: first the held run commands, then `ThermalService.step` with `link.t_mono`, `link.t_utc`, the link, and the `ArmedView` of that step (or `None`). The result goes in `EngineSnapshot.thermal`. The existing order of the step is not changed.
  - With telemetry off the service still runs, on link and page data only. In demo mode it runs without a page, because a demo must not reach the air unit.
  - `Engine.close` discards held run commands and closes the service before `self._monitor.close()`, because the stop of a run is written to the session log.
- Depends on: S7. Wave: 4. Model: opus. Review tier: R2 (shared snapshot contract).
- Test targets: `uv run pytest tests/core/test_engine_thermal.py tests/core/test_engine_contract.py tests/core/test_engine.py tests/core/test_engine_telemetry.py tests/core/test_engine_controls.py tests/core/test_engine_bench.py tests/core/test_repo_rules.py -q`
- Contract tests: `tests/core/test_engine_contract.py`, extended: `thermal` is a `ThermalSnapshot` with the series names of `SERIES` when enabled and `None` when disabled; `StartRun` and `StopRun` change `run.active`. `test_snapshot_fields_and_types` compares the full list of field names, so `"thermal"` is added at its end; every other existing assertion is unchanged.
- Tests, with `FakeClock`, a temporary directory, and a fake listener fed from `mav_scenario`:
  - `thermal`: the newest sample holds the MAVLink and the vehicle temperature in separate fields, which shows that messages reach the service.
  - `thermal_dropout` in a run: the file has dropout rows, loads with `skipped_lines == 0`, and the session log holds the two run events and no directory name.
  - `StartRun` and `StopRun` posted before one step are applied in order; one posted before `close` starts nothing; `close` during a run leaves a complete file with `run_stop`.
  - With telemetry disabled in the configuration, `thermal` is present and `armed` is `""`.
  - `thermal.enabled = false` gives `thermal=None` and no file. `build_engine(record=False)` starts no run and gives the error text.
  - `build_engine` creates a `TemperaturePage` only with a `page_url`, and never with `demo=True`.
- Acceptance: test targets pass; lint and types pass for the three files.
- Out of scope: `thermal/`, `monitor.py`, `recorder.py`, `cli.py`, `control/`, `airunit/`, any GUI file.

### S13: End-to-end GUI test

- Goal: show that the slices work together, from datagrams and page answers to the screen and the file.
- Read first: Ref T-A.2, Ref T-D, the S3 and S6 interface lines; `tests/gui/test_app_e2e_telemetry.py` as the pattern.
- Files: create `tests/gui/test_app_e2e_thermal.py`.
- Interfaces exposed: none.
- Depends on: S10. Wave: 6. Model: opus. Review tier: R1.
- Test targets: `QT_QPA_PLATFORM=offscreen uv run pytest tests/gui/test_app_e2e_thermal.py -q`
- Contract tests: none.
- Tests, with `SimServer`, a fake listener fed from `mav_scenario("thermal_dropout")`, a `TemperaturePage` with `threaded=False` against `TemperaturePageServer`, a real `Engine` with `FakeClock`, `run_dir` in a temporary data directory, `ui.render_interval_ms = 0`, and `Session(threaded=False)`: open the Thermal tab; AIR TEMP and RADIO TEMP show the page values; after the dropout cycle the page shows DROPOUT and a span on both plots, and the temperature goes on; with the page server stopped, the source becomes `mavlink`; Start then Stop by clicks leaves one run file that loads with `skipped_lines == 0` and has a dropout row. A second test: the page opened after the data arrived shows the newest sample at once.
- Acceptance: test target passes in under 30 s; lint and types pass for the file. A failure that needs a change under `src/` is reported as blocked with the cause, and goes to the integrator.
- Out of scope: every file under `src/`.

## 6. Orchestration and integration notes

### 6.1 Run notes for the orchestrator

- Waves: 1 (S1, S2, S3); 2 (S4, S5, S6); 3 (S7, S8, S11); 4 (S12); 5 (S9, S10); 6 (S13).
- Contract test runs at wave ends (testing policy 7): wave 1 `tests/core/thermal/test_types_contract.py tests/core/test_config.py tests/core/test_repo_rules.py tests/gui/widgets/test_plot.py`; wave 4 `tests/core/test_engine_contract.py`. `tests/core/test_repo_rules.py` is also part of the targeted run after every merge that adds a file under `src/`.
- Each worktree needs its own `uv sync --locked` before tests. GUI tests need `QT_QPA_PLATFORM=offscreen` and `libegl1` (P1).
- No file is listed by two slices.

### 6.2 Cross-slice touchpoints

| # | Touchpoint | Slices | What the integrator checks |
|---|---|---|---|
| IT-1 | `config.py`, `defaults.toml`, `test_config.py`, `test_settings_export.py` | S1 only | No other slice changed them. Every key of Ref T-C.1 is present with its default, and `page_url` is empty |
| IT-2 | `tests/core/test_repo_rules.py` | S1 only | One new write entry (`thermal/runlog.py`) and one new rule (HTTP modules only in `thermal/page.py` and `sim/`). The send, bind, and process lists are as on `main` |
| IT-3 | `thermal/types.py` | S1; all others but S2, S3, S11 | `test_types_contract.py` passes unchanged after every later wave |
| IT-4 | `sim/mavlink_sender.py` | S3; S7, S9, S12, S13 | Consumers import the scenarios and constants; none re-implements a scenario. The seven earlier scenarios produce the same datagrams as before |
| IT-5 | `EngineSnapshot` and `Command` | S12; S9, S10 | `thermal` defaults to `None`; the step order of Ref T-A is unchanged; every earlier assertion in `test_engine_contract.py`, except the list of field names, and the M3 and M4 engine tests pass unchanged |
| IT-6 | `widgets/plot.py`, `widgets/icons.py` | S2; S8 | The Link page tests pass unchanged. `plot.py` is still the only pyqtgraph importer |
| IT-7 | `cli.py` | S9 only | `uv run gcspanel --help` lists `thermal`; the earlier commands behave as before |
| IT-8 | `session.py`, `app.py`, `shell/window.py` | S10 only | Seven tabs fit at 1280 px with 5 px to spare; the control and bench methods of `Session` are untouched; the hidden-page and pacing rules of plan gui-cpu hold for the new page |
| IT-9 | Run file format | S5; S7, S9, S12, S13 | A file written by the engine loads with `skipped_lines == 0` and equal samples |
| IT-10 | Documents | S11 | `docs/decisions.md` has appended rows only. Nothing private: read the diff for product names, device paths, and addresses, not only the scanner's rules |
| IT-11 | The one network client | S6; S7, S12, S9 | No request without a `page_url`, in demo mode, in `preflight` and `monitor`, or after close. No address in a snapshot, log, CSV, or error text |
| IT-12 | `StartRun` and `StopRun` | S12; S9, S10 | Held until the link snapshot of the step exists; discarded on close; an active run is closed before the session log |

### 6.3 Acceptance

| # | Item | Evidence |
|---|---|---|
| AT1 | One row per interval, every column present, missing data blank | S5, S7 tests |
| AT2 | Air-unit and flight-controller temperatures never merged; page and MAVLink values in separate columns | S4, S7 tests |
| AT3 | Dropouts detected within one sample of the threshold, written, and drawn on both plots | S4, S7, S8, S13 tests |
| AT4 | Peak and temperature at first dropout equal hand-computed values | S5 tests |
| AT5 | The temperature page is read without holding up the engine, and only when its address is set | S6, S12 tests |
| AT6 | No state change: rule tests pass with one new write entry and one confined network client; no MAVLink send, bind, or process added | S1 tests |
| AT7 | Core suite passes without PySide6 | Final integration, `core` group |
| AT8 | End to end through the GUI against the simulators | S13 test |
| AT9 | Bounded buffers | S7 tests |

MT is accepted on AT1 to AT9, all tested against simulator. No thermal test is part of the acceptance (OT6).

### 6.4 Final integration (integrator, mode `final`)

1. Apply Deferred items from PROGRESS.md.
2. Full suite, once, as the two CI jobs: `FULL_SUITE_OK=1 tools/check.sh gui` in the normal environment; then `UV_PROJECT_ENVIRONMENT=.venv-core uv sync --locked --no-group gui` and `FULL_SUITE_OK=1 UV_PROJECT_ENVIRONMENT=.venv-core tools/check.sh core`. One re-run of the failing group is allowed after fixes. Record the wall time of each group: the CI jobs stop after 5 minutes, and the budget in `docs/build-plan.md` 5.4 is 3. Over the budget, report it to the owner; do not remove tests.
3. One manual check on loopback with a temporary data directory and a configuration file that sets `wfb.port` and `mavlink.listen_port` to free ports (the simulators refuse the real WFB-ng port and the QGroundControl port): start `gcspanel sim wfb`, `gcspanel sim temperature`, and `gcspanel sim mavlink --scenario thermal_dropout`, set `thermal.page_url` to the printed URL, run `gcspanel thermal log --label check --duration 90`, then `gcspanel thermal stats --latest`. Record that the run has dropout rows and a first-dropout temperature. This is "tested against simulator".
4. Fill the Result and SHA columns of `docs/mt-acceptance.md`.
5. Read `git diff --cached` for the items in the `CLAUDE.md` "Public repository" section before the final commit.
6. Stop for owner review. Open a pull request only if the owner has asked for one.

### 6.5 What this plan does not deliver

- Any hardware observation. Every statement about the air unit is [SOURCE] or [PROPOSED] until M5 stage 2.
- Thermal test runs, cooling labels, rate of rise, and the overlay of saved runs (OT6, OP2).
- A temperature limit, a warning, or any automatic change. The QGroundControl panel has its own warning color, which this plan does not touch.
- A change to the owner's script or to anything on the air unit.
- A record of the temperature while the radio link is down.
- A soak run or a CPU reading with the thermal page. `tools/soak.py` and `tools/cpu_probe.py` are not changed. Requirement N-5 is still open on the owner's ground station.

## 7. Hardware check in M5 stage 2 (owner)

Read-only for the panel. S11 adds these rows to the stage 2 sheet after its existing steps, which set up the MAVLink mirror.

| Step | Check | Closes |
|---|---|---|
| 10 | Set `thermal.page_url` in local configuration and restart the panel. AIR TEMP and RADIO TEMP appear, and the hotter one agrees with the QGroundControl panel within 2 degrees | GT3 |
| 11 | QGroundControl still shows telemetry and its own temperature. Note the link loss with the panel's reads on and off | GT4 |
| 12 | On the Telemetry page, note the system and component ids of every `RAW_IMU` source, and whether `POWER_STATUS`, `SYS_STATUS`, `MCU_STATUS`, and `SYSTEM_TIME` arrive | GT1, GT2, GT5 |
| 13 | Record one run of 10 minutes with the Thermal page open. Every column with a source has values, and the power-on time is plausible. Note the panel's CPU use | GT6, GT7 |

## 8. Gaps

| ID | Gap | Assumption until closed | Closes at |
|---|---|---|---|
| GT1 | Whether the installed forwarder sends a temperature | Unknown. The page is the main source, and the MAVLink column is blank if not | Step 12 |
| GT2 | The system and component ids of the air unit's MAVLink messages | 1 and 250; both are configuration values. Without such messages the air-unit message age is blank | Step 12 |
| GT3 | The page has not been read by this panel; form and units come from the script | As in Ref T-E | Step 10 |
| GT4 | The effect of a second reader on the radio link | Negligible | Step 11 |
| GT5 | Whether this flight controller reports `POWER_STATUS`, `MCU_STATUS`, and a boot time at the configured stream rates | It does. Each column is blank if not, and the power-on reference falls back to the first packet | Step 12 |
| GT6 | The MAVLink mirror on the ground station has never been run | It works as in the simulator | Stage 2, before step 10 |
| GT7 | How long the air unit takes from power to its first packet, which is the error of the fallback power-on reference | About 20 s (an owner's note in the research file) | Step 13 |

## 9. Risks

| ID | Risk | Mitigation |
|---|---|---|
| KT1 | No temperature is recorded while the radio link is down | Stated in 2.1. The last value before the loss is in the file, never repeated |
| KT2 | A slow or silent page holds up the engine, and with it the armed state | Own thread; `poll` never waits; tests with a hanging server |
| KT3 | The page reads add traffic to the radio link in flight | One small request every 2 s, off by default; OP1; step 11 |
| KT4 | The owner changes the script's answer | Tolerant parser: an unknown form gives blank values and "unreadable answer" |
| KT5 | A run file or sheet with site details is committed | `CLAUDE.md` rules; run files live outside the repository; scanner; IT-10 |
| KT6 | The simulator and the code share a misunderstanding of the forwarder or the page | S3 is written from Ref T-B and the MAVLink definitions, S6 from Ref T-E; S4 tests use hand-built messages; stage 2 compares with the real unit |
| KT7 | The Thermal page raises the CPU use of a panel whose N-5 reading is still open | It draws only when a sample arrives (1 s or slower) and only while in view; step 13 |
