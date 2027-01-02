# PROGRESS: gui-cpu

Plan: docs/plans/gui-cpu/PLAN.md
Integration branch: claude/gui-cpu-n5   Base: main
Updated: 2027-01-02 by planner (skeleton)
Current wave: 1 of 2   Max parallel: 3

## Next step

S1 is running. Get the owner's answers to O1 and O2 (PLAN.md section 1.2), write them under Decisions, then dispatch S2 if O1 is "yes".

## Slices

| ID | Title | Wave | Model | Review | Status | Slice branch | Merge SHA | Tested SHA | Tests | Notes |
|----|-------|------|-------|--------|--------|--------------|-----------|------------|-------|-------|
| S1 | Skip unchanged style sheets, with the regression test | 1 | opus | R1 | dispatched | claude/gui-cpu-n5--S1 | | | | |
| S2 | Render pacing | 1 | opus | R2 | todo | | | | | needs O1 |
| S3 | CPU probe tool and operator sheet | 2 | opus | R1 | todo | | | | | |
| S4 | Update only the page in view | 2 | opus | R2 | todo | | | | | needs O2 |

Status: todo, dispatched, merged, verified, blocked. Tests: pass, fail, or blank.

Contract tests at the end of wave 1: `tests/gui/test_restyle.py` (S1), `tests/gui/shell/test_window_pacing.py` (S2).

## Integration

- [ ] All slices merged
- [ ] Deferred items applied
- [ ] Full suite run: SHA ______ result ______
- [ ] Container reading with `tools/cpu_probe.py` (tested against simulator): Preflight ______ Link ______
- [ ] Stopped for owner review; N-5 is measured by the owner on the ground station
- [ ] PR opened or updated

## Deferred

## Blocked

## Flaky

## Integrator log

## Decisions

- O1 (render at most every `ui.render_interval_ms`, default 250): open
- O2 (update only the page in view): open
- Environment: `uv sync --locked`, `QT_QPA_PLATFORM=offscreen`. main (PR 10, test cleanup only) merged into the integration branch before wave 1.
