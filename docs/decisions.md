# Project decisions log

Append-only. One line per row. A supersession is a new row; the old row gets an italic "(Superseded YYYY-MM-DD: ...)" note.

| Date | Decision | Source |
|------|----------|--------|
| 2026-12-26 | Scope: a companion panel to QGroundControl. No map, mission planning, parameter editing, arming, or flight commands. | Owner (handoff) |
| 2026-12-26 | M1 is a read-only link monitor. Work stops for owner review at the end of M1. | Owner (handoff) |
| 2026-12-26 | The nine rules in PRD section 5 bind every milestone. | Owner (handoff) |
| 2026-12-26 | Channel allowlist is `[165]`. Only the bench power preset (index 1) ships until the owner sets a flight index. | Owner (handoff) |
| 2026-12-26 | WFB-ng is used over its socket only. Its code is not copied or imported. | Owner (handoff) |
| 2026-12-27 | Where the handoff and the desktop-app blueprint differ, the handoff wins. | Owner (handoff) |
| 2026-12-27 | Blueprint deviation: a recovery override exists in the GUI (rule 3), against the blueprint's "no override in the GUI" rule, because a dead link leaves the vehicle state unknown. | Owner (handoff); coding agent (record) |
| 2026-12-27 | Blueprint deviation: evidence tags are CONFIRMED, SOURCE, PROPOSED as in the handoff. | coding agent (owner to confirm) |
| 2026-12-27 | Blueprint deviation: no output gate in M1 (no consequential output). In M3 and M4 the equivalent is helper-side validation plus mandatory read-back. | coding agent (owner to confirm) |
| 2026-12-27 | Blueprint deviation: single Linux target; install by git checkout and `uv sync --locked`, no PyInstaller bundle. | coding agent (owner to confirm) |
| 2026-12-27 | Stack: `uv`-managed Python 3.12 (the OS ships 3.14); `PySide6-Essentials` 6.12.x; Qt Widgets; pyqtgraph behind an adapter. | coding agent (owner to confirm) |
| 2026-12-27 | The mockup is the visual target. Each region ships with its milestone; a control with no backing feature is omitted. | coding agent (owner to confirm) |
| 2026-12-27 | The repository is public. No hostnames, addresses, secrets, private documents, or unsanitized captures are committed. The handoff and mockup are kept out of the repository. Rule recorded in `CLAUDE.md`. | Owner |
| 2026-12-27 | Open: the repository carries a GPL-3.0 license file; the earlier default was proprietary. Owner to confirm the license before code lands. | coding agent (owner to decide) |
| 2026-12-27 | Plan reviewed independently; findings R-01 to R-15 applied to the PRD and build plan (`docs/reviews/2026-12-27-plan-review.md`). | coding agent |
| 2026-12-27 | Sequence change: the aircraft is not operational during the build, so no build milestone expects a hardware test. M1 to M4 are accepted against simulators. Hardware validation is one final staged milestone (M5) before a release candidate. Earlier per-milestone hardware gates are superseded. | Owner |
| 2026-12-27 | Later-scope items (embedded video, thermal stream, installer scripts) move from M5 to M6. | coding agent (follows from the sequence change) |
| 2026-12-27 | Validation lock: link-affecting feature groups are disabled in tracked defaults and enabled only by local configuration after their M5 stage passes. | coding agent (owner to confirm) |
| 2026-12-27 | M1 delivers CI: one workflow, one Ubuntu runner, two jobs (`core` without PySide6, `gui` offscreen), one entry point `tools/check.sh`, a 3-minute budget, no matrix, no packaging, no coverage service, no scheduled runs. | Owner (request); coding agent (design, owner to confirm) |
| 2026-12-27 | Blueprint deviation: hardware feedback is last, not early. Mitigated by simulators per milestone, the validation lock, and staged M5. | Owner |
| 2026-12-27 | License is GPL-3.0. The earlier proprietary default is superseded. WFB-ng is still used over its socket only. | Owner |
| 2026-12-27 | PRD recommendations accepted: mockup differences D1 to D10; two pages in M1; no sleep inhibit in M1; full screen on its own virtual desktop; M3 interlock matrix, override rules, and the stated helper limitation; three staleness cases; pymavlink for M2; validation lock. | Owner |
| 2026-12-27 | Builds use the multi-agent workflow v1.2 (planner, orchestrator, slice agents, integrator) with its testing policy and review tiers, as recorded in `CLAUDE.md`. | Owner |
| 2026-12-27 | M1 and M2 are planned and built in one session (`docs/plans/m1-m2/PLAN.md`). The stop for owner review at the end of M1 becomes a recorded checkpoint commit; the owner reviews M1 and M2 together at the end of the session. The M2 gate "M1 accepted" is superseded for this session only. | Owner (instruction); coding agent (record, owner to confirm the reading) |
| 2026-12-27 | M2 is planned in the multi-agent plan format under `docs/plans/`, not as a separate `docs/m2-plan.md`. | coding agent (follows from the workflow decision) |
| 2026-12-27 | Proposed defaults pending owner confirmation, listed in `docs/plans/m1-m2/PLAN.md` section 1.2: minimum window 1280 x 800; preflight re-run 2 s and stale 3 s; MAVLink position fields redacted in the session log by default; an unreadable last-known-armed file reads as ARMED; the MAVLink simulator sends to loopback only and refuses port 14550; driver and power-parameter names are configuration values with unverified defaults. | coding agent (owner to confirm) |
| 2026-12-30 | The proposed defaults in `docs/plans/m1-m2/PLAN.md` section 1.2 (O2 to O8) and the single-session reading of the M1 review stop are confirmed. The driver and power-parameter names remain unverified on hardware until M5 stage 1. | Owner |
| 2026-12-30 | Default applied pending owner confirmation: with `mavlink.log_position = false`, the session log also redacts positions carried under other names (local positions, command and mission parameters, landing, camera, and operator coordinates, altitudes, raw data and payload fields, and named values whose name suggests a position). Free text is still logged. The on-screen inspector is unchanged. | coding agent (owner to confirm) |
| 2026-12-30 | Default applied pending owner confirmation: the session log always redacts MAVLink credentials, whatever `mavlink.log_position` is: signing and authentication keys, passwords, passkeys, logins, network names, secure-command data, URIs (they can hold a login), and parameters or named values whose name suggests a credential. The on-screen inspector is unchanged. | coding agent (owner to confirm) |
| 2026-12-31 | The extended session-log redaction of positions and credentials (two rows of 2026-12-30) is confirmed. Position logging stays off by default. | Owner |
| 2026-12-31 | A repeated MAVLink sequence number is ignored in the gap count. This replaces the literal reading of rule 3 in PLAN.md Ref E for duplicates. | Owner |
| 2026-12-31 | While the statistics link is DISCONNECTED the panel shows no last values (PRD 6.2). This supersedes the dimmed values of plan slice S12. The history plots are kept. | Owner |
| 2026-12-31 | The full-screen window has an on-screen close button, operated by press-and-hold. | Owner (button); coding agent (press-and-hold, from the recommendation) |
| 2026-12-31 | Before M3: a failed save of an ARMED state is retried on every heartbeat and the old last-known file is invalidated; M3 blocks the recovery override while saving is failing. A read-only disk followed by a restart remains a documented gap. | Owner |
| 2026-12-31 | A validation stamp unlocks a feature group only if its stage number matches the stage that validates that group. | Owner |
| 2026-12-31 | The private-data scanner limit (a MAC address joined to another two-digit hex group) is accepted; staged diffs are still read before each commit. | Owner |
| 2026-12-31 | M1 and M2 are merged to main with soak criterion A4 not yet passed. The 60-minute soak is re-run on the merged code; if it fails, it is tracked as an issue. M3 work starts while it runs. | Owner |
