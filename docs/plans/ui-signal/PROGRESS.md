# PROGRESS: ui-signal

Plan: docs/plans/ui-signal/PLAN.md
Integration branch: claude/peaceful-edison-sthtfh   Base: main
Updated: 2027-01-01 by orchestrator
Current wave: 2 of 6   Max parallel: 3

## Next step

Finish the S1 review. Merge S3, S4, S5, then dispatch wave 3 (S6, S7).

## Slices

| ID | Title | Wave | Model | Review | Status | Slice branch | Merge SHA | Tested SHA | Tests | Notes |
|----|-------|------|-------|--------|--------|--------------|-----------|------------|-------|-------|
| S1 | Theme tokens and bundled font | 1 | opus | R2 | verified | claude/peaceful-edison-sthtfh--S1 | 6f03c40 | 6f03c40 | pass | R2 pass, see Deferred D1 |
| S2 | RSSI display range | 1 | sonnet | R0 | verified | claude/peaceful-edison-sthtfh--S2 | 0038e11 | 0038e11 | pass | |
| S3 | Buttons, segments, icons, pager, dialog | 2 | opus | R2 | merged | claude/peaceful-edison-sthtfh--S3 | 1fd3748 | 1fd3748 | fail | cross-slice failure with S4, INT-1; R2 review running |
| S4 | Panels, labels, banner | 2 | opus | R2 | verified | claude/peaceful-edison-sthtfh--S4 | de7bfb7 | de7bfb7 | pass | R2 pass |
| S5 | Plot panel and signal meter | 2 | opus | R2 | dispatched | claude/peaceful-edison-sthtfh--S5 | | | | |
| S6 | Shell: navigation, status line, footer, marker sheet | 3 | opus | R2 | todo | | | | | |
| S7 | Settings page and export dialog | 3 | opus | R1 | todo | | | | | |
| S8 | Link page | 4 | opus | R1 | todo | | | | | |
| S9 | Preflight page | 4 | opus | R1 | todo | | | | | |
| S10 | Telemetry page | 4 | opus | R1 | todo | | | | | |
| S11 | Controls page | 5 | opus | R2 | todo | | | | | |
| S12 | Bench page | 5 | opus | R2 | todo | | | | | |
| S13 | Cleanup and project documents | 6 | opus | R1 | todo | | | | | |

Status: todo, dispatched, merged, verified, blocked. Tests: pass, fail, or blank.

## Integration

- [ ] All slices merged
- [ ] Deferred items applied
- [ ] Full suite run: SHA ______ result ______
- [ ] Pictures of every page and state sent to the owner (not committed)
- [ ] Stopped for owner review

## Deferred

- D1 (S1 review, non-blocking): the disabled button rule in `theme.py` fills with SURFACE; Ref C says no fill. Apply after S3 merges.

## Blocked

- (none)

## Flaky

- (none)

## Integrator log

- INT-1 dispatched: cross-slice, `test_confirm.py::test_badge_draws_the_diamond` fails after S3 and S4.
- INT-2 dispatched: Deferred D1.

## Decisions

- 2027-01-01 O1 to O7 of PLAN.md section 1.2 accepted as written (owner). O5: this plan is built before the MT plan
- 2027-01-01 Preconditions P0 to P5 of PLAN.md section 1.1 passed (orchestrator).
- 2027-01-01 Slice and integrator branches stay local to the run machine. Only the integration branch is pushed (orchestrator).
- 2027-01-01 The public members S4 added beyond Ref C (on Panel, Banner, ValueCell) may be used by later slices (orchestrator, S4 review).
