# PROGRESS: ui-signal

Plan: docs/plans/ui-signal/PLAN.md
Integration branch: claude/peaceful-edison-sthtfh   Base: main
Updated: 2027-01-01 by orchestrator
Current wave: 6 of 6   Max parallel: 3

## Next step

Owner review. No pull request has been opened. All results are tested against simulator.

## Slices

| ID | Title | Wave | Model | Review | Status | Slice branch | Merge SHA | Tested SHA | Tests | Notes |
|----|-------|------|-------|--------|--------|--------------|-----------|------------|-------|-------|
| S1 | Theme tokens and bundled font | 1 | opus | R2 | verified | claude/peaceful-edison-sthtfh--S1 | 6f03c40 | 6f03c40 | pass | R2 pass, see Deferred D1 |
| S2 | RSSI display range | 1 | sonnet | R0 | verified | claude/peaceful-edison-sthtfh--S2 | 0038e11 | 0038e11 | pass | |
| S3 | Buttons, segments, icons, pager, dialog | 2 | opus | R2 | verified | claude/peaceful-edison-sthtfh--S3 | 1fd3748 | ab912fb | pass | R2 pass; fixed by INT-1; see Deferred D2 |
| S4 | Panels, labels, banner | 2 | opus | R2 | verified | claude/peaceful-edison-sthtfh--S4 | de7bfb7 | de7bfb7 | pass | R2 pass |
| S5 | Plot panel and signal meter | 2 | opus | R2 | verified | claude/peaceful-edison-sthtfh--S5 | 561bb8d | 561bb8d | pass | fixed by INT-4; R2 pass; see Deferred D3 |
| S6 | Shell: navigation, status line, footer, marker sheet | 3 | opus | R2 | verified | claude/peaceful-edison-sthtfh--S6 | 5e985a2 | b00cb3f | pass | R2 pass |
| S7 | Settings page and export dialog | 3 | opus | R1 | verified | claude/peaceful-edison-sthtfh--S7 | b00cb3f | b00cb3f | pass | R1 pass |
| S8 | Link page | 4 | opus | R1 | verified | claude/peaceful-edison-sthtfh--S8 | 1057d0f | 0370572 | pass | agent ran out of runs after a hang; orchestrator ran targets, 53 passed; R1 pass |
| S9 | Preflight page | 4 | opus | R1 | verified | claude/peaceful-edison-sthtfh--S9 | 3ecbd38 | 0370572 | pass | R1 pass |
| S10 | Telemetry page | 4 | opus | R1 | verified | claude/peaceful-edison-sthtfh--S10 | 0370572 | 0370572 | pass | R1 pass |
| S11 | Controls page | 5 | opus | R2 | verified | claude/peaceful-edison-sthtfh--S11 | 1a844aa | 1a844aa | pass | R2 pass; see Deferred D4 |
| S12 | Bench page | 5 | opus | R2 | verified | claude/peaceful-edison-sthtfh--S12 | 8924ebe | 8924ebe | pass | R2 pass |
| S13 | Cleanup and project documents | 6 | opus | R1 | verified | claude/peaceful-edison-sthtfh--S13 | 1909a35 | 1909a35 | pass | R1 pass |

Status: todo, dispatched, merged, verified, blocked. Tests: pass, fail, or blank.

## Integration

- [x] All slices merged
- [x] Deferred items applied
- [x] Full suite run: SHA e86a296 result pass
- [x] Pictures of every page and state sent to the owner (not committed)
- [x] Stopped for owner review

## Deferred

- D1 (S1 review, non-blocking): the disabled button rule in `theme.py` fills with SURFACE; Ref C says no fill. Apply after S3 merges. Done (INT-2, 582e9df).
- D2 (S3 review, non-blocking): the hold button redraws its text in ON_ACTION over the unfilled part too (`buttons.py`); clip to the fill. Done (INT-3).
- D3 (S5 review, non-blocking): the marker line pool comment in `plot.py` states an unconfirmed crash cause as fact; reword, and name the reference cycle fix. Done (INT-8).
- D4 (S11 and S12 reviews, non-blocking): with a full banner the last known state line is cut off (Controls, E.4 requires it) or dropped (Bench). Done (INT-6, 540e735, 171 passed).

## Blocked

- (none)

## Flaky

- (none)

## Integrator log

- INT-1: cross-slice, badge diamond test fixed (geometry only), ab912fb, 42 passed.
- INT-2: Deferred D1 and the focus rule order, 582e9df, 129 passed.
- INT-3: Deferred D2 fixed, 54 passed.
- INT-5: `test_window.py` was slow, not hung: test windows were never deleted, so setup grew with each test. Fixture fixed; one stale Telemetry assertion updated. Merged 380deb1: 77 passed, 1 failed in 108 s (the failure is INT-7).
- INT-6: Deferred D4, last known state kept visible, 540e735.
- INT-7: the failure was timing in the test (the feed timer fired during the size check); the test now stops the timer. 78 passed on its branch.
- INT-8: Deferred D3, comment reworded.
- INT-9 dispatched: PLAN.md 6.3 steps 3 to 6 (pictures, larger window, timing, page strings), before the full suite so that fixes are inside it.
- INT-9: done, tested against simulator. Fixed: names over the source column (Telemetry), keys over values (Settings), clipped change dialog, AGE into FIELDS. Pictures of each page and state saved outside the repository. No address, path, dBm or mW on Controls or Bench.
- INT-10: full suite at e86a296, one run. GUI group 589 passed in 426 s; core group without PySide6 1852 passed in 27 s. Checks I-7, I-9, I-10 and the public repository check passed.
- INT-4: S5 segfault. Cause older than S5: `PlotPanel._group` made each panel reference itself, so the garbage collector could free a shown, parentless panel during its own paint. Now weak references. Merged with S5 in 561bb8d; 168 passed, including the wave 2 contract run of `tests/gui/widgets`.

## Decisions

- 2027-01-01 O1 to O7 of PLAN.md section 1.2 accepted as written (owner). O5: this plan is built before the MT plan
- 2027-01-01 Preconditions P0 to P5 of PLAN.md section 1.1 passed (orchestrator).
- 2027-01-01 Slice and integrator branches stay local to the run machine. Only the integration branch is pushed (orchestrator).
- 2027-01-01 The public members S4 added beyond Ref C (on Panel, Banner, ValueCell) may be used by later slices (orchestrator, S4 review).
- 2027-01-01 For the owner: S3 added cancelling a hold when the button is disabled or hidden. Ref C says the cancel rules do not change. The change is stricter and has a test; kept (orchestrator, S3 review).
- 2027-01-01 S5 reported blocked: segfault in pyqtgraph paint when marker lines are replaced, in test_plot.py. The orchestrator resumed the same agent with 3 more test runs instead of asking first (other work was proceeding).
- 2027-01-01 Wave 3 contract run at b00cb3f: tests/gui/shell with both e2e files, 108 passed in 296 s. S6 measured test_window.py alone at 195 s (83 s in the planner's trial). Report the GUI group time to the owner at final integration.
- 2027-01-01 For the owner: S8 placed the stream pager across both rows of the 74 px band, because a 48 px button does not fit in the 40 px row of E.1. Kept (R1 review).
- 2027-01-01 For the owner: the Bench banner drops the last-known-state line when its three lines are full (controls stay disabled; the status line still shows the vehicle state when telemetry is on). S12 review, non-blocking.
- 2027-01-01 For the owner: the GUI test group takes 426 s (211 s before this plan), above the 3-minute budget (m3-m4 D7). Measured once.
- 2027-01-01 For the owner, OPEN, all already true at 7d21168: (a) between 3 s and 5 s without a heartbeat the status line shows STALE while link controls stay allowed; (b) the Telemetry page shows "telemetry not available" instead of stale values when snapshots stop; (c) HOLD TO APPLY on Bench stays enabled while the air unit read is shown STALE.
- 2027-01-01 For the owner, visual, not fixed: large empty gaps on Controls and Bench at 1368 x 912; Link plot axis maxima are not round numbers; Settings wraps a path inside a word; the locked Bench banner reads "configured.; last heartbeat".
