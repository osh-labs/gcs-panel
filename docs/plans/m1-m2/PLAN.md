# PLAN: M1 link monitor and M2 telemetry, one build session

Status: written 2026-12-27 by the planner. Defaults in section 1.2 confirmed by the owner, 2026-12-30. Under owner review as a pull request; dispatch follows the merge. No code exists yet.

Requirements: `docs/prd.md` (F-101 to F-122, F-201 to F-209). Outline: `docs/build-plan.md` section 5. This file is the executable plan; where it is more specific than the build plan, this file governs.

## Bottom line

- 23 slices in 9 waves, then one final integration. M1 is S1 to S9, S11 to S15, and S17. M2 is S10, S16, and S18 to S22. S23 is the CI workflow file.
- M1 slices have priority. M2 slices that depend only on the foundation fill spare slots in M1 waves; they add modules that nothing in M1 imports. No M2 slice edits an M1 file before the M1 checkpoint.
- M1 checkpoint: the merge commit of S17 in wave 7. The orchestrator records its SHA and starts the 60-minute soak (A4) there in the background. The build does not stop at the checkpoint (owner instruction: one session). The owner reviews M1 and M2 together at the end.
- Everything is accepted as "tested against simulator". No statement in this plan is a claim about the target hardware.
- No pull request is opened unless the owner asks. CI therefore cannot be observed green in this session; the final integration reproduces both CI jobs locally (section 6).

## 1. How to use this plan

A slice agent reads: `CLAUDE.md`, its own slice in section 5, and the reference sections that slice names under "Read first". Nothing else is needed. Reference sections are the contract between slices that cannot see each other's code. If a slice cannot meet a signature in a reference section, it stops and reports blocked; it does not change the signature.

### 1.1 Preconditions (orchestrator, before wave 1)

| # | Step | Evidence |
|---|---|---|
| P0 | `apt-get update && apt-get install -y --no-install-recommends libegl1` | [CONFIRMED in the planning container, 2026-12-27] PySide6 fails to import without `libEGL.so.1`; after the install, PySide6-Essentials 6.12.1 offscreen, pyqtgraph 0.14.0, and pymavlink 2.4.50 ran on Python 3.12.3 |
| P1 | `uv --version` succeeds and `uv python find 3.12` returns an interpreter | [CONFIRMED in the planning container] uv 0.11.32, CPython 3.12.3 |
| P2 | Integration branch is the build session's assigned branch and contains this file | `git log -1 -- docs/plans/m1-m2/PLAN.md` |

P0 is not saved in an environment setup script. If the build session runs in a new container, P0 is run again.

### 1.2 Owner decisions used by this plan

| # | Item | Default used | Tag |
|---|---|---|---|
| O1 | M1 and M2 in one session; the stop for review at the end of M1 becomes a recorded checkpoint | As instructed | Owner, 2026-12-27 |
| O2 | Minimum logical window size (N-10) | 1280 x 800, from configuration | Owner confirmed, 2026-12-30 |
| O3 | Preflight re-run interval and stale threshold | Re-run 2.0 s, stale 3.0 s (rule 5 read literally). CPU cost is measured in the soak; both are configuration values | Owner confirmed, 2026-12-30 |
| O4 | MAVLink position fields in the session log | Replaced by their type name at write time unless `mavlink.log_position = true` in local configuration | Owner confirmed, 2026-12-30 |
| O5 | Unreadable or corrupt last-known-armed file | Treated as last known ARMED (fail-safe for the M3 interlock) | Owner confirmed, 2026-12-30 |
| O6 | MAVLink simulator destination | Loopback only; refuses port 14550 so that it cannot inject into QGC | Owner confirmed, 2026-12-30 |
| O7 | Driver name seen in sysfs and the power-index parameter name | `rtl88xxau_wfb` and `rtw_tx_pwr_idx_override`, both configuration values | Default confirmed by owner, 2026-12-30; the names are not in the research file and stay unverified on hardware until M5 stage 1 (G6) |
| O8 | CPU budget N-5 | Measured in the build container for information only; the target-machine figure stays with M5 stage 1 | Follows from the sequence decision |

The owner confirmed defaults O2 to O8 on 2026-12-30. Confirmation of a default is not a hardware observation: O3 and O7 are still checked at M5 stage 1.

### 1.3 Things a slice must not do

- Add a runtime dependency, or edit `pyproject.toml`, `uv.lock`, `tools/check.sh`, `src/gcspanel/defaults.toml`, or `src/gcspanel/config.py`. Only S1 owns them. A slice that needs a change reports it; the orchestrator files it under Deferred for the integrator.
- Import Qt, pyqtgraph, or `gcspanel_app` from `src/gcspanel` or `tests/core`.
- Write a real hostname, user name, home path, non-loopback address, MAC address, or MAC-bearing interface name anywhere, including test data. Simulated interface names are `sim0`, `sim1`. Simulated coordinates are within 0.01 degrees of latitude 0, longitude 0.
- Copy WFB-ng source. The wire format in Ref B is all a slice needs.

## 2. Slice map

| ID | Title | MS | Wave | Depends on | Model | Review |
|---|---|---|---|---|---|---|
| S1 | Foundation, configuration, check script | M1 | 1 | none | opus | R1 |
| S2 | WFB model | M1 | 2 | S1 | opus | R2 |
| S3 | WFB simulator | M1 | 2 | S1 | opus | R1 |
| S4 | System checks | M1 | 2 | S1 | opus | R1 |
| S5 | Recorder and export | M1 | 3 | S2 | opus | R1 |
| S6 | Statistics client | M1 | 3 | S2, S3 | opus | R1 |
| S7 | History buffers | M1 | 3 | S2 | opus | R1 |
| S8 | Monitor and engine | M1 | 4 | S4 to S7 | opus | R2 |
| S9 | Theme and widgets | M1 | 4 | S1 | opus | R1 |
| S10 | MAVLink types, decoder, inspector | M2 | 4 | S1 | opus | R1 |
| S11 | Session object | M1 | 5 | S8 | opus | R1 |
| S12 | Link page | M1 | 5 | S8, S9 | opus | R1 |
| S13 | Preflight page | M1 | 5 | S8, S9 | opus | R0 |
| S14 | Shell and application | M1 | 6 | S11 to S13 | opus | R1 |
| S15 | CLI | M1 | 6 | S8 | opus | R1 |
| S16 | Armed-state tracker | M2 | 6 | S10 | opus | R2 |
| S17 | M1 integration pieces: soak tool, launcher, acceptance documents | M1 | 7 | S14, S15 | opus | R0 |
| S18 | MAVLink listener and simulator sender | M2 | 7 | S10 | opus | R1 |
| S19 | Telemetry page | M2 | 7 | S9, S10 | opus | R1 |
| S20 | Telemetry in the engine, recorder, and CLI | M2 | 8 | S15 to S18 | opus | R2 |
| S21 | Telemetry in the shell | M2 | 8 | S14, S19 | opus | R1 |
| S22 | M2 acceptance tests and documents | M2 | 9 | S20, S21 | opus | R1 |
| S23 | CI workflow file | M1 | 9 | S1 | sonnet | R0 |

Review tier reasons: S2, S8, and S20 define or change a shared contract that most slices consume. S16 produces the armed state that the M3 interlock will trust. No slice requests R2-fable.

Merge order inside a wave is ascending slice ID, with two fixed points: in wave 7, S17 merges first (M1 checkpoint); in wave 9, S23 merges last and is pushed on its own (section 6, note I-9).

## 3. Reference sections

### Ref A: conventions

- `None` means "no value". A missing value is never shown, stored, or exported as 0.
- Fractions are 0 to 1 in the model. History and plots hold loss in percent, RSSI in dBm, SNR in dB, bitrate in bit/s.
- Every function that depends on time takes it as a parameter or takes a `Clock`. Age uses `Clock.monotonic()`. Stored timestamps are UTC epoch seconds from `Clock.utc()`.
- State enums are `str` enums whose value is the display text (`"NO SIGNAL"`).
- Public dataclasses are `frozen=True`. Collections in them are tuples or read-only mappings.
- Python 3.12, `from __future__ import annotations`, mypy strict, ruff as configured by S1.
- Test files follow the mapping in `CLAUDE.md`. Top-level modules map to `tests/core/test_<module>.py`.
- Evidence tags in docstrings and documents: [CONFIRMED], [SOURCE], [PROPOSED]. Anything about the installed system is [SOURCE] or [PROPOSED].

### Ref B: WFB-ng statistics wire format

Source: `docs/research/2026-12-27-findings.md` section 1 [SOURCE], plus the planner's reading of the upstream JSON protocol for key lists the research file does not spell out. Lines marked (U) are unverified until the M5 stage 0 capture (gap G1); the parser must tolerate their absence.

Transport: TCP, UTF-8 JSON objects, one per line, `\n` delimiter. The server ignores input. The first line after connect is the `settings` record. The server drops records to a slow client. Streams are not synchronized.

```text
settings: {"type":"settings","profile":"gs","is_cluster":false,"wlans":["sim0"],          (U: profile, is_cluster, wlans)
           "settings":{"common":{"version":"26.11","log_interval":1000,"wifi_channel":165,"wifi_region":"US", ...},
                       "gs_video":{"fec_k":8,"fec_n":12, ...}, "gs_mavlink":{...}, "gs_tunnel":{...}, ...}}
rx:       {"type":"rx","timestamp":1800000000.12,"id":"video rx","tx_wlan":0,
           "packets":{"all":[d,t],"all_bytes":[d,t],"dec_err":[d,t],"session":[d,t],"data":[d,t],"uniq":[d,t],
                      "fec_rec":[d,t],"lost":[d,t],"bad":[d,t],"out":[d,t],"out_bytes":[d,t],"frags":[d,t],"frags_lost":[d,t]},
           "rx_ant_stats":[{"ant":256,"freq":5825,"mcs":1,"bw":20,"pkt_recv":480,
                            "rssi_min":-52,"rssi_avg":-50,"rssi_max":-48,"snr_min":28,"snr_avg":30,"snr_max":33}, ...],
           "session":{"fec_type":"VDM_RS","fec_k":8,"fec_n":12,"epoch":0}}              (U: fec_type text, epoch)
tx:       {"type":"tx","timestamp":1800000000.31,"id":"mavlink tx",
           "packets":{"incoming":[d,t],"incoming_bytes":[d,t],"injected":[d,t],"injected_bytes":[d,t],
                      "dropped":[d,t],"truncated":[d,t],"fec_timeouts":[d,t]},          (U: all but injected, dropped)
           "tx_ant_stats":[{"ant":255,"pkt_sent":10,"pkt_drop":0,"lat_min":120,"lat_avg":300,"lat_max":900}],
           "rf_temperature":{}}                                                          (U: tx_ant_stats key names)
```

Rules:

1. Each `packets` value is a pair `[per-interval, total]`. Only the first element is used for rates. Totals reset on service restart.
2. 26.11 `rx` keys are as shown. 25.01 `rx` keys are `all, all_bytes, dec_err, dec_ok, fec_rec, lost, bad, out, out_bytes`: no `frags`, `frags_lost`, `session`, `data`, `uniq`. In 25.01 the top-level `session` key is treated as absent (U).
3. `session` is `null` when no session has been established, and an object otherwise.
4. `frags` is fragments expected (data plus FEC, `fec_n` per block), counted one block late. Received is `frags - frags_lost`. A block lost beyond the ring adds `gap * fec_n` to both.
5. `lost` counts data packets only, and only when later packets arrive. A dead link reports `lost` = 0 and `all` = 0.
6. `ant = (rx_node_ipv4 << 32) | (wlan_index << 8) | antenna_index`. The upper 32 bits are 0 in local mode. `rx_ant_stats` has one entry per `(ant, freq, mcs, bw)`. On transmit records the low byte is `0xff`.
7. SNR 0 means not reported. `tx_wlan` is `null` until the first antenna selection. Latency fields are microseconds. `rf_temperature` keys are strings and the object is empty for this adapter.
8. Stream ids are `<name> rx` and `<name> tx`. Record types on the wire are `settings`, `rx`, `tx` only.
9. `settings.settings` is the full WFB-ng configuration. It may contain paths and interface names. It is never logged except through the allowlist in Ref C.5.

### Ref C: core API (package `gcspanel`, Qt-free)

Signatures are binding. Private helpers are free.

#### C.1 `clock.py` and `config.py` (S1)

```python
class Clock(Protocol):
    def monotonic(self) -> float: ...
    def utc(self) -> float: ...
class SystemClock: ...                       # time.monotonic, time.time
class FakeClock:                             # for tests in both trees
    def __init__(self, mono: float = 1000.0, utc: float = 1_800_000_000.0) -> None: ...
    def advance(self, seconds: float) -> None: ...

@dataclass(frozen=True)
class Config:
    wfb: WfbConfig; plots: PlotConfig; preflight: PreflightConfig; ui: UiConfig
    paths: PathsConfig; sim: SimConfig; mavlink: MavlinkConfig; validation: ValidationConfig
@dataclass(frozen=True)
class LoadedConfig:
    config: Config; sources: tuple[Path, ...]; warnings: tuple[str, ...]
@dataclass(frozen=True)
class FeatureStatus:
    group: str; locked: bool; text: str      # text: "tested against simulator" or "stage N passed YYYY-MM-DD"

def load_config(explicit: Path | None = None, *, env: Mapping[str, str] | None = None,
                cwd: Path | None = None) -> LoadedConfig: ...
def data_dir(cfg: Config, env: Mapping[str, str] | None = None) -> Path: ...
def config_rows(cfg: Config) -> tuple[tuple[str, str], ...]: ...    # ("wfb.port", "8103"), for display
def validation_status(cfg: Config) -> tuple[FeatureStatus, ...]: ...
```

Load order, later wins: packaged `defaults.toml`; `$XDG_CONFIG_HOME/gcspanel/config.toml` (or `~/.config/...`); `gcspanel.local.toml` in `cwd`; `explicit`. An unknown key or a wrong type adds a warning and keeps the default; loading never raises for content errors.

Tracked defaults (`defaults.toml`), complete for M1 and M2:

| Section | Key | Default | Note |
|---|---|---|---|
| `wfb` | `host`, `port` | `"127.0.0.1"`, `8103` | |
| `wfb` | `primary_stream` | `"video rx"` | |
| `wfb` | `stale_after_s` | `3.0` | Rule 5 |
| `wfb` | `default_log_interval_ms` | `1000` | Used, and flagged as assumed, when `settings` gives none |
| `wfb` | `reconnect_max_s`, `connect_timeout_s` | `2.0`, `1.0` | Reconnect within 5 s |
| `wfb` | `max_line_bytes` | `1048576` | At least 64 kB (F-101) |
| `wfb` | `expected_version` | `""` | Empty: version shown, no comparison |
| `plots` | `windows_min`, `default_window_min` | `[1, 5, 15]`, `5` | |
| `plots` | `rssi_min_dbm`, `rssi_max_dbm` | `-100`, `-20` | Bar meter range |
| `plots` | `loss_floor_pct`, `loss_fixed_pct` | `2.0`, `20.0` | D9 |
| `preflight` | `expected_kernel` | `""` | Empty: check reports UNKNOWN "not configured". Site value goes in the local file |
| `preflight` | `parent_service`, `worker_service` | `"wifibroadcast"`, `"wifibroadcast@gs"` | |
| `preflight` | `driver`, `module`, `power_param` | `"rtl88xxau_wfb"`, `"88XXau_wfb"`, `"rtw_tx_pwr_idx_override"` | O7 |
| `preflight` | `interface_glob`, `channel` | `"wlx*"`, `165` | |
| `preflight` | `battery_warn_pct`, `disk_warn_mb` | `20`, `500` | |
| `preflight` | `rerun_interval_s`, `stale_after_s`, `command_timeout_s` | `2.0`, `3.0`, `2.0` | O3 |
| `ui` | `min_width`, `min_height`, `touch_target_px` | `1280`, `800`, `48` | O2 |
| `ui` | `marker_notes` | `["flicker", "freeze", "artifact", "other"]` | F-119 |
| `paths` | `data_dir` | `""` | Empty: `$XDG_DATA_HOME/gcspanel` or `~/.local/share/gcspanel` |
| `sim` | `wfb_port`, `mavlink_port` | `18103`, `14551` | |
| `mavlink` | `enabled` | `true` | |
| `mavlink` | `listen_host`, `listen_port` | `"127.0.0.1"`, `14551` | Non-loopback host is refused |
| `mavlink` | `vehicle_sysid`, `vehicle_compid` | `1`, `1` | G8 |
| `mavlink` | `radio_sysid`, `radio_compid` | `3`, `68` | |
| `mavlink` | `heartbeat_timeout_s` | `5.0` | Rule 2 |
| `mavlink` | `log_traffic`, `log_position`, `log_ring`, `max_rows` | `true`, `false`, `500`, `512` | O4 |
| `validation` | `link_monitor`, `telemetry`, `ground_controls`, `air_unit` | `""` each | Empty means not hardware-validated. Value format `"stage<N>:YYYY-MM-DD"`. `ground_controls` and `air_unit` are locked while empty (F-501) |

#### C.2 `wfb/model.py` (S2)

```python
@dataclass(frozen=True)
class AntennaEntry:
    ant: int; freq: int | None; mcs: int | None; bw: int | None; pkt_recv: int | None
    rssi_min: int | None; rssi_avg: int | None; rssi_max: int | None
    snr_min: int | None; snr_avg: int | None; snr_max: int | None      # 0 on the wire becomes None
    @property
    def adapter_index(self) -> int: ...        # (ant >> 8) & 0xff
    @property
    def antenna_index(self) -> int: ...        # ant & 0xff
    @property
    def remote_addr(self) -> int: ...          # ant >> 32
@dataclass(frozen=True)
class SessionInfo:
    fec_type: str | None; fec_k: int | None; fec_n: int | None
@dataclass(frozen=True)
class RxRecord:
    stream_id: str; timestamp: float | None
    interval: Mapping[str, int]; total: Mapping[str, int]     # first and second element of each pair
    antennas: tuple[AntennaEntry, ...]
    session: SessionInfo | None; session_reported: bool        # False when the key is absent (25.01)
@dataclass(frozen=True)
class TxAntennaEntry:
    ant: int; pkt_sent: int | None; pkt_drop: int | None
    lat_min: int | None; lat_avg: int | None; lat_max: int | None
@dataclass(frozen=True)
class TxRecord:
    stream_id: str; timestamp: float | None
    interval: Mapping[str, int]; total: Mapping[str, int]; antennas: tuple[TxAntennaEntry, ...]
@dataclass(frozen=True)
class SettingsRecord:
    raw: Mapping[str, object]
    version: str | None; log_interval_ms: int | None; channel: int | None; region: str | None
@dataclass(frozen=True)
class UnknownRecord:
    record_type: str | None
@dataclass(frozen=True)
class ParseError:
    reason: str
Parsed = RxRecord | TxRecord | SettingsRecord | UnknownRecord | ParseError

def parse_line(line: bytes) -> Parsed: ...                    # never raises

@dataclass(frozen=True)
class RxMetrics:
    loss_before_fec: float | None; loss_after_fec: float | None
    fec_recovered: int | None; errors: int | None; out_bitrate_bps: float | None
    interval_s: float; interval_assumed: bool

def resolve_interval(settings: SettingsRecord | None, default_ms: int) -> tuple[float, bool]: ...
def rx_metrics(rec: RxRecord, *, interval_s: float, interval_assumed: bool) -> RxMetrics: ...
def is_gap(prev_timestamp: float | None, timestamp: float | None, interval_s: float) -> bool: ...

class RxState(str, Enum):
    DISCONNECTED = "DISCONNECTED"; STALE = "STALE"; NO_SIGNAL = "NO SIGNAL"; NO_SESSION = "NO SESSION"
    ERRORS = "ERRORS"; NO_OUTPUT = "NO OUTPUT"; LOSS = "LOSS"; FEC_ACTIVE = "FEC ACTIVE"; OK = "OK"; UNKNOWN = "UNKNOWN"
class TxState(str, Enum):
    DISCONNECTED = "DISCONNECTED"; STALE = "STALE"; DROPPING = "DROPPING"; IDLE = "IDLE"; OK = "OK"; UNKNOWN = "UNKNOWN"

def rx_state(*, connected: bool, record: RxRecord | None, age_s: float | None,
             stale_after_s: float, metrics: RxMetrics | None) -> RxState: ...
def tx_state(*, connected: bool, record: TxRecord | None, age_s: float | None,
             stale_after_s: float) -> TxState: ...

@dataclass(frozen=True)
class AntennaView:
    adapter_index: int; antenna_index: int; remote_addr: int; entry: AntennaEntry
def antenna_views(rec: RxRecord) -> tuple[AntennaView, ...]: ...   # one per (adapter, antenna); highest pkt_recv wins
def best_antenna(views: Sequence[AntennaView]) -> AntennaView | None: ...
def linear_mean_db(values: Iterable[float]) -> float | None: ...   # mean in the linear domain
def channel_to_freq_mhz(channel: int) -> int | None: ...           # 1-13: 2407+5c; 14: 2484; 32-177: 5000+5c
```

Metric rules (PRD section 7): loss before FEC is `frags_lost / frags`, `None` when `frags` is 0 or absent. Loss after FEC is `lost / (out + lost)`, `None` when the sum is 0 or a key is absent. `errors` is `dec_err + bad`, `None` when both are absent. Bitrate is `out_bytes * 8 / interval_s`, `None` only when `out_bytes` is absent. `is_gap` is true only when both timestamps exist and the delta exceeds 1.5 intervals; a backward delta is false.

State rules (PRD 6.2), first match wins. `age_s` is the time since the last record for the stream, or since the connection opened if there is none yet.

| Order | RxState | Condition |
|---|---|---|
| 1 | DISCONNECTED | `connected` is false |
| 2 | STALE | `age_s` is `None` or exceeds `stale_after_s` |
| 3 | UNKNOWN | no record yet, or `all` absent |
| 4 | NO SIGNAL | `all` = 0 |
| 5 | NO SESSION | `session_reported` and `session` is `None` |
| 6 | ERRORS | `errors` > 0 and `out` = 0 |
| 7 | NO OUTPUT | `out` = 0 |
| 8 | LOSS | loss after FEC > 0 |
| 9 | FEC ACTIVE | loss after FEC = 0 and (`fec_rec` > 0 or loss before FEC > 0) |
| 10 | OK | `out` > 0 and loss after FEC = 0 |
| 11 | UNKNOWN | anything else, including `out` absent |

TxState: DISCONNECTED and STALE as above; then DROPPING when `dropped` > 0; IDLE when `injected` = 0; OK when `injected` > 0 and `dropped` = 0; UNKNOWN otherwise.

#### C.3 `wfb/history.py` (S7)

```python
class Series:
    def __init__(self, capacity: int) -> None: ...
    def append(self, t_mono: float, value: float | None) -> None: ...     # None draws a gap
    def window(self, now: float, window_s: float) -> tuple[tuple[float, ...], tuple[float | None, ...]]: ...
    def __len__(self) -> int: ...                                         # never exceeds capacity
@dataclass(frozen=True)
class WindowStats:
    current: float | None; minimum: float | None; maximum: float | None; average: float | None; count: int
def window_stats(series: Series, now: float, window_s: float, *, linear_db: bool = False) -> WindowStats: ...
class StreamHistory:
    MAX_SERIES = 64
    def __init__(self, capacity: int) -> None: ...
    def add(self, name: str, t_mono: float, value: float | None) -> bool: ...   # False when MAX_SERIES is reached
    def add_gap(self, t_mono: float) -> None: ...                               # None into every series
    def names(self) -> tuple[str, ...]: ...
    def series(self, name: str) -> Series | None: ...
def capacity_for(max_window_s: float, interval_s: float) -> int: ...            # clamped to 64..20000
```

`window` returns x as seconds relative to `now` (zero or negative), oldest first.

#### C.4 `wfb/client.py` (S6)

```python
@dataclass(frozen=True)
class Connected:
    t_mono: float; t_utc: float
@dataclass(frozen=True)
class Disconnected:
    t_mono: float; t_utc: float; reason: str
@dataclass(frozen=True)
class Line:
    t_mono: float; t_utc: float; data: bytes            # one line without the delimiter
@dataclass(frozen=True)
class Overflow:
    t_mono: float; t_utc: float; discarded: int
ClientEvent = Connected | Disconnected | Line | Overflow

class LineFramer:
    def __init__(self, max_line_bytes: int) -> None: ...
    def feed(self, data: bytes) -> list[bytes | int]: ...     # bytes: a line; int: bytes discarded by an overflow

class StatsClient:
    def __init__(self, host: str, port: int, *, clock: Clock, max_line_bytes: int = 1_048_576,
                 reconnect_max_s: float = 2.0, connect_timeout_s: float = 1.0,
                 connect: Callable[[tuple[str, int], float], socket.socket] | None = None) -> None: ...
    @property
    def connected(self) -> bool: ...
    def poll(self, timeout_s: float = 0.1) -> list[ClientEvent]: ...
    def close(self) -> None: ...
```

`poll` does one bounded step: a connect attempt when one is due (blocking at most `connect_timeout_s`), otherwise a receive wait of at most `timeout_s`. It never raises for network errors and never sends a byte. Reconnect delay starts at 0.25 s, doubles, and is capped at `reconnect_max_s`.

#### C.5 `recorder.py` (S5; extended by S20)

```python
SETTINGS_ALLOWLIST: tuple[str, ...] = (
    "type", "settings.common.version", "settings.common.log_interval",
    "settings.common.wifi_channel", "settings.common.wifi_region",
    "settings.*.fec_k", "settings.*.fec_n", "settings.*.fec_type", "settings.*.fec_timeout", "settings.*.fec_delay")
def redact_settings(raw: Mapping[str, object]) -> dict[str, object]: ...

class SessionRecorder:
    def __init__(self, directory: Path, *, clock: Clock) -> None: ...   # creates directory/sessions/session-<UTC>.jsonl
    @property
    def path(self) -> Path: ...
    @property
    def started_utc(self) -> float: ...
    def write_raw(self, t_utc: float, kind: Literal["rx", "tx"], line: bytes) -> None: ...
    def write_settings(self, t_utc: float, raw: Mapping[str, object]) -> None: ...
    def write_event(self, t_utc: float, event: str, **fields: object) -> None: ...
    def write_marker(self, t_utc: float, number: int, note: str | None) -> None: ...
    def write_check(self, t_utc: float, check_id: str, value: bool) -> None: ...
    def close(self) -> None: ...

@dataclass(frozen=True)
class SessionFile:
    path: Path; started_utc: float | None; size_bytes: int
@dataclass(frozen=True)
class ExportResult:
    out_path: Path; rows: int; markers: int; skipped_lines: int
def list_sessions(directory: Path) -> tuple[SessionFile, ...]: ...      # newest first
def export_csv(session: Path, out: Path, *, default_interval_ms: int) -> ExportResult: ...
```

File format: one JSON object per line, `{"t": <utc>, "kind": <kind>, "data": <object>}`. Kinds in M1: `rx`, `tx` (data is the record as received), `settings` (redacted), `event` (`session_start`, `connected`, `disconnected`, `parse_error`, `overflow`, `session_end`), `marker` (`number`, `note`; a note set later is a second marker line with the same number), `check`. S20 adds `mavlink` and `armed`. The file is opened in append mode and flushed after every line except `mavlink` lines, which are flushed at most once per second.

`redact_settings`: a leaf whose dotted path matches the allowlist (`*` matches one section name) is kept. Every other leaf is replaced by its type name (`"str"`, `"int"`, `"list"`, ...). Dictionaries are walked; lists are not walked and become `"list"`. Key names are kept.

The recorder never writes a hostname, a user name, or a path.

CSV export: the session file is replayed through `parse_line` and `rx_metrics`. One row per `rx` and `tx` record, marker, and event. The first line is the comment `# statistics are per interval (about 1 s); an event shorter than one interval may leave no trace`. Columns, in order: `t_utc, iso_utc, kind, stream, record_state, all, out, lost, fec_rec, frags, frags_lost, loss_before_fec_pct, loss_after_fec_pct, errors, out_bitrate_bps, best_rssi_dbm, best_snr_db, marker_number, marker_note, event`. `record_state` is `rx_state` or `tx_state` with `connected=True, age_s=0`. An empty cell means no value. A marker whose note was set later is exported once, with the note.

#### C.6 `system/` (S4)

```python
# system/readers.py
@dataclass(frozen=True)
class CommandResult:
    returncode: int; stdout: str
class Readers(Protocol):
    def run(self, argv: tuple[str, ...]) -> CommandResult | None: ...     # None: not installed, timed out, or failed to start
    def read_text(self, path: str) -> str | None: ...
    def list_dir(self, path: str) -> tuple[str, ...] | None: ...
    def read_link(self, path: str) -> str | None: ...
    def disk_free_mb(self, path: str) -> float | None: ...
    def kernel_release(self) -> str | None: ...
class SystemReaders:                                                       # the only place that uses subprocess
    def __init__(self, *, timeout_s: float = 2.0) -> None: ...
def is_allowed_command(argv: tuple[str, ...]) -> bool: ...

# system/checks.py
class Status(str, Enum):
    PASS = "PASS"; WARN = "WARN"; FAIL = "FAIL"; UNKNOWN = "UNKNOWN"
@dataclass(frozen=True)
class CheckResult:
    check_id: str; label: str; status: Status; value: str; detail: str; ran_mono: float; ran_utc: float
@dataclass(frozen=True)
class LinkFacts:
    last_record_age_s: float | None; wfb_version: str | None
CHECK_IDS: tuple[str, ...] = ("kernel", "worker_service", "services_enabled", "adapter", "network_manager",
                              "mode_channel", "power_index", "stats_api", "wfb_version", "battery", "disk", "sleep")
def run_checks(cfg: Config, readers: Readers, clock: Clock, *, link: LinkFacts, data_path: str) -> tuple[CheckResult, ...]: ...
```

Allowed commands, exact shapes: `systemctl is-active <unit>`, `systemctl is-enabled <unit>`, `nmcli -t -f DEVICE,STATE device status`, `iw dev <interface> info`. `<unit>` must match `[A-Za-z0-9@._-]+`; `<interface>` must match `[a-z0-9]+`. `SystemReaders.run` raises `ValueError` for anything else, runs without a shell, and with a timeout.

#### C.7 `monitor.py` and `engine.py` (S8; extended by S20)

```python
# monitor.py
@dataclass(frozen=True)
class Marker:
    number: int; t_mono: float; t_utc: float; note: str | None
@dataclass(frozen=True)
class StreamView:
    stream_id: str; kind: Literal["rx", "tx"]; state: str; age_s: float | None
    rx: RxRecord | None; tx: TxRecord | None; metrics: RxMetrics | None
    antennas: tuple[AntennaView, ...]; best: AntennaView | None
@dataclass(frozen=True)
class PlotData:
    window_s: float; data_seq: int
    series: Mapping[str, tuple[tuple[float, ...], tuple[float | None, ...]]]
    stats: Mapping[str, WindowStats]
    markers: tuple[tuple[float, int], ...]            # (x relative to now, marker number)
@dataclass(frozen=True)
class LinkSnapshot:
    seq: int; t_mono: float; t_utc: float
    connected: bool; primary_id: str; primary: StreamView | None; streams: tuple[StreamView, ...]
    wfb_version: str | None; channel: int | None; region: str | None
    freq_mhz: int | None; bw_mhz: int | None; mcs: int | None; channel_mismatch: bool
    interval_s: float; interval_assumed: bool
    last_record_age_s: float | None
    markers: tuple[Marker, ...]; plots: PlotData
    recording: bool; rec_elapsed_s: float | None; rec_file: str | None      # file name only, no directory
    parse_errors: int
class LinkMonitor:
    def __init__(self, cfg: Config, *, clock: Clock, recorder: SessionRecorder | None) -> None: ...
    def handle(self, event: ClientEvent) -> None: ...
    def tick(self) -> LinkSnapshot: ...
    def mark(self) -> Marker: ...
    def set_note(self, number: int, note: str) -> None: ...
    def set_window(self, minutes: int) -> None: ...

# engine.py
@dataclass(frozen=True)
class CheckView:
    result: CheckResult; age_s: float; stale: bool
@dataclass(frozen=True)
class EngineSnapshot:
    link: LinkSnapshot
    preflight: tuple[CheckView, ...]; preflight_active: bool
    manual: Mapping[str, bool]                  # {"antennas": False}; resets each session
    host: str                                   # display only; never logged
    telemetry: object | None = None             # S20 narrows this to TelemetrySnapshot | None

@dataclass(frozen=True)
class Mark: ...
@dataclass(frozen=True)
class SetNote:
    number: int; note: str
@dataclass(frozen=True)
class SetWindow:
    minutes: int
@dataclass(frozen=True)
class SetPreflightActive:
    active: bool
@dataclass(frozen=True)
class SetManual:
    check_id: str; value: bool
Command = Mark | SetNote | SetWindow | SetPreflightActive | SetManual

class Engine:
    def __init__(self, cfg: Config, *, clock: Clock, client: StatsClient, recorder: SessionRecorder | None,
                 readers: Readers) -> None: ...
    def post(self, command: Command) -> None: ...             # thread-safe
    def step(self, timeout_s: float = 0.1) -> EngineSnapshot: ...
    def close(self) -> None: ...
def build_engine(cfg: Config, *, clock: Clock | None = None, record: bool = True) -> Engine: ...
```

Series names in `PlotData.series` and `.stats`, all for the primary stream: `loss_before`, `loss_after` (percent), `fec_rec` (count), `bitrate` (bit/s), `best_rssi`, `best_snr`, and per antenna `rssi:<adapter>:<antenna>`, `snr:<adapter>:<antenna>`. Stats for RSSI and SNR names use `linear_db=True`.

`PlotData` is rebuilt only when a record for the primary stream arrives, a marker is added, or the window changes; otherwise the previous object is reused and `data_seq` is unchanged. Plots redraw on a `data_seq` change only (N-5).

`Engine.step` drains posted commands, calls `client.poll(timeout_s)`, feeds the monitor, starts a preflight run on one background worker thread when preflight is active and `rerun_interval_s` has passed and no run is in flight, collects a finished run, and returns a snapshot. It never blocks on a subprocess. `CheckView.stale` is true when `age_s` exceeds `preflight.stale_after_s`. A caller that loops on `step` with the default timeout meets the four-evaluations-per-second rule.

### Ref D: GUI API (package `gcspanel_app`)

Every color, font, and size comes from `theme.py`. Pages and widgets never call the core except to read snapshot types. Nothing in the GUI opens a socket, a subprocess, or a file.

```python
# theme.py (S9)
@dataclass(frozen=True)
class StateStyle:
    text: str; shape: str; color: str; dim: bool        # shape: "circle", "triangle", "square", "cross", "dash", "ring"
def state_style(state: str) -> StateStyle: ...          # every RxState, TxState, Status, and ArmedState value; unknown text maps to the UNKNOWN style
TOUCH_PX: int                                           # 48
def apply_theme(app: QApplication) -> None: ...
def series_pen(index: int) -> SeriesStyle: ...          # color plus a distinct dash pattern per index

# widgets/ (S9)
class TouchButton(QPushButton): ...                     # minimum size TOUCH_PX in both directions
class StateBadge(QWidget):
    def set_state(self, state: str, detail: str = "") -> None: ...
class Tile(QFrame):
    def __init__(self, title: str, unit: str = "") -> None: ...
    def set_value(self, text: str, *, dim: bool = False) -> None: ...
    def set_lines(self, lines: Sequence[str]) -> None: ...
class BarMeter(QWidget):
    def __init__(self, minimum: float, maximum: float) -> None: ...
    def set_value(self, value: float | None) -> None: ...
class Pager(QWidget):                                    # Prev, "n / m", Next; no scrolling anywhere
    pageChanged = Signal(int)
    def set_page_count(self, count: int) -> None: ...
class PlotPanel(QWidget):                                # the only module that imports pyqtgraph
    def __init__(self, title: str, y_label: str) -> None: ...
    def set_series(self, name: str, x: Sequence[float], y: Sequence[float | None], *, label: str,
                   style_index: int, right_axis: bool = False) -> None: ...
    def remove_missing(self, keep: Collection[str]) -> None: ...
    def set_markers(self, markers: Sequence[tuple[float, int]]) -> None: ...
    def set_window(self, seconds: float) -> None: ...     # x range is -seconds..0
    def set_y_range(self, low: float, high: float) -> None: ...
    def set_y_auto(self, floor_high: float) -> None: ...  # auto-range, never below 0..floor_high
    def link_x(self, other: "PlotPanel") -> None: ...
    def series_names(self) -> tuple[str, ...]: ...        # for tests
    def marker_numbers(self) -> tuple[int, ...]: ...      # for tests

# session.py (S11)
class Session(QObject):
    snapshot = Signal(object)                             # EngineSnapshot, emitted on the GUI thread
    exportFinished = Signal(object)                       # ExportResult or an error string
    def __init__(self, engine: Engine, cfg: Config, *, threaded: bool = True) -> None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...                           # joins the worker and closes the engine
    def pump(self) -> None: ...                           # threaded=False only: one engine step, emit
    def mark(self) -> None: ...
    def set_note(self, number: int, note: str) -> None: ...
    def set_window(self, minutes: int) -> None: ...
    def set_preflight_active(self, active: bool) -> None: ...
    def set_manual(self, check_id: str, value: bool) -> None: ...
    def request_export(self, session: Path | None) -> None: ...   # None: current session; runs on the worker
    def sessions(self) -> tuple[SessionFile, ...]: ...

# pages (S12, S13, S19): each is a QWidget with these members
class LinkPage(QWidget):
    markRequested = Signal(); noteChosen = Signal(int, str); windowChanged = Signal(int); exportRequested = Signal()
    def __init__(self, cfg: Config) -> None: ...
    def apply(self, snap: EngineSnapshot) -> None: ...
class PreflightPage(QWidget):
    manualToggled = Signal(str, bool); activeChanged = Signal(bool)   # active follows showEvent and hideEvent
    def __init__(self, cfg: Config) -> None: ...
    def apply(self, snap: EngineSnapshot) -> None: ...
class TelemetryPage(QWidget):
    def __init__(self, cfg: Config) -> None: ...
    def apply_telemetry(self, tel: TelemetrySnapshot | None) -> None: ...

# shell/ and app.py (S14; extended by S21)
@dataclass(frozen=True)
class PageSpec:
    title: str; widget: QWidget
class MainWindow(QMainWindow):
    def __init__(self, cfg: LoadedConfig, session: Session, pages: Sequence[PageSpec]) -> None: ...
    def apply(self, snap: EngineSnapshot) -> None: ...
def build_window(cfg: LoadedConfig, session: Session) -> MainWindow: ...   # app.py; creates pages and wires signals
def main(argv: Sequence[str] | None = None) -> int: ...                    # app.py
```

GUI test rules: `QT_QPA_PLATFORM=offscreen`, `pytest-qt`. Tests drive `Session(threaded=False)` with a `FakeClock` and `pump()`, or call `apply` with hand-built snapshots. No test sleeps longer than 0.2 s.

### Ref E: MAVLink (M2)

pymavlink is used as a parser only, dialect `pymavlink.dialects.v20.ardupilotmega`. [CONFIRMED in the planning container] `MAVLink(None).parse_buffer(data)` with `robust_parsing = True` returns several messages for one buffer that holds several frames.

```python
# mavlink/types.py (S10)
class ArmedState(str, Enum):
    ARMED = "ARMED"; DISARMED = "DISARMED"; UNKNOWN = "UNKNOWN"
@dataclass(frozen=True)
class LastKnown:
    state: ArmedState                    # UNKNOWN means never seen
    t_utc: float | None; store_error: bool = False
@dataclass(frozen=True)
class ArmedView:
    state: ArmedState; heartbeat_age_s: float | None
    last_known: LastKnown; last_known_age_s: float | None
@dataclass(frozen=True)
class MavMessage:
    t_mono: float; t_utc: float; sysid: int; compid: int; seq: int; msg_id: int; name: str
    fields: Mapping[str, object]         # JSON-safe: NaN and infinity become None, bytes become a hex string
@dataclass(frozen=True)
class InspectorRow:
    sysid: int; compid: int; name: str; msg_id: int; count: int; rate_hz: float; age_s: float
    fields: Mapping[str, object]
@dataclass(frozen=True)
class SourceStats:
    sysid: int; compid: int; role: Literal["vehicle", "radio", "other"]
    received: int; gap_events: int; gap_messages: int
@dataclass(frozen=True)
class RadioStatusView:
    rssi_dbm: int | None; remrssi_dbm: int | None; noise_dbm: int | None
    link_lost: bool; link_jammed: bool; rxerrors: int; fixed: int; age_s: float
@dataclass(frozen=True)
class InspectorSnapshot:
    rows: tuple[InspectorRow, ...]; sources: tuple[SourceStats, ...]; log: tuple[MavMessage, ...]
    radio: RadioStatusView | None; bad_bytes: int; dropped_rows: int
@dataclass(frozen=True)
class TelemetrySnapshot:
    armed: ArmedView; inspector: InspectorSnapshot
    listener_ok: bool; listener_detail: str; datagrams: int

# mavlink/decoder.py (S10)
class MavDecoder:
    def feed(self, data: bytes, *, t_mono: float, t_utc: float) -> list[MavMessage]: ...   # never raises
    @property
    def bad_bytes(self) -> int: ...
def decode_radio_status(fields: Mapping[str, object], *, age_s: float) -> RadioStatusView: ...

# mavlink/inspector.py (S10)
class Inspector:
    def __init__(self, cfg: MavlinkConfig) -> None: ...
    def add(self, msg: MavMessage) -> None: ...
    def snapshot(self, now_mono: float, *, bad_bytes: int = 0) -> InspectorSnapshot: ...

# mavlink/armed.py (S16)
class LastKnownStore:
    def __init__(self, path: Path) -> None: ...
    def load(self) -> LastKnown: ...
    def save(self, state: ArmedState, t_utc: float) -> None: ...     # atomic: temporary file, then os.replace
class ArmedTracker:
    def __init__(self, cfg: MavlinkConfig, *, store: LastKnownStore | None) -> None: ...
    def on_message(self, msg: MavMessage) -> bool: ...               # True when the armed state changed
    def view(self, now_mono: float, now_utc: float) -> ArmedView: ...

# mavlink/listener.py (S18)
@dataclass(frozen=True)
class Datagram:
    t_mono: float; t_utc: float; data: bytes
class MavListener:
    def __init__(self, host: str, port: int, *, clock: Clock) -> None: ...   # ValueError unless host is loopback
    @property
    def ok(self) -> bool: ...
    @property
    def detail(self) -> str: ...
    def poll(self) -> list[Datagram]: ...                # non-blocking drain; retries a failed bind every 2 s
    def close(self) -> None: ...
```

Rules:

1. Armed state comes only from `HEARTBEAT` messages whose source is `(vehicle_sysid, vehicle_compid)`. ARMED when `base_mode & 128`, else DISARMED. Heartbeats from any other source are ignored for armed state.
2. The state is UNKNOWN before the first vehicle heartbeat and when the newest one is older than `heartbeat_timeout_s`. A heartbeat exactly at the timeout is still current.
3. Sequence gaps are per `(sysid, compid)`: `missing = (seq - previous - 1) mod 256`. A nonzero `missing` is one gap event of `missing` messages. The first message from a source sets the baseline. The radio source `(radio_sysid, radio_compid)` has role `radio` and is never added to vehicle totals.
4. Injected `RADIO_STATUS` [SOURCE, research file 1.2 item 14]: `rssi`, `remrssi`, and `noise` are unsigned bytes read as two's-complement dBm, and -128 becomes `None`. `remnoise` is flags: bit 0 link lost, bit 1 link jammed. `rxerrors` and `fixed` are counts. `txbuf` is ignored.
5. Rate is the message count in the last 5 s divided by 5, or by the time since the first message if shorter (minimum 1 s).
6. The panel never sends MAVLink. No module under `src/gcspanel/mavlink` or `src/gcspanel_app` calls a socket send function. The listener binds one UDP socket on loopback and only receives.
7. Position field names for O4: `lat`, `lon`, `lng`, `latitude`, `longitude`, `alt`, `altitude`, `relative_alt`, `lat_int`, `lon_int`, `alt_ellipsoid`, `terrain_height`, `current_height`, and every field of `HOME_POSITION`, `GPS_GLOBAL_ORIGIN`, and `SET_HOME_POSITION`.

## 4. Requirement coverage

| Requirement | Slices |
|---|---|
| F-101, F-102 | S6, S2 |
| F-103, F-104, F-105, F-106 | S2, S8 |
| F-107, F-118 | S7, S8, S9, S12 |
| F-108, F-109, F-119 | S8, S12 |
| F-110, F-111, F-112 | S5, S8, S14 (export dialog), S15 |
| F-113 | S4, S8, S13 |
| F-114 | S1 |
| F-115 | S15 |
| F-116 | S3 |
| F-117, F-121 | S14 |
| F-120 | S1 (rule tests), every slice |
| F-122 | S1 (check script), S23 (workflow) |
| F-201, F-209 | S18 |
| F-202, F-203, F-204, F-206 | S10, S19 |
| F-205 | S16, S20, S21 |
| F-207 | S20 |
| F-208 | S1 (rule test), S18 |
| A1 | S2, S3, S6 |
| A2, A3 | S6, S8, S14 |
| A4 | S17 (tool), orchestrator (run), final integration (record) |
| A5, A6 | S1, final integration |

## 5. Slices

### S1: Foundation, configuration, check script

- Goal: create the project skeleton, the complete configuration for M1 and M2, the single check entry point, and the repository-rule tests that every later slice must keep green.
- Read first: Ref A, Ref C.1.
- Files (create): `pyproject.toml`, `uv.lock`, `tools/check.sh`, `tools/scan_private.py`, `src/gcspanel/__init__.py`, `src/gcspanel/clock.py`, `src/gcspanel/config.py`, `src/gcspanel/defaults.toml`, `src/gcspanel/cli.py` (stub: `main()` prints the version and returns 0), `src/gcspanel_app/__init__.py`, `src/gcspanel_app/app.py` (stub `main()`), `tests/conftest.py`, `tests/gui/conftest.py`, `tests/core/test_clock.py`, `tests/core/test_config.py`, `tests/core/test_repo_rules.py`, `tests/core/test_scan_private.py`, `tests/gui/test_plot_smoke.py`. Modify: `README.md`, `.gitignore` (add `.venv-core/`, `exports/`), and, only if the commands differ from the list in `CLAUDE.md`, the "Project commands" list and `FULL_SUITE` in `.claude/hooks/guard-full-suite.sh`.
- Interfaces exposed: Ref C.1; the commands below.
  - `pyproject.toml`: hatchling, `src` layout, `requires-python = "==3.12.*"`, `defaults.toml` shipped as package data. Runtime dependency: `pymavlink`. Dependency groups: `dev` (ruff, mypy, pytest) and `gui` (`PySide6-Essentials==6.12.*`, `pyqtgraph`, `pytest-qt`); both are default groups. Scripts: `gcspanel = "gcspanel.cli:main"`, `gcspanel-gui = "gcspanel_app.app:main"`. Pytest: `--import-mode=importlib`, `testpaths = ["tests"]`. Mypy: strict, with missing-import overrides for `pymavlink.*` and `pyqtgraph.*`. Ruff: a banned-import rule that forbids `PySide6`, `pyqtgraph`, and `gcspanel_app` under `src/gcspanel` and `tests/core`.
  - `tools/check.sh <stage>...`: stages `scan`, `lint`, `types-core`, `test-core`, `types-gui`, `test-gui`; groups `core` (the first four), `gui` (the last two), `all`. No argument means `all`. The script sets `QT_QPA_PLATFORM=offscreen` for GUI stages, stops at the first failing stage, and prints one line per stage. `types-core` checks `src/gcspanel tests/core tools`; `types-gui` checks `src/gcspanel_app tests/gui`.
  - `tools/scan_private.py [paths]`: scans tracked files (`git ls-files`) and exits 1 with `file:line: rule` lines on a hit. Rules: IPv4 in private, link-local, or carrier-grade ranges; a MAC address; `wlx` followed by 12 hex digits; a PEM private-key header; a path under `/home/` or `/Users/` followed by a name; and each line of an optional untracked `.denylist.local`. Loopback addresses pass. Binary files are skipped by content sniffing, and image files are listed in a notice line (they need a human look).
- Depends on: none. Wave: 1. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/test_clock.py tests/core/test_config.py tests/core/test_repo_rules.py tests/core/test_scan_private.py tests/gui/test_plot_smoke.py -q`
- Contract tests: `tests/core/test_config.py`, `tests/core/test_repo_rules.py`.
  - `test_config.py`: every default in the Ref C.1 table; load order; unknown key and wrong type give a warning and the default; `validation_status` reports `ground_controls` and `air_unit` locked with tracked defaults (F-501); `data_dir` honors the environment mapping.
  - `test_repo_rules.py`, by AST scan of `src/`, written so that it passes on an empty tree and constrains every later slice:
    1. `subprocess`, `os.system`, and `os.popen` appear only in `src/gcspanel/system/readers.py`.
    2. `bind` and `listen` calls appear only under `src/gcspanel/sim/` and in `src/gcspanel/mavlink/listener.py`.
    3. `send`, `sendall`, and `sendto` calls appear only under `src/gcspanel/sim/`.
    4. Write-mode `open`, `Path.write_text`, `Path.write_bytes`, `os.replace`, `os.remove`, and `shutil` appear only in `src/gcspanel/recorder.py`, `src/gcspanel/mavlink/armed.py`, and under `src/gcspanel/sim/`.
    5. Import probe: a subprocess with an import hook that raises for `PySide6`, `shiboken6`, and `pyqtgraph` imports every module under `src/gcspanel`.
    6. Nothing under `src/gcspanel_app` imports `socket`, `subprocess`, or `pymavlink`.
  - `tests/gui/test_plot_smoke.py`: closes G3 for the build container. A pyqtgraph `PlotWidget` under offscreen PySide6 plots a series containing NaN with `connect="finite"` and renders to a non-empty image.
- Acceptance:
  - `uv sync --locked` succeeds; `uv run gcspanel` exits 0.
  - `uv run pytest <test targets> -q` passes.
  - `tools/check.sh scan lint types-core types-gui` exits 0.
  - `UV_PROJECT_ENVIRONMENT=.venv-core uv sync --locked --no-group gui` followed by `UV_PROJECT_ENVIRONMENT=.venv-core uv run --no-sync pytest tests/core/test_repo_rules.py -q` passes with PySide6 absent. If the group flags differ in the installed uv, use the equivalent and record the exact commands in `README.md`.
  - `README.md` states: what the panel is, the install and check commands, "tested against simulator" status, and where local configuration goes. No site values.
- Out of scope: any module not listed; the CI workflow file (S23).

### S2: WFB model

- Goal: typed records, tolerant parsing, metrics, stream state, and antenna rules, exactly as Ref C.2.
- Read first: Ref A, Ref B, Ref C.2.
- Files (create): `src/gcspanel/wfb/__init__.py`, `src/gcspanel/wfb/model.py`, `tests/core/wfb/test_model.py`, `tests/core/wfb/test_model_contract.py`.
- Interfaces exposed: Ref C.2. Consumed: none.
- Depends on: S1. Wave: 2. Model: opus. Review tier: R2 (shared contract; every later core slice consumes it).
- Test targets: `uv run pytest tests/core/wfb/test_model.py tests/core/wfb/test_model_contract.py -q`
- Contract tests: `tests/core/wfb/test_model_contract.py`: one literal 26.11 `rx`, `tx`, and `settings` line and one 25.01 `rx` line (written by hand from Ref B, not produced by any simulator) with every parsed attribute asserted; every row of both state tables in order, each with a case where an earlier row also matches (precedence).
- Tests in `test_model.py` (table-driven):
  - Parsing: unknown keys ignored; missing keys give `None`; non-object JSON, invalid UTF-8, invalid JSON, a pair that is not a two-element list, and a 64 kB line each give `ParseError` or a tolerant record, never an exception; unknown `type` gives `UnknownRecord`.
  - Counter trap 1: `frags` is expected, not received. A block case with known `fec_k`, `fec_n`, and lost fragments gives the stated loss before FEC.
  - Counter trap 2: a dead link (`all` = 0, `lost` = 0) gives loss after FEC `None` and state NO SIGNAL, never 0 % or OK.
  - Zero denominators; 25.01 key set gives loss before FEC `None` and never NO SESSION; `session: null` with packets gives NO SESSION.
  - Interval: from `settings`; default flagged as assumed; counter reset (totals drop) leaves metrics unchanged; a dropped record, a first record, and a backward timestamp do not change any rate; `is_gap` cases.
  - Antenna: id decoding including a nonzero remote address; several entries per antenna; empty list; SNR 0 excluded; `linear_mean_db` against a hand-computed value; best antenna ignores `pkt_recv` = 0.
  - `channel_to_freq_mhz(165) == 5825`.
- Acceptance: test targets pass; `uv run ruff check src/gcspanel/wfb tests/core/wfb && uv run mypy src/gcspanel/wfb tests/core/wfb` exit 0.
- Out of scope: sockets, files, history, any import from `sim`.

### S3: WFB simulator

- Goal: a loopback statistics server and six deterministic scenarios, written from Ref B and not from the parser (risk K13).
- Read first: Ref A, Ref B.
- Files (create): `src/gcspanel/sim/__init__.py`, `src/gcspanel/sim/scenarios.py`, `src/gcspanel/sim/wfb_server.py`, `tests/core/sim/test_scenarios.py`, `tests/core/sim/test_wfb_server.py`.
- Interfaces exposed:

```python
# sim/scenarios.py
SCENARIOS: tuple[str, ...] = ("clean", "fec", "loss", "nosignal", "restart", "malformed")
@dataclass(frozen=True)
class Truth:                      # what the generator did, for tests of other slices
    stream_id: str; blocks: int; fec_k: int; fec_n: int
    fragments_lost: int; data_lost: int; fec_recovered: int; out_packets: int; link_dead: bool
@dataclass(frozen=True)
class Send:
    data: bytes; truth: Truth | None = None     # data may be a partial line
@dataclass(frozen=True)
class Wait:
    seconds: float
@dataclass(frozen=True)
class Restart:
    down_seconds: float                          # close every connection and the listener, then listen again
Step = Send | Wait | Restart
def settings_line(key_set: Literal["26.11", "25.01"] = "26.11", *, pad_bytes: int = 0) -> bytes: ...
def scenario(name: str, *, key_set: Literal["26.11", "25.01"] = "26.11", interval_s: float = 1.0,
             start_utc: float = 1_800_000_000.0, cycles: int | None = None) -> Iterator[Step]: ...

# sim/wfb_server.py
REFUSED_PORTS: frozenset[int] = frozenset({8002, 8003, 8102, 8103})
class SimServer:
    def __init__(self, port: int, steps: Iterator[Step], *, key_set: Literal["26.11", "25.01"] = "26.11",
                 sleep: Callable[[float], None] = time.sleep, speed: float = 1.0) -> None: ...   # ValueError for a refused port
    @property
    def port(self) -> int: ...                   # port 0 picks a free port, for tests
    def start(self) -> None: ...                 # background thread; binds 127.0.0.1 only
    def stop(self) -> None: ...
```

- Scenario content: streams `video rx`, `mavlink rx`, `tunnel rx`, `mavlink tx`, `tunnel tx`, not synchronized (offset timestamps). Two antennas on adapter 0. Counters are derived from `Truth` by the rules in Ref B (items 4 and 5), with totals accumulating and resetting on `Restart`. `clean`: no loss. `fec`: fragments lost, all recovered. `loss`: data lost after FEC. `nosignal`: `all` = 0 and an empty antenna list on receive streams. `restart`: clean, a `Restart`, clean again. `malformed`: clean records interleaved with a line split across two sends, invalid JSON, a JSON array, invalid UTF-8, an unknown record type, an unknown key, and one valid record padded to 64 kB. `cycles=None` repeats forever. The `settings` line is sent to each new connection by the server; with `pad_bytes` it exceeds 5 kB. All values are synthetic; the interface name is `sim0`.
- Depends on: S1. Wave: 2. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/sim/test_scenarios.py tests/core/sim/test_wfb_server.py -q`
- Contract tests: none (consumers test through their own slices).
- Tests: every scenario yields valid JSON lines except the deliberate malformed ones; counters match `Truth` by the Ref B rules, checked with arithmetic written in the test and not imported from `gcspanel.wfb`; 25.01 key set has no `frags`; server binds loopback only (`getsockname`), refuses each refused port, sends `settings` first, serves two clients, and survives a client that disconnects; `Restart` closes and reopens; tests use `speed` or an injected `sleep` and port 0, with no real waits above 0.2 s.
- Acceptance: test targets pass; lint and types pass for `src/gcspanel/sim tests/core/sim`; `tests/core/test_repo_rules.py` passes.
- Out of scope: `cli.py`, the MAVLink sender (S18), any import from `gcspanel.wfb`.

### S4: System checks

- Goal: the read-only preflight checks of PRD 6.3 behind injectable readers.
- Read first: Ref A, Ref C.1 (`preflight` keys), Ref C.6.
- Files (create): `src/gcspanel/system/__init__.py`, `src/gcspanel/system/readers.py`, `src/gcspanel/system/checks.py`, `tests/core/system/test_readers.py`, `tests/core/system/test_checks.py`.
- Interfaces exposed: Ref C.6. Consumed: `Config`, `Clock`.
- Check rules. A reader that returns `None` always gives UNKNOWN for that check.

| `check_id` | PASS | Otherwise |
|---|---|---|
| `kernel` | release equals `expected_kernel` | FAIL on mismatch; UNKNOWN when `expected_kernel` is empty |
| `worker_service` | `systemctl is-active` prints `active` | FAIL |
| `services_enabled` | both units print `enabled` | FAIL; value lists each unit |
| `adapter` | exactly one interface matches `interface_glob` and its `device/driver` link ends in `driver` | FAIL with the count; the value is the count and driver, never the interface name |
| `network_manager` | the adapter's `nmcli` state is `unmanaged` | FAIL; UNKNOWN if `nmcli` is absent or there is no single adapter |
| `mode_channel` | `iw` reports `type monitor` and the configured channel | FAIL; value `monitor, ch 165` |
| `power_index` | value shown | WARN if 0; UNKNOWN if unreadable |
| `stats_api` | `last_record_age_s` is at most 3 s | FAIL; UNKNOWN if `None` |
| `wfb_version` | equals `expected_version` | WARN on mismatch; PASS with the value when `expected_version` is empty; UNKNOWN if `None` |
| `battery` | percent shown | WARN below threshold; UNKNOWN with no `BAT*` supply |
| `disk` | free megabytes shown | WARN below threshold |
| `sleep` | automatic suspend is off | WARN if on; UNKNOWN if the setting or its file is absent |

  The `sleep` check reads `~/.config/powerdevilrc` through `read_text` (group path `AC`, `SuspendAndShutdown`, key `AutoSuspendAction`, 0 meaning off). This layout is [PROPOSED] and unverified (gap G14); an absent key is UNKNOWN, never PASS. The home directory is taken from an argument or the environment, not hard-coded, and is not included in the result text.
- Depends on: S1. Wave: 2. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/system/test_readers.py tests/core/system/test_checks.py -q`
- Contract tests: none.
- Tests: each check with fake readers for pass, fail or warn, and cannot-run (UNKNOWN); results carry `ran_mono` and `ran_utc` from the clock; no result text contains an interface name; `is_allowed_command` accepts the four shapes and rejects extra arguments, other programs, shell metacharacters, and path arguments; `SystemReaders.run` raises for a disallowed command and returns `None` for a missing program (`shutil.which` is monkeypatched to find nothing) and for a timeout; no test runs a real system command.
- Acceptance: test targets pass; lint and types pass for `src/gcspanel/system tests/core/system`; `tests/core/test_repo_rules.py` passes.
- Out of scope: scheduling and staleness of results (S8); the manual antenna tick (S8, S13).

### S5: Recorder and export

- Goal: the JSONL session log with the settings allowlist, and the CSV export.
- Read first: Ref A, Ref B (item 9), Ref C.2, Ref C.5.
- Files (create): `src/gcspanel/recorder.py`, `tests/core/test_recorder.py`, `tests/core/fixtures/session_small.jsonl` (hand-written, synthetic).
- Interfaces exposed: Ref C.5. Consumed: `parse_line`, `rx_metrics`, `resolve_interval`, `rx_state`, `tx_state`, `antenna_views`, `best_antenna` from S2.
- Depends on: S2. Wave: 3. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/test_recorder.py -q`
- Contract tests: none.
- Tests: round trip of every kind; file name is UTC and unique when two sessions start in the same second; allowlist keeps exactly the listed paths and replaces a secret-like unknown key (`"keypair": "/x/y.key"`), a list of interface names, and a nested unknown section by type names; the written file contains none of the replaced values; each line is on disk after the call returns (read through a second handle, no `close`); a truncated last line is skipped by `export_csv` and counted in `skipped_lines`; CSV for the fixture equals the values computed with the model functions; an empty cell, not 0, for no value; a marker with a later note exports once with the note; `list_sessions` order.
- Acceptance: test targets pass; lint and types pass for the two source paths; `tests/core/test_repo_rules.py` passes.
- Out of scope: MAVLink kinds (S20); any GUI code.

### S6: Statistics client

- Goal: the reconnecting TCP client with line framing, as Ref C.4.
- Read first: Ref A, Ref B (transport paragraph), Ref C.4, and the S3 interface block.
- Files (create): `src/gcspanel/wfb/client.py`, `tests/core/wfb/test_client.py`.
- Interfaces exposed: Ref C.4. Consumed: `SimServer`, `scenario` (tests only), `parse_line` (tests only), `Clock`.
- Depends on: S2, S3. Wave: 3. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/wfb/test_client.py -q`
- Contract tests: none.
- Tests: `LineFramer` with a line split over three feeds, several lines in one feed, a 5 kB line, a 64 kB line, and an overflow that discards up to the next delimiter and then recovers; every scenario end to end over loopback against `SimServer` (port 0, fast `speed`), with each received valid line parsing without `ParseError` and the malformed scenario producing parse errors but no exception; `Connected` then lines; server stop gives `Disconnected`; reconnect after `Restart` within 5 s of fake-clock time and within the test's real-time budget; no connect attempt before the backoff is due; connection refused does not raise; the client sends nothing (the test server asserts zero received bytes); a silent server produces no events and no disconnect.
- Acceptance: test targets pass; lint and types pass; `tests/core/test_repo_rules.py` passes.
- Out of scope: state and staleness (S2, S8); threads.

### S7: History buffers

- Goal: bounded ring buffers and window statistics, as Ref C.3.
- Read first: Ref A, Ref C.3.
- Files (create): `src/gcspanel/wfb/history.py`, `tests/core/wfb/test_history.py`.
- Interfaces exposed: Ref C.3. Consumed: `linear_mean_db` from S2.
- Depends on: S2. Wave: 3. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/wfb/test_history.py -q`
- Contract tests: none.
- Tests: capacity never exceeded after 10 times capacity appends; `window` returns only samples inside the window, oldest first, x relative to `now`; `None` samples are kept as gaps and excluded from statistics; `average` in the linear domain against a hand value; statistics of an empty or all-`None` window are all `None` with `count` 0; `MAX_SERIES` refusal; `add_gap` reaches every series; `capacity_for` clamps.
- Acceptance: test targets pass; lint and types pass.
- Out of scope: anything that knows about records or streams.

### S8: Monitor and engine

- Goal: the one Qt-free path that both the CLI and the GUI use: events in, snapshots out, recording and preflight scheduling inside.
- Read first: Ref A, Ref C.1 to C.7.
- Files (create): `src/gcspanel/monitor.py`, `src/gcspanel/engine.py`, `tests/core/test_monitor.py`, `tests/core/test_engine.py`, `tests/core/test_engine_contract.py`.
- Interfaces exposed: Ref C.7. Consumed: S2, S4, S5, S6, S7 interfaces; `SimServer` in tests.
- Behavior:
  - Streams are discovered from record ids. The primary stream is `cfg.wfb.primary_stream`. Before its first record, its view is built with `record=None` and age since connect.
  - On `Connected`: event to the recorder. On a `settings` record: store version, interval, channel, region; write through `write_settings`. On `rx` or `tx`: write raw, update the stream, and for `rx` streams append to that stream's history (a gap first when `is_gap`). On `ParseError` and `Overflow`: count and log an event. On `Disconnected`: event; every stream becomes DISCONNECTED; history gets a gap.
  - `freq_mhz`, `bw_mhz`, and `mcs` come from the primary stream's best antenna entry. `channel_mismatch` is true when both the settings channel and the frequency exist and `channel_to_freq_mhz(channel)` differs.
  - Markers are numbered from 1 per session, kept in a bounded list of 1000, written to the recorder, and drawn from `t_mono`.
  - History capacity is `capacity_for(max(windows) * 60, interval_s)`, rebuilt once if the interval from `settings` differs from the assumed one.
  - `build_engine` creates the data directory, the recorder (when `record`), `SystemReaders`, and the client from configuration. `host` is `platform.node()`.
  - The manual check `antennas` starts false each session; a change is written with `write_check`.
- Depends on: S4, S5, S6, S7. Wave: 4. Model: opus. Review tier: R2 (shared contract for S11 to S15, S20).
- Test targets: `uv run pytest tests/core/test_monitor.py tests/core/test_engine.py tests/core/test_engine_contract.py -q`
- Contract tests: `tests/core/test_engine_contract.py`: an engine built with a fake client (scripted event lists), `FakeClock`, fake readers, and no recorder returns an `EngineSnapshot` whose fields and types match Ref C.7, including the series names; `telemetry` is `None`; posting each command changes the next snapshot as specified.
- Tests:
  - The three staleness cases (A3) with `FakeClock`: socket closed gives DISCONNECTED on the next step; socket open and silent gives STALE once age exceeds 3.0 s and not at 3.0 s; records with `all` = 0 give NO SIGNAL with loss `None`.
  - Restart (A2): through `SimServer` `restart`, no exception, no negative value in any series, reconnect within 5 s, totals reset has no effect.
  - Each scenario end to end over loopback: primary state sequence contains the expected state (`clean` OK, `fec` FEC ACTIVE, `loss` LOSS, `nosignal` NO SIGNAL).
  - `PlotData` identity is reused when nothing changed; `data_seq` increments on a primary record, a marker, and a window change; a timestamp gap inserts a `None` sample.
  - Channel mismatch flag; interval assumed flag; unsynchronized streams update independently.
  - Preflight: inactive means no run; active runs at the interval; a slow fake reader does not delay `step` beyond its timeout; a result older than the threshold is `stale`; only one run in flight.
  - Recorder integration with a temporary directory: the session file holds `session_start`, `connected`, redacted `settings`, raw records, the marker, the check tick, and does not contain the snapshot's `host` string.
- Acceptance: test targets pass; lint and types pass for the two source files and three test files; `tests/core/test_repo_rules.py` passes.
- Out of scope: `cli.py`; any MAVLink import; any formatting of values for display.

### S9: Theme and widgets

- Goal: the theme and the reusable touch widgets, including the plot adapter that hides pyqtgraph.
- Read first: Ref A, Ref D (theme and widgets parts), Ref C.1 (`ui`, `plots` keys).
- Files (create): `src/gcspanel_app/theme.py`, `src/gcspanel_app/widgets/__init__.py`, `src/gcspanel_app/widgets/buttons.py`, `src/gcspanel_app/widgets/badge.py`, `src/gcspanel_app/widgets/tile.py`, `src/gcspanel_app/widgets/meter.py`, `src/gcspanel_app/widgets/pager.py`, `src/gcspanel_app/widgets/plot.py`, `tests/gui/test_theme.py`, `tests/gui/widgets/test_widgets.py`, `tests/gui/widgets/test_plot.py`.
- Interfaces exposed: Ref D theme and widgets. `widgets/__init__.py` re-exports the six widget classes. Consumed: none from the core (state names are plain strings).
- Design rules: dark, high-contrast palette; body text at least 14 pt, tile values at least 28 pt; every state style has text and a shape, and two states never share a shape and color pair; series differ by dash pattern as well as color and carry a direct text label at the right edge; `PlotPanel` disables mouse and touch pan, zoom, and the context menu (no hover, no right-click); a `None` in y draws a gap, never a connecting line; markers are vertical lines with their number as a label; the right axis is used for `right_axis=True` series.
- Depends on: S1. Wave: 4. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/test_theme.py tests/gui/widgets -q`
- Contract tests: none.
- Tests: `state_style` returns a style for each of these texts, and the UNKNOWN style for an unlisted one: the ten RxState values, DROPPING, IDLE, PASS, WARN, FAIL, ARMED, DISARMED; no two share shape and color; `TouchButton` and `Pager` buttons have minimum size 48 x 48; `Tile`, `BarMeter`, and `StateBadge` show `None` as an em dash or "no value" text, never 0; `PlotPanel`: series added, updated, and removed; a y sequence with `None` produces two segments; `set_markers` gives `marker_numbers`; `link_x` makes two panels report the same x range after `set_window`; `set_y_auto(2.0)` never ranges below 0 to 2; no pyqtgraph import outside `widgets/plot.py` (grep test).
- Acceptance: test targets pass with `QT_QPA_PLATFORM=offscreen`; lint and types pass for `src/gcspanel_app/theme.py src/gcspanel_app/widgets tests/gui/test_theme.py tests/gui/widgets`.
- Out of scope: pages, shell, session; any import from `gcspanel` other than `gcspanel.config`.

### S10: MAVLink types, decoder, inspector (M2)

- Goal: the M2 data contract, the pymavlink wrapper, and the inspector model. Nothing in M1 imports these modules.
- Read first: Ref A, Ref C.1 (`mavlink` keys), Ref E.
- Files (create): `src/gcspanel/mavlink/__init__.py`, `src/gcspanel/mavlink/types.py`, `src/gcspanel/mavlink/decoder.py`, `src/gcspanel/mavlink/inspector.py`, `tests/core/mavlink/test_types_contract.py`, `tests/core/mavlink/test_decoder.py`, `tests/core/mavlink/test_inspector.py`.
- Interfaces exposed: Ref E `types.py`, `decoder.py`, `inspector.py`. Consumed: `MavlinkConfig`. `mavlink/__init__.py` stays empty and `types.py` does not import pymavlink, so the GUI can import the types without loading the parser.
- Depends on: S1. Wave: 4. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/mavlink/test_types_contract.py tests/core/mavlink/test_decoder.py tests/core/mavlink/test_inspector.py -q`
- Contract tests: `tests/core/mavlink/test_types_contract.py`: constructs every dataclass in `types.py` with the Ref E field names and checks the enum values.
- Tests (frames are built in the test with pymavlink's encoder, source system and component set explicitly, synthetic coordinates per section 1.3):
  - Decoder: one frame; three frames in one buffer; a frame split across two `feed` calls; garbage before a frame counts `bad_bytes` and still yields the frame; a MAVLink 1 frame; a NaN field becomes `None`; bytes fields become text; `fields` is JSON-serializable.
  - Inspector: one row per type per source; count and latest fields; rate per Ref E rule 5 with a `FakeClock`-style time argument; gap rules including wraparound from 255 to 0, a first message, and a duplicate sequence number (no negative count); the radio source has role `radio` and its gaps are not in vehicle totals; `max_rows` is enforced with `dropped_rows`; the log ring holds `log_ring` messages; `decode_radio_status` for 206 (-50 dBm), 128 (`None`), and `remnoise` 1, 2, 3.
- Acceptance: test targets pass; lint and types pass for `src/gcspanel/mavlink tests/core/mavlink`; `tests/core/test_repo_rules.py` passes (no socket use here).
- Out of scope: sockets, files, armed state, any edit outside `mavlink/`.

### S11: Session object

- Goal: the only GUI object that touches the core: it runs the engine off the GUI thread and re-emits snapshots.
- Read first: Ref A, Ref C.5 (export functions), Ref C.7, Ref D (`session.py`).
- Files (create): `src/gcspanel_app/session.py`, `tests/gui/test_session.py`.
- Interfaces exposed: Ref D `Session`. Consumed: `Engine`, commands, `export_csv`, `list_sessions`, `data_dir`.
- Behavior: with `threaded=True`, one worker thread loops on `engine.step()` and emits `snapshot` through a queued connection, so slots run on the GUI thread; at most one undelivered snapshot is kept (a newer one replaces it). Public methods post commands and return at once. Export runs on the worker, writes to `<data_dir>/exports/<session name>.csv`, and reports through `exportFinished`. `stop` is idempotent and returns within 2 s. The GUI thread never blocks on the socket, a subprocess, or a file (N-3).
- Depends on: S8. Wave: 5. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/test_session.py -q`
- Contract tests: none.
- Tests: `threaded=False` with a fake engine: `pump` emits one snapshot; each public method posts the matching command; threaded mode with a fake engine whose `step` sleeps 10 ms: snapshots arrive on the GUI thread (thread identity asserted), `stop` joins, and a second `stop` is harmless; a fake engine whose `step` blocks for 0.15 s does not delay `mark()` returning; export of a small fixture session emits an `ExportResult`, and a missing file emits an error string.
- Acceptance: test targets pass offscreen; lint and types pass.
- Out of scope: widgets, pages, the window.

### S12: Link page

- Goal: the M1 main page: toolbar, tiles, per-antenna list, and the two synchronized plots.
- Read first: Ref A, Ref C.2 (types only), Ref C.3 (`WindowStats`), Ref C.7 (snapshot types), Ref D.
- Files (create): `src/gcspanel_app/pages/__init__.py`, `src/gcspanel_app/pages/link.py`, `tests/gui/pages/test_link.py`.
- Interfaces exposed: Ref D `LinkPage`. Consumed: snapshot types, widgets, theme.
- Layout, top to bottom. The owner's mockup is private and is not available to this slice; this text is the specification.
  1. Toolbar of `TouchButton`s: Pause (checkable), Mark Flicker, Export, and a three-way window selector labeled from `cfg.plots.windows_min`.
  2. Tile row: RSSI (best antenna value, `BarMeter` with the configured range, then one line per other antenna, then window min, average, max), SNR, Loss after FEC (current, window peak and average), Loss before FEC (same), FEC recovered (current, window peak), Bitrate.
  3. Session line: frequency, MCS, bandwidth, FEC type, k, n, and "interval assumed" when flagged.
  4. Plot 1, RSSI: one series per antenna (`rssi:*`), y range from configuration.
  5. Plot 2, Loss: `loss_before` and `loss_after` in percent on the left axis with `set_y_auto(loss_floor_pct)`, `fec_rec` on the right axis; a toggle button switches the left axis to the fixed 0 to `loss_fixed_pct` scale.
  6. Marker note row, shown for 10 s after a mark: one button per `cfg.ui.marker_notes`; a press emits `noteChosen(number, note)` and hides the row.
  7. A one-line note under the plots: "Statistics arrive about once per second; a shorter event may leave no trace."
- Behavior: plots are linked on x and redraw only when `plots.data_seq` changes; Pause freezes both plots and shows "PAUSED" text on them while tiles and the state keep updating; when the primary state is DISCONNECTED or STALE the tile values are dimmed and show their age; NO SIGNAL shows loss as "no value"; values with no data show an em dash; every marker appears on both plots. Number formatting is the only computation in this file.
- Depends on: S8, S9. Wave: 5. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/pages/test_link.py -q`
- Contract tests: none.
- Tests (hand-built `EngineSnapshot`s through a small factory in the test file): the page builds; for each RxState the loss tiles show the text required by PRD 6.2 (no "0" for NO SIGNAL, NO SESSION, NO OUTPUT, UNKNOWN); a marker appears in `marker_numbers()` of both plots; pause stops series updates and resume applies the latest data; window buttons emit `windowChanged` with minutes; Mark emits `markRequested`, the note row appears, and a note press emits `noteChosen`; two antennas give two RSSI series with different style indexes; an unchanged `data_seq` does not call `set_series` (spy); all buttons are at least 48 x 48; at `min_width` x `min_height` no child widget's geometry extends outside the page and no label is elided.
- Acceptance: test targets pass offscreen; lint and types pass for the two paths.
- Out of scope: status strip, footer, export dialog (S14); any import of `Session`.

### S13: Preflight page

- Goal: the read-only preflight page.
- Read first: Ref A, Ref C.6 (`CheckResult`, `Status`, `CHECK_IDS`), Ref C.7 (`CheckView`, `EngineSnapshot`), Ref D.
- Files (create): `src/gcspanel_app/pages/preflight.py`, `tests/gui/pages/test_preflight.py`.
- Interfaces exposed: Ref D `PreflightPage`. Consumed: snapshot types, widgets, theme.
- Layout: a fixed grid of one row per check in `CHECK_IDS` order (two columns of rows so that 13 rows fit at the minimum size without scrolling): `StateBadge`, label, value, detail, and "ran N s ago". A last row "Antennas attached and tight" with a checkable `TouchButton`; it emits `manualToggled("antennas", value)`. A stale `CheckView` shows the STALE style and its age and never the PASS style. Before the first result each row shows UNKNOWN "not run yet". `showEvent` emits `activeChanged(True)`, `hideEvent` emits `activeChanged(False)`.
- Depends on: S8, S9. Wave: 5. Model: opus. Review tier: R0 (isolated UI).
- Test targets: `uv run pytest tests/gui/pages/test_preflight.py -q`
- Contract tests: none.
- Tests: builds; one row per check id; each `Status` renders its text; a stale PASS result does not render "PASS"; a missing result renders "not run yet"; show and hide emit `activeChanged`; the tick emits `manualToggled` and follows `snap.manual`; sizes and no clipping at the minimum size.
- Acceptance: test targets pass offscreen; lint and types pass.
- Out of scope: running checks; any other page.

### S14: Shell and application

- Goal: the main window, status strip, stream row, footer, settings view, export dialog, and the application entry point; plus the M1 end-to-end GUI tests.
- Read first: Ref A, Ref C.1, Ref C.5 (`SessionFile`, `ExportResult`), Ref C.7, Ref D.
- Files (create): `src/gcspanel_app/shell/__init__.py`, `src/gcspanel_app/shell/window.py`, `src/gcspanel_app/shell/status_strip.py`, `src/gcspanel_app/shell/footer.py`, `src/gcspanel_app/shell/settings_view.py`, `src/gcspanel_app/shell/export_dialog.py`, `tests/gui/shell/test_window.py`, `tests/gui/shell/test_settings_export.py`, `tests/gui/test_app_e2e.py`. Modify: `src/gcspanel_app/app.py` (replace the S1 stub).
- Interfaces exposed: Ref D `PageSpec`, `MainWindow`, `build_window`, `main`. Consumed: `Session`, `LinkPage`, `PreflightPage`, widgets, theme, configuration.
- Layout:
  - Status strip (top): `StateBadge` for the primary stream; channel; frequency; bandwidth; video bitrate; SNR of the best antenna; UTC clock from `snap.link.t_utc`. A channel mismatch shows a warning badge with both values. No armed indicator in M1 (the region is absent, not disabled).
  - Stream row: one compact `StateBadge` per stream in `snap.link.streams`, labeled with the stream id.
  - Page bar: large tabs, one per `PageSpec`, plus a Settings button that opens the settings view as a page.
  - Footer: REC indicator with text, elapsed time, session file name, host, and "updated N s ago" from `last_record_age_s` ("no data" when `None`).
  - Settings view (read-only): `config_rows`, the configuration source paths, warnings from loading, and one line per `validation_status` entry ("tested against simulator" for every group with tracked defaults). Long lists use `Pager`, not scrolling.
  - Export dialog: "Current session" and up to five previous sessions as buttons (from `session.sessions()`), then the result text with the output file name. No keyboard entry and no file chooser.
- Wiring in `build_window`: session `snapshot` to `MainWindow.apply`, which forwards to the pages; page signals to session methods; `PreflightPage.activeChanged` to `set_preflight_active`; Export to the dialog. `main` loads configuration, applies the theme, builds the engine and session, shows the window full screen (`--windowed` for development; `--exit-after SECONDS` closes it after a delay, for checks and the soak tool), and stops the session on close. `main` refuses to run as root (effective user id 0) with a message and exit code 2 (rule 1).
- Depends on: S11, S12, S13. Wave: 6. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/shell tests/gui/test_app_e2e.py -q`
- Contract tests: none.
- Tests:
  - Window: builds with the two pages; strip shows each RxState text for the primary stream; footer shows "no data", then an age; mismatch warning; stream row follows the stream list; every button in the window is at least 48 x 48; at the minimum size nothing is clipped on either page or the settings view.
  - Settings and export: rows match `config_rows`; each feature group line reads "tested against simulator"; export of the current session reports the file name.
  - End to end (`test_app_e2e.py`), using `SimServer` on port 0, a real `Engine` with `FakeClock`, a temporary data directory, and `Session(threaded=False)`: `clean` shows OK; `nosignal` shows NO SIGNAL and no "0 %"; stopping the server shows DISCONNECTED on the next pump; a silent connected server shows STALE after the fake clock passes 3 s (A3); `restart` returns to OK (A2); Mark Flicker puts marker 1 on both plots and in the session file.
  - `main` returns 2 when the effective user id is patched to 0.
- Acceptance: test targets pass offscreen; lint and types pass for `src/gcspanel_app/shell src/gcspanel_app/app.py` and the test paths; `QT_QPA_PLATFORM=offscreen uv run gcspanel-gui --windowed --exit-after 2` exits 0 (the flag closes the window after 2 s; it exists for this check and for the soak tool).
- Out of scope: telemetry (S21); edits to pages or widgets (report a needed change instead).

### S15: CLI

- Goal: `gcspanel monitor`, `preflight`, `sim wfb`, and `export` on the same engine as the GUI.
- Read first: Ref A, Ref C.1, Ref C.5, Ref C.6, Ref C.7, and the S3 interface block.
- Files: modify `src/gcspanel/cli.py` (replace the S1 stub); create `tests/core/test_cli.py`.
- Interfaces exposed:
  - `gcspanel [--config PATH] monitor [--duration S] [--no-record]`: one line per second: UTC time, primary state, loss before and after FEC, FEC recovered, bitrate, best RSSI and SNR, then each other stream's state. "no value" is printed as `-`.
  - `gcspanel preflight [--json]`: one line per check; exit 0 when no check is FAIL, 1 otherwise. UNKNOWN is printed as UNKNOWN and does not count as a pass in the summary line.
  - `gcspanel sim wfb [--scenario NAME] [--port N] [--key-set 26.11|25.01] [--speed X]`: runs `SimServer` until interrupted; a refused port exits 2 with a message that names the reason.
  - `gcspanel export [--session PATH | --latest] [--out PATH]`: prints the output path and row counts.
  - `main(argv: Sequence[str] | None = None, *, clock: Clock | None = None, stdout: TextIO | None = None) -> int`.
- Depends on: S8. Wave: 6. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/test_cli.py -q`
- Contract tests: none.
- Tests: `monitor --duration` against `SimServer` (port 0 through a configuration file in a temporary directory) prints OK lines for `clean` and NO SIGNAL with `-` for `nosignal`; `preflight` with patched readers gives the exit codes; `sim wfb --port 8103` exits 2 and binds nothing; `export --latest` writes the CSV; unknown subcommand exits 2; the module imports without PySide6.
- Acceptance: test targets pass; lint and types pass; `uv run gcspanel sim wfb --port 8103; echo $?` prints 2.
- Out of scope: `sim mavlink` and armed output (S20); GUI start-up.

### S16: Armed-state tracker (M2)

- Goal: armed state from the vehicle heartbeat with the UNKNOWN timeout and a persisted last known state.
- Read first: Ref A, Ref C.1 (`mavlink` keys), Ref E (types, `armed.py`, rules 1 and 2), section 1.2 item O5.
- Files (create): `src/gcspanel/mavlink/armed.py`, `tests/core/mavlink/test_armed.py`.
- Interfaces exposed: Ref E `LastKnownStore`, `ArmedTracker`. Consumed: `types.py` from S10.
- Behavior:
  - Store file content: `{"state": "ARMED" | "DISARMED", "t_utc": <float>}`. A missing file loads as never seen (`UNKNOWN`, `t_utc` `None`). A file that exists but cannot be read or parsed, or holds another state value, loads as `ARMED` with `store_error=True`.
  - `on_message` saves on every state change, and otherwise at most once per 10 s to refresh the time. A failed save never raises; it sets `store_error` on later views.
  - Last known ARMED persists across restarts: a tracker created over a store holding ARMED reports `state=UNKNOWN`, `last_known.state=ARMED` until a DISARMED vehicle heartbeat arrives.
  - `last_known_age_s` uses UTC (it spans restarts); `heartbeat_age_s` uses monotonic time.
- Depends on: S10. Wave: 6. Model: opus. Review tier: R2 (this state feeds the M3 interlock).
- Test targets: `uv run pytest tests/core/mavlink/test_armed.py -q`
- Contract tests: none.
- Tests: never seen; DISARMED; ARMED; UNKNOWN at timeout plus epsilon and still current at exactly the timeout; heartbeat from another system, another component, and the radio source ignored; armed bit with other mode bits set; ARMED to silence gives UNKNOWN with last known ARMED; restart over each stored state; corrupt file, empty file, wrong type, and unreadable directory give ARMED with `store_error`; atomic save (a failure injected at `os.replace` leaves the old file intact); save throttling; a non-HEARTBEAT message is ignored.
- Acceptance: test targets pass; lint and types pass; `tests/core/test_repo_rules.py` passes.
- Out of scope: sockets; the engine; any interlock logic (M3).

### S17: M1 integration pieces

- Goal: the soak tool, the launcher template, and the M1 acceptance and validation documents. Its merge is the M1 checkpoint.
- Read first: Ref A, Ref D (`main` flags), `docs/build-plan.md` sections 5.3 and 6.2, PRD N-4 and N-5.
- Files (create): `tools/soak.py`, `tests/gui/test_soak_tool.py`, `packaging/gcspanel.desktop.in`, `docs/m1-acceptance.md`, `docs/validation/README.md`, `docs/validation/stage1-operator-sheet.md`.
- Interfaces exposed: `uv run python tools/soak.py --minutes 60 --warmup 10 --out docs/validation/<name>.log [--scenario clean]`.
  - Starts `gcspanel sim wfb` as a child process on a free loopback port, then the real window and threaded session offscreen in its own process with a temporary data directory, at real rate.
  - Samples its own resident memory and CPU time every 10 s. After the warm-up it fits a least-squares line to resident memory.
  - Log content: a header with the tool arguments, package versions, and the git SHA; one `elapsed_s,rss_kb,cpu_s` line per sample; a summary with `slope_mb_per_hour`, `cpu_percent_of_one_core`, and `RESULT: PASS` when the slope is under 1.0, else `RESULT: FAIL`. The log holds no hostname, user name, or path. The CPU line is labeled "build container, not the target machine".
  - Exit code 0 for PASS, 1 for FAIL, 2 for a tool error.
- Documents: `docs/m1-acceptance.md` has the A1 to A8 table with, per item, the test files that are the evidence, a blank "Result" and "SHA" column for the integrator, and the sentence "Accepted against the simulator only; A7 and A8 close at M5 stage 1." `stage1-operator-sheet.md` is a draft checklist of build plan 6.2 with a result box per step and a sanitizing reminder; it contains no site values. `gcspanel.desktop.in` uses the placeholder `@CHECKOUT@` for the path and is not installed by any script.
- Depends on: S14, S15. Wave: 7 (merged first). Model: opus. Review tier: R0.
- Test targets: `uv run pytest tests/gui/test_soak_tool.py -q`
- Contract tests: none.
- Tests: `--minutes 0.2 --warmup 0.05 --interval 1` completes, writes a log with the three sections, and the log matches none of the `scan_private` rules; the slope fit against a synthetic sample list; exit code mapping.
- Acceptance: test target passes; `tools/check.sh scan` exits 0; lint and types pass for `tools/soak.py`.
- Out of scope: running the 60-minute soak (orchestrator, section 6); filling results into the acceptance document (integrator).

### S18: MAVLink listener and simulator sender (M2)

- Goal: the loopback UDP listener and the MAVLink simulator that feeds it.
- Read first: Ref A, Ref C.1 (`mavlink`, `sim` keys), Ref E (`listener.py`, rules 6 and 7), section 1.2 item O6, and the `Step` types in the S3 interface block.
- Files (create): `src/gcspanel/mavlink/listener.py`, `src/gcspanel/sim/mavlink_sender.py`, `tests/core/mavlink/test_listener.py`, `tests/core/sim/test_mavlink_sender.py`.
- Interfaces exposed: Ref E `MavListener`, `Datagram`, and:

```python
# sim/mavlink_sender.py
MAV_SCENARIOS: tuple[str, ...] = ("disarmed", "armed", "arm_disarm", "silent", "gaps", "multiframe", "radio")
REFUSED_UDP_PORTS: frozenset[int] = frozenset({14550})
@dataclass(frozen=True)
class SendDatagram:
    data: bytes
@dataclass(frozen=True)
class Pause:
    seconds: float
MavStep = SendDatagram | Pause
def mav_scenario(name: str, *, vehicle: tuple[int, int] = (1, 1), radio: tuple[int, int] = (3, 68),
                 cycles: int | None = None) -> Iterator[MavStep]: ...
class MavSender:
    def __init__(self, port: int, steps: Iterator[MavStep], *, sleep: Callable[[float], None] = time.sleep,
                 speed: float = 1.0) -> None: ...       # destination is always 127.0.0.1; ValueError for a refused port
    def run(self, stop: threading.Event | None = None) -> None: ...
```

- Scenario content, built with pymavlink's encoder from the MAVLink definitions (not from `decoder.py`): every scenario sends a 1 Hz vehicle `HEARTBEAT` unless stated, plus `ATTITUDE` and `GLOBAL_POSITION_INT` at 4 Hz with synthetic coordinates near latitude 0, longitude 0. `disarmed`: `base_mode` without bit 7. `armed`: with bit 7. `arm_disarm`: 5 s disarmed, 5 s armed, 5 s disarmed. `silent`: 3 s of disarmed traffic, then no vehicle messages (radio `RADIO_STATUS` continues). `gaps`: skips sequence numbers at known points (the count is documented in the docstring for tests). `multiframe`: three frames per datagram. `radio`: adds `RADIO_STATUS` from the radio source at 1 Hz with a link-lost flag toggling. Also one GCS-type heartbeat from system 255 in `disarmed`, to prove it is ignored downstream.
- Listener: one non-blocking UDP socket bound to a loopback address, receive buffer raised to 1 MB where allowed, datagrams up to 64 kB, time stamped at receipt. A bind failure sets `ok` false with a `detail` that names the port; `poll` retries every 2 s. The class has no send path.
- Depends on: S10. Wave: 7. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/mavlink/test_listener.py tests/core/sim/test_mavlink_sender.py -q`
- Contract tests: none.
- Tests: listener rejects a non-loopback host; binds loopback (`getsockname`); receives several datagrams in one `poll`; a port in use gives `ok` false, then recovers after the other socket closes; sender refuses 14550; each scenario's datagrams decode with `MavDecoder` into the expected message names, sources, and counts; `gaps` produces the documented gap count through `Inspector`; `multiframe` gives three messages per datagram; every latitude and longitude in every scenario is within 0.01 degrees of zero; sender to listener over loopback end to end with an ephemeral port and fast `speed`.
- Acceptance: test targets pass; lint and types pass; `tests/core/test_repo_rules.py` passes (send calls only under `sim/`).
- Out of scope: `cli.py`, `engine.py` (S20).

### S19: Telemetry page (M2)

- Goal: the MAVLink inspector page.
- Read first: Ref A, Ref D, Ref E (`types.py`).
- Files (create): `src/gcspanel_app/pages/telemetry.py`, `tests/gui/pages/test_telemetry.py`.
- Interfaces exposed: Ref D `TelemetryPage`. Consumed: `mavlink/types.py`, widgets, theme.
- Layout:
  1. Header: armed `StateBadge` with heartbeat age, and for UNKNOWN the last known state and its age ("last heartbeat: DISARMED, 14 min ago"; "never seen" when there is none; a store error is shown as text); listener state with its detail.
  2. Source row: one block per `SourceStats` with role, received count, and "MAVLink gaps: N events, M messages". The radio source is labeled "WFB-ng injected" and is visibly separate. The words "packet loss" are not used for these counts.
  3. Radio panel when `radio` exists: RSSI, remote RSSI, noise in dBm, "link lost" and "link jammed" flags as text, `rxerrors`, `fixed`. The `remnoise` field is never shown as a noise value.
  4. Filter buttons: All, Vehicle, Radio, Other. Pause button (freezes the table and log; the header keeps updating). View toggle: Types or Log.
  5. Types view: a fixed number of rows per page with `Pager`: source, message name, rate in Hz, age, and the first fields as text. Pressing a row shows all of its fields in a detail panel. Log view: the newest messages first, paged.
  6. `apply_telemetry(None)` shows "telemetry not available".
- Row order is stable (source, then message name) so that rows do not jump under a finger.
- Depends on: S9, S10. Wave: 7. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/pages/test_telemetry.py -q`
- Contract tests: none.
- Tests (hand-built `TelemetrySnapshot`s): builds; each armed state text; UNKNOWN shows last known and age; `None` shows the unavailable text; filters; pause and resume; paging with more rows than one page; detail panel; log view order; radio panel flags; the page text never contains "packet loss"; sizes and no clipping at the minimum size.
- Acceptance: test targets pass offscreen; lint and types pass.
- Out of scope: the status strip and page registration (S21); the engine.

### S20: Telemetry in the engine, recorder, and CLI (M2)

- Goal: wire the listener, decoder, inspector, and armed tracker into the engine; log MAVLink; add the CLI commands.
- Read first: Ref A, Ref C.5, Ref C.7, Ref E (all), section 1.2 items O4 and O5, and the S18 interface block.
- Files (modify): `src/gcspanel/engine.py`, `src/gcspanel/recorder.py`, `src/gcspanel/cli.py`, `tests/core/test_engine.py`, `tests/core/test_engine_contract.py`, `tests/core/test_recorder.py`, `tests/core/test_cli.py`. Create: `tests/core/test_engine_telemetry.py`.
- Interfaces exposed (additive; no existing signature changes except the narrowing below):
  - `EngineSnapshot.telemetry: TelemetrySnapshot | None` (narrowed from `object | None`). `None` when `cfg.mavlink.enabled` is false.
  - `Engine.__init__(..., listener: MavListener | None = None, armed_store: LastKnownStore | None = None)`. `build_engine` creates both when enabled; the store path is `<data_dir>/state/armed.json`.
  - `SessionRecorder.write_mavlink(t_utc: float, msg: MavMessage, *, keep_position: bool) -> None` and `write_armed(t_utc: float, state: str, last_known: str) -> None`. `redact_position(name: str, fields: Mapping[str, object]) -> dict[str, object]` applies Ref E rule 7 by replacing values with type names.
  - CSV export: `armed` lines become rows with `kind=armed` and the state in the `event` column. `mavlink` lines are not exported.
  - CLI: `gcspanel sim mavlink [--scenario NAME] [--port N] [--speed X]` (refused port exits 2); `gcspanel monitor` appends the armed state to each line.
- Behavior: in `step`, after the client poll, drain the listener, decode, feed the inspector and the tracker, and log each message when `log_traffic` is true. An armed state change, including the change to UNKNOWN by timeout, is written with `write_armed` and as an event. Telemetry never affects link state or the status strip's link badge. The engine has no send path.
- Depends on: S15, S16, S17 (checkpoint), S18. Wave: 8. Model: opus. Review tier: R2 (changes the shared snapshot contract and the log format).
- Test targets: `uv run pytest tests/core/test_engine.py tests/core/test_engine_contract.py tests/core/test_engine_telemetry.py tests/core/test_recorder.py tests/core/test_cli.py -q`
- Contract tests: `tests/core/test_engine_contract.py` (updated: `telemetry` is a `TelemetrySnapshot` when enabled, `None` when disabled; every M1 assertion unchanged).
- Tests in `test_engine_telemetry.py`, with `FakeClock` and a fake listener fed from `mav_scenario`, plus one loopback run with `MavSender` and a real `MavListener`:
  - M2 exit evidence: `disarmed` gives DISARMED; `armed` gives ARMED; `arm_disarm` follows both transitions within one heartbeat; `silent` gives UNKNOWN after 5 s and not before; before any heartbeat the state is UNKNOWN.
  - A GCS heartbeat does not change the state. The radio source is separate and excluded from vehicle gaps. `gaps` reports the documented count. `multiframe` yields three messages per datagram.
  - Recorder: position values are absent from the file by default and present with `log_position = true`; `armed` lines on each change; `mavlink` lines are flushed within 1 s of fake time.
  - A listener bind failure gives `listener_ok` false and does not disturb the link snapshot.
  - Restart with a stored ARMED state gives UNKNOWN with last known ARMED.
- Acceptance: test targets pass; lint and types pass for the modified paths; `tests/core/test_repo_rules.py` passes; `uv run gcspanel sim mavlink --port 14550; echo $?` prints 2.
- Out of scope: any GUI file; changing M1 behavior of `monitor.py` (it is not in the Files list).

### S21: Telemetry in the shell (M2)

- Goal: show armed state in the status strip and register the Telemetry page.
- Read first: Ref A, Ref C.7 (`EngineSnapshot.telemetry`), Ref D, Ref E (`types.py`).
- Files (modify): `src/gcspanel_app/shell/status_strip.py`, `src/gcspanel_app/shell/window.py`, `src/gcspanel_app/shell/settings_view.py`, `src/gcspanel_app/app.py`, `tests/gui/shell/test_window.py`, `tests/gui/shell/test_settings_export.py`.
- Interfaces exposed: none new. Consumed: `TelemetryPage`, `TelemetrySnapshot`.
- Behavior: `MainWindow.apply` reads `snap.telemetry`, checks it with `isinstance(..., TelemetrySnapshot)` (the field is typed `object | None` until S20 merges, and this slice must pass on both), and passes it or `None` to `TelemetryPage.apply_telemetry`. The status strip gains an armed `StateBadge` showing ARMED, DISARMED, or UNKNOWN with text and shape; with telemetry `None` it shows UNKNOWN "no telemetry". `build_window` adds the Telemetry page after Link and Preflight only when `cfg.mavlink.enabled`; when disabled the badge is absent. The settings view lists the `mavlink` rows (they are already in `config_rows`) and the telemetry validation line.
- Depends on: S14, S19. Wave: 8. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/shell -q`
- Contract tests: none.
- Tests: the three armed states and the `None` case in the strip; the badge is absent and there are two pages when disabled; three pages when enabled; an `object()` in `telemetry` is treated as `None`; sizes and no clipping at the minimum size with the badge present.
- Acceptance: test targets pass offscreen; lint and types pass for the modified paths.
- Out of scope: `engine.py`, `telemetry.py`, any control or interlock.

### S22: M2 acceptance tests and documents

- Goal: end-to-end proof of M2 through the GUI, and the M2 documents.
- Read first: Ref A, Ref D, Ref E, the S18 interface block, `docs/build-plan.md` section 6.3.
- Files (create): `tests/gui/test_app_e2e_telemetry.py`, `docs/m2-acceptance.md`, `docs/validation/stage2-operator-sheet.md`. Modify: `tools/soak.py` and `tests/gui/test_soak_tool.py` (add `--mavlink`, which also starts `gcspanel sim mavlink --scenario disarmed` on a free port), `docs/m1-acceptance.md` only if a file name it cites has changed.
- Interfaces exposed: `tools/soak.py --mavlink`.
- Tests in `test_app_e2e_telemetry.py`, with `SimServer`, a fake listener fed from `mav_scenario`, a real `Engine` with `FakeClock`, a temporary data directory, and `Session(threaded=False)`: the strip and the Telemetry page show DISARMED, ARMED, then UNKNOWN after silence; the M1 link badge is unchanged by telemetry state; the injected radio source appears as a separate block; the inspector row count and the log length stay within `max_rows` and `log_ring` after 10 000 messages (bounded buffers, N-4).
- Documents: `docs/m2-acceptance.md` maps F-201 to F-209 to their test files, with blank Result and SHA columns and the sentence "Accepted against the simulator only; hardware check at M5 stage 2." It lists the open items G8 and G9. `stage2-operator-sheet.md` is a draft checklist of build plan 6.3 with result boxes and no site values.
- Depends on: S20, S21. Wave: 9. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/test_app_e2e_telemetry.py tests/gui/test_soak_tool.py -q`
- Contract tests: none.
- Acceptance: test targets pass offscreen; `tools/check.sh scan` exits 0; lint and types pass for the modified paths.
- Out of scope: any change under `src/`.

### S23: CI workflow file

- Goal: the single CI workflow of build plan 5.4, with no check logic of its own.
- Read first: `docs/build-plan.md` section 5.4, the S1 interface block (`tools/check.sh` stages), section 1.1 row P0.
- Files (create): `.github/workflows/ci.yml`.
- Interfaces exposed: none.
- Content: triggers `pull_request` and `push` to `main`; `concurrency` keyed on the ref with cancel-in-progress; `permissions: contents: read`; runner `ubuntu-24.04`; a pinned `astral-sh/setup-uv` version with its cache enabled and Python 3.12. Job `core`: `uv sync --locked --no-group gui`, then `tools/check.sh core`. Job `gui`: install `libegl1 libxkbcommon0 libfontconfig1 libdbus-1-3` with apt, `uv sync --locked`, then `tools/check.sh gui`. `timeout-minutes: 5` per job. Nothing else: no matrix, cache service, coverage, artifact upload, or schedule.
- Depends on: S1. Wave: 9 (merged last; see I-9). Model: sonnet. Review tier: R0.
- Test targets: none (the slice adds no Python code). It runs `tools/check.sh scan` once.
- Contract tests: none.
- Acceptance: the file parses as YAML (`uv run --with pyyaml python -c "import yaml,sys; yaml.safe_load(open('.github/workflows/ci.yml'))"`); each `run:` line calls only `apt-get`, `uv sync`, or `tools/check.sh`; `tools/check.sh scan` exits 0.
- Out of scope: every other file.

## 6. Orchestration and integration notes

### 6.1 Run notes for the orchestrator

- Waves: 1 (S1); 2 (S2, S3, S4); 3 (S5, S6, S7); 4 (S8, S9, S10); 5 (S11, S12, S13); 6 (S14, S15, S16); 7 (S17, S18, S19); 8 (S20, S21); 9 (S22, S23).
- Contract test runs at wave ends (testing policy 7): wave 1 `tests/core/test_config.py tests/core/test_repo_rules.py`; wave 2 `tests/core/wfb/test_model_contract.py`; wave 4 `tests/core/test_engine_contract.py tests/core/mavlink/test_types_contract.py`; wave 8 `tests/core/test_engine_contract.py`. `tests/core/test_repo_rules.py` is also part of the targeted run after every merge that adds a file under `src/`.
- Each worktree needs its own `uv sync --locked` before tests. Remove a slice's worktree after its merge to keep disk use bounded.
- M1 checkpoint: after S17 merges and its targeted tests pass, record the merge SHA in PROGRESS.md under Decisions as `M1 checkpoint: <sha>`. Then start the soak in the background from a separate worktree at that SHA: `uv run python tools/soak.py --minutes 60 --warmup 10 --out <scratch>/m1-soak.log`. Do not wait for it; continue with S18 and S19. The integrator collects the log in final integration.
- If the session cannot finish, M1 slices take priority over M2 slices in any wave that must be cut down.

### 6.2 Cross-slice touchpoints

| # | Touchpoint | Slices | What the integrator checks |
|---|---|---|---|
| I-1 | `pyproject.toml`, `uv.lock`, `tools/check.sh`, `defaults.toml`, `config.py` | S1 only | No other slice changed them. A Deferred request for a new key or dependency is applied here, with `test_config.py` updated |
| I-2 | `tests/core/test_repo_rules.py` allowlists | S1; constrains all | Still the lists in S1. A slice that needed a new exception was routed back, not waved through |
| I-3 | `wfb/model.py` contract | S2; S5 to S8, S12, S14, S15 | `test_model_contract.py` passes unchanged after every later wave |
| I-4 | Simulator `Step` types | S3; S6, S8, S14, S15 | Consumers import from `gcspanel.sim.scenarios`; no consumer re-implements a scenario |
| I-5 | `EngineSnapshot` | S8; S11 to S15; S20, S21 | After wave 8: `telemetry` is typed `TelemetrySnapshot | None`; S21's `isinstance` path still passes; `test_engine_contract.py` M1 assertions are unchanged |
| I-6 | `recorder.py` | S5; S20 | The M1 line format is unchanged; S5's tests pass unmodified apart from additions |
| I-7 | `cli.py` and `app.py` stubs | S1; S15, S14; S20, S21 | Entry points in `pyproject.toml` still resolve: `uv run gcspanel --help`, `uv run gcspanel-gui --windowed --exit-after 2` offscreen |
| I-8 | Theme and widgets | S9; S12, S13, S14, S19, S21 | No page defines a color, font, or size; `PlotPanel` is the only pyqtgraph importer |
| I-9 | `.github/workflows/ci.yml` | S23 | Merge S23 last and push that merge by itself. If the remote refuses the push because the session's token may not write workflow files, undo the unpushed merge (`git reset --hard` to the previous pushed commit), mark S23 blocked with the remote's message, and leave the slice branch unpushed for the owner. Do not retry and do not place the workflow at another path |
| I-10 | `tools/soak.py` | S17; S22 | `--mavlink` is additive; the M1 invocation in 6.1 still works |
| I-11 | `docs/decisions.md` | Planner rows only | Append rows for any decision the owner made during the run; never edit old rows |

### 6.3 Final integration (integrator, mode `final`)

1. Apply Deferred items from PROGRESS.md.
2. Full suite, once, as the two CI jobs:
   - `FULL_SUITE_OK=1 tools/check.sh gui` in the normal environment, then
   - `UV_PROJECT_ENVIRONMENT=.venv-core uv sync --locked --no-group gui` and `FULL_SUITE_OK=1 UV_PROJECT_ENVIRONMENT=.venv-core tools/check.sh core`, which is the evidence for A5 (PySide6 absent).
   Together these run every stage once. One re-run of the failing group is allowed after fixes.
3. Collect the M1 soak log. Copy it to `docs/validation/m1-soak-<UTC date>.log`, run `tools/check.sh scan`, and record `RESULT` and the slope for A4. A FAIL is a finding: do not re-run the hour automatically; record it under Blocked with the slope and ask the owner.
4. Informational run, not an acceptance threshold: `uv run python tools/soak.py --mavlink --minutes 15 --warmup 5 --out docs/validation/m2-soak-<UTC date>.log`. Record the slope in `docs/m2-acceptance.md` as information.
5. Fill the Result and SHA columns of `docs/m1-acceptance.md` and `docs/m2-acceptance.md` from PROGRESS.md and the runs above. Every result line says "tested against simulator". A7, A8, G8, and G9 stay open.
6. Append to `docs/build-plan.md` gap register: G3 annotated with the smoke-test evidence. Do not mark any hardware gap closed.
7. Read `git diff --cached` for the items in the `CLAUDE.md` "Public repository" section before the final commit.
8. Stop for owner review. Open a pull request only if the owner has asked for one.

### 6.4 What this plan does not deliver

- Any hardware observation. A7, A8, and gaps G1, G4 to G9, G14, G15 stay open for M5.
- The CPU figure N-5 on the target machine.
- Controls, the helper, the interlock, or the validation lock's enforcement (M3). The lock's configuration keys and their display exist; nothing consumes them yet.
- A CI run. The workflow first runs when the owner opens a pull request or merges to `main`.
