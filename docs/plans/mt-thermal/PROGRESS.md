# PROGRESS: mt-thermal

Plan: docs/plans/mt-thermal/PLAN.md
Integration branch: <set by the orchestrator>   Base: <main, or the M1 and M2 build branch; see PLAN.md P0>
Updated: 2026-12-31 by planner (skeleton)
Current wave: 0 of 4   Max parallel: 3

## Next step

Run preconditions P0 to P3 of PLAN.md section 1.1. Then dispatch S1, S2, S3 (wave 1).

## Slices

| ID | Title | Wave | Model | Review | Status | Slice branch | Merge SHA | Tested SHA | Tests | Notes |
|----|-------|------|-------|--------|--------|--------------|-----------|------------|-------|-------|
| S1 | Configuration, types, rule-test allowance | 1 | opus | R1 | todo | | | | | |
| S2 | Plot panel: absolute x range and shaded spans | 1 | opus | R1 | todo | | | | | |
| S3 | Simulator scenarios | 1 | opus | R1 | todo | | | | | |
| S4 | Sampler | 2 | opus | R2 | todo | | | | | |
| S5 | Run log and statistics | 2 | opus | R2 | todo | | | | | |
| S6 | Air-unit script, device feed, merge | 2 | opus | R1 | todo | | | | | |
| S7 | Thermal service and engine | 3 | opus | R2 | todo | | | | | |
| S8 | Thermal page | 3 | opus | R1 | todo | | | | | |
| S9 | CLI | 4 | opus | R1 | todo | | | | | |
| S10 | Session and shell | 4 | opus | R1 | todo | | | | | |
| S11 | Requirement, plan, and validation documents | 4 | sonnet | R0 | todo | | | | | |

Status: todo, dispatched, merged, verified, blocked. Tests: pass, fail, or blank.

## Contract test runs

| Wave end | Command (targets) | SHA | Result |
|----------|-------------------|-----|--------|
| 1 | `tests/core/thermal/test_types_contract.py tests/core/test_config.py tests/core/test_repo_rules.py` | | |
| 3 | `tests/core/test_engine_contract.py` | | |

## Integration

- [ ] All slices merged
- [ ] Deferred items applied
- [ ] Full suite run (gui group, then core group without PySide6): SHA ______ result ______
- [ ] Manual loopback check (PLAN.md 6.4 step 3): result ______
- [ ] Acceptance document filled (`docs/mt-acceptance.md`); AT10 left open
- [ ] Stopped for owner review. Pull request only if the owner asks

## Deferred

- (none)

## Blocked

- (none)

## Flaky

- (none)

## Integrator log

- (none)

## Decisions

- 2026-12-31 Defaults OT1 to OT8 in PLAN.md 1.3 are proposals pending owner confirmation (planner)
