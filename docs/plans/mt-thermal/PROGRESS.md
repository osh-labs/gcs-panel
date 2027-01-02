# PROGRESS: mt-thermal

Plan: docs/plans/mt-thermal/PLAN.md
Integration branch: claude/keen-davinci-bt3bgt   Base: main (603d173)
Updated: 2027-01-02 by planner (revised for main at 603d173 and owner decisions OT1 to OT8; branch claude/keen-davinci-bt3bgt)
Current wave: 6 of 6   Max parallel: 3

## Next step

Owner review. GUI group sped up (46 to 48 s here, parallel); CI time is unmeasured until a pull request is opened.

Slice branches are `claude/keen-davinci-bt3bgt--<ID>`. They are local worktree branches; only the integration branch is pushed.

## Slices

| ID | Title | Wave | Model | Review | Status | Slice branch | Merge SHA | Tested SHA | Tests | Notes |
|----|-------|------|-------|--------|--------|--------------|-----------|------------|-------|-------|
| S1 | Configuration, types, rule tests | 1 | opus | R2 | verified | claude/keen-davinci-bt3bgt--S1 | 04ced1e | 04ced1e | pass | 378 passed; R2 pass |
| S2 | Plot panel: shaded spans; page icon | 1 | opus | R2 | verified | claude/keen-davinci-bt3bgt--S2 | 3bb290d | 3bb290d | pass | 117 passed; R2 pass |
| S3 | MAVLink simulator scenarios | 1 | opus | R1 | verified | claude/keen-davinci-bt3bgt--S3 | 12c96af | 12c96af | pass | 133 passed; R1 pass |
| S4 | Sampler | 2 | opus | R2 | verified | claude/keen-davinci-bt3bgt--S4 | 8fe0aca | 8fe0aca | pass | 107 passed; R2 pass |
| S5 | Run log and statistics | 2 | opus | R2 | verified | claude/keen-davinci-bt3bgt--S5 | 52c519a | 52c519a | pass | 129 passed; R2 pass after one fix |
| S6 | Temperature page reader and simulated page | 2 | opus | R2 | verified | claude/keen-davinci-bt3bgt--S6 | 6033ce8 | 6033ce8 | pass | 127 passed; R2 pass after one fix |
| S7 | Thermal service | 3 | opus | R2 | verified | claude/keen-davinci-bt3bgt--S7 | 35a8630 | 35a8630 | pass | R2 pass |
| S8 | Thermal page | 3 | opus | R1 | verified | claude/keen-davinci-bt3bgt--S8 | 37b77cb | 37b77cb | pass | R1 pass |
| S11 | Requirement, plan, and validation documents | 3 | sonnet | R0 | merged | claude/keen-davinci-bt3bgt--S11 | e0e61e3 | e0e61e3 | pass | started early: no dependencies, no shared files |
| S12 | Engine | 4 | opus | R2 | verified | claude/keen-davinci-bt3bgt--S12 | 86b00f3 | 86b00f3 | pass | 152 passed; R2 pass |
| S9 | CLI | 5 | opus | R1 | verified | claude/keen-davinci-bt3bgt--S9 | 8ba7f18 | 8ba7f18 | pass | R1 pass |
| S10 | Window and session | 5 | opus | R1 | verified | claude/keen-davinci-bt3bgt--S10 | d9ace37 | d9ace37 | pass | 224 passed; R1 pass |
| S13 | End-to-end GUI test | 6 | opus | R1 | verified | claude/keen-davinci-bt3bgt--S13 | 70c5d7b | 70c5d7b | pass | 2 passed; R1 pass; flakiness fix merged 66a139f |

Status: todo, dispatched, merged, verified, blocked. Tests: pass, fail, or blank.

## Contract test runs

| Wave end | Command (targets) | SHA | Result |
|----------|-------------------|-----|--------|
| 1 | `tests/core/thermal/test_types_contract.py tests/core/test_config.py tests/core/test_repo_rules.py tests/gui/widgets/test_plot.py` | 12c96af | pass (397) |
| 4 | `tests/core/test_engine_contract.py` | 86b00f3 | pass (in the S12 merge run) |

## Integration

- [x] All slices merged
- [x] Deferred items applied (5 in part; see Integrator log)
- [x] Full suite run (gui group, then core group without PySide6): SHA e7a0ab2, pass (gui 677, core 2161), wall time gui 301 s core 38 s
- [x] Manual loopback check (PLAN.md 6.4 step 3): pass, tested against simulator
- [x] Acceptance document filled (`docs/mt-acceptance.md`)
- [x] Stopped for owner review. Pull request only if the owner asks

## Deferred

1. (applied, INT-1) thermal/sampler.py: `_clear_memory` should also reset the dropout state, so a run does not start with an unpaired `dropout_end` event; add a test (S4 review, minor)
2. (applied, INT-1) thermal/sampler.py: a NaN float should read as no value (S4 review, minor)
3. (applied, INT-2) Documents from S11 (and PLAN.md 1.4) still call OP1 and OP2 pending: record them as decided
4. (applied, INT-2) pages/thermal.py: battery and loss details show a fixed or inferred text when the value is blank (S8 review, minor, cosmetic)
5. (applied in part, INT-1) thermal/service.py: the stop row reuses the last link values without ageing them, and close can write a zero-length interval (S7 review, minor; check after S12 how the engine calls stop_run)
6. (applied, INT-1) engine.py: thermal calls are not guarded, so control continuity relies on the service never raising; close the page if Engine construction fails (S12 review, minor)
7. (closed) S9 stops `preflight` and `monitor` from creating a page; confirmed by the S9 review

## Blocked

- (none)

## Flaky

- (none)

## Integrator log

- INT-1 (e1ebc31): deferred 1, 2, 6 applied, 5 in part. Left open: close() can write a zero-length stop interval, and a stop row repeats the last packet and loss values while the link is fresh (needs a signature change)
- INT-3 (813383e): final integration, full suite and loopback check pass, no fixes
- SPEED (ee3acb5, owner request): GUI group 314 s to 46-48 s, 677 tests, adds pytest-xdist to the gui group
- INT-2 (d65a867): deferred 3 and 4 applied; 24 passed

## Decisions

- 2027-01-02 OT1 to OT8 decided; rows in `docs/decisions.md` (owner)
- OP1 (read the temperature page over the radio link, also while armed) and OP2 (defer the overlay) in PLAN.md 1.4 are open; the build starts on their defaults (planner)
- 2027-01-02 OP1 (a) and OP2 (a) decided by the owner; rows in `docs/decisions.md`
- P3 base SHA: 603d173. P0 to P2 pass (orchestrator)
