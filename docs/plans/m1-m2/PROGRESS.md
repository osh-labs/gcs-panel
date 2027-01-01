# PROGRESS: m1-m2

Plan: docs/plans/m1-m2/PLAN.md
Integration branch: claude/keen-euler-5zjpqh   Base: main
Updated: 2026-12-30 by orchestrator
Current wave: 9 of 9   Max parallel: 3

## Next step

Preconditions P0 to P2 done. S1 verified. S4 merged, R2 review running. S2 merged, R2 review running. S3 merged, S4 verified; S1-S4 verified. S6 verified. S5 merged, R2 review running. S5, S7 verified. S9 verified. S10 verified. S16 verified. S18 merged, R2 review running. S8 merged; S18 verified; S8 verified. S11 verified. S12 verified. S19 verified. S13 verified. S15 verified. S14 verified, staleness fix merged. S17 verified (M1 checkpoint). S21 verified; S20 verified. S22 verified. S23 merged. INT-4 merged; credential redaction merged; full suite passed; Stopped for owner review. Open: A4 soak FAIL, OPEN entries under Decisions, D1, D2, D6; soak running. S23 built, merges last.

## Slices

| ID | Title | Wave | Model | Review | Status | Slice branch | Merge SHA | Tested SHA | Tests | Notes |
|----|-------|------|-------|--------|--------|--------------|-----------|------------|-------|-------|
| S1 | Foundation, configuration, check script | 1 | opus | R1 | verified | claude/keen-euler-5zjpqh--S1 | f4b69ad | f4b69ad | pass | R1 blocking (scanner MAC rule) fixed |
| S2 | WFB model | 2 | opus | R2 | verified | claude/keen-euler-5zjpqh--S2 | 432e9d6 | 432e9d6 | pass | R2 pass. For S8: series name must include remote_addr when nonzero; NO SESSION test lines need a 26.11 counter |
| S3 | WFB simulator | 2 | opus | R2 | verified | claude/keen-euler-5zjpqh--S3 | 1f3a6cc | 1f3a6cc | pass | R2 pass. S6, S8, S14, S15: use cycles=None or a gated step iterator |
| S4 | System checks | 2 | opus | R2 | verified | claude/keen-euler-5zjpqh--S4 | 2864088 | 2864088 | pass | Raised to R2: diff over 400 lines. S8 must pass preflight.command_timeout_s to SystemReaders(timeout_s=) |
| S5 | Recorder and export | 3 | opus | R2 | verified | claude/keen-euler-5zjpqh--S5 | 78de729 | 78de729 | pass | Raised to R2: diff over 400 lines. For S8: recorder writes no session_start/end itself; write_event is not redacted. S11/S15: pass data dir, not sessions/ |
| S6 | Statistics client | 3 | opus | R2 | verified | claude/keen-euler-5zjpqh--S6 | 723c015 | 723c015 | pass | Raised to R2: diff over 400 lines. For S8: failed connect gives no event; pass poll a small timeout with a fake clock |
| S7 | History buffers | 3 | opus | R1 | verified | claude/keen-euler-5zjpqh--S7 | 27482d0 | 27482d0 | pass | WindowStats.current is None during a gap |
| S8 | Monitor and engine | 4 | opus | R2 | verified | claude/keen-euler-5zjpqh--S8 | f5d95b8 | f5d95b8 | pass | build_engine raises OSError if the data dir cannot be created; S20 writes via LinkMonitor.record; after a quick reconnect the old state can show briefly (R2: acceptable). S12/S14/S15: gate stats current, freq, mcs, bw, version, channel on primary state and age |
| S9 | Theme and widgets | 4 | opus | R2 | verified | claude/keen-euler-5zjpqh--S9 | 0647e9c | 0647e9c | pass | Raised to R2: diff over 400 lines. S12/S13/S19: Tile.add_widget, set_value(None), BarMeter.text exist; series labels cover newest data; a stopped series keeps its label; pages pass dim=True for stale |
| S10 | MAVLink types, decoder, inspector (M2) | 4 | opus | R2 | verified | claude/keen-euler-5zjpqh--S10 | 61283c1 | 61283c1 | pass | Raised to R2: diff over 400 lines. S20: UNKNOWN_<id> fields["data"] holds the whole frame as hex, so it must be redacted unless log_position. S19: log is oldest first |
| S11 | Session object | 5 | opus | R2 | verified | claude/keen-euler-5zjpqh--S11 | bd17978 | bd17978 | pass | Raised to R2: diff over 400 lines. S14: connect failed(str) and show stale; S14 status strip gates channel, freq, bw, SNR on state and age; re-read sessions() when the export dialog opens; enable Export only after the first snapshot |
| S12 | Link page | 5 | opus | R2 | verified | claude/keen-euler-5zjpqh--S12 | 941c65e | 941c65e | pass | Raised to R2: diff over 400 lines |
| S13 | Preflight page | 5 | opus | R0 | verified | claude/keen-euler-5zjpqh--S13 | 0b0da11 | 0b0da11 | pass | R0. Antennas button changes on the next snapshot |
| S14 | Shell and application | 6 | opus | R2 | verified | claude/keen-euler-5zjpqh--S14 | 927802d | 927802d | pass | Raised to R2: diff over 400 lines. S17: GUI refuses root, run it as non-root. S21: a stopped engine re-applies the last snapshot as stale with telemetry=None; armed badge must fit beside mismatch badge. R2 pass; hung-engine staleness fixed (43576ea). S21: add the silence to telemetry ages in MainWindow._aged |
| S15 | CLI | 6 | opus | R2 | verified | claude/keen-euler-5zjpqh--S15 | 34426e8 | 34426e8 | pass | Raised to R2: diff over 400 lines. S20: sim already has a mavlink subparser group; --version added beyond plan |
| S16 | Armed-state tracker (M2) | 6 | opus | R2 | verified | claude/keen-euler-5zjpqh--S16 | b4aef48 | b4aef48 | pass | Failed save retried only after 10 s or on next change; file can hold DISARMED while armed until then (under R2) |
| S17 | M1 integration pieces | 7 | opus | R2 | verified | claude/keen-euler-5zjpqh--S17 | ab99260 | ab99260 | pass | Raised to R2: diff over 400 lines. A4 at risk: 6-min run gave 22 MB/h. Soak refuses root. S22: --mavlink must set mavlink.enabled |
| S18 | MAVLink listener and simulator sender (M2) | 7 | opus | R2 | verified | claude/keen-euler-5zjpqh--S18 | cd29991 | cd29991 | pass | Raised to R2: diff over 400 lines. S20/S22: scenario cycle is 1 s; arm_disarm needs cycles=15 |
| S19 | Telemetry page (M2) | 7 | opus | R2 | verified | claude/keen-euler-5zjpqh--S19 | f955f46 | f955f46 | pass | Raised to R2: diff over 400 lines. S21: page needs 581 px height, 219 px left for the shell at 1280x800; S21 minimum-size test must include this page with data |
| S20 | Telemetry in the engine, recorder, and CLI (M2) | 8 | opus | R2 | verified | claude/keen-euler-5zjpqh--S20 | fa9473c | 6b81494 | pass | Telemetry is None with no listener; preflight turns telemetry off so it does not take the port |
| S21 | Telemetry in the shell (M2) | 8 | opus | R2 | verified | claude/keen-euler-5zjpqh--S21 | 6b81494 | 6b81494 | pass | Status strip is two rows; 11 px spare at 1280x800 |
| S22 | M2 acceptance tests and documents | 9 | opus | R2 | verified | claude/keen-euler-5zjpqh--S22 | b6234d8 | b6234d8 | pass | Raised to R2: diff over 400 lines. --mavlink smoke-tested only (12 s) |
| S23 | CI workflow file | 9 | sonnet | R0 | merged | claude/keen-euler-5zjpqh--S23 | 9979e0a | 9979e0a | pass | Pushed alone, accepted. tools/check.sh scan ok; workflow not yet observed running |

Status: todo, dispatched, merged, verified, blocked. Tests: pass, fail, or blank.

## Contract test runs

| Wave end | Command (targets) | SHA | Result |
|----------|-------------------|-----|--------|
| 1 | `tests/core/test_config.py tests/core/test_repo_rules.py` | 5bf4895 | pass |
| 2 | `tests/core/wfb/test_model_contract.py` | 1f3a6cc | pass |
| 4 | `tests/core/test_engine_contract.py tests/core/mavlink/test_types_contract.py` | f5d95b8 | pass |
| 8 | `tests/core/test_engine_contract.py` | 6b81494 | pass |

## Integration

- [x] All slices merged
- [x] M1 checkpoint SHA recorded; 60-minute soak started at that SHA
- [x] Deferred items applied (D1, D2, D6 left open for the owner; D11 waits on the soak)
- [x] Full suite run (gui group, then core group without PySide6): SHA 1354b9c result pass
- [x] M1 soak log collected: slope 1.364 MB/h result FAIL
- [x] M2 informational soak: slope 14.085 MB/h (55150f2, 15 min; not evidence for N-4)
- [x] Acceptance documents filled (`docs/m1-acceptance.md`, `docs/m2-acceptance.md`)
- [x] Stopped for owner review. Pull request only if the owner asks

## Deferred

- D1 (owner question, before M3): any well-formed `stage<N>:date` validation value unlocks a group; N is not matched to the group (Ref C.1 does not require it)
- D2 (known limit): the scanner does not flag a MAC directly joined to another two-digit hex group (for example grep -n output)
- D4 (applied, 6891c34): wfb/client.py lets UnicodeError escape poll for a malformed wfb.host; connect_timeout_s does not bound DNS lookup (document or require a numeric host)
- D5 (applied, 6891c34): mavlink/decoder.py keeps consumed bytes when every feed ends mid-frame, so the buffer grows without bound on a chunked sender; drop the consumed prefix and add a test
- D6 (owner decision before M3): if saving a DISARMED to ARMED change fails and the panel restarts before a good save with no heartbeat, the old file loads as DISARMED. Suggested: retry every heartbeat and truncate the old file; block the override while store_error is set
- D7 (applied, 6891c34): mavlink/listener.py creates the socket outside the try in _bind, so an OSError can escape poll; _fail must accept None
- D8 (applied, 86bf286): config accepts plots.loss_floor_pct <= 0 and rssi_min_dbm >= rssi_max_dbm, which PlotPanel and BarMeter reject with ValueError; warn and keep defaults
- D9 (applied, 86bf286): pages/link.py _loss_text can show a dimmed 0.0 percent on an old UNKNOWN or NO SESSION record that showed no value while live; return no value in those states and test both
- D10 (applied, 4c75285): cli.py export --session . raises a traceback (move with_suffix into the try); monitor piped to a closed stdout raises BrokenPipeError
- D11 (open, see Blocked A4): possible memory growth; a 6-minute run gave 22 MB/h, and the GUI side is not investigated
- D12 (applied, 0d61f38): docs/validation/README.md does not mention soak --mavlink or list stage2-operator-sheet.md
- D3 (applied, 6891c34): sim/wfb_server.py raises in the player thread, with no error to the caller, if the re-bind after Restart fails

## Blocked

- A4 (M1 60-minute soak at ab99260): RESULT FAIL, slope 1.364 MB/h against a limit below 1.0 (10-minute warm-up). Information only: fitted from 15, 20, 30 minutes the same log gives 0.79, 0.74, 0.93. Not re-run (plan 6.3 step 3); owner decides

## Flaky

- (none)

## Integrator log

- INT-2 (merged 86bf286, 158 passed): D8 and D9 applied. Side effect of D9: an old UNKNOWN record with nonzero loss now shows a dash
- INT-4 (merged 4f17a7d, 119 passed): position redaction extended (default, owner to confirm). Still logged: STATUSTEXT, URI, rangefinder and obstacle distances, waypoint distance and bearing
- INT-4 second pass (merged 9e498ed, 125 passed): credential fields always redacted (default, owner to confirm). With log_position = true, raw carrier frames are logged in full and may hold a credential
- INT-5 (final, merged 0d61f38): full suite at 1354b9c, gui group 201 and core group 738 tests collected, 0 failed, one run each. D12 applied. I-1 to I-11 checked
- INT-3 (merged 4c75285, 64 passed): D10 applied; BrokenPipeError handled in monitor only
- INT-1 (merged 6891c34, 135 passed): D3, D4, D5, D7 applied. D4 DNS limit is documented only, numeric host not enforced

## Decisions

- 2026-12-27 M1 and M2 are built in one session; the end-of-M1 stop is a recorded checkpoint, with owner review of both at the end (owner)
- 2026-12-30 Defaults O2 to O8 in PLAN.md 1.2 confirmed (owner)
- 2026-12-30 Slice and integrator branches stay local in the build container; only the integration branch is pushed (session push restriction)
- 2026-12-30 OPEN: a duplicate MAVLink sequence number counts as one gap of 255 messages (Ref E rule 3 read literally). Default: keep until the owner decides
- 2026-12-30 OPEN: on the link page DISCONNECTED shows dimmed last values with their age (plan slice S12); PRD 6.2 says show none. Default: plan until the owner decides
- 2026-12-30 OPEN: the full-screen window has no on-screen way to close it (the plan does not ask for one). Default: leave as is until the owner decides
- 2026-12-30 M1 checkpoint: ab99260 (60-minute soak started at this SHA)
- 2026-12-30 OPEN (O4 gap): Ref E rule 7 misses positions carried under other names (COMMAND_INT and MISSION_ITEM x/y/z, COMMAND_LONG param5-7, LOCAL_POSITION_NED x/y/z, landing and camera and operator latitudes, ALTITUDE, raw data/payload), so they are logged by default. Default: extend redaction in final integration (fail-safe, matches O4 intent) unless the owner says otherwise
- 2026-12-31 Owner accepted all recommendations and asked for a close button (docs/decisions.md). This closes the OPEN entries above and D1, D2, D6; A4 waits for the memory investigation. INT-6 (armed save, duplicates, validation stamps) and INT-7 (disconnected view, close button) apply them
- 2026-12-31 INT-6 merged (7e3ad9c). For M3: a removed last-known file loads as never seen, which may also permit the override; the M3 interlock design must not treat it as disarmed
- 2026-12-31 INT-7 merged (5f0ad58): disconnected view shows no values; hold-to-close button (1.0 s, constant CLOSE_HOLD_MS, not yet a config key). Touch input untested
- 2026-12-31 Memory investigation (A4, D11): no unbounded leak found. Plot history filling its 15-minute buffer for all 3 receive streams explains most of the growth; allocator high-water steps the rest (bounded in test). Fix on local branch claude/keen-euler-5zjpqh--mem (db59a01), unreviewed and unmerged: preallocated arrays, primary stream only. Soaks with it: M1 30 min 0.197 MB/h, M2 15 min 2.808 MB/h. Not yet run for 60 minutes. Owner decides on merge and A4 re-run

- 2026-12-31 Owner: merge the memory fix (merged, f23eb36; targeted 97 passed), open and merge the PR, start M3 while the A4 soak runs; a soak failure becomes an issue
- 2026-12-31 INT-9 merged (184789c): CI gui clipping fixed (runner font wider than the container's; inferred). Open: the theme names no font family; a much wider or taller UI font can still clip
- 2026-12-31 PR 3 merged to main (ba3f390). A4 re-run at 0fbceea: PASS, 0.069 MB/h (docs/validation/m1-soak-2026-12-31.log). No issue opened. M2 soak with the fix was not run for acceptance

