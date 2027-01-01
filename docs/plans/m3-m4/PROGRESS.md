# PROGRESS: m3-m4

Plan: docs/plans/m3-m4/PLAN.md
Integration branch: claude/affectionate-hawking-kyc6ma   Base: main, after the M1 and M2 pull request merged (PLAN.md P0)
Updated: 2027-01-01 by orchestrator (preflight)
Current wave: 9 of 9 (all slices verified)   Max parallel: 3

## Next step

Owner review of M3 and M4. No pull request unless the owner asks.

## Slices

| ID | Title | Wave | Model | Review | Status | Slice branch | Merge SHA | Tested SHA | Tests | Notes |
|----|-------|------|-------|--------|--------|--------------|-----------|------------|-------|-------|
| S1 | Configuration, rule tests, process guard | 1 | opus | R2 | verified | claude/affectionate-hawking-kyc6ma--S1 | 083a485 | 083a485 | pass | |
| S2 | Shared types | 1 | opus | R2 | verified | claude/affectionate-hawking-kyc6ma--S2 | 919743d | 919743d | pass | |
| S3 | Theme states and confirmation dialog | 1 | opus | R1 | verified | claude/affectionate-hawking-kyc6ma--S3 | cadd058 | cadd058 | pass | S9, S18: read `dialog.hold_button` after `open_for`; it is a new object each time |
| S4 | Root helper (M3) | 2 | opus | R2-fable | verified | claude/affectionate-hawking-kyc6ma--S4 | 756a609 | 756a609 | pass | R2-fable approved by the owner, 2027-01-01, for S4 only |
| S5 | Fake ground system (M3) | 2 | opus | R1 | verified | claude/affectionate-hawking-kyc6ma--S5 | 954b21b | 954b21b | pass | S7: the launcher raises ValueError for a non-launch argv. S13: name constants are in `sim/ground.py` |
| S6 | Interlock and last-known marker (M3) | 2 | opus | R2 | verified | claude/affectionate-hawking-kyc6ma--S6 | adb50ad | adb50ad | pass | |
| S7 | Helper client, read-back, action log (M3) | 3 | opus | R2 | verified | claude/affectionate-hawking-kyc6ma--S7 | 0f6f222 | fdad6c2 | pass | Review pass; two minor defects fixed in fdad6c2 |
| S8 | Air unit operations and file reader (M4) | 3 | opus | R2 | verified | claude/affectionate-hawking-kyc6ma--S8 | 8196dd8 | 31b039b | pass | Review pass; two minor defects fixed in 31b039b |
| S9 | Controls page (M3) | 3 | opus | R1 | verified | claude/affectionate-hawking-kyc6ma--S9 | dda255e | dda255e | pass | |
| S10 | Ground controls service (M3) | 4 | opus | R2 | verified | claude/affectionate-hawking-kyc6ma--S10 | 80e0827 | 64f34cf | pass | Early-read confirm finding fixed in 64f34cf; re-review pass |
| S11 | Application launcher (M3) | 4 | opus | R1 | verified | claude/affectionate-hawking-kyc6ma--S11 | 0710196 | 0710196 | pass | Dropped first if the session is cut |
| S12 | Fake air unit (M4) | 4 | opus | R1 | verified | claude/affectionate-hawking-kyc6ma--S12 | 6aed120 | 6aed120 | pass | |
| S13 | Ground controls in the engine (M3) | 5 | opus | R2 | verified | claude/affectionate-hawking-kyc6ma--S13 | cb6e01b | cb6e01b | pass | |
| S14 | SSH transport (M4) | 5 | opus | R2 | verified | claude/affectionate-hawking-kyc6ma--S14 | 6064f63 | 6064f63 | pass | |
| S15 | Helper packaging templates and firewall proposal (M3) | 5 | opus | R2 | verified | claude/affectionate-hawking-kyc6ma--S15 | 7216a40 | eb7ccb0 | pass | Sudoers staging finding fixed in eb7ccb0; re-review pass |
| S16 | Ground controls in the shell (M3) | 6 | opus | R1 | verified | claude/affectionate-hawking-kyc6ma--S16 | d6d81e2 | d6d81e2 | pass | |
| S17 | Bench service (M4) | 6 | opus | R2 | verified | claude/affectionate-hawking-kyc6ma--S17 | 203f800 | c13d42b | pass | Three blocking findings fixed in c13d42b; re-review pass |
| S18 | Bench page (M4) | 6 | opus | R1 | verified | claude/affectionate-hawking-kyc6ma--S18 | ef59ec2 | 3ef73c2 | pass | Stale dialog finding fixed in 3ef73c2; re-review pass |
| S19 | M3 acceptance tests and documents (M3) | 7 | opus | R1 | verified | claude/affectionate-hawking-kyc6ma--S19 | 0edcda9 | 0edcda9 | pass | Merges first in wave 7: M3 checkpoint |
| S20 | Bench page in the engine (M4) | 7 | opus | R2 | verified | claude/affectionate-hawking-kyc6ma--S20 | af02027 | af02027 | pass | Reviewed (pass) before merge |
| S21 | Bench page in the shell (M4) | 8 | opus | R1 | verified | claude/affectionate-hawking-kyc6ma--S21 | 382bc92 | 382bc92 | pass | |
| S22 | M4 acceptance tests and documents (M4) | 9 | opus | R1 | verified | claude/affectionate-hawking-kyc6ma--S22 | 814ac1c | 29c5cbb | pass | Review pass; two minor findings fixed in 29c5cbb |
| S23 | Project documents | 8 | sonnet | R0 | verified | claude/affectionate-hawking-kyc6ma--S23 | 1a1558a | 1a1558a | scan ok | O1 to O19 are all confirmed; brief names any later change |

Status: todo, dispatched, merged, verified, blocked. Tests: pass, fail, or blank.

## Contract test runs

| Wave end | Command (targets) | SHA | Result |
|----------|-------------------|-----|--------|
| 1 | `tests/core/test_config.py tests/core/test_repo_rules.py tests/core/test_process_guard.py tests/core/control/test_types_contract.py tests/core/airunit/test_types_contract.py` | aabde8d | pass (343) |
| 2 | `tests/core/control/test_helper.py tests/core/control/test_interlock.py` | 756a609 | pass (352) |
| 3 | `tests/core/control/test_helper_with_fake.py tests/core/airunit/test_ops.py` | 0f6f222 | pass (112) |
| 4 | `tests/core/control/test_service.py` | 80e0827 | pass (47) |
| 5 | `tests/core/test_engine_contract.py` | cb6e01b | pass (9) |
| 6 | `tests/core/airunit/test_service.py` | 203f800 | pass (45) |
| 7 | `tests/core/test_engine_contract.py` | af02027 | pass (10) |

## Integration

- [x] All slices merged
- [x] M3 checkpoint SHA recorded (merge of S19)
- [x] Deferred items applied (D6; D1 to D5 deliberately left open for the owner)
- [x] Full suite run (gui group, then core group without PySide6): SHA 0e2d422 result pass, no re-run; wall time gui 211 s (soak running at the same time), core 23 s
- [x] Helper under Python 3.14 (information): 3.14.6, one JSON line with code USAGE, exit 2
- [x] Informational soak: slope 0.483 MB/h (15 min after 5 min warmup, simulator; information only, not N-4 evidence)
- [x] Tracked defaults confirmed locked (PLAN.md 6.3 step 7)
- [x] Acceptance documents filled (`docs/m3-acceptance.md`, `docs/m4-acceptance.md`)
- [x] Stopped for owner review. Pull request only if the owner asks

## Deferred

- D1 (owner, not blocking) S4 review: the state read after the steps makes the longest helper run 80 s, not the 70 s of Ref D; still under `helper_timeout_s` 90
- D2 (owner, not blocking) S4 review: the trust check uses `lstat` and the later open follows links; `O_NOFOLLOW` with `fstat` would close the gap, which needs root or a writable parent directory
- D3 (owner, not blocking) S4 review: no signal handling; a SIGTERM between stop and start in `reload-driver` leaves the link stopped
- D4 (owner, not blocking) S7 review: a launcher start failure such as a permission error is reported as "no answer in time"
- D5 (owner, not blocking) S14 review: the shell test guard checks only the first word of a command string; checking the whole string against the transport patterns would be stronger
- D6 (applied, 0067c04) S20 review: `BenchService.close` now closes its action log
- D7 (owner, finding) final integration: the two test groups took 211 s and 23 s, over the 3-minute CI budget; the soak ran at the same time, so the gui time is probably inflated

## Blocked

- (none)

## Flaky

- (none)

## Integrator log

- INT-1 (cross-slice): D6 applied, merged 0067c04, 70 targeted tests pass
- INT-2 (final): full suite pass at 0e2d422; acceptance documents filled; merged 5e2e949
- INT-3 (cross-slice, from CI on PR 6): 7 layout tests failed under the runner's fonts; fixed in the Controls page and state badge, merged 6b44af0

## Decisions

- 2026-12-31 M3 and M4 are planned for one build session; the end-of-M3 stop is a recorded checkpoint (owner instruction; planner judged it feasible)
- 2027-01-01 O3 (adapter rule per helper command), O7 (marker for a removed last-known file), and O13 (restore refused for a value outside the allowlists) confirmed as written (owner)
- 2027-01-01 O12 changed: the bench page is also blocked while there is no heartbeat and the last known state is ARMED, until a DISARMED heartbeat arrives (owner)
- 2027-01-01 O12, second answer: the bench page is also blocked while telemetry is disabled in configuration (owner)
- 2027-01-01 O17: R2-fable review approved for S4 only (owner)
- 2027-01-01 Build order: this plan before the MT plan (owner)
- 2027-01-01 O2, O4 to O6, O8 to O11, O14 to O16, O18, and O19 of PLAN.md section 1.2 confirmed as written. Every item O1 to O19 now has the owner's answer (owner)
- 2027-01-01 Preconditions: P0 to P3 and P5 pass; P4: the MT plan was not built first (`src/gcspanel/thermal` is absent). P3 compared signatures by name
- 2027-01-01 Agent definitions pinned to the 5.5 model versions; `slice-implementer-mechanical` (S23) and `slice-reviewer-deep` (R2) added (owner)
- 2027-01-01 Slice and integrator branches stay local and are not pushed: this session may push only the integration branch
- 2027-01-01 S2 reported running on the 5.6 model: wave 1 was dispatched before the new agent definitions loaded. Its work is kept. Later dispatches report their model
- 2027-01-01 S6: `decide` also blocks a DISARMED view whose last known state is ARMED. Ref E.2 row 3 and the S6 test line disagree for that input; the stricter reading was built. The R2 review found that the tracker cannot produce that view, so no real vehicle state changes
- 2027-01-01 S4 review run on Fable, as approved (O17)
- 2027-01-01 S4 choices the plan left open : `state` is null when a run stops before any system command; a `modprobe -r` timeout also restarts the service and reports TIMEOUT; an index with a leading zero or `+` gives USAGE
- 2027-01-01 S23 is held until S21 is merged: its README text states that the Controls and Bench pages exist
- 2027-01-01 M3 checkpoint: 0edcda9
