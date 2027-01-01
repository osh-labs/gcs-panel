# M3 acceptance

Accepted against the simulator and the fake backend only; hardware check at M5 stage 3.

The runtime power command has never been run on the target hardware (gap G7).

The items are the requirements of `docs/prd.md` section 6.6 (F-301 to F-312) and the M3 exit
evidence of `docs/build-plan.md` section 4. The integrator fills in Result and SHA in final
integration. A result line says "tested against simulator". An empty Result is not a pass.

Ground controls stay locked in tracked defaults. They are unlocked only by the stage 3 stamp in a
local configuration, after the owner's check at M5 stage 3 (`docs/validation/stage3-operator-sheet.md`).

| ID | Requirement | Evidence | Result | SHA |
|---|---|---|---|---|
| F-301 | Root helper with a fixed command list, installed root-owned outside any user-writable path | `tests/core/control/test_helper.py`, `tests/core/control/test_helper_with_fake.py`, `tests/core/test_packaging.py`, `packaging/helper/README.md` | pass, tested against simulator | 0e2d422 |
| F-302 | No interface, unit, module, or path argument; the helper finds the adapter itself (adapter rule per command: section 1.2 item O3 of the plan) | `tests/core/control/test_helper.py`, `tests/core/control/test_helper_with_fake.py` | pass, tested against simulator | 0e2d422 |
| F-303 | Power index checked against a root-owned allowlist, shipped with the bench index only; 0 and values outside 1 to 63 refused | `tests/core/control/test_helper.py`, `tests/core/control/test_helper_with_fake.py`, `tests/core/test_packaging.py` | pass, tested against simulator | 0e2d422 |
| F-304 | Interlock on every link-affecting control, with the reason shown | `tests/core/control/test_interlock.py`, `tests/core/control/test_service.py`, `tests/gui/pages/test_controls.py`, `tests/gui/test_app_e2e_controls.py` | pass, tested against simulator | 0e2d422 |
| F-305 | Recovery override: press-and-hold, logged, only for the recovery commands, never while the last known state is ARMED | `tests/core/control/test_interlock.py`, `tests/core/control/test_service.py`, `tests/gui/widgets/test_confirm.py`, `tests/gui/pages/test_controls.py`, `tests/gui/test_app_e2e_controls.py` | pass, tested against simulator | 0e2d422 |
| F-306 | Ground power labeled "index", applied at runtime, not persisted | `tests/core/control/test_helper.py`, `tests/gui/pages/test_controls.py` | pass, tested against simulator | 0e2d422 |
| F-307 | Read-back after every action; the read-back is what is displayed | `tests/core/control/test_readback.py`, `tests/core/control/test_service.py`, `tests/gui/pages/test_controls.py`, `tests/gui/test_app_e2e_controls.py` | pass, tested against simulator | 0e2d422 |
| F-308 | Launch QGroundControl and the video viewer; refuse a second consumer of the video port | `tests/core/control/test_launch.py`, `tests/core/test_engine_controls.py`, `tests/gui/pages/test_controls.py` | pass, tested against simulator | 0e2d422 |
| F-309 | Action log: every helper call, its arguments, result, and read-back | `tests/core/control/test_actionlog.py`, `tests/core/control/test_service.py`, `tests/core/test_engine_controls.py`, `tests/gui/test_app_e2e_controls.py` | pass, tested against simulator | 0e2d422 |
| F-310 | Written firewall proposal for the statistics ports, not applied | `docs/proposals/stats-port-firewall.md` | pass: proposal written, not applied; tested against simulator (document review) | 0e2d422 |
| F-311 | Helper test backend: every command, refusal, and read-back path tested without root or hardware | `tests/core/sim/test_ground.py`, `tests/core/control/test_helper_with_fake.py`, `tests/core/control/test_client.py`, `tests/gui/test_app_e2e_controls.py` | pass, tested against simulator | 0e2d422 |
| F-312 | Ground controls locked by default | `tests/core/test_config.py`, `tests/core/control/test_service.py`, `tests/gui/pages/test_controls.py`, `tests/gui/test_app_e2e_controls.py` | pass, tested against simulator | 0e2d422 |

## M3 exit evidence

| Exit item (build plan section 4) | Evidence | Result | SHA |
|---|---|---|---|
| Every helper command, refusal, and read-back path tested on the fake backend | `tests/core/control/test_helper_with_fake.py`, `tests/core/control/test_client.py`, `tests/core/control/test_readback.py`, `tests/core/sim/test_ground.py` | pass, tested against simulator | 0e2d422 |
| Interlock matrix tested row by row | `tests/core/control/test_interlock.py` | pass, tested against simulator | 0e2d422 |
| Controls locked in tracked defaults | `tests/core/test_config.py`, `tests/gui/test_app_e2e_controls.py` | pass, tested against simulator | 0e2d422 |
| End to end through the window: hold, read-back, armed block, override, not confirmed | `tests/gui/test_app_e2e_controls.py` | pass, tested against simulator | 0e2d422 |
| Demo mode runs against the fakes only | `tests/core/sim/test_demo.py` | pass, tested against simulator | 0e2d422 |

The end-to-end tests in `tests/gui/test_app_e2e_controls.py` run the root helper's `main` in the
test process against `FakeGroundSystem`. They show, tested against simulator:

- Disarmed: a full hold on "Restart link" ends CONFIRMED, and the service tile shows the value read
  from the fake.
- A hold on "Hold: index 1" sets the fake's power index, and the tile shows the value read back.
- Armed: every action control is disabled, no override is offered, and no system command runs.
- Silence after a disarmed heartbeat: only Start, Restart, and Reload offer "Override". One full hold
  with the statement checked runs the action once, and the action log marks it as an override.
- A stored ARMED state with silence: no override is offered.
- A change the system ignores ends NOT CONFIRMED and shows the value that was read.
- Tracked defaults: no action control, and no system command after any signal the page can emit.
- The link badge and the armed badge of the status strip do not change with an action.

## Final integration runs (information)

- Full suite at 0e2d422, tested against simulator: gui group 211 s (a soak ran at the same time),
  core group without PySide6 23 s. Together over the 3-minute CI budget of build plan 5.4; a
  finding for the owner.
- Helper under Python 3.14 with no arguments: one JSON line with `"code": "USAGE"`, exit 2.
- Soak with `--mavlink`, 15 minutes after a 5-minute warmup, as an unprivileged user in the build
  container: slope 0.483 MB per hour, 61 samples, RESULT PASS. Information only; not evidence for
  N-4.

## Open gaps

These stay open until M5 stage 3. None is closed by this milestone.

| Gap | Subject | Closed by |
|---|---|---|
| G7 | The runtime power command has never been run on the target hardware | Owner bench test by hand, then through the panel |
| G10 | Which launch method the target provides; both `pkexec` and `sudo -n` are written | Check on the target |
| G12 | The GCS-loss failsafe is not chosen; stopping the link can trigger it | Owner decision |

## Section 1.2 items still pending

The owner confirmed items O1 to O19 of `docs/plans/m3-m4/PLAN.md` section 1.2 on 2027-01-01 (UTC).
A confirmed item is a design decision, not a hardware observation. What is still pending:

- Recording the items in `docs/decisions.md` (slice S23).
- O2, O3, O4, O5, O6: the installed helper, its adapter rule, the launch method, the hold times,
  and the action log are checked on the ground station only at M5 stage 3.
- O1: the owner reviews M3 and M4 together at the end of the session; this file is the M3
  checkpoint, not the owner's acceptance.
