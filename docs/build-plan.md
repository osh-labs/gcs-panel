# GCS Panel build plan

Status: draft for owner review, 2026-12-27. Revised after independent review R-01 to R-15. No code exists yet.

## Bottom line

Five milestones, each gated by hardware evidence from the one before. M1 is a read-only link monitor built and tested against a simulator, then checked by the owner against `wfb-cli gs` on the ground station. M1 is planned in detail below; M2 to M5 are outlines that get their own plan documents when their gates open. The main risk is building on interface claims that were read in upstream source but not yet observed on the installed system. The owner's live capture closes most of that.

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

A closed gap is annotated here with its evidence, not deleted.

| ID | Gap | Impact | How to close | Needed by |
|---|---|---|---|---|
| G1 | No live capture from the installed WFB-ng; installed package version unconfirmed | Parser built on source reading only | Owner runs the capture in 6.1 | M1 hardware acceptance |
| G2 | License: the repository carries GPL-3.0; the earlier default was proprietary | Dependency choices; contributor expectations | Owner decision (PRD Q1) | First code commit |
| G3 | pyqtgraph 0.14.0 not verified on PySide6 6.12 | Plot layer may need the custom-widget fallback | Smoke test in slice M1.0 | M1.0 |
| G4 | Touch behavior of wheel-bundled Qt Widgets on Plasma Wayland (scrolling, on-screen keyboard, display scale, logical resolution) | Layout and input choices | Owner runs a touch test build after M1.6 | M1 GUI |
| G5 | Content of the `settings` record is untested | Log hygiene | Allowlist storage regardless (PRD F-111); inspect key paths only (6.1) | M1.4 |
| G6 | Unprivileged reads (`iw dev info`, module parameter, `systemctl`) not observed on the target | A preflight check may report UNKNOWN | `gcspanel preflight` on the target | M1 hardware acceptance |
| G7 | Runtime power command (`iw ... set txpower fixed -N`) never run on this hardware | M3 power control design | Owner bench test with read-back, before M3 planning | M3 |
| G8 | Vehicle system and component ids, MAVLink stream rates | Armed-state source; inspector load | First M2 capture | M2 |
| G9 | pymavlink throughput on the target CPU | Inspector thread design | Benchmark in M2 | M2 |
| G10 | Which of `pkexec`, `polkitd`, and `sudo` variants the target provides | Helper launch method | Check on the target | M3 |
| G11 | Radio operating rules | Any power or channel expansion | Owner decision | M3 flight preset |
| G12 | GCS-loss failsafe not chosen | Whether `link-stop` can trigger a failsafe | Owner decision; until then assume it can | M3 |
| G13 | Air unit SSH authentication and host key | M4 access design | Owner sets key authentication | M4 |
| G14 | Automatic suspend setting on the target | A failed resume disables touch mid-session | Preflight row; owner confirms | M1 (informational) |
| G15 | Whether an idle low-rate stream reports `all` = 0 | NO SIGNAL on non-primary streams may be a false alarm | Live capture | M1 hardware acceptance |
| G16 | Intended screen arrangement with QGC and the minimum window size | Layout reference for N-10 | Owner answer (PRD Q5) | M1.6 |

## 3. Architecture

### 3.1 Layers

```text
src/gcspanel/              Qt-free core
  config.py                TOML settings and expected values; local override file
  wfb/model.py             Typed records, tolerant parsing, antenna decoding, metrics, stream state
  wfb/client.py            TCP client: framing, reconnect, staleness
  recorder.py              JSONL session log, settings allowlist, markers, CSV export
  system/                  Read-only checks behind injectable readers
  sim/                     Fake WFB-ng server and scenarios
  mavlink/                 M2
  control/                 M3: interlock, helper client
  cli.py                   monitor, preflight, sim, export
src/gcspanel_app/          PySide6 shell
  session.py               Only object that calls the core; owns the worker thread
  theme.py                 Only owner of colors, fonts, sizes
  shell/                   Window, page bar, status strip, footer, settings view, export dialog
  pages/                   link, preflight (M1); telemetry, controls, bench (later)
  widgets/                 Plot adapter, tiles
helper/                    M3
tests/<area>/              One directory per slice area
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
| Nothing private in the repository | `CLAUDE.md` rule; a CI and pre-commit scan for private address ranges, MAC-bearing interface names, and key material, plus an untracked local denylist of site names |

### 3.3 Blueprint deviations

The house desktop-app blueprint applies, with these deviations recorded in `docs/decisions.md`.

| Blueprint item | Here | Reason |
|---|---|---|
| Output gate on consequential output | Not applicable to M1 (no output leaves the machine). In M3 and M4 the equivalent is helper-side validation plus mandatory read-back. | The consequential actions are commands, not files |
| No override in the GUI | A recovery override exists (rule R3) | Owner's decision: a dead link leaves the state unknown |
| Evidence tags CONFIRMED, STRONG, HYPOTHESIS | CONFIRMED, SOURCE, PROPOSED | The owner's tags are already in use |
| PyInstaller bundle, three OS targets | Git checkout and `uv sync --locked` on one Linux machine | Single target |
| Golden files | Sanitized captures as fixtures with expected derived metrics | Same intent, different artifact |

## 4. Milestones

| Milestone | Delivers | Gate to start | Exit evidence |
|---|---|---|---|
| M1 Link monitor | PRD F-101 to F-121 | PRD Q1 for the first code commit; Q2, Q3, Q5 for the GUI slices | Six software acceptance items met; two owner checks run on the target |
| M2 Telemetry | PRD F-201 to F-208 | M1 accepted; mirror line added and QGC still working | Armed state shown correctly on hardware, disarmed and armed (props off) |
| M3 Ground controls | PRD F-301 to F-310 | M2 armed state proven; G7 and G10 closed; PRD Q6 answered | Each helper command exercised on hardware with read-back; interlock refusal observed while armed |
| M4 Air unit bench page | PRD F-401 to F-406 | Owner present; props off; G13 closed | Change, read-back, and restore of one value on the air unit |
| M5 Later | Embedded video, thermal stream, installer scripts | Owner decision | Per item |

Each of M2 to M5 gets a `docs/mN-plan.md` with its own slices and owner questions when its gate opens. They are not planned further here because their inputs (G7 to G13) are open.

### 4.1 Sequencing rationale

- M1 first: it has an immediate use, it is low risk (see K5 and K10), and it builds the client, recorder, and GUI shell that every later milestone reuses.
- M2 before M3: the interlock depends on armed state, which must be proven on hardware before any control exists.
- M3 before M4: M4 reuses the read-back pattern and the interlock.
- Hardware feedback is pulled early: the owner can run the CLI monitor against the real link as soon as slice M1.5 merges, before any GUI exists.

## 5. M1 plan

### 5.1 Slices

Sizes are relative (S, M, L), not durations. Slices in the same wave can run in parallel. Each slice owns its files and `tests/<area>/`. `pyproject.toml` and the configuration schema belong to M1.0, which defines the whole M1 schema up front; later slices change them only through the integrator.

| Slice | Wave | Owns | Depends on | Size |
|---|---|---|---|---|
| M1.0 Foundation: `pyproject.toml`, `uv.lock`, ruff, mypy strict, pytest, CI on Ubuntu (core job without PySide6, GUI job offscreen), private-data scan, `config.py` with the full default TOML, pyqtgraph smoke test (G3) | 0 | Repo root, `config.py`, `.github/` | PRD Q1 | M |
| M1.1 Model: record types, tolerant parser, antenna decoding, derived metrics, stream state | 1 | `wfb/model.py` | M1.0 | L |
| M1.2 Simulator: TCP server, six scenarios, 25.01 and 26.11 key sets, loopback-only bind and port refusal | 1 | `sim/` | M1.0 | M |
| M1.3 System checks: read-only checks behind injectable readers, with last-run time | 1 | `system/` | M1.0 | M |
| M1.4 Recorder: JSONL writer, settings allowlist, markers, CSV export | 2 | `recorder.py` | M1.1 | M |
| M1.5 Client and CLI: reconnecting client, staleness, `monitor`, `preflight`, `sim`, `export` | 3 | `wfb/client.py`, `cli.py` | M1.1 to M1.4 | L |
| M1.6 GUI shell: window, page bar, theme, status strip, footer, settings view, export dialog, session object and worker thread | 4 | `gcspanel_app/` except `pages/` and `widgets/` | M1.5; PRD Q2, Q3, Q5 | L |
| M1.7 Link page: tiles, plot adapter, synchronized axes, markers and marker notes, window selector, pause | 5 | `pages/link.py`, `widgets/` | M1.6 | L |
| M1.8 Preflight page: checks, periodic re-run, stale display | 5 | `pages/preflight.py` | M1.6 | S |
| M1.Z Integration: soak and CPU measurement, acceptance document, owner steps, launcher | Last | `docs/m1-acceptance.md`, status lines | All | M |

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
| Soak | GUI (offscreen) and core for 60 minutes at real rate; memory slope after warm-up against the N-4 limit; log saved under `docs/validation/` |
| Fixtures | The owner's capture, once sanitized and approved, with expected derived values |

### 5.3 Acceptance

| # | Acceptance item | Evidence planned | Type |
|---|---|---|---|
| A1 | All simulator scenarios have tests, including both counter traps | Simulator and model tests | Software |
| A2 | Server restart: no crash, no negative rates, reconnect within 5 s | Restart scenario test | Software |
| A3 | A lost source is visible within 3 s (plus one evaluation tick); zero-packet records show NO SIGNAL | The three staleness cases; GUI offscreen test | Software |
| A4 | 60-minute run, memory growth under the N-4 limit | Soak log | Software |
| A5 | Core suite passes without PySide6 | CI job | Software |
| A6 | No state-changing code; no root needed | No-state-change tests; owner runs as the normal user without `sudo` | Software and owner |
| A7 | Values agree with `wfb-cli gs` beside it: per-interval counters equal within one interval of alignment; RSSI within 1 dB | Owner check, 6.2 | Hardware |
| A8 | 10-minute bench run with flicker markers recorded and exported | Owner check, 6.3 | Hardware |

Software acceptance is reported as "tested against simulator". A7 and A8 stay open until the owner runs them.

## 6. Owner steps on the ground station

### 6.1 Live capture (closes G1, G5, G15; any time)

With the link running:

```bash
timeout 120 nc 127.0.0.1 8103 > wfb_capture.jsonl
dpkg -s wfb-ng | grep Version
tail -n +2 wfb_capture.jsonl > wfb_records.jsonl
head -1 wfb_capture.jsonl | jq -c '[paths | map(tostring) | join(".")]' > wfb_settings_keys.json
```

Share `wfb_records.jsonl`, `wfb_settings_keys.json` (key names only, no values), and the version line. Do not share `wfb_capture.jsonl` itself: its first line is the full WFB-ng configuration. Share these privately, not through the repository; a capture becomes a fixture only after it is sanitized and approved.

### 6.2 Agreement with `wfb-cli gs` (A7; after M1.5 for the CLI, again after M1.7 for the GUI)

1. Start the link and the air unit. Wait for video.
2. Run `wfb-cli gs` in one terminal and `gcspanel monitor` (later, the GUI) beside it, as the normal user without `sudo`.
3. Compare for the video stream over about one minute: packets received, lost, FEC recovered, and RSSI per antenna.
4. Shield or move the air unit's antenna briefly to force FEC recovery. Confirm both displays respond in the same second or the next.
5. Power off the air unit. Confirm the panel shows NO SIGNAL, not 0 % loss.
6. On the bench only, with the vehicle disarmed, stop the service. Confirm the panel shows DISCONNECTED, then reconnects within 5 s of a restart.
7. Run `gcspanel preflight` and note any check that reports UNKNOWN (closes G6).
8. Note the panel's CPU use in the system monitor while QGC shows video (N-5).

### 6.3 Bench run (A8; after M1.7)

1. Start the panel; confirm REC and the elapsed timer.
2. Run the bench setup for 10 minutes with video in QGC.
3. Press Mark Flicker at each flicker seen.
4. Press Export and keep the CSV and the session JSONL.
5. Read each marker against the table in PRD section 12.
6. Repeat for a few minutes with the panel closed, to confirm the panel does not change the flicker rate (K5).

## 7. Risks

| ID | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| K1 | Installed WFB-ng output differs from the source reading | Unknown until G1 | Medium | Tolerant parser; capture as fixture |
| K2 | pyqtgraph incompatible with PySide6 6.12 | Medium | Low | Plot adapter; custom widget fallback |
| K3 | Touch input on Plasma Wayland behaves poorly with wheel-bundled Qt | Medium | Medium | Early touch test (G4); no text entry or scrolling needed in M1 |
| K4 | The flicker is shorter than the statistics interval and leaves no trace | Medium | Medium | State the limit in the UI and export |
| K5 | Panel load disturbs QGC video decoding and causes flicker itself | Low | High | Redraw at record rate; CPU budget; comparison run with the panel closed |
| K6 | A later control is used in flight and drops the link | Low | High | Interlock, read-back, helper validation; nothing link-affecting before M3 |
| K7 | Open-source PySide6 6.12 patch releases stop | High | Low | Pin and freeze; revisit at each milestone |
| K8 | Private data reaches the public repository or a shared log | Medium | High | `CLAUDE.md` rule; settings allowlist; scan in CI and pre-commit; fixtures need owner approval |
| K9 | Mockup scope pulls M2 to M4 features into M1 | Medium | Medium | PRD section 4 mapping; omit controls with no backing feature |
| K10 | The simulator is run on the ground station and takes a WFB-ng port | Low | High | Loopback-only bind, different default port, refusal of the WFB-ng ports |
| K11 | A stale last-known DISARMED state is trusted during a recovery override | Low | High | Operator confirmation each time; state age shown; ARMED persists across restarts |

## 8. Open questions

See PRD section 10. Q1 gates the first code commit. Q2, Q3, and Q5 gate the GUI slices (M1.6 onward) but not waves 0 to 3.
