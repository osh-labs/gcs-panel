# PROGRESS: gui-cpu

Plan: docs/plans/gui-cpu/PLAN.md
Integration branch: claude/gui-cpu-n5   Base: main
Updated: 2027-01-02 by planner (skeleton)
Current wave: 1 of 2   Max parallel: 3

## Next step

S2 is running and S1 is in R1 review. When S2 is merged and verified, dispatch S3 and S4 (wave 2).

## Slices

| ID | Title | Wave | Model | Review | Status | Slice branch | Merge SHA | Tested SHA | Tests | Notes |
|----|-------|------|-------|--------|--------|--------------|-----------|------------|-------|-------|
| S1 | Skip unchanged style sheets, with the regression test | 1 | opus | R1 | merged | claude/gui-cpu-n5--S1 | 63be240 | 63be240 | pass | 249 passed; R1 running |
| S2 | Render pacing | 1 | opus | R2 | dispatched | claude/gui-cpu-n5--S2 | | | | O1 yes |
| S3 | CPU probe tool and operator sheet | 2 | opus | R1 | todo | | | | | |
| S4 | Update only the page in view | 2 | opus | R2 | todo | | | | | O2 yes |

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

- O1 (render at most every `ui.render_interval_ms`, default 250): yes, 250 (owner, 2027-01-02)
- O2 (update only the page in view): yes (owner, 2027-01-02)
- Environment: `uv sync --locked`, `QT_QPA_PLATFORM=offscreen`. main (PR 10, test cleanup only) merged into the integration branch before wave 1.
