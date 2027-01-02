# GCS Panel build plan

Status: accepted by the owner, 2026-12-27. Revised after independent review R-01 to R-15, and re-sequenced at the owner's direction: no hardware test before the final milestone. No code exists yet.

## Bottom line

The aircraft is not operational during the build. M1 to M4 are therefore built, tested, and accepted against simulators only, and no milestone waits on a hardware test. All hardware validation is one final milestone, M5, run in stages just before a release candidate is cut. Two consequences shape the plan: the simulators and fakes are deliverables in their own right, and link-affecting controls built in M3 and M4 stay locked until their M5 stage passes. The main risk is late discovery: interface claims read in upstream source are first observed on the installed system at the end. M1 also delivers a small CI suite, specified in 5.4.

Requirements are in `docs/prd.md`. Research evidence is in `docs/research/2026-12-27-findings.md`. The repository is public: `CLAUDE.md` sets what must never be committed.

## 1. Sources

| Source | What it proves | Tag |
|---|---|---|
| Owner's handoff (private) | Target system, rules, M1 scope and acceptance | Mixed, tagged per line there |
| Owner's mockup (private) | Visual target for the combined screen | [PROPOSED] |
| WFB-ng source, `release-26.11` branch | Statistics API schema, counter definitions, MAVLink mirror | [SOURCE] |
| rtl8812au source, `v5.2.20` branch | Power index override behavior | [SOURCE] |
| Owner's runbook (private), as-built section | Installed configuration and current command-line methods | Owner's record; read, not re-observed |
| Ubuntu, Kubuntu, Qt, and PyPI pages read 2026-12-27 | Platform and dependency versions | [SOURCE] |

## 2. Gap register

A closed gap is annotated here with its evidence, not deleted. Gaps that need hardware no longer block a build milestone; each names the M5 stage that closes it and the assumption used until then.

| ID | Gap | Assumption until closed | How to close | Closes at |
|---|---|---|---|---|
| G1 | No live capture from the installed WFB-ng; installed package version unconfirmed | Output matches the `release-26.11` source reading; parser is tolerant | Capture, 6.1 | M5 stage 0 |
| G2 | License: the repository carries GPL-3.0; the earlier default was proprietary | None | **Closed 2026-12-27:** owner confirmed GPL-3.0 | Closed |
| G3 | pyqtgraph 0.14.0 not verified on PySide6 6.12 | Works; a plot adapter allows a custom-widget fallback | Smoke test. **Evidence 2026-12-30:** `tests/gui/test_plot_smoke.py` passes with pyqtgraph 0.14.0 on PySide6 6.12.1, on the offscreen platform in the build container. Drawing on the target display is not observed | M1.0 |
| G4 | Touch behavior of wheel-bundled Qt Widgets on Plasma Wayland (scrolling, on-screen keyboard, display scale, logical resolution) | Design needs no text entry, no scrolling, no hover in M1; large fixed targets | Touch check on the ground station | M5 stage 1 (earlier if 6.6 is possible) |
| G5 | Content of the `settings` record is untested | Stored through an allowlist regardless | Inspect key names | M5 stage 0 |
| G6 | Unprivileged reads (`iw dev info`, module parameter, `systemctl`) not observed on the target | They work; a failed read reports UNKNOWN | `gcspanel preflight` on the target | M5 stage 1 |
| G7 | Runtime power command never run on this hardware | Behaves as the driver source reads | Owner bench test by hand, then through the panel | M5 stage 3 |
| G8 | Vehicle system and component ids, MAVLink stream rates | ArduPilot defaults (system 1, component 1), both configurable | First real MAVLink capture | M5 stage 2 |
| G9 | pymavlink throughput on the target CPU | Adequate; benchmarked on the development machine with margin | Measure on the target | M5 stage 2 |
| G10 | Which of `pkexec`, `polkitd`, and `sudo` variants the target provides | Helper launch is behind one small adapter; both methods are written (2027-01-01: both launch methods are written; the method on the target is still unknown) | Check on the target | M5 stage 3 |
| G11 | Radio operating rules | Bench preset only | Owner decision | Before any flight preset |
| G12 | GCS-loss failsafe not chosen | Stopping the link can trigger a failsafe | Owner decision | M5 stage 3 |
| G13 | Air unit SSH authentication and host key | Key authentication, pinned host key, from local configuration (2027-01-01: fixed `ssh` options and a pinned host key file are written; not tried against the air unit) | Owner sets it up | M5 stage 4 |
| G14 | Automatic suspend setting on the target | Unknown; preflight shows it | Owner confirms | M5 stage 1 |
| G15 | Whether an idle low-rate stream reports `all` = 0 | Only the primary stream drives the status strip | Capture | M5 stage 0 |
| G16 | Intended screen arrangement with QGC and the minimum window size | Full screen on its own virtual desktop | **Closed 2026-12-27:** owner accepted full screen on its own virtual desktop. The minimum logical size is still to be measured (G4) | Closed |

MT gaps (plan `docs/plans/mt-thermal/PLAN.md` section 8):

| ID | Gap | Assumption until closed | Closes at |
|---|---|---|---|
| GT1 | Whether the installed forwarder sends a temperature | Unknown. The page is the main source, and the MAVLink column is blank if not | M5 stage 2, step 12 |
| GT2 | The system and component ids of the air unit's MAVLink messages | 1 and 250; both are configuration values. Without such messages the air-unit message age is blank | M5 stage 2, step 12 |
| GT3 | The page has not been read by this panel; form and units come from the owner's script | As described in the MT plan, Ref T-E [SOURCE] | M5 stage 2, step 10 |
| GT4 | The effect of a second reader on the radio link | Negligible | M5 stage 2, step 11 |
| GT5 | Whether this flight controller reports `POWER_STATUS`, `MCU_STATUS`, and a boot time at the configured stream rates | It does. Each column is blank if not, and the power-on reference falls back to the first packet | M5 stage 2, step 12 |
| GT6 | The MAVLink mirror on the ground station has never been run | It works as in the simulator | M5 stage 2, before step 10 |
| GT7 | How long the air unit takes from power to its first packet, which is the error of the fallback power-on reference | About 20 s (an owner's note) [PROPOSED] | M5 stage 2, step 13 |

## 3. Architecture

### 3.1 Layers

```text
src/gcspanel/              Qt-free core
  config.py                TOML settings and expected values; local override file
  wfb/model.py             Typed records, tolerant parsing, antenna decoding, metrics, stream state
  wfb/client.py            TCP client: framing, reconnect, staleness
  recorder.py              JSONL session log, settings allowlist, markers, CSV export
  system/                  Read-only checks behind injectable readers
  sim/                     Fake WFB-ng server and scenarios; later MAVLink sender, fake helper backend, fake air unit
  mavlink/                 M2
  control/                 M3: interlock, helper client; helper.py, the root helper (one stdlib-only file, plan decision O2)
  airunit/                 M4: air unit client, allowlisted operations, fake transport
  cli.py                   monitor, preflight, sim, export
src/gcspanel_app/          PySide6 shell
  session.py               Only object that calls the core; owns the worker thread
  theme.py                 Only owner of colors, fonts, sizes; loads the bundled fonts
  fonts/                   JetBrains Mono 2.304 Regular and Bold, with its OFL.txt (plan ui-signal O4)
  shell/                   Window, navigation, status line, footer, marker sheet, settings view, export dialog
  pages/                   link, preflight (M1); telemetry, controls, bench (later)
  widgets/                 Plot adapter, segment meter, buttons, segments, icons, pager, confirm dialog,
                           labels, panels, banner, state badge
(no top-level helper/ directory: the helper source is src/gcspanel/control/helper.py, see plan m3-m4 decision O2)
tests/core/<area>/         Core tests, run without PySide6
tests/gui/<area>/          Offscreen GUI tests
docs/
```

### 3.2 Design rules

| Rule | How it is enforced |
|---|---|
| Qt-free core | Ruff banned-import rule plus an import-probe test; core tests run in a CI job without PySide6 |
| Time and bytes are parameters | The parser takes bytes; every staleness and rate function takes `now`; age uses a monotonic clock |
| One path for CLI and GUI | Both consume the same client, model, and recorder; the GUI computes nothing |
| No state change in M1 | Tests assert: subprocess calls only from `system/` on a fixed read-only list; file writes only under the data directory; no listening socket outside `sim/` |
| Expected values in configuration | `config.py` loads TOML; tracked defaults hold placeholders or upstream defaults, site values go in an untracked local file |
| Tolerant parsing | Unknown keys ignored by the model; missing keys become "no value" |
| Bounded memory | Fixed-size ring buffers sized from the longest window |
| Nothing private in the repository | `CLAUDE.md` rule; a scan step in `tools/check.sh` for private address ranges, MAC-bearing interface names, and key material, plus an untracked local denylist of site names |
| Unvalidated controls stay locked | Feature groups are disabled in tracked defaults and enabled only by a local entry naming the M5 stage passed (PRD F-501); a test asserts the tracked default |

### 3.3 Blueprint deviations

The house desktop-app blueprint applies, with these deviations recorded in `docs/decisions.md`.

| Blueprint item | Here | Reason |
|---|---|---|
| Output gate on consequential output | Not applicable to M1 (no output leaves the machine). In M3 and M4 the equivalent is helper-side validation plus mandatory read-back. | The consequential actions are commands, not files |
| No override in the GUI | A recovery override exists (rule R3) | Owner's decision: a dead link leaves the state unknown |
| Evidence tags CONFIRMED, STRONG, HYPOTHESIS | CONFIRMED, SOURCE, PROPOSED | The owner's tags are already in use |
| PyInstaller bundle, three OS targets | Git checkout and `uv sync --locked` on one Linux machine | Single target |
| CI matrix on three operating systems; package and release workflows | One workflow on one Ubuntu runner (5.4) | Single target; owner's instruction to avoid CI bloat |
| Real-world feedback by M1 or M2 | Hardware validation is the last milestone | Owner's instruction: the aircraft is not operational during the build. Mitigated by simulators, the validation lock, and risk K12 |
| Golden files | Sanitized captures as fixtures with expected derived metrics | Same intent, different artifact |

## 4. Milestones

No build milestone has a hardware gate. Each one exits on software acceptance, reported as "tested against simulator".

| Milestone | Delivers | Gate to start | Exit evidence |
|---|---|---|---|
| M1 Link monitor and CI | PRD F-101 to F-122 | PRD Q1 for the first code commit; Q2, Q3, Q5 for the GUI slices | Software acceptance A1 to A6; CI green |
| M2 Telemetry | PRD F-201 to F-209 | M1 accepted; PRD Q8 | Armed, disarmed, and unknown states correct against the MAVLink simulator |
| M3 Ground controls | PRD F-301 to F-312 | M2 accepted; PRD Q6, Q11 | Every helper command, refusal, and read-back path tested on the fake backend; interlock matrix tested row by row; controls locked in tracked defaults |
| M4 Air unit bench page | PRD F-401 to F-408 | M3 accepted | Read, backup, apply, read-back, verify, and restore tested against the fake air unit; page locked in tracked defaults |
| M5 Hardware validation and release candidate | PRD F-501 to F-504 | M1 to M4 accepted; aircraft operational | Stages 0 to 4 passed with saved logs; release candidate tagged |
| MT Air-unit temperature log | `docs/prd.md` 6.10, F-T01 to F-T15 | Built while M5 is in progress, before stage 2 (owner decision OT1) | Acceptance AT1 to AT9 of `docs/mt-acceptance.md`, tested against simulator; hardware check in M5 stage 2 |
| M6 After the release candidate | Embedded video, thermal stream, installer scripts | Owner decision | Per item |

M2 to M4 each get a `docs/mN-plan.md` with slices and owner questions when the previous milestone is accepted. M5 gets operator sheets under `docs/validation/`.

### 4.1 Sequencing rationale

- M1 first: it builds the client, recorder, GUI shell, and CI that every later milestone reuses.
- M2 before M3: the interlock consumes armed state.
- M3 before M4: M4 reuses the read-back pattern, the interlock, and the validation lock.
- Hardware last, by the owner's direction. To keep that safe, each milestone adds the simulator or fake that stands in for its hardware, and M5 validates in dependency order so that a read-only fault is found before any control is unlocked.

### 4.2 Test doubles by milestone

| Milestone | Stand-in | Built from |
|---|---|---|
| M1 | WFB-ng statistics server with six scenarios; fake system readers | Upstream source reading [SOURCE] |
| M2 | MAVLink sender: heartbeats, multi-frame datagrams, gaps, injected `RADIO_STATUS` | MAVLink specification; upstream source for the injected message |
| M3 | Fake helper backend that records the commands it would run and returns scripted read-backs | Driver and service behavior as read in source |
| M4 | Fake air unit: SSH server in a container, or a fake transport, with synthetic configuration files | Owner's description of the two files |

A stand-in is only as good as its source. Each one states its evidence tag, and M5 stage 0 compares the WFB-ng simulator with a real capture before anything else is trusted.

## 5. M1 plan

### 5.1 Slices

Sizes are relative (S, M, L), not durations. Slices in the same wave can run in parallel. Each slice owns its files and its test directory (`tests/core/<area>/` or `tests/gui/<area>/`). `pyproject.toml`, `tools/check.sh`, and the configuration schema belong to M1.0, which defines the whole M1 schema up front; later slices change them only through the integrator.

| Slice | Wave | Owns | Depends on | Size |
|---|---|---|---|---|
| M1.0 Foundation and CI: `pyproject.toml`, `uv.lock`, ruff, mypy strict, pytest, `tools/check.sh`, the CI workflow (5.4), `config.py` with the full default TOML, pyqtgraph smoke test (G3) | 0 | Repo root, `config.py`, `tools/`, `.github/` | PRD Q1 | M |
| M1.1 Model: record types, tolerant parser, antenna decoding, derived metrics, stream state | 1 | `wfb/model.py` | M1.0 | L |
| M1.2 Simulator: TCP server, six scenarios, 25.01 and 26.11 key sets, loopback-only bind and port refusal | 1 | `sim/` | M1.0 | M |
| M1.3 System checks: read-only checks behind injectable readers, with last-run time | 1 | `system/` | M1.0 | M |
| M1.4 Recorder: JSONL writer, settings allowlist, markers, CSV export | 2 | `recorder.py` | M1.1 | M |
| M1.5 Client and CLI: reconnecting client, staleness, `monitor`, `preflight`, `sim`, `export` | 3 | `wfb/client.py`, `cli.py` | M1.1 to M1.4 | L |
| M1.6 GUI shell: window, page bar, theme, status strip, footer, settings view, export dialog, session object and worker thread | 4 | `gcspanel_app/` except `pages/` and `widgets/` | M1.5; PRD Q2, Q3, Q5 | L |
| M1.7 Link page: tiles, plot adapter, synchronized axes, markers and marker notes, window selector, pause | 5 | `pages/link.py`, `widgets/` | M1.6 | L |
| M1.8 Preflight page: checks, periodic re-run, stale display | 5 | `pages/preflight.py` | M1.6 | S |
| M1.Z Integration: soak and CPU measurement, acceptance document, draft M5 stage 1 operator sheet, launcher | Last | `docs/m1-acceptance.md`, `docs/validation/`, status lines | All | M |

Merge order follows the waves.

### 5.2 Test strategy

| Layer | Tests |
|---|---|
| Model | Table-driven cases for each metric; both counter traps; zero denominators; missing and unknown keys; 25.01 key set; counter reset; a dropped record, a first record, and a backward timestamp (no effect on rates) |
| State | Each row of both PRD 6.2 tables, including precedence; `all` > 0 with `out` = 0; a record missing `all` |
| Antenna | Id decoding; several entries per antenna; empty list; SNR 0 excluded; linear-domain averages |
| Simulator and client | Every scenario end to end over a loopback socket with an injected clock; reconnect within 5 s; partial and malformed lines; a 5 kB first line and a 64 kB line; refusal to bind the WFB-ng ports |
| Staleness | Three named cases: socket closed; socket open with a silent server; records with `all` = 0 |
| Recorder | Round trip; allowlist with an unknown secret-like key; crash-safe flush; CSV matches the model for a fixture |
| System checks | Each check with fake readers for pass, fail, and cannot-run (must be UNKNOWN); stale result is not PASS |
| No state change | Subprocess list, write paths, and listening sockets as in 3.2 |
| Qt-free core | Import probe; CI job with PySide6 absent |
| GUI | Offscreen: pages build; display for each stream state; marker appears on both plots; 48 px minimum sizes; no clipping at the N-10 size |
| Soak | GUI (offscreen) and core for 60 minutes at real rate; memory slope after warm-up against the N-4 limit. Run by hand at integration, not in CI; log saved under `docs/validation/` |

### 5.3 Acceptance

| # | Acceptance item | Evidence planned | Closes at |
|---|---|---|---|
| A1 | All simulator scenarios have tests, including both counter traps | Simulator and model tests | M1 |
| A2 | Server restart: no crash, no negative rates, reconnect within 5 s | Restart scenario test | M1 |
| A3 | A lost source is visible within 3 s (plus one evaluation tick); zero-packet records show NO SIGNAL | The three staleness cases; GUI offscreen test | M1 |
| A4 | 60-minute run, memory growth under the N-4 limit | Soak log | M1 |
| A5 | Core suite passes without PySide6 | CI `core` job | M1 |
| A6 | No state-changing code; no root needed | No-state-change tests | M1 (re-observed at M5 stage 1) |
| A7 | Values agree with `wfb-cli gs` beside it: per-interval counters equal within one interval of alignment; RSSI within 1 dB | Owner check, 6.2 | M5 stage 1 |
| A8 | 10-minute bench run with flicker markers recorded and exported | Owner check, 6.2 | M5 stage 1 |

M1 is accepted on A1 to A6. A7 and A8 are carried to M5 and do not hold up M2.

### 5.4 CI

Aim: one fast signal on every pull request, from the same command a developer runs locally. Small enough to read in one sitting.

| Item | Choice |
|---|---|
| Workflows | One file, `.github/workflows/ci.yml` |
| Triggers | Pull requests, and pushes to `main` |
| Runner | One Ubuntu LTS image, pinned by version. Python 3.12 from `uv`, with `uv`'s cache |
| Concurrency | A new push to a branch cancels that branch's running job |
| Entry point | `tools/check.sh <stage>`. CI calls it; developers call it. No check logic lives in the workflow file |
| Time budget | Under 3 minutes wall time for the whole workflow. A change that breaks the budget needs a decision row |

Two jobs, because they need different environments:

| Job | Environment | Runs |
|---|---|---|
| `core` | `uv sync --locked` without the GUI dependency group, so PySide6 is absent | Private-data scan; `ruff check`; `ruff format --check`; `mypy`; `pytest tests/core` |
| `gui` | `uv sync --locked` with the GUI group; `QT_QPA_PLATFORM=offscreen`; the few system libraries Qt needs | `pytest tests/gui`, in parallel with pytest-xdist (one worker per CPU, one test file per worker at a time) |

The `core` job is what proves the Qt-free rule and acceptance item A5, which is the reason it is a separate job and not a step.

Deliberately not included, with the reason:

| Left out | Reason |
|---|---|
| Operating system or Python version matrix | One target machine, one pinned interpreter |
| Packaging, release, or publish workflows | Install is a git checkout; a release candidate is a tag made by hand in M5 |
| Coverage upload and badges | No third-party service; coverage can be read locally when wanted |
| Soak, benchmark, or scheduled runs | Slow and noisy; run by hand at milestone integration and logged |
| Path filters that skip CI on documentation changes | The private-data scan matters most on documentation |
| Dependency update bots | The lockfile is refreshed deliberately at milestone boundaries |
| Separate lint, type, and test jobs | Each extra job repeats setup; steps in one job fail just as clearly |

Rules for adding to it later:

1. A new check is a new stage or step in `tools/check.sh`, not a new workflow.
2. A new job is justified only by a different environment (as `gui` is). M3's helper tests and M4's fake air unit run inside the existing jobs unless they need root or a container; if they do, that is one more job, recorded as a decision.
3. A check that cannot run in the time budget runs by hand at integration, with its log saved.
4. A flaky test is fixed or removed; it is never retried in CI or skipped.

## 6. M5: hardware validation

Run once M1 to M4 are accepted and the aircraft is operational. Stages run in order. A failed step is a finding to take back to the desk; it is not retried or worked around on site. Each stage has an operator sheet and a log under `docs/validation/` (sanitized before commit, per `CLAUDE.md`). A feature group is unlocked in local configuration only after its stage passes.

| Stage | Validates | Unlocks | Closes |
|---|---|---|---|
| 0 Capture and compare | Real statistics output against the simulator and parser | Nothing | G1, G5, G15 |
| 1 Read-only monitor | M1 on the ground station | Nothing (read-only) | A7, A8, G4, G6, G14 |
| 2 Telemetry | M2: mirror line, QGC unaffected, armed state | Nothing (read-only) | G8, G9 |
| 3 Ground controls | M3: helper commands one at a time, interlock, override | Ground controls | G7, G10, G12 |
| 4 Air unit | M4: read, change, read back, restore | Air unit page | G13 |
| Release candidate | All logs saved; findings fixed and their stages rerun | | |

### 6.1 Stage 0: capture and compare

With the link running:

```bash
timeout 120 nc 127.0.0.1 8103 > wfb_capture.jsonl
dpkg -s wfb-ng | grep Version
tail -n +2 wfb_capture.jsonl > wfb_records.jsonl
head -1 wfb_capture.jsonl | jq -c '[paths | map(tostring) | join(".")]' > wfb_settings_keys.json
```

Share `wfb_records.jsonl`, `wfb_settings_keys.json` (key names only, no values), and the version line, privately and not through the repository. Do not share `wfb_capture.jsonl` itself: its first line is the full WFB-ng configuration. Any difference from the simulator is fixed, and the sanitized capture becomes a fixture once approved, before stage 1.

### 6.2 Stage 1: read-only monitor

1. Start the link and the air unit. Wait for video.
2. Run `wfb-cli gs` in one terminal and the panel beside it, as the normal user without `sudo`.
3. Compare for the video stream over about one minute: packets received, lost, FEC recovered, and RSSI per antenna (A7).
4. Shield or move the air unit's antenna briefly to force FEC recovery. Confirm both displays respond in the same second or the next.
5. Power off the air unit. Confirm NO SIGNAL, not 0 % loss.
6. With the vehicle disarmed, stop the service. Confirm DISCONNECTED, then a reconnect within 5 s of a restart.
7. Open the preflight page and note any check that reports UNKNOWN.
8. Check touch: every control reachable by finger, no clipped layout, readable outdoors.
9. Run 10 minutes with video in QGC, pressing Mark Flicker at each flicker. Export and keep the CSV and session log (A8). Read the markers against PRD section 12.
10. Note the panel's CPU use while QGC shows video. Repeat a few minutes with the panel closed to confirm it does not change the flicker rate (K5).

### 6.3 Stage 2: telemetry

1. Add the mirror line to the WFB-ng configuration and restart the service. Confirm QGC still connects and shows telemetry.
2. Confirm the inspector shows the vehicle's messages and the injected `RADIO_STATUS` as a separate source. Record the vehicle's system and component ids.
3. Props off: arm and disarm. Confirm the panel follows both within one heartbeat.
4. Power off the air unit. Confirm the state becomes UNKNOWN after 5 s.
5. MT hardware check, read-only for the panel (`docs/plans/mt-thermal/PLAN.md` section 7):
   - Set `thermal.page_url` in local configuration and restart the panel. AIR TEMP and RADIO TEMP appear, and the hotter one agrees with the QGroundControl panel within 2 degrees (GT3).
   - QGroundControl still shows telemetry and its own temperature. Note the link loss with the panel's reads on and off (GT4).
   - On the Telemetry page, note the system and component ids of every `RAW_IMU` source, and whether `POWER_STATUS`, `SYS_STATUS`, `MCU_STATUS`, and `SYSTEM_TIME` arrive (GT1, GT2, GT5).
   - Record one run of 10 minutes with the Thermal page open. Every column with a source has values, and the power-on time is plausible. Note the panel's CPU use (GT6, GT7).

### 6.4 Stage 3: ground controls

Props off, vehicle disarmed, bench power only.

1. By hand, before the panel is involved: run the runtime power command at the bench index and read the module parameter back (G7). Stop here if it does not behave as the driver source reads.
2. Install the helper. Confirm it is root-owned and refuses an index outside its allowlist when called directly.
3. Unlock ground controls in local configuration. Exercise each command once and compare the panel's read-back with the system.
4. Arm (props off). Confirm every control is blocked and no override is offered.
5. Disarm, power off the air unit. Confirm the override is offered only for the three recovery commands, and is logged.

### 6.5 Stage 4: air unit

Owner present, props off, Ethernet connected.

1. Confirm key authentication and the pinned host key.
2. Unlock the bench page. Read both files; confirm the factory backups are untouched.
3. Change one allowlisted value, read it back, confirm the link parameter on the ground side, then restore it.

### 6.6 Optional early checks (only if the ground station is available without the aircraft)

None of these is assumed or required. Each would retire a risk early.

- Touch check of an M1 build on the Surface (G4).
- `gcspanel preflight` for the unprivileged reads (G6).
- A partial capture with the service running and no aircraft: the `settings` key names, transmit records, and no-signal receive records (part of G1, G5).

## 7. Risks

| ID | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| K1 | Installed WFB-ng output differs from the source reading | Unknown until G1 | Medium | Tolerant parser; stage 0 runs first |
| K2 | pyqtgraph incompatible with PySide6 6.12 | Medium | Low | Plot adapter; custom widget fallback |
| K3 | Touch input on Plasma Wayland behaves poorly with wheel-bundled Qt | Medium | Medium | Conservative input design; optional early check (6.6) |
| K4 | The flicker is shorter than the statistics interval and leaves no trace | Medium | Medium | State the limit in the UI and export |
| KT1 | No temperature is recorded while the radio link is down | Stated in PRD 6.10. The last value before the loss is in the file, never repeated |
| KT2 | A slow or silent page holds up the engine, and with it the armed state | Own thread; `poll` never waits; tests with a hanging server |
| KT3 | The page reads add traffic to the radio link in flight | One small request every 2 s, off by default; OP1 (decided, see `docs/decisions.md`); stage 2 step 11 |
| KT4 | The owner changes the script's answer | Tolerant parser: an unknown form gives blank values and "unreadable answer" |
| KT5 | A run file or sheet with site details is committed | `CLAUDE.md` rules; run files live outside the repository; scanner |
| KT6 | The simulator and the code share a misunderstanding of the forwarder or the page | Simulator written from the MAVLink definitions and the description of the page; stage 2 compares with the real unit |
| KT7 | The Thermal page raises the CPU use of a panel whose N-5 reading is still open | It draws only when a sample arrives (1 s or slower) and only while in view; stage 2 step 13 |
| K5 | Panel load disturbs QGC video decoding and causes flicker itself | Low | High | Redraw at record rate; CPU budget; comparison run with the panel closed |
| K6 | A control is used in flight and drops the link | Low | High | Interlock, read-back, helper validation, validation lock |
| K7 | Open-source PySide6 6.12 patch releases stop | High | Low | Pin and freeze; revisit at each milestone |
| K8 | Private data reaches the public repository or a shared log | Medium | High | `CLAUDE.md` rule; settings allowlist; scan in `tools/check.sh`; fixtures need owner approval |
| K9 | Mockup scope pulls later features into M1 | Medium | Medium | PRD section 4 mapping |
| K10 | The simulator is run on the ground station and takes a WFB-ng port | Low | High | Loopback-only bind, different default port, refusal of the WFB-ng ports |
| K11 | A stale last-known DISARMED state is trusted during a recovery override | Low | High | Operator confirmation each time; state age shown; ARMED persists across restarts |
| K12 | Hardware findings arrive only at M5, after four milestones are built on unobserved assumptions | High | Medium to high | Assumptions listed per gap (section 2); each hardware touchpoint behind one small adapter; M5 staged in dependency order; time reserved in M5 for rework; optional early checks (6.6) |
| K13 | A simulator encodes the same misunderstanding as the code it tests | Medium | Medium | Simulators are written from upstream source and specifications, not from the parser; stage 0 compares against a real capture |
| K14 | CI grows until it is slow and ignored | Medium | Low | Time budget and the four rules in 5.4 |

## 8. Open questions

See PRD section 10. The owner answered every blocking question on 2026-12-27, so M1 can start. The open ones (Q9, Q10, Q12) do not block the build.

M1 is executed with the multi-agent workflow described in `CLAUDE.md`. The slice table in 5.1 is the outline; the executable plan is written to `docs/plans/` in that workflow's format before any slice is dispatched.

The executable plan for M1 and M2 together is `docs/plans/m1-m2/PLAN.md` (owner instruction, 2026-12-27: one build session for both). It supersedes the slice table in 5.1 where the two differ and replaces the separate `docs/m2-plan.md` named in section 4.

The executable plan for M3 and M4 together is `docs/plans/m3-m4/PLAN.md` (owner instruction, 2026-12-31: one build session for both). Its decisions O1 to O19 are recorded in `docs/decisions.md`.
