# Plan review, 2026-12-27

Status: complete. All findings applied to `docs/prd.md` and `docs/build-plan.md` on the same day.

## Bottom line

A separate agent session reviewed the first drafts of the PRD and build plan against the owner's handoff, the research summary, and the mockup, without the drafting session's conclusions. It raised 1 blocker, 10 major, and 4 minor findings. None changed the milestone structure; most tightened definitions that would otherwise have been decided ad hoc during coding.

| ID | Severity | Finding | Resolution |
|---|---|---|---|
| R-01 | Blocker | Stream state fell through to OK without evidence of health (transmit streams, decrypt-only traffic, missing keys) | PRD 6.2: OK is a positive condition; ERRORS, NO OUTPUT, UNKNOWN added; transmit table; strip uses the primary stream |
| R-02 | Major | Interval derived from record timestamps would halve bitrate on a dropped record and risk negative rates | PRD 7: interval from `settings`, timestamps only detect gaps |
| R-03 | Major | "STALE within 3 s" undefined: clock, evaluation rate, and what "source" means | PRD 6.2: monotonic receive time, 4 Hz evaluation, three named cases; Q7 |
| R-04 | Major | The simulator could bind a WFB-ng port on the ground station | PRD F-116, F-120; risk K10 |
| R-05 | Major | Antenna series key and tile sources under-specified | PRD 6.4 |
| R-06 | Major | Interlock and override left holes: stale last-known state, restart, scope of override | PRD 6.6 matrix and override rules; Q6; risk K11 |
| R-07 | Major | Helper accepted any power index and an interface argument; interlock not enforceable in the helper | PRD F-302, F-303, stated limitation |
| R-08 | Major | Settings redaction was a denylist | PRD F-111 allowlist; build plan 6.1 shares key names only |
| R-09 | Major | Slice dependencies and file ownership collisions; features without a slice | Build plan 5.1 |
| R-10 | Major | Preflight results could go stale unnoticed; sleep row promised but absent | PRD F-113, 6.3 |
| R-11 | Major | Acceptance items without thresholds or evidence | PRD N-4, N-5; build plan 5.3 |
| R-12 | Minor | No reference window size; bar meter unmapped | PRD N-10, Q5, section 4 |
| R-13 | Minor | Helper launch method stated more firmly than its evidence | PRD section 9: undecided, gap G10 |
| R-14 | Minor | Several claims stronger than their evidence | Reworded in all three documents |
| R-15 | Minor | M4 lacked a fixed remote operation list and host key pinning | PRD F-401, F-402 |
