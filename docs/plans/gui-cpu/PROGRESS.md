# PROGRESS: gui-cpu

Plan: docs/plans/gui-cpu/PLAN.md
Integration branch: claude/gui-cpu-n5   Base: main
Updated: 2027-01-02 by planner (skeleton)
Current wave: 2 of 2   Max parallel: 3

## Next step

Plan complete. Owner review: run docs/validation/n5-cpu-operator-sheet.md on the ground station. No PR until the owner asks.

## Slices

| ID | Title | Wave | Model | Review | Status | Slice branch | Merge SHA | Tested SHA | Tests | Notes |
|----|-------|------|-------|--------|--------|--------------|-----------|------------|-------|-------|
| S1 | Skip unchanged style sheets, with the regression test | 1 | opus | R1 | verified | claude/gui-cpu-n5--S1 | 63be240 | 63be240 | pass | 249 passed; R1 pass |
| S2 | Render pacing | 1 | opus | R2 | verified | claude/gui-cpu-n5--S2 | d9304ac | d9304ac | pass | O1 yes; 231 core, 166 GUI passed; R2 pass |
| S3 | CPU probe tool and operator sheet | 2 | opus | R1 | verified | claude/gui-cpu-n5--S3 | af38b82 | af38b82 | pass | 104 core, 12 GUI passed, scan clean; R1 pass |
| S4 | Update only the page in view | 2 | opus | R2 | verified | claude/gui-cpu-n5--S4 | 89ba7ef | 89ba7ef | pass | O2 yes; 175 GUI passed; R2 pass |

Status: todo, dispatched, merged, verified, blocked. Tests: pass, fail, or blank.

Contract tests at the end of wave 1: `tests/gui/test_restyle.py` (S1), `tests/gui/shell/test_window_pacing.py` (S2).

## Integration

- [x] All slices merged
- [x] Deferred items applied
- [x] Full suite run: SHA bdb1b90 result pass (all 6 stages of tools/check.sh; the --help fix 2a38b9d came after, and test_cpu_probe passed at 19458dd)
- [x] Container reading with `tools/cpu_probe.py` (tested against simulator): Preflight 3.7 % Link 3.5 % (offscreen container, unprivileged user; not evidence for N-5)
- [x] Stopped for owner review; N-5 is measured by the owner on the ground station
- [ ] PR opened or updated

## Deferred

1. S3 review: `--page` ignores a False return from `show_page` (`settings` is listed but has no page). Make it a parser error. Apply after S4.
2. S3 review: the operator sheet's header says the probe was tested against the simulator in a container; it was tested against a fake `/proc` tree. Reword.
3. S2 review (older behavior): check whether a snapshot can reach the window after an engine failure and be drawn as live. Closed by the S4 R2 review: it cannot (same-thread signal order; confirmed by reading). An optional `_failed` guard in `offer` is not applied.

## Blocked

## Flaky

## Integrator log

- INT-2 (final): full suite pass; fixed `cpu_probe.py --help` (2a38b9d, merged at 19458dd). Ran the simulator on port 18517, because it refuses 8103.

- INT-1: applied Deferred 1 and 2 (f71f16c, pushed straight to the integration branch), merged at 5ed8b21; 3 passed.

- Wave 1 contract tests (test_restyle, test_window_pacing) passed at d9304ac.

## Decisions

- O1 (render at most every `ui.render_interval_ms`, default 250): yes, 250 (owner, 2027-01-02)
- O2 (update only the page in view): yes (owner, 2027-01-02)
- Environment: `uv sync --locked`, `QT_QPA_PLATFORM=offscreen`. main (PR 10, test cleanup only) merged into the integration branch before wave 1.
- S4 contract conflict (orchestrator, not an owner decision): `test_restyle.py::test_a_changed_state_is_still_shown` reads a Preflight row on a hidden page, which O2 no longer updates. S4 may add one Preflight tab click before that assertion. No assertion is removed.
