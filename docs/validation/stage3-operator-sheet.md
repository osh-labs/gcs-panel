# Stage 3 operator sheet: ground controls

Status: DRAFT [PROPOSED]. Not yet run on hardware. The steps follow `docs/build-plan.md` section
6.4.

**Sanitize before sharing.** Fill in a copy in `docs/private/`, never this file. This repository is
public: a completed sheet must not reach it with host names, user names, home paths, addresses,
interface names that hold a MAC address, link ids, keys, or locations. The same applies to
screenshots, exports, session logs, and the action log. The owner approves the sanitized version
first.

## Before the start

- [ ] Stage 2 (telemetry) has passed.
- [ ] The propellers are off, and they stay off for every step.
- [ ] The vehicle is disarmed.
- [ ] Bench power only.
- [ ] The GCS-loss failsafe that stopping the link can trigger is known (G12).
- [ ] The panel runs as the normal user, without `sudo`.
- [ ] The bench power index is known. Write it only in the private copy.

Date (UTC): ____________  Panel commit: ____________

Result is PASS, FAIL, or NOT RUN. Write what was seen, not what was expected.

## 1. Power by hand, before the panel (G7)

The operator runs these by hand at the terminal. The panel is not involved. Use the adapter name
and the bench index of this ground station; write them only in the private copy.

| # | Step | Expected | Result | Observed |
|---|---|---|---|---|
| 1.1 | Read the module parameter `rtw_tx_pwr_idx_override`. | A whole number | [ ] | |
| 1.2 | Run `iw dev <wlx> set txpower fixed -<index * 100>` with the bench index. | Exit status 0 | [ ] | |
| 1.3 | Read the module parameter again. | It equals the bench index | [ ] | |
| 1.4 | Look at the link on the Link page. | The link stays up | [ ] | |

Stop here if 1.3 does not show the bench index. G7 stays open, and the panel's power control is
not used.

## 2. Install the helper

Follow `packaging/helper/README.md`: the helper file, `/etc/gcspanel/helper.toml`, and one launch
file, for `pkexec` or for `sudo -n` (G10). Run each check command that the README lists.

| # | Step | Expected | Result | Observed |
|---|---|---|---|---|
| 2.1 | Launch method used | `pkexec` or `sudo -n` (G10) | [ ] | |
| 2.2 | Owner and mode of the helper, its directory, and its configuration file | root, not writable by group or others | [ ] | |
| 2.3 | Call the helper directly with `set-power 0`. | Refused, nothing changes | [ ] | |
| 2.4 | Call the helper directly with an index outside `power_allowlist`. | Refused, nothing changes | [ ] | |
| 2.5 | Call the helper directly with an extra argument. | Refused (`USAGE`), nothing changes | [ ] | |

## 3. Each helper command once, through the panel

Set the stage 3 stamp for `ground_controls` in the local configuration (`*.local.toml`, never a
tracked file), and restart the panel. Vehicle disarmed, with a current heartbeat.

"Panel read-back" is what the Controls page shows after the action. "System value" is what the
operator reads on the system by hand at the same time (`systemctl is-active`, the module
parameter, `iw dev <wlx> info`).

| # | Helper command | Expected outcome | Panel read-back | System value | Result |
|---|---|---|---|---|---|
| 3.1 | `link-stop` | CONFIRMED; service inactive | | | [ ] |
| 3.2 | `link-start` | CONFIRMED; service active, monitor mode, channel as configured | | | [ ] |
| 3.3 | `link-restart` | CONFIRMED; service active | | | [ ] |
| 3.4 | `set-power <bench index>` | CONFIRMED; index equals the bench index | | | [ ] |
| 3.5 | `reload-driver` | CONFIRMED; one adapter, service active | | | [ ] |

After each row, check that the action log has one `intent` and one `result` line for the action,
and that the panel's value matches the system value. A mismatch is a FAIL, even when the page
shows CONFIRMED.

## 4. Armed

| # | Step | Expected | Result | Observed |
|---|---|---|---|---|
| 4.1 | Propellers off: arm the vehicle. | The strip and the Controls page show ARMED | [ ] | |
| 4.2 | Look at every control on the Controls page. | Each is disabled and shows the reason; no "Override" button | [ ] | |
| 4.3 | Press and hold each control. | Nothing runs; the action log has no new line for it | [ ] | |
| 4.4 | Disarm the vehicle. | The controls are offered again | [ ] | |

## 5. Override

| # | Step | Expected | Result | Observed |
|---|---|---|---|---|
| 5.1 | Vehicle disarmed: power off the air unit. Wait until the state is UNKNOWN. | Only Start, Restart, and Reload show "Override"; Stop and power are disabled | [ ] | |
| 5.2 | Open the override for Restart. | The dialog shows the last known state and its age | [ ] | |
| 5.3 | Hold without checking the statement. | Nothing runs | [ ] | |
| 5.4 | Check the statement, then a full hold. | The action runs once | [ ] | |
| 5.5 | Read the action log. | The action is logged with `override: true` | [ ] | |

## Outcome

- [ ] G7: the runtime power command behaved as the driver source reads
- [ ] G10: the launch method on the target is recorded
- [ ] G12: the failsafe that a stopped link can trigger is known
- [ ] Every panel read-back matched the system value
- [ ] No control ran while armed, and no override was offered while the last known state was ARMED
- [ ] This sheet and its files were checked for private values before anything left `docs/private/`

Open points:
