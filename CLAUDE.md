# GCS Panel

A touch-first desktop panel that runs beside QGroundControl on a Linux ground station. It monitors
a WFB-ng radio link, and in later milestones inspects MAVLink and performs a fixed set of link
operations. Requirements: `docs/prd.md`. Plan: `docs/build-plan.md`. Decisions: `docs/decisions.md`.

## Public repository

This repository is public. Everything committed, and everything written in a commit message, pull
request, issue, or review comment, is published and cannot be reliably withdrawn.

Never commit or post any of the following:

- Hostnames, user names, or home directory paths of real machines.
- IP addresses other than loopback, MAC addresses, and interface names that embed a MAC address
  (for example `wlx` followed by twelve hex digits). Write `<gcs-host>`, `<air-unit-ip>`, `<wlx>`.
- Secrets: key files or their contents, passwords, tokens, SSH keys, link ids, and the paths or
  page links of private documentation.
- The owner's handoff documents, runbook exports, or other private notes, in whole or in part.
- Screenshots, mockups, or photos that show any of the above. Check the image content, not only
  the file name.
- Live captures or session logs from real hardware, until they are sanitized and the owner has
  approved the sanitized file as a fixture.
- Location data: real coordinates in MAVLink fixtures or logs. Use synthetic values.

How to work with private material:

- Private inputs live in `docs/private/`, which is ignored by git. Read them there; do not copy
  text from them into tracked files. Restate requirements in general terms.
- Site-specific values (expected kernel, addresses, interface names) belong in a local
  configuration file matching `*.local.toml`, which is ignored. Tracked defaults use placeholders
  or upstream defaults.
- Before every commit, read the staged diff (`git diff --cached`) for the items above, including
  added binary files. If something private was committed, stop and tell the owner; do not try to
  hide it with a follow-up commit, because history keeps it.
- When unsure whether a value is private, treat it as private and ask.

## Rules that bind every milestone

1. The GUI never runs as root. Privileged actions go through one root-owned helper with a fixed
   command list. The helper validates again.
2. Link-affecting controls are blocked when the vehicle is armed or its state is unknown.
3. The recovery override is press-and-hold, logged, and never offered while the last known state
   is armed.
4. Read back every change. Display the state read from the system, never the state requested.
5. Values older than 3 seconds are shown as stale.
6. The core package (`src/gcspanel`) never imports Qt and is testable without hardware.
7. Do not claim hardware behavior that was not observed. Say "tested against simulator" when
   that is the case. Tag claims [CONFIRMED], [SOURCE], or [PROPOSED].
8. The channel allowlist and power presets change only by owner decision.
9. The panel never transmits MAVLink and never touches the RC link.
10. M1 changes no system state and needs no root access.

## Working conventions

- Expected values come from configuration, not code.
- Parsers take bytes, and time is a parameter, so tests are repeatable.
- WFB-ng is used over its socket. Do not copy its source into this repository without an owner
  decision.
- Record decisions in `docs/decisions.md` (append-only, one row each).
- Stop for owner review at the end of each milestone.

## Multi-agent workflow

<!-- multi-agent-workflow policy v1.2. Installed from the owner's workflow kit. Update this copy when the kit changes. -->

This repo uses a plan -> orchestrate -> slice -> integrate workflow.

- Planner (Opus or Fable): writes PLAN.md and the PROGRESS.md skeleton. Writes no code.
- Orchestrator (Sonnet, medium effort): runs the implement-plan skill. Dispatches, merges clean merges, runs targeted and contract tests, and updates PROGRESS.md. Never reads or edits source code.
- Integrator (Opus, medium effort): called by the orchestrator, fresh each time, for merge conflicts, cross-slice test failures, contract-test failures, and final integration.
- Slice agents (Opus, medium effort, by default; Sonnet, medium effort, for mechanical slices): implement one slice each, in their own worktree and branch. Haiku is not used for slices.

### Project commands

Fill these in per repo. All agents use these exact commands.

These follow `docs/build-plan.md` section 5.4. The files they use (`pyproject.toml`, `tools/check.sh`) are created by the first M1 slice; if that slice lands different commands, it updates this list and `FULL_SUITE` in `.claude/hooks/guard-full-suite.sh` in the same change.

- Targeted tests: `uv run pytest {test paths} -q`
- Full suite: `tools/check.sh` (runs every stage), or `uv run pytest -q`
- GUI group: `tools/check.sh gui`. It runs the GUI tests in parallel with pytest-xdist (GUI group only; the core group does not have it). `GUI_TEST_WORKERS=0` runs them in one process. Targeted runs stay serial.
- Lint and types: `uv run ruff check {paths} && uv run ruff format --check {paths} && uv run mypy {paths}`
- Source-to-test mapping: `src/gcspanel/<area>/<module>.py -> tests/core/<area>/test_<module>.py`; `src/gcspanel_app/<area>/<module>.py -> tests/gui/<area>/test_<module>.py`
- GUI tests need `QT_QPA_PLATFORM=offscreen`. Tests under `tests/core` must pass with PySide6 not installed.
- Every agent follows the "Public repository" section above. Slice reports, PROGRESS.md, branch names, and commit messages are published too.

### Testing policy (all agents)

1. Slice agents run targeted tests only for the files they changed, once, after their final change. On failure, fix and run again. After 3 failed runs, stop and report the slice as blocked with the failing test names.
2. Do not run tests after intermediate edits. Do not re-run a passing test on unchanged code.
3. Only the integrator runs the full suite, and only during final integration: once, plus at most one re-run after fixes, with the `FULL_SUITE_OK=1` prefix. A hook blocks other full-suite runs.
4. A suspected flaky test may be re-run once. If it then passes, record it under Flaky in PROGRESS.md and move on.
5. Pipe test output through `2>&1 | tail -n 40`. Report results in 10 lines or fewer: pass and fail counts, and failing test names. Never paste full logs into reports or PROGRESS.md.
6. After each merge, the orchestrator runs targeted tests for the merge diff once and records the SHA and result in PROGRESS.md. Skip any run whose SHA already has a recorded pass.
7. At the end of a wave that included a slice exposing a shared interface, the orchestrator runs that slice's contract tests once. Failures go to the integrator. No full suite at wave boundaries.

### Review tiers

The planner assigns one tier per slice. Slice agents never change a tier. The orchestrator may raise a tier only when a trigger below applies, and must state which one.

- R0: tests and lint only. Default for docs, config, isolated UI, and diffs under 150 lines.
- R1: one Sonnet reviewer, read-only, report of 300 words or fewer against the slice's acceptance criteria.
- R2: deep review on Opus. Only for changes to shared interfaces or contracts, security or data-integrity code, diffs over 400 lines, or an R1 that found a blocking issue.
- R2 on Fable: only with the user's explicit approval, for unusual complexity or risk. The planner may request it in the slice (`R2-fable: <reason>`); the orchestrator asks the user before running it, uses Opus if not approved, and records the decision in PROGRESS.md.

### PROGRESS.md

- Lives next to the plan file. It and git are the record of run state; conversation history is not.
- Only the orchestrator edits it. Slice agents never touch it.
- Update and commit it after every slice state change, message `progress: <slice> <status>`, and push with the merge.
- Status values: todo, dispatched, merged, verified, blocked.
- Change requests that arrive mid-run go under Deferred, not to a running agent, unless the user says otherwise.
- On resume, rebuild state from PROGRESS.md and `git log` only. Do not re-read old transcripts or re-explore the codebase. If PROGRESS.md and git disagree, git wins.

### Plan format (planner)

Write the plan to `docs/plans/<plan-name>/PLAN.md` and a PROGRESS.md skeleton beside it. Put the branch name and plan path in the commit message. Each slice has:

- ID and title (S1, S2, ...)
- Goal: one or two sentences
- Files: exact paths to create or modify
- Interfaces: signatures or contracts the slice exposes or consumes
- Depends on: slice IDs, or none
- Wave: slices in the same wave are independent and can run in parallel
- Model: opus (default) or sonnet (mechanical: renames, boilerplate, config, docs, test scaffolding from a given spec). Both run at medium effort. No haiku.
- Review tier: R0, R1, R2, or R2-fable with a one-line reason
- Test targets: the test files or command the slice must pass
- Contract tests: for a slice that exposes a shared interface, the test file that later slices must also pass
- Acceptance: runnable commands and observable results, not prose
- Out of scope: what the slice must not touch

Each slice must be self-contained: an agent that reads only its slice and this file can finish it without exploring the codebase. Waves hold at most 3 slices by default.

Integration rules for the planner:
- Slices in the same wave must not list any of the same files. If two slices must touch one file, put them in different waves.
- Shared-interface slices go in the earliest wave and ship their contract tests with them.
- End the plan with an Integration notes section: the cross-slice touchpoints (shared files, registries, routes, config, migrations) and what the integrator should check at each.
