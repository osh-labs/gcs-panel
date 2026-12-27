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
