# PLAN: M3 ground controls and M4 air unit bench page, one build session

Status: written 2026-12-31 by the planner. The owner answered every item of section 1.2 on 2027-01-01 (UTC): O12 was changed from the planner's first default, and the other items were confirmed as written. No code for these milestones exists.

Base: the M1 and M2 build (`docs/plans/m1-m2/PLAN.md`), which is merged to `main` (commit `eeb0468`). The planner read the build at commit `0fbceea` of its build branch. Between the two, the code changed only in how three GUI files measure text: `theme.py` gained `lines_height(metrics, lines)`, and no signature in Ref B changed.

Requirements: `docs/prd.md` (F-301 to F-312, F-401 to F-408, F-501, F-502). Outline: `docs/build-plan.md` sections 3, 4, and 6. This file is the executable plan. Where it is more specific than the build plan, this file governs.

## Bottom line

- 23 slices in 9 waves, then one final integration. M3 is S4 to S7, S9 to S11, S13, S15, S16, and S19. M4 is S8, S12, S14, S17, S18, and S20 to S22. S1 to S3 are shared foundations. S23 is project documents.
- One build session is feasible. The M1 and M2 session built 23 slices of similar size. M3 slices have priority. M4 slices that depend only on the foundation fill spare slots in M3 waves and add modules that nothing in M3 imports.
- M3 checkpoint: the merge commit of S19 in wave 7. The build does not stop there. The owner reviews M3 and M4 together at the end (section 1.2, O1).
- Both feature groups stay locked in tracked defaults (F-501). The build installs nothing, runs no privileged command, and opens no connection to an air unit. Every test uses a fake.
- Everything is accepted as "tested against simulator". No statement in this plan is a claim about the target hardware. The runtime power command, the helper launch method, and the air unit's SSH behavior stay [SOURCE] or [PROPOSED] until M5 stages 3 and 4.
- Four items change or tighten what the PRD says. They are in section 1.2 as O3, O7, O12, and O13. The owner confirmed all four on 2027-01-01.
- No pull request is opened unless the owner asks.

## 1. How to use this plan

A slice agent reads `CLAUDE.md`, its own slice in section 5, and the reference sections that slice names under "Read first". A slice that modifies an existing file also reads that file. Reference sections are the contract between slices. A slice that cannot meet a signature stops and reports blocked. It does not change the signature.

### 1.1 Preconditions (orchestrator, before wave 1)

| # | Step | Check |
|---|---|---|
| P0 | The integration branch is cut from `main` after the M1 and M2 pull request merged, and it contains this plan | `test -f src/gcspanel/engine.py && grep -q "telemetry: TelemetrySnapshot" src/gcspanel/engine.py && grep -q "def invalidate" src/gcspanel/mavlink/armed.py && test -f docs/plans/m3-m4/PLAN.md` |
| P1 | `apt-get update && apt-get install -y --no-install-recommends libegl1` | PySide6 imports offscreen (same as the M1 and M2 plan, P0) |
| P2 | `uv sync --locked` succeeds | Exit code 0 |
| P3 | Compare the signatures in Ref B with the code on the integration branch | Any difference: stop and ask for this plan to be revised |
| P4 | Check whether the MT plan (`docs/plans/mt-thermal/`) was built and merged first. The owner's order (2027-01-01) is this plan first, then MT | `test -d src/gcspanel/thermal` is expected to fail. Record the answer in PROGRESS.md under Decisions. See note I-12 |
| P5 | Check that PROGRESS.md under Decisions holds the owner's answers to section 1.2 | Every item O1 to O19 is confirmed. An answer that the owner changes later is recorded there first |

The build container's login can be root. That matters here more than in M1 and M2: see section 1.3.

### 1.2 Owner decisions used by this plan

The owner confirmed every item on 2027-01-01 (UTC). O12 is the owner's own, stricter choice. The Source column keeps who proposed each item. A confirmed item is a design decision, not a hardware observation: what is tagged [PROPOSED] or [SOURCE] in the reference sections stays so until M5. S23 records the items in `docs/decisions.md`.

| # | Item | Default used | Source |
|---|---|---|---|
| O1 | M3 and M4 in one session | The gate "M3 accepted" before M4 becomes a recorded checkpoint commit (S19). The owner reviews both at the end | Owner instruction, 2026-12-31 ("if we can do both"). Planner: feasible |
| O2 | Where the helper source lives | `src/gcspanel/control/helper.py`, one file that imports only the standard library. The build plan (3.1) sketched a top-level `helper/` directory. Inside the package, the existing lint, type, and rule stages cover it, and tests and the demo run the same code. The installed copy is a root-owned file outside any user-writable path, as F-301 requires | Owner confirmed, 2027-01-01. Proposed by the planner |
| O3 | Adapter rule per helper command | F-302 says the helper refuses unless there is exactly one adapter. That would block `reload-driver` when the adapter has disappeared, which is the case it exists for. Default: `set-power`, `link-start`, `link-restart` need exactly one adapter. `link-stop` needs none. `reload-driver` refuses when there is more than one, and requires exactly one after the reload | Owner confirmed, 2027-01-01. Deviation from the letter of F-302 |
| O4 | Helper launch | `pkexec` by default, `sudo -n` selectable in configuration. Both are written (gap G10). No password prompt per call (PRD Q6, accepted 2026-12-27) | Owner confirmed, 2027-01-01. Q6 accepted 2026-12-27. Default method proposed by the planner |
| O5 | Press-and-hold | Every link-affecting control is a hold button (1.0 s). The recovery override is a dialog with a confirmation statement and a longer hold (2.0 s). Both times are configuration values | Owner confirmed, 2027-01-01. Proposed by the planner. Rule 3 requires the hold only for the override |
| O6 | Action log | A separate append-only file, written and synced before the helper or the air unit is called. If the line cannot be written, the action is refused. This applies to normal actions and to the override | Owner confirmed, 2027-01-01. Proposed by the planner. Rule 3 and F-309 require the log. The refusal is the proposal |
| O7 | Removed last-known file | The M2 store loads a missing file as "never seen", which permits the override. Default: the store writes a marker file at its first save. A missing state file beside an existing marker loads as ARMED with `store_error`. This closes the case that the M1 and M2 progress record names for M3. To clear a stuck state by hand, both files are removed | Owner confirmed, 2027-01-01. Changes `mavlink/armed.py` |
| O8 | Telemetry disabled in configuration | Every ground control is BLOCKED, with the reason shown. There is no armed state to judge, so there is no override either | Owner confirmed, 2027-01-01. Proposed by the planner |
| O9 | Application launch (F-308, priority S) | Outside the validation lock, because it does not affect the link. The buttons are absent until the owner sets the commands in local configuration. It is the first slice to drop if the session must be cut (S11) | Owner confirmed, 2027-01-01. Proposed by the planner |
| O10 | Air unit connection | The system `ssh` client as a subprocess, with fixed options, a pinned host key file, and key authentication. No new dependency. The fake is a transport object, not an SSH server in a container, so CI needs no new job | Owner confirmed, 2027-01-01. Proposed by the planner. F-407 allows either fake |
| O11 | Air unit allowlists | Channel: `[165]` (decision of 2026-12-26). Power index: empty in tracked defaults, so the power control is absent until the owner lists values in local configuration | Owner confirmed, 2027-01-01. Proposed by the planner. Rule 8: only the owner sets presets |
| O12 | Bench gate | Blocked while a current heartbeat reports ARMED, and also while there is no heartbeat and the last known state is ARMED. A DISARMED heartbeat unblocks it. With no heartbeat and a last known state of DISARMED or "never seen", changes need the propellers-off confirmation. Reason: the panel cannot tell a bench Ethernet address from an address that is reachable over the radio link, so the cable is not an interlock. With telemetry disabled in configuration the stored state is not read, so the page is blocked in that mode too, as the ground controls are (O8). The bench page therefore needs `mavlink.enabled = true`, which is the default | Owner, 2027-01-01. Stricter than the letter of F-406, and it replaces the planner's first default (warn and permit) |
| O13 | Restore | The panel keeps one backup of the WFB file on the air unit, beside the file, with its own suffix. Restore is refused when the backup holds a channel or power value outside the allowlists. The first change away from a factory value therefore cannot be undone from the panel | Owner confirmed, 2027-01-01. F-402 does not say what restore does with a value that is not allowlisted |
| O14 | Air unit values | Read on demand and after each operation, not polled. Each value shows its age and is shown stale after 3 s (rule 5). A poll would start an SSH session on the air unit every few seconds | Owner confirmed, 2027-01-01. Proposed by the planner |
| O15 | Demo mode | `gcspanel-gui --demo` runs the controls and the bench page against the fakes, behind a permanent "DEMO" banner. It cannot reach the helper or an air unit. It lets the owner review both pages before M5 | Owner confirmed, 2027-01-01. Proposed by the planner |
| O16 | Applying an air unit change | One fixed command, `reboot`, as in the owner's current method. The panel confirms the restart from the air unit's uptime | Owner confirmed, 2027-01-01. Proposed by the planner. [SOURCE: research file 2.2] |
| O17 | Deep review of the helper | S4 is reviewed at `R2-fable`. The approval covers S4 only | Owner approved, 2027-01-01 |
| O18 | Command line | No `gcspanel` subcommand for controls or the bench page. The helper can be called directly for the M5 stage 3 checks | Owner confirmed, 2027-01-01. Proposed by the planner |
| O19 | Old commands | A control command that waits more than 2.0 s in the engine's queue is refused as expired | Owner confirmed, 2027-01-01. Proposed by the planner |

### 1.3 Things a slice must not do

- Run, in a test or by hand: `pkexec`, `sudo`, `systemctl start`, `systemctl stop`, `systemctl restart`, `modprobe`, `iw ... set`, `ssh`, or `reboot`. The build container may run as root, so a real call can do harm. Every test injects a fake. S1 adds a guard to `tests/conftest.py` that fails a test which starts one of these programs.
- Install anything outside the repository. No file is written under `/etc`, `/usr`, or a polkit or sudoers directory. Templates stay under `packaging/`.
- Edit `pyproject.toml`, `uv.lock`, `tools/check.sh`, `src/gcspanel/defaults.toml`, `src/gcspanel/config.py`, `tests/conftest.py`, or `tests/core/test_repo_rules.py`. Only S1 owns them. A slice that needs a change reports it. The orchestrator files it under Deferred.
- Add a dependency. None is needed.
- Import Qt, pyqtgraph, or `gcspanel_app` from `src/gcspanel` or `tests/core`.
- Add a socket send call, a MAVLink encoder call, or any write to the RC link (rule 9).
- Write a real hostname, user name, home path, non-loopback address, MAC address, MAC-bearing interface name, link id, or key anywhere, including test data. Simulated interface names are `sim0`, `sim1`. A test that needs an air unit address uses `127.0.0.2`.
- Show, log, or return an interface name, an address, a host name, a key path, or the raw text of an air unit file.
- Copy WFB-ng or driver source. Ref G is all a slice needs.
- Change the channel allowlist or a power preset (rule 8).

## 2. Slice map

| ID | Title | MS | Wave | Depends on | Model | Review |
|---|---|---|---|---|---|---|
| S1 | Configuration, rule tests, process guard | both | 1 | none | opus | R2 |
| S2 | Shared types | both | 1 | none | opus | R2 |
| S3 | Theme states and confirmation dialog | both | 1 | none | opus | R1 |
| S4 | Root helper | M3 | 2 | S1 | opus | R2-fable |
| S5 | Fake ground system | M3 | 2 | S1 | opus | R1 |
| S6 | Interlock and last-known marker | M3 | 2 | S2 | opus | R2 |
| S7 | Helper client, read-back, action log | M3 | 3 | S2, S4, S5 | opus | R2 |
| S8 | Air unit operations and file reader | M4 | 3 | S1, S2 | opus | R2 |
| S9 | Controls page | M3 | 3 | S2, S3, S6 | opus | R1 |
| S10 | Ground controls service | M3 | 4 | S5, S6, S7 | opus | R2 |
| S11 | Application launcher | M3 | 4 | S1, S2 | opus | R1 |
| S12 | Fake air unit | M4 | 4 | S2, S8 | opus | R1 |
| S13 | Ground controls in the engine | M3 | 5 | S10, S11 | opus | R2 |
| S14 | SSH transport | M4 | 5 | S8 | opus | R2 |
| S15 | Helper packaging templates and firewall proposal | M3 | 5 | S4 | opus | R2 |
| S16 | Ground controls in the shell | M3 | 6 | S9, S13 | opus | R1 |
| S17 | Bench service | M4 | 6 | S7, S8, S12, S14 | opus | R2 |
| S18 | Bench page | M4 | 6 | S2, S3, S6 | opus | R1 |
| S19 | M3 acceptance tests and documents | M3 | 7 | S15, S16 | opus | R1 |
| S20 | Bench page in the engine | M4 | 7 | S13, S17 | opus | R2 |
| S21 | Bench page in the shell | M4 | 8 | S16, S18, S20 | opus | R1 |
| S22 | M4 acceptance tests and documents | M4 | 9 | S21 | opus | R1 |
| S23 | Project documents | both | 8 | none | sonnet | R0 |

Review tier reasons. S1 and S2 define contracts that every slice consumes. S4 is code that runs as root: `R2-fable: root-privileged code behind a fixed command list, where a defect is a privilege or link-safety defect` (O17). S6 decides which control an armed or unknown vehicle blocks. S7 and S14 start privileged or remote processes. S8 renders the commands that run on the air unit. S10, S13, S17, and S20 enforce the interlock, the lock, and the log at the point of action. S15 holds privilege-granting templates.

Merge order inside a wave is ascending slice ID, with one fixed point: in wave 7, S19 merges first (M3 checkpoint).

## 3. Reference sections

### Ref A: conventions

Ref A of `docs/plans/m1-m2/PLAN.md` applies unchanged. In short: `None` means "no value" and is never shown, stored, or logged as 0. Every time-dependent function takes the time or a `Clock`. Public dataclasses are frozen. Python 3.12, `from __future__ import annotations`, mypy strict. Test files follow the mapping in `CLAUDE.md`.

Additions for this plan:

- New state enums are `StrEnum` classes whose value is the display text.
- A "ground control" is one of the five helper commands. A "bench operation" is one of the four air unit operations. "Action" means either.
- Text that the core returns for display or for a log never holds an interface name, a host name, an address, or a path. It says "the adapter" and "the air unit".
- The displayed state of the system is always a value read from the system (rule 4). A requested value appears only while its action runs, and it is labeled "requested".
- No test waits longer than 0.2 s of real time. Workers are driven with injected callables and a `FakeClock`.

### Ref B: what the M1 and M2 build provides

[CONFIRMED by reading the build at `0fbceea`.] Signatures that this plan consumes.

```python
# gcspanel.clock
Clock (Protocol: monotonic(), utc()); SystemClock; FakeClock(mono=1000.0, utc=1_800_000_000.0).advance(seconds)

# gcspanel.config
Config(wfb, plots, preflight, ui, paths, sim, mavlink, validation)       # frozen dataclasses per section
LoadedConfig(config, sources, warnings); load_config(explicit=None, *, env=None, cwd=None)
data_dir(cfg, env=None) -> Path; config_rows(cfg); validation_status(cfg) -> tuple[FeatureStatus, ...]
FeatureStatus(group, locked, text)        # groups: link_monitor, telemetry, ground_controls, air_unit
# ground_controls unlocks only with validation.ground_controls = "stage3:YYYY-MM-DD", air_unit only with "stage4:...".
# A new section needs: a frozen dataclass, a field on Config, a call in _build, and its keys in defaults.toml.
# _merge rejects unknown sections and keys with a warning. _problem takes the expected type from the default value:
# a list must be non-empty and its items have the type of the first default item. Numbers must be above zero
# unless the key is in _ANY_NUMBER. Ports are listed in _PORTS.
# preflight keys used here: worker_service, driver, module, power_param, interface_glob, channel.

# gcspanel.system.readers
CommandResult(returncode, stdout)
Readers (Protocol): run(argv) -> CommandResult | None; read_text(path) -> str | None; list_dir(path) -> tuple[str, ...] | None;
                    read_link(path) -> str | None; disk_free_mb(path) -> float | None; kernel_release() -> str | None
is_allowed_command(argv) -> bool          # systemctl is-active|is-enabled <unit>; nmcli -t -f DEVICE,STATE device status; iw dev <if> info
SystemReaders(timeout_s=2.0)              # run() raises ValueError for any other command

# gcspanel.mavlink.types
ArmedState: ARMED, DISARMED, UNKNOWN
LastKnown(state, t_utc, store_error=False)            # state UNKNOWN means never seen
ArmedView(state, heartbeat_age_s, last_known, last_known_age_s)
TelemetrySnapshot(armed: ArmedView, inspector, listener_ok, listener_detail, datagrams)

# gcspanel.mavlink.armed
LastKnownStore(path).load() -> LastKnown      # missing file: never seen; unreadable or damaged file: ARMED with store_error
LastKnownStore.save(state, t_utc)             # atomic; raises OSError
LastKnownStore.invalidate()                   # empties the file, or removes it when that fails
ArmedTracker(cfg.mavlink, store=...)          # store_error is set while a save fails

# gcspanel.monitor
LinkSnapshot: .t_mono .t_utc .connected .primary: StreamView | None .freq_mhz .channel .last_record_age_s ...
StreamView: .state: str .age_s .rx .metrics .best: AntennaView | None        # best.entry.rssi_avg: int | None
LinkMonitor.record(write: Callable[[SessionRecorder], None]) -> None       # no-op when not recording
# gcspanel.wfb.model: RxState values "OK", "FEC ACTIVE", "LOSS", ...; channel_to_freq_mhz(165) == 5825
# gcspanel.recorder: SessionRecorder.write_event(t_utc, event, **fields); write_check(t_utc, check_id, value)

# gcspanel.engine
EngineSnapshot(link, preflight, preflight_active, manual, host, telemetry: TelemetrySnapshot | None = None)
Command = Mark | SetNote | SetWindow | SetPreflightActive | SetManual        # SetManual(check_id, value)
MANUAL_CHECKS = ("antennas",)
Engine(cfg, *, clock, client, recorder, readers, listener=None, armed_store=None)   # .post(command) .step(timeout_s) .close()
build_engine(cfg, *, clock=None, record=True) -> Engine
# step(): apply commands, poll the client, receive telemetry, monitor.tick(), preflight, build the snapshot.
# The telemetry snapshot is built last. A preflight run uses one daemon thread and a result queue. Follow that pattern.

# gcspanel_app
theme: TOUCH_PX, SPACING_PX, colors, body_font(), value_font(), lines_height(metrics, lines), NO_VALUE, StateStyle(text, shape, color, dim), state_style(text)
#   shapes: "circle", "triangle", "square", "cross", "dash", "ring". No two states share a shape and color pair.
widgets: TouchButton, HoldButton(text, hold_ms).held, StateBadge.set_state(state, detail), Tile, BarMeter, Pager, PlotPanel
Session(engine, cfg, *, threaded=True): snapshot, exportFinished, failed signals; mark(), set_manual(check_id, value), ...; _post(command)
MainWindow(cfg: LoadedConfig, session, pages: Sequence[PageSpec])   # _show() dispatches by page type; _aged() ages a snapshot
shell.status_strip.telemetry_of(snap) -> TelemetrySnapshot | None
app.build_window(cfg, session) -> MainWindow; app.main(argv)        # flags --windowed, --exit-after; refuses root
# A page has about 1264 x 560 logical px at the minimum window size (1280 x 800). tests/gui/shell/test_window.py
# has a test that checks sizes and clipping at the minimum size for every page.
```

`tests/core/test_repo_rules.py` holds the lists `PROCESS_ALLOWED`, `BIND_ALLOWED`, `SEND_ALLOWED`, and `WRITE_ALLOWED`. `tests/gui/test_app_e2e.py` shows the end-to-end pattern: `SimServer` on port 0, a real `Engine` with `FakeClock`, a temporary data directory, and `Session(threaded=False)` with `pump()`.

### Ref C: configuration (S1)

New dataclasses `ControlsConfig`, `LaunchConfig`, `AirUnitConfig`, and the `Config` fields `controls`, `launch`, `air_unit`. New functions in `config.py`:

```python
def is_locked(cfg: Config, group: str) -> bool: ...      # from validation_status; KeyError for an unknown group
def air_unit_configured(cfg: Config) -> bool: ...        # host, identity_file, and known_hosts_file are all set
```

`config_rows` never returns the value of `air_unit.host`, `air_unit.identity_file`, or `air_unit.known_hosts_file`. It returns `(set)` when the value is not empty, and the empty text otherwise. The Settings view shows every row, and these three values must not appear on the screen (section 1.3).

Tracked defaults added to `defaults.toml`:

| Section | Key | Default | Rule for an override |
|---|---|---|---|
| `controls` | `launch` | `"pkexec"` | `"pkexec"` or `"sudo"` |
| `controls` | `power_presets` | `[1]` | Whole numbers 1 to 63, not empty. Rule 8: the tracked value changes only by owner decision |
| `controls` | `readback_interval_s`, `stale_after_s` | `2.0`, `3.0` | Above zero |
| `controls` | `helper_timeout_s`, `confirm_timeout_s` | `90.0`, `15.0` | Above zero. The helper's longest run is 70 s (Ref D) |
| `controls` | `command_max_age_s` | `2.0` | Above zero (O19) |
| `controls` | `hold_ms`, `override_hold_ms` | `1000`, `2000` | Whole numbers, at least 500 |
| `launch` | `qgc_command`, `viewer_command` | `[]`, `[]` | List of text, may be empty. The first item is an absolute path |
| `launch` | `video_port` | `5600` | Port |
| `launch` | `settle_s` | `5.0` | Above zero |
| `air_unit` | `host` | `""` | Empty, or an IP address literal. No name lookup |
| `air_unit` | `port`, `user` | `22`, `"root"` | Port. User matches `[a-z_][a-z0-9_-]*` |
| `air_unit` | `identity_file`, `known_hosts_file` | `""`, `""` | Empty, or an absolute or `~/` path with no white space |
| `air_unit` | `ssh_options` | `[]` | May be empty. Each item is `Name=value`. Name is one of `HostKeyAlgorithms`, `PubkeyAcceptedAlgorithms`, `KexAlgorithms`, `Ciphers`, `MACs`. Value matches `[A-Za-z0-9@.,+-]+` |
| `air_unit` | `wfb_file`, `telemetry_file` | `"/etc/wfb.conf"`, `"/etc/telemetry.conf"` | Absolute, matches `/[A-Za-z0-9._/-]+`, holds no `..` |
| `air_unit` | `display_keys_wfb` | `["channel", "driver_txpower_override"]` | Each matches `[a-z0-9_]+`. A name that matches the secret pattern in Ref F.2 is refused |
| `air_unit` | `display_keys_telemetry` | `["router", "channels"]` | Same |
| `air_unit` | `channel_allowlist` | `[165]` | Whole numbers 1 to 177, not empty. Rule 8 |
| `air_unit` | `power_allowlist` | `[]` | Whole numbers 1 to 63, may be empty (O11). Rule 8 |
| `air_unit` | `connect_timeout_s`, `command_timeout_s` | `5.0`, `15.0` | Above zero |
| `air_unit` | `reboot_timeout_s`, `poll_interval_s`, `link_wait_s` | `90.0`, `3.0`, `30.0` | Above zero |

The file names and key names of the air unit are from the owner's as-built record (research file 2.1). They are [SOURCE: owner's record], not observed by this project.

`_problem` gains two things: a list that may be empty, and an item type that is declared per key and not taken from the first default item. Every rule in the table gives a warning and keeps the earlier value, as for existing keys.

### Ref D: root helper (S4)

One file, `src/gcspanel/control/helper.py`. It imports only these standard-library modules: `__future__`, `collections.abc`, `dataclasses`, `fnmatch`, `json`, `os`, `re`, `stat`, `subprocess`, `sys`, `time`, `tomllib`, `typing`. It never imports `gcspanel`. It must run under the ground station's system Python 3.14 as well as 3.12 [PROPOSED until M5 stage 3], so it uses no syntax or module that either version lacks.

Installed form (by hand, at M5 stage 3, never by this build): the file is copied to `HELPER_PATH`, owned by root, mode 0755, with the first line `#!/usr/bin/python3 -I`.

```python
HELPER_PATH = "/usr/local/libexec/gcspanel-helper"
CONFIG_DIR = "/etc/gcspanel"
CONFIG_PATH = "/etc/gcspanel/helper.toml"
PROTOCOL = 1
COMMANDS: tuple[str, ...] = ("link-start", "link-stop", "link-restart", "set-power", "reload-driver")
EXIT: Mapping[str, int] = {"OK": 0, "USAGE": 2, "CONFIG": 3, "NOT_ALLOWED": 4, "ADAPTER": 5, "COMMAND_FAILED": 6, "TIMEOUT": 7}
COMMAND_TIMEOUT_S = 10.0

class Backend(Protocol):
    def euid(self) -> int: ...
    def run(self, argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None: ...   # (exit status, stdout); None: timed out or not started
    def read_text(self, path: str) -> str | None: ...
    def list_dir(self, path: str) -> tuple[str, ...] | None: ...
    def read_link(self, path: str) -> str | None: ...
    def owner_and_mode(self, path: str) -> tuple[int, int] | None: ...    # (uid, permission bits)
    def sleep(self, seconds: float) -> None: ...

class RealBackend: ...                    # the only code that touches the system; runs without a shell, PATH fixed to
                                          # /usr/sbin:/usr/bin:/sbin:/bin, LC_ALL=C
def is_helper_command(argv: tuple[str, ...]) -> bool: ...
def main(argv: Sequence[str], *, backend: Backend, stdout: TextIO) -> int: ...
# The file ends with: if __name__ == "__main__": sys.exit(main(sys.argv[1:], backend=RealBackend(), stdout=sys.stdout))
```

Command line: `<command>` alone, or `set-power <index>`. No option, and no interface, unit, module, or path argument (F-302). Anything else is `USAGE`.

Reply: exactly one line of JSON on standard output, then the exit status from `EXIT`.

```json
{"v": 1, "command": "set-power", "ok": true, "code": "OK", "detail": "", "steps": [["iw-set-txpower", 0]], "state": {"service": "active", "adapters": 1, "power_index": 1}}
```

`steps` lists each system command that ran, as a fixed step name and its exit status (`null` for a timeout). `state` is read after the steps and is for the action log only. The reply never holds an interface name or a path.

Root-owned configuration, `CONFIG_PATH`. Every key is required, and an unknown key is an error.

| Key | Shipped value | Rule |
|---|---|---|
| `worker_service` | `"wifibroadcast@gs"` | `[A-Za-z0-9@._-]+`, no leading `-` |
| `module` | `"88XXau_wfb"` | `[A-Za-z0-9_]+` |
| `driver` | `"rtl88xxau_wfb"` | `[A-Za-z0-9_]+` |
| `power_param` | `"rtw_tx_pwr_idx_override"` | `[A-Za-z0-9_]+` |
| `interface_glob` | `"wlx*"` | `[a-z0-9*?]+` |
| `power_allowlist` | `[1]` | Whole numbers 1 to 63, not empty. Shipped with the bench index only (F-303) |
| `reload_wait_s` | `10` | Whole number 1 to 30 |

Checks, in this order. The first failure ends the run, before any system command.

1. Arguments. Failure: `USAGE`.
2. `backend.euid()` is 0. Failure: `CONFIG`, "must run as root".
3. `HELPER_PATH`, `CONFIG_DIR`, and `CONFIG_PATH` are each owned by uid 0 and not writable by group or others. Failure: `CONFIG`.
4. The configuration parses and every key passes its rule. Failure: `CONFIG`.
5. For `set-power`: the index is a whole number, is 1 to 63, and is in `power_allowlist`. 0 is rejected. Failure: `NOT_ALLOWED`.
6. Adapter count: the names under `/sys/class/net` that match `interface_glob` and whose `device/driver` link ends in `driver`. The rule per command is in the table below. Failure: `ADAPTER`.

| Command | Adapter rule (O3) | Steps |
|---|---|---|
| `link-start` | Exactly one | `systemctl start <unit>` |
| `link-restart` | Exactly one | `systemctl restart <unit>` |
| `link-stop` | None | `systemctl stop <unit>` |
| `set-power N` | Exactly one | `iw dev <if> set txpower fixed -<N*100>`. Then read the module parameter. A value other than N is `COMMAND_FAILED`, "read-back differs" |
| `reload-driver` | Not more than one | `systemctl stop <unit>`. `modprobe -r <module>`. `modprobe <module>`. Count adapters every 0.5 s until there is exactly one, for at most `reload_wait_s`. `systemctl start <unit>` |

Each step runs with `COMMAND_TIMEOUT_S`, so the longest run is four steps and the wait: 70 s. A step with a nonzero exit status is `COMMAND_FAILED`. A step that returns `None` is `TIMEOUT`. Both end the run, with two exceptions in `reload-driver`. If `modprobe -r` fails, the helper runs `systemctl start <unit>` to restore the link and then reports `COMMAND_FAILED`. If no single adapter appears after the reload, the helper reports `ADAPTER` and does not start the service.

`is_helper_command` accepts exactly these shapes, and `RealBackend.run` raises `ValueError` for any other: `systemctl start|stop|restart|is-active <unit>`, `modprobe -r <module>`, `modprobe <module>`, `iw dev <interface> set txpower fixed -<digits>00`. `<interface>` matches `[a-z0-9]+`.

### Ref G: system behavior that the helper and the fake assume

The helper (S4) and the fake ground system (S5) are both written from this section and not from each other (risk K13). S7 then runs one against the other.

1. `systemctl start|stop|restart <unit>` needs root and exits 0 on success. `systemctl is-active <unit>` prints one of `active`, `inactive`, `failed`, `activating`, `deactivating`.
2. At service start, WFB-ng sets the region, monitor mode, and the channel on the adapter. It sets transmit power only when its `wifi_txpower` option is set, and the as-built configuration does not set it. A service start or restart therefore leaves the power index override unchanged. [SOURCE: WFB-ng `release-26.11`, `server.py`, `init_wlans`; research file 2.1]
3. `iw dev <if> set txpower fixed <mBm>` reaches the driver's set-power handler. The handler divides the value by 100. A negative result sets the module-wide variable `rtw_tx_pwr_idx_override` to its absolute value. A result of zero or more clears the override to 0. The handler then applies the power level at once. So index N is set with the value `-(N*100)`. WFB-ng passes negative values to `iw` in the same way. [SOURCE: rtl8812au `v5.2.20`, `ioctl_cfg80211.c`, `cfg80211_rtw_set_txpower`. Never run on the target hardware: gap G7]
4. The override is a module parameter with mode 0644. Any user can read it at `/sys/module/<module>/parameters/<power_param>`. It is one value for every adapter that uses the driver. The read-back proves the driver's variable. It does not prove the radiated power. [SOURCE: `os_intfs.c`]
5. The override is not persisted. After a driver reload it has the value from the modprobe configuration. [SOURCE: research file 2.2]
6. Driver reload, as the owner does it by hand: remove the module, load it, wait about 3 s, start the service. Stopping the service before the removal is [PROPOSED]. Whether `modprobe -r` fails while the service runs is not known. The fake models it as a failure.
7. After a reload and before the service starts, the adapter is not in monitor mode [PROPOSED].
8. The values N that the driver accepts are 0 to 63. The driver bounds a larger value. [SOURCE: research file 1.2 item 15]
9. `iw dev <if> info` prints indented lines. The two that the panel reads are `type <mode>` (for example `type monitor`, `type managed`) and `channel <number> (<frequency> MHz), ...`. The M1 preflight check reads them with the patterns `^\s*type (\S+)` and `^\s*channel ([0-9]+)`. The channel line is absent when no channel is set.
10. An adapter is a name under `/sys/class/net` that matches the interface glob and whose `device/driver` link ends in the driver name. The helper and the read-back count adapters in this same way.

### Ref E: ground controls (package `gcspanel.control`)

#### E.1 `control/types.py` (S2)

```python
class Action(StrEnum):
    LINK_START = "link-start"; LINK_STOP = "link-stop"; LINK_RESTART = "link-restart"
    RELOAD_DRIVER = "reload-driver"; SET_POWER = "set-power"
RECOVERY_ACTIONS: frozenset[Action]       # LINK_START, LINK_RESTART, RELOAD_DRIVER
class Permit(StrEnum):
    ALLOWED = "ALLOWED"; BLOCKED = "BLOCKED"; OVERRIDE = "OVERRIDE ONLY"
@dataclass(frozen=True)
class Decision:
    permit: Permit; reason: str
@dataclass(frozen=True)
class GroundState:                        # every field is read from the system; None: could not be read
    service: str | None; adapters: int | None; power_index: int | None
    mode: str | None; channel: int | None
    read_mono: float; read_utc: float
@dataclass(frozen=True)
class GroundView:
    state: GroundState; age_s: float; stale: bool
class Outcome(StrEnum):
    RUNNING = "RUNNING"; CHECKING = "CHECKING"; CONFIRMED = "CONFIRMED"
    NOT_CONFIRMED = "NOT CONFIRMED"; FAILED = "FAILED"; REFUSED = "REFUSED"
@dataclass(frozen=True)
class ActionResult:
    number: int; action: Action; index: int | None; override: bool
    outcome: Outcome; detail: str
    started_utc: float; finished_utc: float | None
    helper_code: str | None               # a code from the helper, or "LAUNCH"; None when the helper did not run
    before: GroundState | None; after: GroundState | None
@dataclass(frozen=True)
class LauncherView:
    name: str; label: str; available: bool; reason: str       # name: "qgc" or "viewer"
Launcher = Callable[[tuple[str, ...], float], tuple[int, str] | None]    # starts the helper: argv, timeout gives (exit status, stdout); None: not started or timed out
@dataclass(frozen=True)
class ControlsSnapshot:
    locked: bool; lock_text: str; demo: bool
    permits: Mapping[str, Decision]       # one entry per Action value
    ground: GroundView | None             # None before the first read
    busy: Action | None
    last: ActionResult | None
    power_presets: tuple[int, ...]
    log_ok: bool
    launchers: tuple[LauncherView, ...] = ()
```

#### E.2 `control/interlock.py` (S6)

```python
def decide(action: Action, armed: ArmedView | None) -> Decision: ...     # pure; first match wins
def last_known_text(armed: ArmedView | None) -> str: ...                 # "last heartbeat: DISARMED, 14 min ago"; "never seen"
```

| Order | Condition | Recovery actions | `link-stop`, `set-power` | Reason text starts with |
|---|---|---|---|---|
| 1 | `armed` is `None` (telemetry is off, O8) | BLOCKED | BLOCKED | "telemetry is off" |
| 2 | State ARMED | BLOCKED | BLOCKED | "vehicle is ARMED" |
| 3 | State DISARMED | ALLOWED | ALLOWED | "vehicle is DISARMED" |
| 4 | State UNKNOWN, `last_known.store_error` | BLOCKED | BLOCKED | "armed state cannot be saved" |
| 5 | State UNKNOWN, last known ARMED | BLOCKED | BLOCKED | "last known state is ARMED" |
| 6 | State UNKNOWN, last known DISARMED or never seen | OVERRIDE ONLY | BLOCKED | "no heartbeat" |

This is the matrix of PRD 6.6 with the owner's decision of 2026-12-31 as row 4. Rows 5 and 6 read `last_known.state`. The states ARMED and DISARMED mean a heartbeat not older than `mavlink.heartbeat_timeout_s`: the tracker reports UNKNOWN after that.

#### E.3 `control/client.py`, `control/readback.py`, `control/actionlog.py` (S7)

```python
# client.py                               (Launcher comes from control/types.py)
@dataclass(frozen=True)
class HelperReply:
    ok: bool; code: str; detail: str; exit_status: int | None
    steps: tuple[tuple[str, int | None], ...]; state: Mapping[str, object]
def helper_argv(launch: str, action: Action, index: int | None) -> tuple[str, ...]: ...
#   "pkexec": ("pkexec", HELPER_PATH, <command>[, <index>])     "sudo": ("sudo", "-n", HELPER_PATH, <command>[, <index>])
def is_launch_command(argv: tuple[str, ...]) -> bool: ...
class HelperClient:
    def __init__(self, launch: str, *, launcher: Launcher | None = None, timeout_s: float = 90.0) -> None: ...
    def call(self, action: Action, index: int | None = None) -> HelperReply: ...     # never raises

# readback.py
def read_ground_state(cfg: Config, readers: Readers, clock: Clock) -> GroundState: ...   # never raises; uses only is_allowed_command shapes
def expectation_met(action: Action, index: int | None, state: GroundState) -> bool: ...

# actionlog.py
class ActionLog:
    def __init__(self, directory: Path, *, clock: Clock) -> None: ...     # file: directory/actions/actions.jsonl, opened at the first write
    @property
    def ok(self) -> bool: ...                                             # False after a failed write, until a write succeeds
    def write(self, kind: str, **fields: object) -> bool: ...             # one JSON line, flushed and synced; False on OSError
```

`HelperClient.call`: the default launcher starts the process without a shell and waits at most `timeout_s`. It does not try to end a helper that is still running after the timeout, because a root process cannot be signaled by the user, and the helper bounds its own steps. A reply is valid when standard output holds one JSON object with `"v": 1` and a `code` from `EXIT`. Anything else gives `HelperReply(ok=False, code="LAUNCH", ...)`. The detail names the cause in general words: exit status 126 "not authorized", 127 "helper or launcher not found", `None` "no answer in time", other "no valid reply".

`read_ground_state`: `service` from `systemctl is-active <preflight.worker_service>`. `adapters` is the adapter count of Ref G item 10, with `preflight.interface_glob` and `preflight.driver`. `power_index` from `/sys/module/<module>/parameters/<power_param>`. `mode` and `channel` from `iw dev <if> info` when there is exactly one adapter.

`expectation_met`: `link-start` and `link-restart` need `service == "active"`. `link-stop` needs `service == "inactive"`. `set-power N` needs `power_index == N`. `reload-driver` needs `adapters == 1` and `service == "active"`.

Action log line: `{"t": <utc>, "kind": <kind>, ...fields}`. Kinds: `intent`, `result`, `refused`, `bench_intent`, `bench_step`, `bench_result`. Fields that every action line carries: `number`, `action`, `index` or `value`, `override`, `armed` (state text), `last_known` (state text), `last_known_age_s`, `demo`. A `result` line adds `outcome`, `detail`, `helper_code`, `steps`, `before`, and `after`.

#### E.4 `control/service.py` (S10) and `control/launch.py` (S11)

```python
# service.py
class GroundControls:
    def __init__(self, cfg: Config, *, clock: Clock, readers: Readers, client: HelperClient,
                 log: ActionLog, demo: bool = False, threaded: bool = True) -> None: ...
    def set_active(self, active: bool) -> None: ...          # read-back runs only while active or while an action is checked
    def request(self, action: Action, index: int | None, override: bool, armed: ArmedView | None,
                *, age_s: float = 0.0) -> None: ...          # age_s: how long the command waited before this call
    def tick(self, armed: ArmedView | None) -> ControlsSnapshot: ...      # never blocks
    def close(self) -> None: ...

# launch.py
Spawn = Callable[[tuple[str, ...]], bool]                    # starts a detached process; False when it could not start
def is_app_command(argv: tuple[str, ...]) -> bool: ...
class AppLauncher:
    def __init__(self, cfg: LaunchConfig, *, clock: Clock, readers: Readers, spawn: Spawn | None = None) -> None: ...
    def refresh(self) -> None: ...                           # reads the bound UDP ports; cheap
    def views(self) -> tuple[LauncherView, ...]: ...         # only the applications whose command is configured
    def start(self, name: str) -> tuple[bool, str]: ...      # (started, reason)
```

`GroundControls.request` applies these gates in order. The first that fails makes the result REFUSED with that reason. A refusal is logged when the log can be written.

1. Not expired: `age_s` is not above `controls.command_max_age_s`. Reason: "command expired" (O19).
2. Not locked: `is_locked(cfg, "ground_controls")` is false, or `demo` is true.
3. No action is running or being checked.
4. For `set-power`: `index` is in `controls.power_presets`. For other actions: `index` is `None`.
5. `decide(action, armed)`: BLOCKED refuses. OVERRIDE ONLY refuses unless `override` is true. For ALLOWED, the action runs as a normal action and `override` is recorded as false.
6. The `intent` line is written and synced. If `write` returns false, the reason is "action log cannot be written" (O6).

`ControlsSnapshot.locked` is `is_locked(cfg, "ground_controls") and not demo`.

Then one worker thread calls the helper. `tick` collects the reply. With `threaded=False` the helper call and the read-back run inside `tick`, which is for tests only. A reply that is not `ok` gives FAILED with the helper's code. An `ok` reply gives CHECKING: the service reads the ground state again at once and at each read-back interval, until `expectation_met` is true (CONFIRMED) or `controls.confirm_timeout_s` passes (NOT CONFIRMED, with what was read). The `result` line is written at the end. The displayed state is the unprivileged read-back, never the helper's reply and never the request (rule 4).

Read-back runs on a second worker thread at `controls.readback_interval_s`, as the preflight run does. `GroundView.stale` is true when `age_s` exceeds `controls.stale_after_s`.

`AppLauncher`: a command is an argument list from configuration. `is_app_command` accepts it when the first item is an absolute path. `start` refuses when the name is not configured, when a socket is bound to `launch.video_port` ("video port in use"), or within `launch.settle_s` of an earlier start. The port check parses `/proc/net/udp` and `/proc/net/udp6` through `Readers.read_text` [PROPOSED: not observed on the target]. An unreadable file makes both applications unavailable, with the reason "port state unknown". The default spawn starts the process detached, without a shell, with no standard streams.

#### E.5 Engine additions (S13, S20)

```python
@dataclass(frozen=True)
class RunControl:
    action: Action; index: int | None = None; override: bool = False
@dataclass(frozen=True)
class SetControlsActive:
    active: bool
@dataclass(frozen=True)
class LaunchApp:
    name: str
@dataclass(frozen=True)
class RunBench:                           # S20
    op: BenchOp; value: int | None = None
@dataclass(frozen=True)
class SetBenchActive:                     # S20
    active: bool

EngineSnapshot.controls: ControlsSnapshot | None = None       # S13
EngineSnapshot.bench: BenchSnapshot | None = None             # S20
Engine.__init__(..., controls: GroundControls | None = None, apps: AppLauncher | None = None,
                bench: BenchService | None = None)
build_engine(cfg, *, clock=None, record=True, demo=False) -> Engine
```

All additions are keyword arguments and fields with defaults. No existing signature changes.

Order inside `step`, which is a safety rule. `Engine.post` records the monotonic time of each `RunControl` and `RunBench`. The engine does not apply these two commands with the other commands at the start of the step. It holds them until the telemetry of the same step has been received and the `ArmedView` of that step exists. Then it calls `request` with that view and with `age_s`, the time since the post. The service refuses an old command (O19). In `close`, held and queued `RunControl`, `RunBench`, and `LaunchApp` commands are discarded and not applied: no helper and no remote operation starts during shutdown.

In `step`, the telemetry snapshot is built before the controls. `armed` is `telemetry.armed`, or `None` when there is no telemetry. Then `controls.tick(armed)` and `bench.tick(armed, link)`. The engine sets `ControlsSnapshot.launchers` from `apps.views()` and calls `apps.refresh()` at most once per second while the controls are active. When `last` reaches a final outcome, the engine writes one event to the session log through `LinkMonitor.record`: `write_event(t, "control", number=..., action=..., outcome=...)`, or `"bench"` for a bench result. A `LaunchApp` writes `write_event(t, "launch", name=..., started=...)`. It has no entry in the action log.

Without `demo`, `build_engine` creates all three objects: `HelperClient(cfg.controls.launch, timeout_s=cfg.controls.helper_timeout_s)`, the real readers, `ActionLog(data_dir)`, an `AppLauncher`, and `SshTransport(cfg.air_unit)` when `air_unit_configured(cfg)`, else no transport. With `demo`, it creates the two services from the parts of `gcspanel.sim.demo` and no `AppLauncher`. The demo path creates no `HelperClient` with a real launcher, no `SshTransport`, and nothing that can start a process.

#### E.6 Fakes for the ground side (S5, S13)

```python
# sim/ground.py (S5)
class FakeGroundSystem:
    def __init__(self, *, clock: Clock | None = None, service: str = "active", adapters: int = 1,
                 power_index: int = 1, boot_power_index: int = 1, channel: int = 165) -> None: ...
    @property
    def backend(self) -> FakeBackend: ...                 # satisfies helper.Backend (Ref D) by structure, without importing it
    @property
    def readers(self) -> FakeReaders: ...                 # satisfies system.readers.Readers
    commands: list[tuple[str, ...]]                       # every argv passed to backend.run, in order
    helper_config: str                                    # TOML text served at CONFIG_PATH; interface_glob is "sim*"
    euid: int                                             # default 0
    def set_owner(self, path: str, uid: int, mode: int) -> None: ...
    def fail_next(self, *argv_prefix: str, exit_status: int = 1) -> None: ...
    def hang_next(self, *argv_prefix: str) -> None: ...   # that run returns None
    adapters_after_reload: int                            # default 1
    polls_before_adapter: int                             # list_dir calls before the adapter is back, default 2
    launch_exit: int | None                               # when set, the launcher returns this status and no reply
    def launcher(self, helper_main: Callable[..., int]) -> Launcher: ...   # checks the argv shape, runs helper_main in-process
    # read-only views of the modeled state, for tests: service, adapters, power_index, mode, channel
```

The model follows Ref G. `systemctl start` with no adapter leaves the service `failed`. A start sets monitor mode and the channel. `modprobe -r` fails while the service is active (Ref G item 6), and otherwise removes the adapter. `modprobe` brings `adapters_after_reload` adapters back after `polls_before_adapter` polls, in managed mode, with the power index at `boot_power_index`. `iw ... set txpower fixed -N00` sets the index to N. A value of zero or more sets it to 0. `backend.sleep` advances the clock when one was given. The interface name is `sim0`.

```python
# sim/demo.py (S13; S20 adds the transport)
@dataclass(frozen=True)
class DemoParts:
    cfg: Config                                           # the given configuration with the fake's names
    readers: Readers; client: HelperClient; transport: Transport | None
def demo_parts(cfg: Config, *, clock: Clock) -> DemoParts: ...
```

### Ref F: air unit (package `gcspanel.airunit`)

The air unit is reached only over Ethernet on the bench. The panel runs five fixed remote operations and nothing else (F-402).

#### F.1 `airunit/types.py` (S2)

```python
class Connection(StrEnum):
    NOT_CONFIGURED = "NOT CONFIGURED"; CONNECTED = "CONNECTED"; UNREACHABLE = "UNREACHABLE"
    AUTH_FAILED = "AUTH FAILED"; HOST_KEY = "HOST KEY MISMATCH"; ERROR = "ERROR"

@dataclass(frozen=True)
class ReadFiles: ...
@dataclass(frozen=True)
class Backup: ...
@dataclass(frozen=True)
class SetKey:
    key: str; value: int
@dataclass(frozen=True)
class Apply: ...
@dataclass(frozen=True)
class Restore: ...
RemoteOp = ReadFiles | Backup | SetKey | Apply | Restore

@dataclass(frozen=True)
class RemoteResult:
    connection: Connection
    exit_status: int | None               # of the remote command; None when it did not run
    stdout: bytes                         # only ReadFiles uses it; never logged, never shown
class Transport(Protocol):
    def run(self, op: RemoteOp) -> RemoteResult: ...      # never raises

@dataclass(frozen=True)
class AirFiles:
    wfb: Mapping[str, str]; telemetry: Mapping[str, str]  # display keys only
    hidden: int                                           # number of keys that are not shown
    channel: int | None; power_index: int | None          # the two writable keys
    has_backup: bool; backup_channel: int | None; backup_power_index: int | None
    uptime_s: float | None
    read_mono: float; read_utc: float

class BenchOp(StrEnum):
    READ = "read"; SET_POWER = "set-power"; SET_CHANNEL = "set-channel"; RESTORE = "restore"
class BenchOutcome(StrEnum):
    RUNNING = "RUNNING"; CONFIRMED = "CONFIRMED"; FILE_ONLY = "FILE ONLY"; NOT_CONFIRMED = "NOT CONFIRMED"
    NO_READBACK = "NO READ-BACK"; FAILED = "FAILED"; REFUSED = "REFUSED"
@dataclass(frozen=True)
class JobStep:
    name: str; state: Literal["pending", "running", "done", "failed", "skipped"]; detail: str
@dataclass(frozen=True)
class BenchResult:
    number: int; op: BenchOp; value: int | None
    outcome: BenchOutcome; detail: str; steps: tuple[JobStep, ...]
    started_utc: float; finished_utc: float | None
    file_value: int | None                # the value read from the file after the operation
    ground_note: str                      # what the ground side observed, in words
@dataclass(frozen=True)
class BenchSnapshot:
    locked: bool; lock_text: str; demo: bool; configured: bool
    gate: Decision                        # ALLOWED or BLOCKED, with the reason
    props_off: bool
    connection: Connection; connection_age_s: float | None
    files: AirFiles | None; files_age_s: float | None; files_stale: bool
    busy: BenchOp | None
    last: BenchResult | None
    channel_allowlist: tuple[int, ...]; power_allowlist: tuple[int, ...]
    log_ok: bool
```

#### F.2 `airunit/ops.py` and `airunit/conf.py` (S8)

```python
# ops.py
KEY_CHANNEL = "channel"
KEY_POWER = "driver_txpower_override"
WRITABLE_KEYS: frozenset[str]             # exactly the two keys above
BACKUP_SUFFIX = ".gcspanel.bak"
MARKER = "@@gcspanel@@"
def check_op(op: RemoteOp, cfg: AirUnitConfig) -> str | None: ...     # None when the operation is allowed, else the reason
def render(op: RemoteOp, cfg: AirUnitConfig) -> str: ...              # raises ValueError when check_op gives a reason

# conf.py
SECRET_NAME: re.Pattern[str]              # key|pass|secret|psk|token|ssid|link_id, any letter case
def read_view(data: bytes, cfg: AirUnitConfig, *, clock: Clock) -> AirFiles | None: ...   # None: the output is not a complete read
```

`check_op` allows `SetKey` only when the key is in `WRITABLE_KEYS` and the value is in the matching allowlist (`channel_allowlist` for the channel, 1 to 177; `power_allowlist` for the power index, 1 to 63). It checks the two configured file paths against the rule in Ref C again.

`render` returns exactly these strings. `<wfb>` and `<tel>` are the configured paths. These are the only commands that the panel sends to an air unit.

| Operation | Command |
|---|---|
| `ReadFiles` | `cat /proc/uptime; echo @@gcspanel@@; cat <wfb>; echo; echo @@gcspanel@@; cat <tel>; echo; echo @@gcspanel@@; cat <wfb>.gcspanel.bak 2>/dev/null; echo; echo @@gcspanel@@` |
| `Backup` | `cp -p <wfb> <wfb>.gcspanel.bak` |
| `SetKey(key, value)` | `sed -i 's/^<key>=.*/<key>=<value>/' <wfb>` |
| `Apply` | `reboot` |
| `Restore` | `cp -p <wfb>.gcspanel.bak <wfb>` |

Consequences that tests assert. The only paths written are `<wfb>` and `<wfb>.gcspanel.bak`, so a factory backup under another name is never overwritten (F-405). The telemetry file appears only after `cat`, so the RC channel monitoring setting is never written (F-405). No command reads a key file. `sed` changes an existing line and never adds one.

File syntax [SOURCE: owner's record, not observed]: one `key=value` per line. White space around the key and the value is dropped. One pair of surrounding quotes is dropped. A line that starts with `#`, an empty line, and a line without `=` are ignored. The last line for a key wins.

`read_view` splits the output at the marker lines into uptime, WFB file, telemetry file, and backup. It keeps only the display keys of each file, and it never keeps a key whose name matches `SECRET_NAME`, even if configuration lists it (F-403). `hidden` counts the other keys. The two writable keys are parsed as whole numbers into `channel` and `power_index`, and from the backup into the two `backup_` fields. A value that is not a whole number gives `None`. `has_backup` is true when the backup part holds at least one key. The raw text and the unshown values are discarded before the function returns.

#### F.3 `airunit/transport.py` (S14)

```python
Runner = Callable[[tuple[str, ...], float], tuple[int, bytes, bytes] | None]    # argv, timeout: (exit status, stdout, stderr)
def ssh_argv(cfg: AirUnitConfig, command: str, *, home: str) -> tuple[str, ...]: ...
def is_ssh_command(argv: tuple[str, ...]) -> bool: ...
def classify(exit_status: int | None, stderr: bytes) -> Connection: ...
class SshTransport:
    def __init__(self, cfg: AirUnitConfig, *, runner: Runner | None = None, home: str | None = None) -> None: ...
    def run(self, op: RemoteOp) -> RemoteResult: ...
```

`ssh_argv` returns exactly this, in this order. `<kh>` and `<id>` are the configured paths with a leading `~/` expanded from `home`.

```text
ssh -F none -T
  -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=<kh> -o GlobalKnownHostsFile=/dev/null
  -o UpdateHostKeys=no -o IdentitiesOnly=yes -o IdentityFile=<id> -o IdentityAgent=none
  -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no
  -o ForwardAgent=no -o ClearAllForwardings=yes -o ControlMaster=no -o ControlPath=none
  -o ConnectTimeout=<whole seconds> -o LogLevel=ERROR
  [-o <item> for each item of air_unit.ssh_options]
  -p <port> -l <user> -- <host> <command>
```

The host key is pinned by the owner's known-hosts file, and an unknown or changed key ends the connection (F-401). The panel never reads the identity file or the known-hosts file itself. `-F none` keeps the user's SSH configuration out, so the algorithm options that an old server needs come from `air_unit.ssh_options`. `<command>` is always a string from `render`.

The default runner starts `ssh` without a shell, with no standard input, with `LC_ALL=C`, and without `DISPLAY` and `SSH_ASKPASS` in the environment, and waits at most `air_unit.command_timeout_s`.

`classify` [PROPOSED: message texts of the OpenSSH client, not observed against the air unit]: `None` (timeout) is UNREACHABLE. An exit status other than 255 is CONNECTED, because the remote command ran. For 255, the error text decides: "Host key verification failed" or "HOST IDENTIFICATION HAS CHANGED" is HOST_KEY. "Permission denied" is AUTH_FAILED. "timed out", "No route to host", "Connection refused", or "Network is unreachable" is UNREACHABLE. Anything else is ERROR. The error text is used only here. It can hold the address, so it is never returned, logged, or shown.

For `Apply`, a connection that ends as the air unit restarts is expected. The transport reports what happened, and the service does not judge `Apply` by its result.

#### F.4 `airunit/service.py` (S17)

```python
def bench_gate(armed: ArmedView | None) -> Decision: ...     # pure
class BenchService:
    def __init__(self, cfg: Config, *, clock: Clock, transport: Transport | None, log: ActionLog,
                 sleep: Callable[[float], None] = time.sleep, demo: bool = False, threaded: bool = True) -> None: ...
    def set_active(self, active: bool) -> None: ...
    def set_props_off(self, value: bool) -> None: ...
    def request(self, op: BenchOp, value: int | None, armed: ArmedView | None, *, age_s: float = 0.0) -> None: ...
    def tick(self, armed: ArmedView | None, link: LinkSnapshot) -> BenchSnapshot: ...     # never blocks
    def close(self) -> None: ...
```

`bench_gate` (O12), first match wins:

| Order | Condition | Permit | Reason text starts with |
|---|---|---|---|
| 1 | `armed` is `None` (telemetry is off) | BLOCKED | "telemetry is off" |
| 2 | State ARMED | BLOCKED | "vehicle is ARMED" |
| 3 | State DISARMED | ALLOWED | "vehicle is DISARMED" |
| 4 | State UNKNOWN, last known ARMED | BLOCKED | "last known state is ARMED" |
| 5 | State UNKNOWN, last known DISARMED or never seen | ALLOWED | "no heartbeat" |

Row 1 exists because the stored state is not read while telemetry is off, so a last known ARMED state could not block. Its reason adds "enable telemetry to use the bench page". A bench air unit with no flight controller is row 5, not row 1: telemetry is on and no heartbeat arrives (F-406). Row 4 includes a stored state that cannot be trusted, because the store loads it as ARMED. Its reason adds the age of the last known state and "a DISARMED heartbeat unblocks the bench page". `store_error` alone does not block: with a last known DISARMED state it is row 5. The gate never gives OVERRIDE ONLY. There is no override on the bench page.

`request` applies these gates in order. The first that fails makes the result REFUSED with that reason.

1. Not expired: `age_s` is not above `controls.command_max_age_s` ("command expired", O19).
2. Not locked: `is_locked(cfg, "air_unit")` is false, or `demo` is true.
3. A transport exists ("air unit is not configured").
4. `bench_gate(armed)` is ALLOWED.
5. No operation is running.
6. For every operation except READ: `props_off` is true ("confirm that the propellers are off").
7. For SET_POWER and SET_CHANNEL: `check_op(SetKey(...))` gives no reason.
8. For every operation except READ: the `bench_intent` line is written and synced (O6).

`BenchSnapshot.locked` is `is_locked(cfg, "air_unit") and not demo`. `configured` is true when a transport exists.

The gate is checked again while an operation runs. `tick` stores the newest `bench_gate` result where the worker can read it. The worker reads it before the backup, before the write or the restore, and before the restart. A BLOCKED gate ends the operation as FAILED with the gate's reason, and the detail says whether the file was already changed.

One worker thread runs the remote steps and reports each step through a queue. `tick` turns the queue into `BenchResult.steps`. With `threaded=False` the remote steps run inside `tick`, which is for tests only.

| Operation | Steps, in order |
|---|---|
| READ | 1 read |
| SET_POWER, SET_CHANNEL | 1 read. 2 backup. 3 write. 4 check file. 5 restart. 6 wait. 7 check file again. 8 ground link |
| RESTORE | 1 read. 2 restore. 3 check file. 4 restart. 5 wait. 6 check file again. 7 ground link |

Step rules:

- read: `ReadFiles` must give CONNECTED and a complete `AirFiles`. Otherwise FAILED. For a set operation, the key must be present, else FAILED, "key not found in the file". If it already has the requested value, the steps from backup to "check file again" are skipped, the detail is "already set, nothing changed", and the outcome comes from the ground link step alone. The file can hold a value that the radio does not use yet, so this case is not CONFIRMED without the ground check. For RESTORE, there must be a backup whose channel and power values are both within the allowlists, else FAILED with the reason (O13).
- backup, write, restore: exit status 0, else FAILED.
- check file: a new `ReadFiles`. The file must hold the requested value (for RESTORE, the backup's values). Otherwise FAILED, "the file did not change", and there is no restart.
- restart: `Apply`. Its result is logged and not judged.
- wait: `ReadFiles` every `air_unit.poll_interval_s` until a read shows an uptime lower than the time that has passed since `Apply` was sent. That is true only after a restart, also for a unit that had started just before. If no read succeeds within `air_unit.reboot_timeout_s`: NO READ-BACK. If reads succeed and none shows a restart: NOT CONFIRMED, "the air unit did not restart".
- check file again: the value must still match, else NOT CONFIRMED.
- ground link: done in `tick`, from the `LinkSnapshot`, for at most `air_unit.link_wait_s`. "Receiving" means that the primary stream's state is OK, FEC ACTIVE, or LOSS. For SET_CHANNEL: receiving on `channel_to_freq_mhz(value)` is CONFIRMED, receiving on another frequency is NOT CONFIRMED, and not receiving is FILE ONLY. For SET_POWER and RESTORE: receiving is CONFIRMED, and not receiving is FILE ONLY. `ground_note` states what was seen. For SET_POWER it gives the best RSSI before and after and says that RSSI is information and not proof of the power index.

`set_active(True)` starts one READ when gates 2 to 5 pass. There is no polling (O14). `files_stale` is true when `files_age_s` exceeds `controls.stale_after_s`. `props_off` starts false in each session and returns to false when the gate becomes BLOCKED. Every step of a changing operation is logged as `bench_step`, and the end as `bench_result`, with the key name and the numbers only.

#### F.5 `sim/airunit.py` (S12)

```python
class FakeAirUnit:                        # satisfies Transport
    def __init__(self, *, clock: Clock, channel: int = 132, power_index: int = 58, uptime_s: float = 500.0) -> None: ...
    ops: list[RemoteOp]                   # every operation received, in order
    connection: Connection                # what the next calls report; default CONNECTED
    write_ignored: bool                   # SetKey reports success and changes nothing
    restart_ignored: bool                 # Apply does not restart
    down_reads: int                       # ReadFiles calls that are UNREACHABLE after a restart, default 2
    never_returns: bool                   # UNREACHABLE for ever after a restart
    def remove_key(self, key: str) -> None: ...
    # for tests: wfb_text, backup_text, radio_channel, radio_power_index (the values in effect since the last restart)
```

It interprets operations, not command strings. Its files are synthetic: a comment line, the two writable keys, several other keys, and one line `link_id=SYNTHETIC-NOT-A-REAL-ID` that must never reach a view. The uptime follows the clock. A restart sets it back to zero and copies the file values to the `radio_` values. S14 checks the real command strings against real `sh`, `cat`, `cp`, and `sed`, so that the fake and the templates cannot share one wrong idea unseen (risk K13).

### Ref H: GUI (package `gcspanel_app`)

Every color, font, and size comes from `theme.py`. Pages read snapshot types and emit signals. Nothing in the GUI starts a process or opens a socket or a file.

```python
# theme.py (S3): state_style gains a style for each of these texts
#   ALLOWED, BLOCKED, OVERRIDE ONLY, LOCKED, RUNNING, CHECKING, CONFIRMED, NOT CONFIRMED, FAILED, REFUSED,
#   FILE ONLY, NO READ-BACK, NOT CONFIGURED, CONNECTED, UNREACHABLE, AUTH FAILED, HOST KEY MISMATCH, ERROR
# A seventh shape, "diamond", may be added (theme.py and widgets/badge.py) to keep every shape and color pair unique.

# widgets/confirm.py (S3)
class ConfirmHoldDialog(QDialog):
    confirmed = Signal()
    def __init__(self, parent: QWidget | None = None) -> None: ...
    def open_for(self, *, title: str, lines: Sequence[str], statement: str | None, hold_text: str, hold_ms: int) -> None: ...
    statement_button: TouchButton         # checkable; hidden when statement is None
    hold_button: HoldButton
    cancel_button: TouchButton

# pages/controls.py (S9)
class ControlsPage(QWidget):
    actionRequested = Signal(str, int, bool)      # Action value, index or -1, override
    launchRequested = Signal(str)
    activeChanged = Signal(bool)                  # follows showEvent and hideEvent
    def __init__(self, cfg: Config) -> None: ...
    def apply_controls(self, controls: ControlsSnapshot | None, armed: ArmedView | None) -> None: ...

# pages/bench.py (S18)
class BenchPage(QWidget):
    readRequested = Signal()
    changeRequested = Signal(str, int)            # BenchOp value, value
    restoreRequested = Signal()
    propsToggled = Signal(bool)
    activeChanged = Signal(bool)
    def __init__(self, cfg: Config) -> None: ...
    def apply_bench(self, bench: BenchSnapshot | None, armed: ArmedView | None) -> None: ...

# session.py (S16, S21): new methods; each posts one command and returns at once
Session.run_control(action: str, index: int, override: bool) -> None     # index -1 means None; an unknown action text is ignored
Session.set_controls_active(active: bool) -> None
Session.launch_app(name: str) -> None
Session.bench_read() -> None                                             # S21
Session.bench_change(op: str, value: int) -> None                        # S21
Session.bench_restore() -> None                                          # S21
Session.set_bench_active(active: bool) -> None                           # S21

# app.py (S16): gcspanel-gui --demo
```

`ConfirmHoldDialog`: `open_for` shows the title, the lines, and the hold button with `hold_text`. With a statement, the statement button starts unchecked at every opening, and the hold button is enabled only while it is checked. A full hold emits `confirmed` once and closes the dialog. Cancel, or closing the dialog, emits nothing. One opening gives at most one action (PRD 6.6).

Page rules that both pages share:

- A snapshot of `None` shows "not available" and no control.
- When `locked` is true, the page shows the lock text ("LOCKED", then `lock_text`, then the M5 stage that unlocks it) and the values read from the system. No action control exists in the widget tree (F-501: a locked feature is not shown as a usable control).
- When `demo` is true, the page shows "DEMO: simulated, nothing is changed" at its top.
- A blocked control is visible, disabled, and shows the reason (F-304).
- A value read from the system is the primary number. It shows its age, and it is dimmed and marked STALE when the snapshot says stale (rule 5).
- Power is labeled "index". The texts "dBm" and "mW" do not appear beside a power index (F-306).
- Presets are buttons. There is no text entry and no spin box (D5). No scrolling: use `Pager` if a list is long.
- Every button is at least 48 x 48 logical px. The page fits 1264 x 560 without clipping or elided labels.
- When `log_ok` is false, the page shows "action log cannot be written: actions are refused".

## 4. Requirement coverage

| Requirement | Slices |
|---|---|
| F-301, F-302, F-303 | S4, S15 (installed form), S7 (launch) |
| F-304 | S6, S10, S9 |
| F-305 | S6, S10, S3 (dialog), S9 |
| F-306 | S4, S9 |
| F-307 | S7 (read-back), S10, S9 |
| F-308 | S11, S13, S9 |
| F-309 | S7 (action log), S10, S13 |
| F-310 | S15 |
| F-311 | S5, S7 (helper against the fake), S19 |
| F-312, F-408, F-501 | S1 (tracked defaults stay locked), S10, S17, S9, S18 |
| F-401 | S1 (configuration), S14 |
| F-402, F-405 | S8, S14, S17 |
| F-403 | S8 |
| F-404 | S17, S20, S18 |
| F-406 | S17, S18, S20 |
| F-407 | S12, S14 (template check), S22 |
| F-502 | Exists since M1 (`validation_status`, Settings view). S16 and S21 add tests |
| M3 exit evidence (build plan 4) | S4, S6, S7, S10, S19 |
| M4 exit evidence | S8, S12, S17, S22 |
| Rule 1 | S4, S7, S15. The GUI still refuses to run as root |
| Rules 2, 3 | S6, S10, S13 |
| Rule 4 | S7, S10, S17 |
| Rule 5 | S10, S17, S9, S18, S16, S21 |
| Rule 9 | S1 (rule tests unchanged for send calls) |

## 5. Slices

Lint and type commands, used in every Acceptance line as "lint and types pass for `<paths>`": `uv run ruff check <paths> && uv run ruff format --check <paths> && uv run mypy <paths>`. GUI test commands run with `QT_QPA_PLATFORM=offscreen`.

### S1: Configuration, rule tests, process guard

- Goal: add the configuration for M3 and M4, widen the repository-rule lists for the new modules, and add the guard that stops a test from starting a dangerous program.
- Read first: Ref A, Ref B (`gcspanel.config`), Ref C, Ref D (the list of modules that the helper may import), section 1.3.
- Files (modify): `src/gcspanel/config.py`, `src/gcspanel/defaults.toml`, `tests/core/test_config.py`, `tests/core/test_repo_rules.py`, `tests/conftest.py`. Create: `tests/core/test_process_guard.py`.
- Interfaces exposed: Ref C. The rule lists and the guard below.
  - `tests/core/test_repo_rules.py`: `PROCESS_ALLOWED` gains `gcspanel/control/helper.py`, `gcspanel/control/client.py`, `gcspanel/control/launch.py`, `gcspanel/airunit/transport.py`. `WRITE_ALLOWED` gains `gcspanel/control/actionlog.py`. `BIND_ALLOWED` and `SEND_ALLOWED` do not change. Rename the process test to fit. New tests, each written so that it passes while the named file does not exist yet:
    1. `src/gcspanel/control/helper.py` imports only the modules listed in Ref D.
    2. No module under `src/gcspanel/control` or `src/gcspanel/airunit` imports `socket` or `pymavlink`.
    3. `is_allowed_command` in `system/readers.py` still rejects `systemctl start|stop|restart`, `modprobe`, `iw dev sim0 set ...`, `ssh`, `pkexec`, and `sudo` (the read-only list of M1 is unchanged, acceptance item A6).
    4. Nothing under `src/gcspanel_app` imports `gcspanel.control.helper`, `gcspanel.control.client`, or `gcspanel.airunit.transport`.
  - `tests/conftest.py`: an autouse fixture replaces `subprocess.Popen` for every test with a version that raises `AssertionError` before it starts `pkexec`, `sudo`, `su`, `modprobe`, `rmmod`, `ssh`, `reboot`, `poweroff`, `halt`, `shutdown`, `systemctl` with `start`, `stop`, or `restart`, or `iw` with `set`. It checks the base name of the program, for a list and for a shell string. When the program is a shell with `-c`, it checks the first word of each command in that string, split at `;`, `&`, and `|`. Every other program starts as before.
- Depends on: none. Wave: 1. Model: opus. Review tier: R2 (shared contract and safety guard).
- Test targets: `uv run pytest tests/core/test_config.py tests/core/test_repo_rules.py tests/core/test_process_guard.py -q`
- Contract tests: `tests/core/test_config.py`, `tests/core/test_repo_rules.py`, `tests/core/test_process_guard.py`.
- Tests: every default in the Ref C table. One accepted and one refused override for every rule in the table, with the warning and the kept value. An empty list is accepted for the four keys that allow it and refused for the others. `is_locked` is true for `ground_controls` and `air_unit` with tracked defaults, and false only with the stamp of the right stage (F-501). `air_unit_configured` is false with tracked defaults. `config_rows` lists the new keys, and with an address and two file paths set, none of the three values is in any row. The guard: `subprocess.run(["sudo", "-n", "true"])`, `["systemctl", "stop", "x"]`, `["iw", "dev", "sim0", "set", "txpower", "fixed", "-100"]`, `"reboot"` with `shell=True`, and `["/bin/sh", "-c", "true; reboot"]` each raise before a process starts. `["/bin/sh", "-c", "cat /proc/uptime; echo x"]` does not raise. `["systemctl", "is-active", "x"]` and the Python interpreter do not raise.
- Acceptance: test targets pass. `tools/check.sh scan lint types-core` exits 0. Every test file that existed before this slice is unchanged except the three named above.
- Out of scope: `pyproject.toml`, `uv.lock`, `tools/check.sh` (no change is needed), any new module under `src/`.

### S2: Shared types

- Goal: the data contract of both milestones, with no behavior.
- Read first: Ref A, Ref B (`gcspanel.mavlink.types`), Ref E.1, Ref F.1.
- Files (create): `src/gcspanel/control/__init__.py` (empty), `src/gcspanel/control/types.py`, `src/gcspanel/airunit/__init__.py` (empty), `src/gcspanel/airunit/types.py`, `tests/core/control/test_types_contract.py`, `tests/core/airunit/test_types_contract.py`.
- Interfaces exposed: Ref E.1 and Ref F.1, exactly. `airunit/types.py` imports `Decision` from `control/types.py`. Neither file imports configuration, the helper, or anything outside the standard library and `gcspanel.control.types`.
- Depends on: none. Wave: 1. Model: opus. Review tier: R2 (shared interface).
- Test targets: `uv run pytest tests/core/control/test_types_contract.py tests/core/airunit/test_types_contract.py -q`
- Contract tests: both test files. They build every dataclass with the field names of Ref E.1 and Ref F.1, check every enum value against its display text, check that `Action` values equal the helper's command words (written out in the test, not imported), and check that the classes are frozen.
- Acceptance: test targets pass. Lint and types pass for `src/gcspanel/control src/gcspanel/airunit tests/core/control tests/core/airunit`.
- Out of scope: every function. Any other file.

### S3: Theme states and confirmation dialog

- Goal: the state styles that the two new pages need, and the one dialog that every confirmed action uses.
- Read first: Ref A, Ref B (`gcspanel_app`), Ref H (theme and `widgets/confirm.py` parts).
- Files (modify): `src/gcspanel_app/theme.py`, `src/gcspanel_app/widgets/badge.py` (only if the "diamond" shape is added), `src/gcspanel_app/widgets/__init__.py` (export `ConfirmHoldDialog`), `tests/gui/test_theme.py`. Create: `src/gcspanel_app/widgets/confirm.py`, `tests/gui/widgets/test_confirm.py`.
- Interfaces exposed: Ref H theme texts and `ConfirmHoldDialog`.
- Design rules: every existing state keeps its style. No two states share a shape and color pair. BLOCKED, FAILED, REFUSED, HOST KEY MISMATCH, and AUTH FAILED must not look like a passing state. ALLOWED and CONFIRMED must not share a shape with any of them. The dialog is modal, has no keyboard entry, and its three buttons are at least 48 x 48.
- Depends on: none. Wave: 1. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/test_theme.py tests/gui/widgets/test_confirm.py -q`
- Contract tests: `tests/gui/widgets/test_confirm.py` (S9 and S18 rely on the dialog).
- Tests: a style for each text in Ref H, and the UNKNOWN style for an unlisted text. The uniqueness test covers the new states. Dialog: with a statement, the hold button is disabled until the statement is checked. A full hold emits `confirmed` once and closes. Releasing early emits nothing. Cancel emits nothing. A second `open_for` starts with the statement unchecked. With `statement=None` the statement button is hidden and the hold button is enabled. Button sizes. Hold tests set `hold_ms` to 50 or less.
- Acceptance: test targets pass offscreen. Lint and types pass for `src/gcspanel_app/theme.py src/gcspanel_app/widgets tests/gui/test_theme.py tests/gui/widgets/test_confirm.py`.
- Out of scope: pages, shell, session.

### S4: Root helper

- Goal: the single program that runs as root, with a fixed command list and its own validation (F-301 to F-303, F-306, F-311).
- Read first: Ref A, Ref D, Ref G, section 1.3.
- Files (create): `src/gcspanel/control/helper.py`, `tests/core/control/test_helper.py`.
- Interfaces exposed: Ref D, exactly. Consumed: none. The file imports nothing from `gcspanel`.
- Depends on: S1. Wave: 2. Model: opus. Review tier: `R2-fable: root-privileged code behind a fixed command list, where a defect is a privilege or link-safety defect`.
- Test targets: `uv run pytest tests/core/control/test_helper.py tests/core/test_repo_rules.py -q`
- Contract tests: `tests/core/control/test_helper.py` (S7 and S15 must also pass it).
- Tests. A small scripted backend lives in the test file. It records every call and is not the fake of S5. No test builds `RealBackend` with a command that can run: `RealBackend.run` is tested only for the `ValueError` on a shape that is not allowed.
  - Arguments: no command, an unknown command, an extra argument, `set-power` with no index, with text, with `1.5`, with a second index, and any option such as `--help` or `-i` each give `USAGE`, one JSON line, and no backend call.
  - Trust: a nonzero euid, and for each of the three paths a wrong owner, group-writable, other-writable, and missing, each give `CONFIG` with no system command.
  - Configuration: a missing key, an unknown key, a wrong type, and one bad value for each rule in Ref D each give `CONFIG`.
  - `set-power`: 0, 64, -1, and an index that is 1 to 63 but not in the allowlist each give `NOT_ALLOWED` with no system command. An allowed index sends exactly `iw dev <if> set txpower fixed -<N*100>` and reads the parameter. A read-back of another value gives `COMMAND_FAILED`.
  - Adapter rule: each row of the table in Ref D with 0, 1, and 2 adapters. An interface that matches the glob but has another driver is not counted.
  - Steps: the exact argv sequence for each command. A nonzero exit and a `None` at each step. `reload-driver`: the restore start after a failed `modprobe -r`, no start after a failed `modprobe`, `ADAPTER` with no start when the adapter does not return, and the poll count bounded by `reload_wait_s`.
  - Reply: one line, valid JSON, the keys of Ref D, the exit status from `EXIT`. The reply never holds the interface name or a path (checked for every case above).
  - `is_helper_command`: accepts the shapes of Ref D. Rejects a positive power value, a value that is not a multiple of 100, an interface with a dash or a slash, an extra argument, another `systemctl` verb, and another program.
- Acceptance: test targets pass. Lint and types pass for the two files. `uv run python -I src/gcspanel/control/helper.py; echo $?` prints one JSON line with `"code": "USAGE"` and then `2`. This call has no arguments, so it stops at check 1 and touches nothing.
- Out of scope: installing the helper. The launch method (S7). Any fake outside the test file. Armed state: the helper cannot see it.

### S5: Fake ground system

- Goal: the stand-in for the ground station's service, driver, and adapter, written from Ref G and not from the helper (risk K13).
- Read first: Ref A, Ref B (`gcspanel.system.readers`), Ref D (the `Backend` protocol, the three paths, the configuration table, and the signature of `main`), Ref E.1 (`Launcher`), Ref E.3 (the two launch shapes of `helper_argv`), Ref G, Ref E.6.
- Files (create): `src/gcspanel/sim/ground.py`, `tests/core/sim/test_ground.py`.
- Interfaces exposed: Ref E.6 `FakeGroundSystem`. Consumed: the `Readers` protocol and `CommandResult`. The module does not import `gcspanel.control.helper`. It defines the three path constants as its own literals, and a test in S7 checks that they equal the helper's.
- Depends on: S1. Wave: 2. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/sim/test_ground.py -q`
- Contract tests: `tests/core/sim/test_ground.py` (S7, S10, and S13 rely on the fake).
- Tests: each rule of the model in Ref E.6, driven through `backend.run` and read through `readers`. The same state is visible on both sides: a power change through the backend is read back through `readers.read_text`, and a stop through the backend is read through `readers.run(("systemctl", "is-active", ...))`. `commands` records in order. `fail_next` and `hang_next` affect one call. `readers.run` refuses a command that `is_allowed_command` rejects. `launcher` rejects an argv that is not one of the two launch shapes of Ref E.3 and returns `launch_exit` when it is set. No test starts a process.
- Acceptance: test targets pass. Lint and types pass for the two files. `tests/core/test_repo_rules.py` passes.
- Out of scope: the helper, the client, any air unit model.

### S6: Interlock and last-known marker

- Goal: the pure interlock decision, and the marker that stops a removed state file from reading as "never seen" (O7).
- Read first: Ref A, Ref B (`gcspanel.mavlink.types`, `gcspanel.mavlink.armed`), Ref E.1, Ref E.2.
- Files: create `src/gcspanel/control/interlock.py`, `tests/core/control/test_interlock.py`. Modify `src/gcspanel/mavlink/armed.py`, `tests/core/mavlink/test_armed.py`.
- Interfaces exposed: Ref E.2. Change to `LastKnownStore`, with no signature change:
  - The marker is a file beside the state file, with the state file's name plus `.seen`.
  - `save` creates the marker first, when it is absent, and then replaces the state file as before. A marker that cannot be created is an `OSError`, as a failed save is today.
  - `load`: a missing state file with a marker present returns ARMED with `store_error=True`. A missing state file with no marker returns "never seen", as before.
  - `invalidate` is unchanged. Update the module docstring: the removed-file case is closed, and the read-only-disk case stays a documented gap.
- Depends on: S2. Wave: 2. Model: opus. Review tier: R2 (this decides which control an armed or unknown vehicle blocks).
- Test targets: `uv run pytest tests/core/control/test_interlock.py tests/core/mavlink/test_armed.py -q`
- Contract tests: `tests/core/control/test_interlock.py` (S10 and S19 must also pass it).
- Tests:
  - `decide`: every cell of the table in Ref E.2, for each of the five actions, as one parametrized table that states the expected permit in the test. Precedence: `store_error` with last known DISARMED is row 4. State DISARMED with `store_error` is row 3. State ARMED is row 2 whatever the last known state is. No input gives ALLOWED or OVERRIDE ONLY for an ARMED state or for a last known ARMED state.
  - `last_known_text`: seconds, minutes, hours, "never seen", an unknown age, and the `None` view.
  - Store: the first save creates the marker. Removing the state file afterward loads as ARMED with `store_error`. A new directory loads as never seen. A failed marker creation raises `OSError` and the tracker sets `store_error`. Every existing test in `test_armed.py` still passes. One kind of assertion may change and must be named in the slice report: a test that saves, then removes the state file, and expects "never seen" now expects ARMED with `store_error` (at least `test_failed_truncation_removes_the_file_or_tries_again`).
- Acceptance: test targets pass. Lint and types pass for the modified paths. `tests/core/test_repo_rules.py` passes.
- Out of scope: the lock, the log, the helper, any GUI text.

### S7: Helper client, read-back, action log

- Goal: the three small parts between the service and the system: start the helper, read the state back, and write the action log. This slice also runs the helper against the fake.
- Read first: Ref A, Ref B (`gcspanel.system.readers`, configuration keys), Ref D (constants and reply), Ref E.1, Ref E.3, Ref E.6.
- Files (create): `src/gcspanel/control/client.py`, `src/gcspanel/control/readback.py`, `src/gcspanel/control/actionlog.py`, `tests/core/control/test_client.py`, `tests/core/control/test_readback.py`, `tests/core/control/test_actionlog.py`, `tests/core/control/test_helper_with_fake.py`.
- Interfaces exposed: Ref E.3. Consumed: `HELPER_PATH`, `EXIT`, `PROTOCOL`, `COMMANDS`, and `main` from the helper. `FakeGroundSystem` in tests.
- Depends on: S2, S4, S5. Wave: 3. Model: opus. Review tier: R2 (starts a privileged process).
- Test targets: `uv run pytest tests/core/control/test_client.py tests/core/control/test_readback.py tests/core/control/test_actionlog.py tests/core/control/test_helper_with_fake.py -q`
- Contract tests: `tests/core/control/test_helper_with_fake.py`. It is the M3 exit evidence for "every helper command, refusal, and read-back path tested on the fake backend".
- Tests:
  - Client: `helper_argv` for both launch methods and every action, compared with literal tuples. `is_launch_command` rejects another path, an extra option, and another program. `call` with a scripted launcher: a valid reply, a `NOT_ALLOWED` reply, exit 126, exit 127, `None`, empty output, two lines, JSON with another version, and JSON that is not an object. Each gives a `HelperReply` and no exception. The default launcher is not run: its argv check is tested with `subprocess.Popen` replaced.
  - Read-back: each field from fake readers. Each field `None` when its reader fails. No interface name in any field. `expectation_met` for each action, true and false.
  - Action log: a line is on disk when `write` returns (read through a second handle). A directory that cannot be written gives `False` and `ok` false, and a later success sets `ok` true. Fields are JSON. A second `ActionLog` appends to the same file.
  - Helper with the fake, through `FakeGroundSystem.launcher(helper.main)` and `HelperClient`: each of the five commands succeeds and the state read through `fake.readers` meets `expectation_met`. `reload-driver` from a state with no adapter recovers. Each refusal: index not allowlisted, two adapters, untrusted configuration, nonzero euid. Each failure injected with `fail_next` and `hang_next`. The fake's path literals equal the helper's constants.
- Acceptance: test targets pass. Lint and types pass for `src/gcspanel/control tests/core/control`. `tests/core/test_repo_rules.py` passes.
- Out of scope: the interlock, threads, the engine.

### S8: Air unit operations and file reader

- Goal: the fixed remote commands and the reader that keeps key material out (F-402, F-403, F-405).
- Read first: Ref A, Ref C (`air_unit` keys), Ref F.1, Ref F.2, section 1.3.
- Files (create): `src/gcspanel/airunit/ops.py`, `src/gcspanel/airunit/conf.py`, `tests/core/airunit/test_ops.py`, `tests/core/airunit/test_conf.py`.
- Interfaces exposed: Ref F.2. Consumed: `AirUnitConfig`, the types of Ref F.1, `Clock`.
- Depends on: S1, S2. Wave: 3. Model: opus. Review tier: R2 (these strings run on the air unit).
- Test targets: `uv run pytest tests/core/airunit/test_ops.py tests/core/airunit/test_conf.py -q`
- Contract tests: `tests/core/airunit/test_ops.py` (S14 and S17 must also pass it).
- Tests:
  - `render`: each of the five commands compared with a literal string, for the default paths and for one other allowed path. Over every allowed operation: the set of paths that a command can write is a subset of `{<wfb>, <wfb>.gcspanel.bak}`. The telemetry path appears only directly after `cat`. No command holds `;` or `&` outside the fixed `ReadFiles` template, a backquote, `$`, or `>` other than the one `2>/dev/null`.
  - `check_op`: a key outside `WRITABLE_KEYS` (including `channels`, `router`, and a key with a quote or a slash), a channel outside the allowlist, a power value with an empty allowlist, 0, 64, a negative value, and a `bool` are each refused, and `render` raises for them. A configuration built by hand with a path that holds a space, a quote, `..`, or `;` is refused.
  - `read_view`: a complete output gives the display keys only. A key named `link_id`, `password`, or `drone_key` never appears in `wfb`, `telemetry`, or the `repr` of the result, even when configuration lists it. `hidden` counts the rest. Comments, quotes, spaces, a line without `=`, a duplicate key, invalid UTF-8, and a missing backup. A writable key with a value that is not a whole number gives `None`. Output with a missing marker gives `None`. The uptime is parsed, and a bad uptime gives `None`.
- Acceptance: test targets pass. Lint and types pass for `src/gcspanel/airunit tests/core/airunit`.
- Out of scope: running anything. The transport (S14). The fake (S12).

### S9: Controls page

- Goal: the Controls page: read-back, the five ground controls with their interlock state, the override, the result, and the application buttons.
- Read first: Ref A, Ref B (`gcspanel_app`, `ArmedView`), Ref C (`controls` keys), Ref E.1, Ref E.2 (`last_known_text` only), Ref H.
- Files (create): `src/gcspanel_app/pages/controls.py`, `tests/gui/pages/test_controls.py`.
- Interfaces exposed: Ref H `ControlsPage`. Consumed: the types of Ref E.1, `ArmedView`, `last_known_text`, widgets, theme, `ConfirmHoldDialog`.
- Layout, top to bottom. The owner's mockup is private and is not available to this slice. This text is the specification.
  1. Notice line: lock, demo, and log notices per the shared page rules in Ref H.
  2. Interlock line: an armed `StateBadge` and the last known state with its age.
  3. Read-back tiles: Service, Adapters, Mode and channel, "Ground TX power index". Each shows the value read from the system and its age.
  4. Link controls: one row each for Start link, Stop link, Restart link, Reload driver. A row holds a permit `StateBadge` with the reason, and a control. For ALLOWED the control is a `HoldButton` ("Hold to stop link") with `controls.hold_ms`. A full hold emits `actionRequested(action, -1, False)`. For OVERRIDE ONLY the control is a `TouchButton` "Override" that opens the dialog. For BLOCKED the control is disabled. The Stop link row always shows "Stopping the link can trigger the vehicle's failsafe".
  5. Power row: one `HoldButton` per entry of `power_presets`, labeled "Hold: index N". It follows the permit of `set-power`. While a `set-power` action runs, the row shows "requested: index N". There is no override for power.
  6. Result panel: the last result with its outcome badge, detail, and the read-back before and after.
  7. Applications row, only when `launchers` is not empty: one `TouchButton` per launcher. An unavailable launcher is disabled and shows its reason.
- Override dialog (PRD 6.6): title "Recovery override", lines: the action, the last known state and its age, and "The telemetry link is down. The vehicle state is not known." Statement: "Vehicle is disarmed, props clear". Hold text "Hold to override", time `controls.override_hold_ms`. `confirmed` emits `actionRequested(action, -1, True)`. The dialog is never offered for a permit other than OVERRIDE ONLY, and it closes without an action if the permit changes while it is open.
- While `busy` is set, every action control is disabled.
- Depends on: S2, S3, S6. Wave: 3. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/pages/test_controls.py -q`
- Contract tests: none.
- Tests (hand-built snapshots): builds. Locked: no `HoldButton` and no override button exists in the page, and the read-back tiles show values. `None`: "not available". Each permit renders its text and reason. A full hold on an ALLOWED control emits the signal, and an early release does not. BLOCKED controls are disabled. Override: the button opens the dialog with the last known state text, the statement must be checked, a full hold emits with `override=True`, and a permit that changes to BLOCKED closes the dialog with no signal. No override button for `set-power` or `link-stop` in any state. Stale read-back is dimmed with "STALE". The requested index shows only while busy. The text of the page never holds "dBm" or "mW". `log_ok` false shows the notice. Demo shows the notice. Launcher buttons follow `launchers`. Show and hide emit `activeChanged`. Sizes and no clipping at 1264 x 560. Hold tests use a configuration with short hold times.
- Acceptance: test targets pass offscreen. Lint and types pass for the two files.
- Out of scope: the shell and the session (S16). Any import from `gcspanel.control` other than `types` and `interlock.last_known_text`.

### S10: Ground controls service

- Goal: the one place that applies the lock, the interlock, the log, and the read-back to a ground control (F-304, F-305, F-307, F-309, F-312).
- Read first: Ref A, Ref B (`Readers`, `ArmedView`, `is_locked`), Ref C (`controls` keys), Ref E.1 to E.4, Ref E.6.
- Files (create): `src/gcspanel/control/service.py`, `tests/core/control/test_service.py`.
- Interfaces exposed: Ref E.4 `GroundControls`. Consumed: S6, S7, the types, `FakeGroundSystem` and the helper's `main` in tests.
- Depends on: S5, S6, S7. Wave: 4. Model: opus. Review tier: R2.
- Test targets: `uv run pytest tests/core/control/test_service.py tests/core/control/test_interlock.py -q`
- Contract tests: `tests/core/control/test_service.py` (S13 and S19 must also pass it).
- Tests, with `FakeClock`, `FakeGroundSystem`, the real helper `main` through the fake's launcher, a temporary log directory, and `threaded=False` unless stated:
  - Lock: with tracked defaults every request is REFUSED and `fake.commands` stays empty. With the stage 3 stamp, and with `demo=True`, requests pass gate 2, and with `demo=True` the snapshot has `locked` false. A stage 4 stamp in the `ground_controls` key does not unlock (configuration refuses it).
  - Interlock at the point of action, one test per row of Ref E.2 and per action class: `fake.commands` is empty for every BLOCKED case. OVERRIDE ONLY without the override flag is REFUSED. With the flag it runs and the log line has `override: true`. An ALLOWED action with the flag set is logged with `override: false`.
  - Each action end to end: RUNNING, then CHECKING, then CONFIRMED, with `before` and `after` from the read-back. The snapshot's ground values come from `fake.readers`, also when the helper's reply states something else (a scripted launcher returns a reply whose `state` disagrees: the display follows the read-back).
  - NOT CONFIRMED after `confirm_timeout_s` when the fake ignores the change. FAILED for each helper code and for `LAUNCH`. A second request while busy is REFUSED.
  - `set-power` with an index outside `power_presets` is REFUSED before the helper runs. A request with `age_s` above `controls.command_max_age_s` is REFUSED, "command expired", and is logged.
  - Log: the `intent` line is on disk before the launcher is called (the launcher reads the file). A log directory that cannot be written refuses the action and the launcher is not called. Every refusal and result line has the fields of Ref E.3. No line holds `sim0`, a path, or the host name.
  - Read-back: runs only while active or checking. `stale` after `controls.stale_after_s`. A failing reader gives `None` fields, not old values.
  - One threaded test: `tick` returns within 50 ms while a launcher blocks for 0.15 s, and the result arrives afterward.
- Acceptance: test targets pass. Lint and types pass for the two files. `tests/core/test_repo_rules.py` passes.
- Out of scope: the engine, the launcher of applications, any Qt code.

### S11: Application launcher

- Goal: start QGroundControl and the video viewer, and refuse a second consumer of the video port (F-308). This is the first slice to drop if the session must be cut (O9). If it is dropped, S13 passes no launcher and the page shows no application row.
- Read first: Ref A, Ref B (`Readers`), Ref C (`launch` keys), Ref E.1 (`LauncherView`), Ref E.4 (`AppLauncher`).
- Files (create): `src/gcspanel/control/launch.py`, `tests/core/control/test_launch.py`.
- Interfaces exposed: Ref E.4 `AppLauncher`, `is_app_command`, `Spawn`.
- Depends on: S1, S2. Wave: 4. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/control/test_launch.py -q`
- Contract tests: none.
- Tests, with fake readers and a recording spawn: no views with tracked defaults. A configured command gives a view. A port bound in the IPv4 table, and in the IPv6 table, makes both unavailable with "video port in use". Another port does not. An unreadable table gives "port state unknown". `start` passes the configured argv unchanged to spawn. `start` within `settle_s` of an earlier start is refused. An unknown name, a relative path, and an empty command are refused. A spawn that returns false gives `(False, reason)`. The default spawn is tested with `subprocess.Popen` replaced: no shell, detached session, no standard streams. The port tables in the tests are hand-written text in the kernel's format, with loopback addresses only.
- Acceptance: test targets pass. Lint and types pass for the two files. `tests/core/test_repo_rules.py` passes.
- Out of scope: stopping or watching an application. The helper. The engine.

### S12: Fake air unit

- Goal: the stand-in for the air unit (F-407), as a transport.
- Read first: Ref A, Ref F.1, Ref F.2 (file syntax and the meaning of each operation), Ref F.5.
- Files (create): `src/gcspanel/sim/airunit.py`, `tests/core/sim/test_airunit.py`.
- Interfaces exposed: Ref F.5 `FakeAirUnit`. Consumed: the types of Ref F.1, `MARKER` and `BACKUP_SUFFIX` semantics from Ref F.2. The `ReadFiles` output has the same four parts as the real command gives.
- Depends on: S2, S8. Wave: 4. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/sim/test_airunit.py -q`
- Contract tests: `tests/core/sim/test_airunit.py` (S17 and S20 rely on the fake).
- Tests: `read_view` parses the fake's `ReadFiles` output, and the synthetic `link_id` line is not in the view. Backup, set, and restore change the files as the commands of Ref F.2 would. `SetKey` for an absent key changes nothing and reports exit status 0, as `sed` does. The uptime follows the clock. `Apply` sets it back to zero, copies file values to the `radio_` values, and makes the next `down_reads` reads UNREACHABLE. Each scripted mode: `write_ignored`, `restart_ignored`, `never_returns`, and each `Connection` value. `ops` records in order. Every value in the fake is synthetic.
- Acceptance: test targets pass. Lint and types pass for the two files. `tests/core/test_repo_rules.py` passes.
- Out of scope: SSH. The service. Any real address.

### S13: Ground controls in the engine

- Goal: the engine accepts control commands, applies them through the service, and publishes the controls in its snapshot. Demo assembly for the ground side.
- Read first: Ref A, Ref B (`gcspanel.engine`), Ref C, Ref D (the signature of `main`), Ref E.1, Ref E.3, Ref E.4, Ref E.5, Ref E.6, section 1.2 items O15 and O19.
- Files (modify): `src/gcspanel/engine.py`, `tests/core/test_engine_contract.py`. Create: `src/gcspanel/sim/demo.py`, `tests/core/test_engine_controls.py`, `tests/core/sim/test_demo.py`.
- Interfaces exposed: the S13 parts of Ref E.5, and `demo_parts` (Ref E.6) with `transport=None`. Every existing field, command, and argument stays as it is. If the MT plan was built first, its additions stay too (note I-12).
- Demo rule: with `demo=True` the controls service gets the fake's readers, a configuration with the fake's interface names, a client whose launcher is `FakeGroundSystem.launcher(helper.main)`, and `demo=True`. The engine's own readers stay real, so the Preflight page still shows the real computer. The action log is written as usual, with `demo: true` in every line.
- Depends on: S10, S11. Wave: 5. Model: opus. Review tier: R2 (shared snapshot contract).
- Test targets: `uv run pytest tests/core/test_engine_contract.py tests/core/test_engine_controls.py tests/core/sim/test_demo.py tests/core/test_engine.py tests/core/test_engine_telemetry.py -q`
- Contract tests: `tests/core/test_engine_contract.py` (updated: `controls` is a `ControlsSnapshot` when a service is given and `None` otherwise. The exact field list of `EngineSnapshot` in `test_snapshot_fields_and_types` gains `controls` at its end. Every other earlier assertion is unchanged).
- Tests in `test_engine_controls.py`, with a scripted client, a fake listener fed from `mav_scenario`, `FakeGroundSystem`, and `GroundControls(threaded=False)`:
  - `disarmed` heartbeats: `RunControl(LINK_RESTART)` runs and ends CONFIRMED. `armed`: the same command is REFUSED and `fake.commands` is empty. `silent` after disarmed: REFUSED without the override and run with it. Stored ARMED state and no heartbeat: REFUSED with the override flag too.
  - `mavlink.enabled = false`: `controls.permits` are all BLOCKED with "telemetry is off".
  - A `RunControl` posted more than `command_max_age_s` of clock time before the step is REFUSED, "command expired".
  - Order: in one step, the listener delivers an ARMED heartbeat and a `RunControl` is waiting. The command is REFUSED, because the engine uses the view of that step. A `RunControl` that is still queued at `close` starts nothing: `fake.commands` is empty and the launcher is not called.
  - `SetControlsActive` starts and stops the read-back. `LaunchApp` calls the launcher, `launchers` appears in the snapshot, and the session file gets a `launch` event. With no launcher, `launchers` is empty.
  - A final result writes one `control` event to the session file.
  - `build_engine(cfg, demo=True)` in a temporary directory: the snapshot has `locked` false and `demo` true, no launcher is present, and a `RunControl` changes the fake and never calls `subprocess` (replaced to raise). `build_engine(cfg)` with tracked defaults gives a locked snapshot.
- Acceptance: test targets pass. Lint and types pass for the modified and created paths. `tests/core/test_repo_rules.py` passes.
- Out of scope: the bench service (S20). `monitor.py`, `recorder.py`. Any GUI file.

### S14: SSH transport

- Goal: run the fixed remote commands through the system `ssh` client with a pinned host key and key authentication (F-401), and prove the command strings on a real shell.
- Read first: Ref A, Ref C (`air_unit` keys), Ref F.1, Ref F.2, Ref F.3, section 1.3.
- Files (create): `src/gcspanel/airunit/transport.py`, `tests/core/airunit/test_transport.py`, `tests/core/airunit/test_templates_shell.py`.
- Interfaces exposed: Ref F.3. Consumed: `render`, `check_op`, the types.
- Depends on: S8. Wave: 5. Model: opus. Review tier: R2 (starts a remote session).
- Test targets: `uv run pytest tests/core/airunit/test_transport.py tests/core/airunit/test_templates_shell.py tests/core/airunit/test_ops.py -q`
- Contract tests: none.
- Tests:
  - `ssh_argv` compared with a literal tuple for a full configuration, with host `127.0.0.2`. Each `ssh_options` item becomes one `-o` pair. `~/` is expanded from `home`. `is_ssh_command` rejects a changed or missing fixed option, an option after `--`, a command that `render` cannot produce, and another program.
  - `classify`: each case of Ref F.3 with a literal error text.
  - `SshTransport.run` with a recording runner: the command is the `render` string. An operation that `check_op` refuses returns ERROR and the runner is not called. The error text never appears in the result. A runner result of `None` is UNREACHABLE. The default runner is tested with `subprocess.Popen` replaced: no shell, no standard input, `DISPLAY` and `SSH_ASKPASS` absent. No test starts `ssh` (the guard of S1 would fail it).
  - Shell check (`test_templates_shell.py`), for risk K13: with the two file paths set to files in `tmp_path`, the test runs the rendered `Backup`, `SetKey`, `Restore`, and `ReadFiles` strings with `/bin/sh -c`. A helper in the test refuses any string whose first word is not `cat`, `cp`, or `sed`. It asserts the file contents after each step, that `read_view` parses the real `ReadFiles` output, that `sed` leaves the file unchanged for an absent key, and that a comment line and the other keys survive a set and a restore. The `Apply` string is compared by equality only. It is never run.
- Acceptance: test targets pass. Lint and types pass for the three files. `tests/core/test_repo_rules.py` passes.
- Out of scope: the service, the fake, any connection attempt.

### S15: Helper packaging templates and firewall proposal

- Goal: what the owner needs to install the helper by hand at M5 stage 3, and the written firewall proposal of F-310. Nothing is installed or applied by the build.
- Read first: Ref D, Ref E.3 (`helper_argv`), section 1.2 item O4, section 1.3, PRD F-310, `docs/research/2026-12-27-findings.md` section 1.1 (the two rows on statistics ports).
- Files (create): `packaging/helper/helper.toml`, `packaging/helper/org.gcspanel.helper.policy`, `packaging/helper/gcspanel-helper.sudoers.in`, `packaging/helper/README.md`, `docs/proposals/stats-port-firewall.md`, `tests/core/test_packaging.py`.
- Interfaces exposed: none. Consumed: `HELPER_PATH`, `CONFIG_PATH`, and `main` from the helper.
- Content:
  - `helper.toml`: the shipped values of Ref D, with `power_allowlist = [1]` and a comment that only the owner changes it.
  - Policy file: one polkit action for `pkexec`, with the program path set to `HELPER_PATH`, `allow_active` yes, `allow_inactive` no, `allow_any` no. A comment states that this lets the active local user run the five helper commands without a password, as the owner accepted in PRD Q6.
  - Sudoers template: one rule that lets `@USER@` run `HELPER_PATH` as root without a password, and nothing else. No wildcard.
  - `README.md`: the install commands, for the owner to run by hand: copy the helper with the first line of Ref D, set owner and mode for the three paths, install one of the two launch files, and check each with a read command. Then the checks of build plan 6.4 step 2. It states [PROPOSED]: none of it has been run on the ground station, and the launch method that the target provides is not known (gap G10). No site value.
  - Firewall proposal [PROPOSED, not applied]: the finding (the WFB-ng statistics ports 8003 and 8103 listen on all interfaces with no authentication [SOURCE]), a rule that limits them to loopback, how to check it, how to remove it, and what it does not cover. It is a document for the owner's decision.
- Depends on: S4. Wave: 5. Model: opus. Review tier: R2 (templates that grant privilege).
- Test targets: `uv run pytest tests/core/test_packaging.py tests/core/control/test_helper.py -q`
- Contract tests: none.
- Tests: the helper's `main`, with a scripted backend that serves `packaging/helper/helper.toml`, accepts the file and has `power_allowlist == [1]`. The policy file parses as XML, names `HELPER_PATH` (imported from the helper), and has the three settings above. The sudoers template has exactly one rule line, which names `HELPER_PATH` and holds no `*`. Every file passes `tools/scan_private.py`.
- Acceptance: test targets pass. `tools/check.sh scan` exits 0. Lint and types pass for the test file.
- Out of scope: any install script. Any file outside the listed paths.

### S16: Ground controls in the shell

- Goal: show the Controls page, connect it to the session, and add the demo flag.
- Read first: Ref A, Ref B (`gcspanel_app`), Ref E.1, Ref E.5, Ref H, section 1.2 item O15.
- Files (modify): `src/gcspanel_app/session.py`, `src/gcspanel_app/app.py`, `src/gcspanel_app/shell/window.py`, `tests/gui/test_session.py`, `tests/gui/shell/test_window.py`.
- Interfaces exposed: the S16 methods of `Session` in Ref H. `gcspanel-gui --demo`.
- Behavior:
  - `build_window` adds `PageSpec("Controls", ControlsPage(cfg.config))` after the pages that exist. It connects `actionRequested`, `launchRequested`, and `activeChanged` to the session.
  - `MainWindow._show` calls `apply_controls(snap.controls, armed)`, where `armed` comes from `telemetry_of(snap)`.
  - `MainWindow._aged`: the ground view's age grows with the silence and becomes stale by `controls.stale_after_s`. When the engine has been silent for longer than `wfb.stale_after_s`, or has failed, `controls` is `None`, so that no control is offered on old state.
  - `main`: `--demo` calls `build_engine(loaded.config, demo=True)` and sets the window title to "GCS Panel (DEMO)". The root refusal stays first.
  - The page bar must still fit at the minimum width with every button at least 48 px high. If it does not, shorten "Hold to close" to "Close (hold)". Do not remove a page.
- Depends on: S9, S13. Wave: 6. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/test_session.py tests/gui/shell/test_window.py -q`
- Contract tests: none.
- Tests: each new session method posts the matching command, and an unknown action text posts nothing. The window has a Controls page. A snapshot with controls reaches the page. A silent engine ages the ground view to stale, and past the limit the page shows "not available". After an engine failure the page offers no control. With tracked defaults the Settings view line for ground controls reads "tested against simulator (locked)" (F-502). The existing size and clipping test covers the new page with data. `main(["--demo", "--windowed", "--exit-after", "0.2"])` returns 0 with `subprocess.Popen` replaced to raise. The existing tests in `test_window.py` that state the page titles, the stack count, and the page list of the size test are updated for the new page. New tests check that a page is present and do not state a total, so that a page from another plan (note I-12) does not break them.
- Acceptance: test targets pass offscreen. Lint and types pass for the modified paths. `QT_QPA_PLATFORM=offscreen uv run gcspanel-gui --demo --windowed --exit-after 2` exits 0 as a user other than root (see `docs/validation/README.md` for the `setpriv` form).
- Out of scope: the bench page (S21). `status_strip.py`, `footer.py`, `settings_view.py`.

### S17: Bench service

- Goal: the one place that applies the lock, the bench gate, the log, and the read-back and verify sequence to an air unit operation (F-402, F-404, F-406, F-408).
- Read first: Ref A, Ref B (`ArmedView`, `LinkSnapshot`, `is_locked`), Ref C (`air_unit` keys), Ref E.1 (`Decision`), Ref E.3 (`ActionLog`), Ref F.1, Ref F.2, Ref F.4, Ref F.5.
- Files (create): `src/gcspanel/airunit/service.py`, `tests/core/airunit/test_service.py`.
- Interfaces exposed: Ref F.4. Consumed: S7 (`ActionLog`), S8, the `Transport` protocol, `FakeAirUnit` in tests.
- Depends on: S7, S8, S12, S14. Wave: 6. Model: opus. Review tier: R2.
- Test targets: `uv run pytest tests/core/airunit/test_service.py tests/core/airunit/test_ops.py -q`
- Contract tests: `tests/core/airunit/test_service.py` (S20 and S22 must also pass it). It is the M4 exit evidence.
- Tests, with `FakeClock`, `FakeAirUnit`, an injected `sleep` that advances the clock, a temporary log directory, hand-built `LinkSnapshot`s, a configuration whose `power_allowlist` is `[5, 10]`, and `threaded=False` unless stated:
  - Lock: with tracked defaults every request is REFUSED, including READ, and `fake.ops` stays empty. Stage 4 stamp and `demo=True` pass gate 2, and with `demo=True` the snapshot has `locked` false.
  - Gate: every row of the `bench_gate` table in Ref F.4, with the expected permit stated in the test. Precedence: state ARMED is row 2 whatever the last known state is, and state DISARMED is row 3 also after a last known ARMED state. A stored state that cannot be trusted is row 4. `store_error` with last known DISARMED is row 5. No input gives ALLOWED for an ARMED state, for no heartbeat with a last known ARMED state, or for `None`. A BLOCKED view (rows 1, 2, and 4) refuses every operation, READ included, leaves `fake.ops` empty, and sets `props_off` back to false.
  - Gates 3 to 8 in order, one test each. A changing operation without `props_off` is REFUSED and `fake.ops` is empty. READ needs no confirmation.
  - SET_CHANNEL to 165 from 132: the operations are exactly ReadFiles, Backup, SetKey, ReadFiles, Apply, then ReadFiles until the uptime drops. With a link snapshot that receives on 5825 MHz the outcome is CONFIRMED. On another frequency: NOT CONFIRMED. With no link within `link_wait_s`: FILE ONLY.
  - SET_POWER: CONFIRMED with a `ground_note` that holds both RSSI values and the words "not proof". FILE ONLY with no link.
  - Already set: the detail is "already set, nothing changed", there is no Backup, SetKey, or Apply, and the outcome is CONFIRMED with a receiving link and FILE ONLY without one.
  - Gate during an operation: an ARMED view that arrives after the first read ends the operation as FAILED before the write, and one that arrives after the write ends it before the restart. `Apply` is not sent in either case (the threaded form, or a transport that calls `tick` between steps).
  - A request with `age_s` above `controls.command_max_age_s` is REFUSED, "command expired".
  - Failures: key removed (FAILED, no write). `write_ignored` (FAILED, "the file did not change", no Apply). `restart_ignored` (NOT CONFIRMED). `never_returns` (NO READ-BACK after `reboot_timeout_s`). Each `Connection` failure at the first read (FAILED, and `connection` in the snapshot).
  - RESTORE: no backup (FAILED). A backup with channel 132 while the allowlist is `[165]` (FAILED with the reason, no Restore sent). A backup within the allowlists: Restore, check, Apply, wait, outcome.
  - A value outside an allowlist, and SET_POWER with an empty allowlist, are REFUSED before any operation.
  - Log: `bench_intent` is on disk before the first changing operation. Lines hold the key name and numbers only. No line and no snapshot field holds `127.0.0.2`, a path, or `SYNTHETIC`.
  - Display: `files` come from `read_view`. `files_stale` after `controls.stale_after_s`. `set_active(True)` reads once and does not read again.
  - One threaded test: `tick` returns within 50 ms while the transport blocks for 0.15 s.
- Acceptance: test targets pass. Lint and types pass for the two files. `tests/core/test_repo_rules.py` passes.
- Out of scope: the engine, SSH, Qt.

### S18: Bench page

- Goal: the air unit bench page.
- Read first: Ref A, Ref B (`gcspanel_app`, `ArmedView`), Ref C (`controls` hold keys), Ref E.1 (`Decision`), Ref E.2 (`last_known_text` only), Ref F.1, Ref H.
- Files (create): `src/gcspanel_app/pages/bench.py`, `tests/gui/pages/test_bench.py`.
- Interfaces exposed: Ref H `BenchPage`. Consumed: the types of Ref F.1, widgets, theme, `ConfirmHoldDialog`.
- Layout, top to bottom:
  1. Notice line per the shared page rules in Ref H. When `configured` is false: "Air unit is not configured. Set the address, the key file, and the host key file in local configuration." No address is ever shown.
  2. State line: connection `StateBadge` with its age. Gate `StateBadge` with the reason. A checkable `TouchButton` "Propellers are off" that shows `props_off` from the snapshot and emits `propsToggled`. Like the antenna tick of the Preflight page, it shows the state in the snapshot and not the press.
  3. Values panel: the display keys of both files as "key: value", then "N other keys not shown", the age of the read, and a `TouchButton` "Read". Then the backup line: "Panel backup: channel C, power index P" or "Panel backup: none".
  4. Change rows. "Air TX power index": the value read from the file, then one `TouchButton` per entry of `power_allowlist`, or the text "no power value is allowlisted" when the list is empty. "Channel": the value read, then one button per entry of `channel_allowlist`. A button opens the dialog.
  5. A `TouchButton` "Restore backup", which opens the dialog. Disabled with a reason when there is no backup.
  6. Operation panel: the steps with their states, the outcome badge, the detail, the file value, and the ground note.
- Dialog for a change: title "Change air unit setting". Lines: the key, the value read and the new value, and "The air unit restarts. Video and telemetry stop for about 20 s." No statement. Hold text "Hold to apply", time `controls.override_hold_ms`. `confirmed` emits `changeRequested`. Restore uses the same dialog with the backup values and emits `restoreRequested`.
- Change and restore controls are disabled, with the reason, when the gate is BLOCKED, when `props_off` is false ("confirm that the propellers are off"), while `busy` is set, and when the connection is not CONNECTED. "Read" is disabled only when the gate is BLOCKED, while busy, or when not configured.
- Depends on: S2, S3, S6. Wave: 6. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/pages/test_bench.py -q`
- Contract tests: none.
- Tests (hand-built snapshots): builds. Locked: no change, restore, or read control exists. `None`: "not available". Not configured text. Each `Connection` text. Gate BLOCKED disables everything and shows the reason. Without `props_off` the change controls are disabled and "Read" is enabled. The toggle emits `propsToggled` and follows the snapshot. An empty power allowlist shows the text and no button. A change button opens the dialog with both values, a full hold emits `changeRequested("set-channel", 165)`, and cancel emits nothing. Restore likewise. Steps and each `BenchOutcome` render. Stale values are dimmed with "STALE". The page text never holds "dBm", "mW", an address, or a file path. Show and hide emit `activeChanged`. Sizes and no clipping at 1264 x 560.
- Acceptance: test targets pass offscreen. Lint and types pass for the two files.
- Out of scope: the shell and the session (S21). Any import from `gcspanel.airunit` other than `types`, and from `gcspanel.control` other than `types` and `interlock.last_known_text`.

### S19: M3 acceptance tests and documents

- Goal: end-to-end proof of M3 through the GUI, and the M3 documents. Its merge is the M3 checkpoint.
- Read first: Ref A, Ref B (the end-to-end pattern), Ref E (all), Ref H, `docs/build-plan.md` section 6.4, `packaging/helper/README.md`.
- Files (create): `tests/gui/test_app_e2e_controls.py`, `docs/m3-acceptance.md`, `docs/validation/stage3-operator-sheet.md`. Modify: `docs/validation/README.md` (list the new sheet).
- Interfaces exposed: none. Consumed: everything that S4 to S16 expose.
- Tests in `test_app_e2e_controls.py`. The engine is built by hand: `SimServer` on port 0, a fake listener fed from `mav_scenario`, `FakeClock`, a temporary data directory, `FakeGroundSystem`, `GroundControls(threaded=False)` with the helper's `main` behind the fake's launcher, and a configuration with the stage 3 stamp and short hold times. The window comes from `build_window` with `Session(threaded=False)`.
  - Disarmed: a full hold on "Restart link" ends CONFIRMED on the page, and the service tile shows the value from the fake.
  - A hold on "Hold: index 1" sets the fake's power index, and the tile shows the value read back.
  - Armed: every action control is disabled, no override button exists, and `fake.commands` stays empty.
  - Silence after disarmed: Start, Restart, and Reload show "Override". Stop and the power row are disabled. The dialog shows the last known state. A full hold with the statement checked runs the action once, and the action log has one line with `override: true`.
  - Stored ARMED state and silence: no override is offered.
  - The fake ignores a change: the page shows NOT CONFIRMED and the value that was read, not the request.
  - With tracked defaults (no stamp): the Controls page has no action control, and `fake.commands` stays empty after every signal the page can emit.
  - The link badge and the armed badge of the status strip are unchanged by any action.
- Documents:
  - `docs/m3-acceptance.md`: F-301 to F-312 and the M3 exit evidence, each with its test files, and blank Result and SHA columns for the integrator. It holds the sentences "Accepted against the simulator and the fake backend only; hardware check at M5 stage 3." and "The runtime power command has never been run on the target hardware (gap G7)." It lists the open gaps G7, G10, G12 and the items of section 1.2 that are still pending.
  - `stage3-operator-sheet.md`: a draft checklist of build plan 6.4 in the form of the stage 2 sheet, with the sanitizing reminder, the by-hand power test first, then the install steps by reference to `packaging/helper/README.md`, then one row per helper command with "panel read-back" and "system value" columns, then the armed and override checks. No site value.
- Depends on: S15, S16. Wave: 7 (merged first). Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/test_app_e2e_controls.py tests/core/control/test_interlock.py tests/core/control/test_service.py -q`
- Contract tests: none.
- Acceptance: test targets pass offscreen. `tools/check.sh scan` exits 0. Lint and types pass for the test file.
- Out of scope: any change under `src/`.

### S20: Bench page in the engine

- Goal: the engine accepts bench commands and publishes the bench state. Demo assembly for the air unit.
- Read first: Ref A, Ref B (`gcspanel.engine`), Ref C, Ref E.3 (`ActionLog`), Ref E.5, Ref E.6 (`demo_parts`), Ref F.1, Ref F.3 (`SshTransport` constructor), Ref F.4, Ref F.5.
- Files (modify): `src/gcspanel/engine.py`, `src/gcspanel/sim/demo.py`, `tests/core/test_engine_contract.py`, `tests/core/sim/test_demo.py`. Create: `tests/core/test_engine_bench.py`.
- Interfaces exposed: the S20 parts of Ref E.5. `MANUAL_CHECKS` becomes `("antennas", "props_off")`: `SetManual("props_off", value)` calls `bench.set_props_off(value)` and is written with `write_check`, and `snapshot.manual["props_off"]` follows `BenchSnapshot.props_off`. `demo_parts` returns a `FakeAirUnit` as the transport. Every existing field, command, and argument stays as it is.
- Depends on: S13, S17. Wave: 7. Model: opus. Review tier: R2 (shared snapshot contract).
- Test targets: `uv run pytest tests/core/test_engine_contract.py tests/core/test_engine_bench.py tests/core/test_engine_controls.py tests/core/sim/test_demo.py tests/core/test_engine.py -q`
- Contract tests: `tests/core/test_engine_contract.py` (updated: `bench` is a `BenchSnapshot` when a service is given. The exact field list gains `bench` at its end. `manual` has the two keys, both false at the start. Every other earlier assertion is unchanged).
- Tests in `test_engine_bench.py`, with a scripted client, a fake listener, `FakeAirUnit`, and `BenchService(threaded=False)`:
  - `RunBench(READ)` fills `bench.files`. `SetManual("props_off", True)` then `RunBench(SET_CHANNEL, 165)` ends CONFIRMED when the scripted client reports the primary stream on 5825 MHz.
  - Armed heartbeats: `bench.gate` is BLOCKED, the request is REFUSED, and `manual["props_off"]` is false again.
  - No telemetry at all (`mavlink.enabled = false`): `bench.gate` is BLOCKED, "telemetry is off", and a `RunBench`, READ included, sends no operation.
  - Telemetry on and no heartbeat ever (a bench air unit with no flight controller): the gate is ALLOWED, and a change still needs `props_off` (F-406).
  - A stored ARMED state and no heartbeat: `bench.gate` is BLOCKED, "last known state is ARMED", and a `RunBench` sends no operation. After one DISARMED heartbeat and then silence, the gate is ALLOWED.
  - An old `RunBench` is REFUSED, "command expired". A `RunBench` that is still queued at `close` sends no operation.
  - `build_engine(cfg)` with tracked defaults: `bench.locked` is true, `configured` is false, and no `SshTransport` is built (the class is replaced to raise). `build_engine(cfg, demo=True)`: a full change runs against the fake with `subprocess.Popen` replaced to raise.
  - A final result writes one `bench` event to the session file.
- Acceptance: test targets pass. Lint and types pass for the modified and created paths. `tests/core/test_repo_rules.py` passes.
- Out of scope: any GUI file. `control/service.py`.

### S21: Bench page in the shell

- Goal: show the Bench page and connect it to the session.
- Read first: Ref A, Ref B (`gcspanel_app`), Ref E.5, Ref F.1, Ref H.
- Files (modify): `src/gcspanel_app/session.py`, `src/gcspanel_app/app.py`, `src/gcspanel_app/shell/window.py`, `tests/gui/test_session.py`, `tests/gui/shell/test_window.py`.
- Interfaces exposed: the S21 methods of `Session` in Ref H.
- Behavior: `build_window` adds `PageSpec("Bench", BenchPage(cfg.config))` after Controls and connects its signals: `readRequested` to `bench_read`, `changeRequested` to `bench_change`, `restoreRequested` to `bench_restore`, `propsToggled` to `set_manual("props_off", value)`, `activeChanged` to `set_bench_active`. `MainWindow._show` calls `apply_bench(snap.bench, armed)`. `MainWindow._aged`: the file and connection ages grow with the silence and `files_stale` follows. When the engine has been silent for longer than `wfb.stale_after_s`, or has failed, `bench` is `None`. The page bar rule of S16 applies.
- Depends on: S16, S18, S20. Wave: 8. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/test_session.py tests/gui/shell/test_window.py -q`
- Contract tests: none.
- Tests: each new session method posts the matching command, and an unknown operation text posts nothing. The window has a Bench page after Controls. A snapshot with bench data reaches the page. A silent engine ages the file values to stale, and past the limit the page shows "not available". With tracked defaults the Settings view line for the air unit reads "tested against simulator (locked)". The size and clipping test covers the new page with data and the page bar with every page. The existing tests that state page titles and the stack count are updated as in S16.
- Acceptance: test targets pass offscreen. Lint and types pass for the modified paths. `QT_QPA_PLATFORM=offscreen uv run gcspanel-gui --demo --windowed --exit-after 2` exits 0 as a user other than root.
- Out of scope: `engine.py`, the pages, the other shell files.

### S22: M4 acceptance tests and documents

- Goal: end-to-end proof of M4 through the GUI, and the M4 documents.
- Read first: Ref A, Ref B (the end-to-end pattern), Ref F (all), Ref H, `docs/build-plan.md` section 6.5, `tests/gui/test_app_e2e_controls.py`.
- Files (create): `tests/gui/test_app_e2e_bench.py`, `docs/m4-acceptance.md`, `docs/validation/stage4-operator-sheet.md`. Modify: `docs/validation/README.md` (list the new sheet and the demo flag).
- Interfaces exposed: none. Consumed: everything that S8 to S21 expose.
- Tests in `test_app_e2e_bench.py`. The engine is built by hand, as in S19, with `FakeAirUnit`, `BenchService(threaded=False)`, an injected `sleep`, a configuration with the stage 4 stamp, a `power_allowlist` of `[5, 10]`, and the air unit address `127.0.0.2` with file paths in `tmp_path` that are never opened.
  - Opening the page reads once. The values panel shows the display keys, and the text `SYNTHETIC` appears nowhere in the window.
  - Without the propellers confirmation the change buttons are disabled. With it, a change of the channel to 165 through the dialog shows each step and ends CONFIRMED while `SimServer` runs the `clean` scenario. With no simulator connection it ends FILE ONLY.
  - A power change ends with the file value shown as the primary number and the ground note below it.
  - Restore after a power change returns the earlier value. Restore of a backup that holds channel 132 is refused with the reason.
  - Armed heartbeats: the gate shows BLOCKED, every control is disabled, and `fake.ops` gains nothing.
  - No heartbeat, last known ARMED: the gate shows BLOCKED with "last known state is ARMED", every control is disabled, and `fake.ops` gains nothing. After a DISARMED heartbeat and then silence, a change is permitted after the confirmation (O12).
  - With tracked defaults: the page has no read, change, or restore control, and `fake.ops` stays empty.
  - The action log holds `bench_intent`, the steps, and `bench_result` for each change, and no line holds the address.
- Documents:
  - `docs/m4-acceptance.md`: F-401 to F-408 and the M4 exit evidence, each with its test files, and blank Result and SHA columns. It holds the sentence "Accepted against the fake air unit only; hardware check at M5 stage 4, owner present, props off." It lists gap G13, the [PROPOSED] items of Ref F (file syntax, key names, `sed` and `cp` on the air unit's shell, the SSH messages, the restart by `reboot`), and the items of section 1.2 that are still pending.
  - `stage4-operator-sheet.md`: a draft checklist of build plan 6.5 in the form of the stage 2 sheet: key authentication and the pinned host key by hand first, a check that the factory backups are untouched before and after, one read, one change with read-back and the ground-side check, and the restore. No site value.
- Depends on: S21. Wave: 9. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/test_app_e2e_bench.py tests/core/airunit/test_service.py -q`
- Contract tests: none.
- Acceptance: test targets pass offscreen. `tools/check.sh scan` exits 0. Lint and types pass for the test file.
- Out of scope: any change under `src/`.

### S23: Project documents

- Goal: record this plan's decisions and point the project documents at what was built.
- Read first: section 1.2 of this plan, `docs/decisions.md`, `docs/build-plan.md` sections 2, 3.1, and 8, `README.md`. Every item O1 to O19 is confirmed by the owner (2027-01-01, UTC), and O12 was changed by the owner. The orchestrator's brief names any item that the owner changed after that date.
- Files (modify): `docs/decisions.md`, `docs/build-plan.md`, `docs/prd.md`, `README.md`.
- Interfaces exposed: none.
- Content:
  - `docs/decisions.md`: append one row for each item O1 to O19, with the source "Owner" for a confirmed or changed item and "coding agent (owner to confirm)" for a pending one. Do not edit an old row.
  - `docs/build-plan.md`: in the gap register, annotate G10 ("both launch methods are written; the method on the target is still unknown") and G13 ("fixed `ssh` options and a pinned host key file; not tried against the air unit"). Close no gap. In section 3.1, add the `control/` and `airunit/` lines and replace the top-level `helper/` line by a note that points to O2. In section 8, add a pointer to this plan.
  - `docs/prd.md`: for each of O3, O7, O12, and O13 that the owner confirmed, add one sentence at the requirement it changes (F-302, the override rules of 6.6, F-406, F-402) with the date. For a pending item, change nothing in the PRD.
  - `README.md`: the Controls and Bench pages exist, both are locked until M5 stages 3 and 4, `--demo` shows them with simulated data, and the status line stays "tested against simulator only". Remove the sentence that calls both commands stubs if it is still there.
- Depends on: none. Wave: 8. Model: sonnet. Review tier: R0.
- Test targets: none (no code). It runs `tools/check.sh scan` once.
- Contract tests: none.
- Acceptance: `tools/check.sh scan` exits 0. `git diff --stat` shows only the four files. No row of `docs/decisions.md` that existed before is changed.
- Out of scope: every other file.

## 6. Orchestration and integration notes

### 6.1 Run notes for the orchestrator

- Waves: 1 (S1, S2, S3). 2 (S4, S5, S6). 3 (S7, S8, S9). 4 (S10, S11, S12). 5 (S13, S14, S15). 6 (S16, S17, S18). 7 (S19, S20). 8 (S21, S23). 9 (S22).
- Contract test runs at wave ends (testing policy 7): wave 1 `tests/core/test_config.py tests/core/test_repo_rules.py tests/core/test_process_guard.py tests/core/control/test_types_contract.py tests/core/airunit/test_types_contract.py`. Wave 2 `tests/core/control/test_helper.py tests/core/control/test_interlock.py`. Wave 3 `tests/core/control/test_helper_with_fake.py tests/core/airunit/test_ops.py`. Wave 4 `tests/core/control/test_service.py`. Wave 5 `tests/core/test_engine_contract.py`. Wave 6 `tests/core/airunit/test_service.py`. Wave 7 `tests/core/test_engine_contract.py`.
- `tests/core/test_repo_rules.py` is part of the targeted run after every merge that adds a file under `src/`.
- S4 is reviewed at `R2-fable`. The owner approved this on 2027-01-01, for S4 only (O17). Do not ask again, and do not use that tier for another slice without a new approval.
- M3 checkpoint: after S19 merges and its targeted tests pass, record the merge SHA in PROGRESS.md under Decisions as `M3 checkpoint: <sha>`. Do not stop. Then merge S20.
- If the session cannot finish: M3 slices take priority over M4 slices in any wave that must be cut. S11 is dropped first. A session that ends at the M3 checkpoint is a valid stop: record it and leave the M4 slices as todo.
- A slice agent that needs a real `ssh`, `sudo`, `pkexec`, or `systemctl` call to finish is blocked by definition. Do not approve such a call.
- Each worktree needs its own `uv sync --locked` before tests. Remove a slice's worktree after its merge.

### 6.2 Cross-slice touchpoints

| # | Touchpoint | Slices | What the integrator checks |
|---|---|---|---|
| I-1 | `config.py`, `defaults.toml`, `tests/conftest.py`, `tests/core/test_repo_rules.py` | S1 only | No other slice changed them. `pyproject.toml`, `uv.lock`, and `tools/check.sh` are unchanged by this plan. A Deferred request is applied here, with `test_config.py` updated |
| I-2 | Rule lists | S1. Constrains all | `PROCESS_ALLOWED` and `WRITE_ALLOWED` hold exactly the entries of S1 plus the M1 and M2 entries. A slice that needed another exception was routed back |
| I-3 | Types | S2. Every later slice | Both type contract tests pass unchanged after every later wave. No slice added a field without a Deferred entry |
| I-4 | Helper protocol | S4. S5, S7, S10, S15 | `test_helper_with_fake.py` passes. The fake's path literals equal the helper's constants. Nothing outside `control/client.py`, the fakes, and tests imports the helper's `main` |
| I-5 | Interlock | S6. S10, S13, S19 | The decision table in `test_interlock.py` is the one in Ref E.2. `GroundControls.request` is the only caller of `HelperClient.call` (grep) |
| I-6 | `mavlink/armed.py` | S6 | Every M2 assertion in `test_armed.py` is unchanged, except those for a state file removed after a save, which S6 names in its report. The marker sits beside the state file |
| I-7 | Action log | S7. S10, S17 | One file, one writer class. Both services refuse an action when the intent line fails. No line holds an interface name, an address, or a path (grep the test logs for `sim0` and `127.0.0.2`) |
| I-8 | `engine.py` and `sim/demo.py` | S13, then S20 | Additive only. `test_engine_contract.py` earlier assertions are unchanged, except the field list, which S13 and S20 extend, and `manual`, which S20 extends. `RunControl` and `RunBench` reach a service only with the `ArmedView` of the same step, and never from `close`. The demo path builds no real launcher and no `SshTransport` |
| I-9 | `session.py`, `app.py`, `window.py` | S16, then S21 | Entry points still resolve. `gcspanel-gui --windowed --exit-after 2` and the same with `--demo` exit 0 offscreen as a user other than root. No page was removed to make the page bar fit |
| I-10 | Theme and dialog | S3. S9, S18 | No page defines a color, font, or size. Both pages use `ConfirmHoldDialog` and no dialog of their own |
| I-11 | Air unit commands | S8. S12, S14, S17 | `render` is the only source of a remote command string (grep for `sed -i`, `reboot`, and `cp -p` under `src/`). `test_templates_shell.py` passes. The fake interprets operations and holds no command string |
| I-12 | The MT plan (`docs/plans/mt-thermal/`) | S1, S13, S16, S20, S21, S23 | Both plans add to `config.py`, `defaults.toml`, `test_config.py`, `test_repo_rules.py`, `engine.py`, `session.py`, `app.py`, `window.py`, `docs/decisions.md`, `docs/build-plan.md`, and `README.md`. All additions are independent. If MT was merged first (precondition P4), each slice keeps MT's additions, and the integrator checks that MT's contract tests still pass. The owner's order (2027-01-01) is this plan first. MT's planner then revises its Ref T-A against this build before MT is dispatched |
| I-13 | `docs/validation/README.md` | S19, then S22 | Both sheets are listed. No completed sheet, log, or screenshot from hardware is in the repository |
| I-14 | `docs/decisions.md` | S23 | Rows are appended only. Each O item has one row. The status matches PROGRESS.md |

### 6.3 Final integration (integrator, mode `final`)

1. Apply Deferred items from PROGRESS.md.
2. Full suite, once, as the two CI jobs:
   - `FULL_SUITE_OK=1 tools/check.sh gui` in the normal environment, then
   - `UV_PROJECT_ENVIRONMENT=.venv-core uv sync --locked --no-group gui` and `FULL_SUITE_OK=1 UV_PROJECT_ENVIRONMENT=.venv-core tools/check.sh core` (PySide6 absent).
   Together these run every stage once. One re-run of the failing group is allowed after fixes. Record the wall time of each group: the CI budget is 3 minutes for the workflow (build plan 5.4). A group over budget is a finding for the owner, not a reason to remove a test.
3. Information only, not an acceptance threshold: the helper under the target's Python version. `uv run --python 3.14 --no-project python -I src/gcspanel/control/helper.py; echo $?` must print one JSON line with `"code": "USAGE"` and then `2`. The call has no arguments and touches nothing. If Python 3.14 cannot be fetched, record "not run".
4. Information only: `uv run python tools/soak.py --mavlink --minutes 15 --warmup 5 --out <scratch>/m3-m4-soak.log`, as a user other than root. Record the slope in `docs/m3-acceptance.md` as information. It is not evidence for N-4.
5. Read every string that the two pages, the helper reply, and the action log can produce (grep the sources) for an interface name, an address, a path, "dBm", or "mW".
6. Fill the Result and SHA columns of `docs/m3-acceptance.md` and `docs/m4-acceptance.md` from PROGRESS.md and the runs above. Every result line says "tested against simulator". G7, G10, G12, and G13 stay open.
7. Confirm the tracked defaults: `validation.ground_controls` and `validation.air_unit` are empty, `controls.power_presets` is `[1]`, `air_unit.channel_allowlist` is `[165]`, `air_unit.power_allowlist` is empty, and `packaging/helper/helper.toml` has `power_allowlist = [1]`.
8. Read `git diff --cached` for the items in the `CLAUDE.md` "Public repository" section before the final commit.
9. Stop for owner review. Open a pull request only if the owner has asked for one.

### 6.4 What this plan does not deliver

- Any hardware observation. Gaps G7, G10, G12, and G13 stay open for M5 stages 3 and 4.
- An installed helper, a polkit or sudoers change, or a firewall change. The build writes templates and a proposal only.
- An unlocked control. Both feature groups stay locked in tracked defaults. Only a local stamp that names stage 3 or stage 4 unlocks one, and the owner sets it after that stage passes.
- A flight power preset, a second channel, or any air unit power value. Those are owner decisions (rule 8).
- Network setup for the bench Ethernet link, and key or host key setup on the air unit. The owner does both by hand (gap G13).
- A command-line interface for the controls or the bench page (O18).
- Proof that the interlock holds against a vehicle that was armed over the RC link while telemetry was down. The override depends on the operator's confirmation (PRD 6.6, risk K11).
- A CI run. The workflow runs when the owner opens a pull request or merges to `main`.
