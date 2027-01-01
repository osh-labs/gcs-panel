# M4 acceptance

Accepted against the fake air unit only; hardware check at M5 stage 4, owner present, props off.

No operation of the bench page has been run against a real air unit. The SSH connection, the file
syntax, and the restart are untried on the target (gap G13).

The items are the requirements of `docs/prd.md` (F-401 to F-408) and the M4 exit evidence of
`docs/build-plan.md` section 4. The integrator fills in Result and SHA in final integration. A
result line says "tested against simulator". An empty Result is not a pass.

The bench page stays locked in tracked defaults. It is unlocked only by the stage 4 stamp in a
local configuration, after the owner's check at M5 stage 4
(`docs/validation/stage4-operator-sheet.md`).

| ID | Requirement | Evidence | Result | SHA |
|---|---|---|---|---|
| F-401 | SSH with key authentication and a pinned host key; address, key location, and host key from local configuration; no password stored | `tests/core/test_config.py`, `tests/core/airunit/test_transport.py` | pass, tested against simulator | 0e2d422 |
| F-402 | A fixed list of remote operations: read two files, write one allowlisted key, one fixed restart command, restore the panel's own backup | `tests/core/airunit/test_ops.py`, `tests/core/airunit/test_templates_shell.py`, `tests/core/airunit/test_transport.py`, `tests/core/airunit/test_service.py` | pass, tested against simulator | 0e2d422 |
| F-403 | Only allowlisted keys are shown; no key material is returned | `tests/core/airunit/test_conf.py`, `tests/gui/pages/test_bench.py`, `tests/gui/test_app_e2e_bench.py` | pass, tested against simulator | 0e2d422 |
| F-404 | Power index and channel change with backup, apply, read-back, and verify on the file and on the ground link | `tests/core/airunit/test_service.py`, `tests/core/test_engine_bench.py`, `tests/gui/pages/test_bench.py`, `tests/gui/test_app_e2e_bench.py` | pass, tested against simulator | 0e2d422 |
| F-405 | The RC channel monitoring setting is never written, factory backups are never overwritten, key files are never read or moved | `tests/core/airunit/test_ops.py`, `tests/core/airunit/test_templates_shell.py`, `tests/core/sim/test_airunit.py` | pass, tested against simulator | 0e2d422 |
| F-406 | Bench only: propellers-off confirmation, blocked while a heartbeat reports ARMED (and, by O12, while the last known state is ARMED with no heartbeat) | `tests/core/airunit/test_service.py`, `tests/core/test_engine_bench.py`, `tests/gui/pages/test_bench.py`, `tests/gui/test_app_e2e_bench.py` | pass, tested against simulator | 0e2d422 |
| F-407 | Tested against a fake transport that holds synthetic copies of the two files | `tests/core/sim/test_airunit.py`, `tests/core/airunit/test_templates_shell.py`, `tests/gui/test_app_e2e_bench.py` | pass, tested against simulator | 0e2d422 |
| F-408 | The bench page is locked by default (F-501) | `tests/core/test_config.py`, `tests/core/airunit/test_service.py`, `tests/gui/pages/test_bench.py`, `tests/gui/test_app_e2e_bench.py` | pass, tested against simulator | 0e2d422 |

## M4 exit evidence

| Exit item (build plan section 4) | Evidence | Result | SHA |
|---|---|---|---|
| Read, backup, apply, read-back, verify, and restore tested against the fake air unit | `tests/core/airunit/test_service.py`, `tests/core/test_engine_bench.py`, `tests/gui/test_app_e2e_bench.py` | pass, tested against simulator | 0e2d422 |
| The command strings checked against real `sh`, `cat`, `cp`, and `sed` on local files | `tests/core/airunit/test_templates_shell.py` | pass, tested against simulator | 0e2d422 |
| Page locked in tracked defaults | `tests/core/test_config.py`, `tests/gui/test_app_e2e_bench.py` | pass, tested against simulator | 0e2d422 |
| Demo mode runs against the fakes only | `tests/core/sim/test_demo.py` | pass, tested against simulator | 0e2d422 |

The end-to-end tests in `tests/gui/test_app_e2e_bench.py` run a real engine with the bench
service, `FakeAirUnit` in place of SSH, and `SimServer` for the WFB-ng link. They show, tested
against simulator:

- Opening the page reads once. The values panel shows the display keys only, and the synthetic
  `link_id` line of the fake never appears in the window.
- Without the propellers-off confirmation the change buttons are disabled.
- A channel change to 165 through the confirmation dialog shows each step and ends CONFIRMED while
  the simulator plays the `clean` scenario. With no simulator connection it ends FILE ONLY.
- A power change ends with the value read from the file as the primary number and the ground note
  below it.
- Restore after a power change returns the earlier value. Restore of a backup that holds channel 132
  ends FAILED at the read step with the reason, before any write (O13, Ref F.4).
- Armed heartbeats: the gate shows BLOCKED, every control is disabled, and no remote operation runs.
- No heartbeat and a last known ARMED state: BLOCKED with the reason, and no remote operation runs.
  After a DISARMED heartbeat and then silence, a change is permitted after the confirmation (O12).
- Tracked defaults: no read, change, or restore control, and no remote operation after any signal
  the page can emit.
- The action log holds `bench_intent`, the steps, and `bench_result` for each change, and no line
  holds the air unit address.

## Open gaps

These stay open until M5 stage 4. None is closed by this milestone.

| Gap | Subject | Closed by |
|---|---|---|
| G13 | Air unit SSH authentication and host key: fixed `ssh` options and a pinned host key file, not tried against the air unit | Owner sets up key and host key by hand, then the stage 4 check |

## [PROPOSED] items of the air unit design

These come from the owner's record or from upstream documentation. None is observed on the air
unit by this project.

- File syntax: one `key=value` per line, surrounding white space and one pair of quotes dropped,
  comments and lines without `=` ignored, the last line for a key wins.
- Key names: `channel` and `driver_txpower_override` in the WFB file, and the names of the two
  files themselves [SOURCE: owner's record].
- `sed -i` and `cp -p` behave on the air unit's shell as they do on the build machine. The test of
  the command strings ran only against the build machine's tools.
- The OpenSSH client messages that classify a failure (host key, authentication, unreachable).
- The restart by `reboot` (O16), and its confirmation from the air unit's uptime.

## Section 1.2 items still pending

The owner confirmed items O1 to O19 of `docs/plans/m3-m4/PLAN.md` section 1.2 on 2027-01-01 (UTC).
A confirmed item is a design decision, not a hardware observation. What is still pending:

- Recording the items in `docs/decisions.md` (slice S23).
- O10, O11, O13, O14, O16: the SSH connection, the allowlists, the panel backup, the on-demand
  reads, and the restart are checked against the air unit only at M5 stage 4.
- O11: the power allowlist is empty in tracked defaults; only the owner lists values, in local
  configuration (rule 8).
- O12: the bench gate is the owner's stricter choice; its behavior with a real flight controller on
  the bench is checked at M5 stage 4.
- O15: the owner reviews the bench page in demo mode (`gcspanel-gui --demo`) before M5.
- O1: the owner reviews M3 and M4 together at the end of the session; this file is not the owner's
  acceptance.
