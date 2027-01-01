# Stage 4 operator sheet: air unit bench page

Status: DRAFT [PROPOSED]. Not yet run on hardware. The steps follow `docs/build-plan.md` section
6.5.

**Sanitize before sharing.** Fill in a copy in `docs/private/`, never this file. This repository is
public: a completed sheet must not reach it with host names, user names, home paths, addresses,
interface names that hold a MAC address, link ids, keys, key paths, host key fingerprints, or
locations. The same applies to screenshots, exports, and session logs. The owner approves the
sanitized version first.

## Before the start

- [ ] Stage 3 (ground controls) has passed.
- [ ] The owner is present.
- [ ] The propellers are off, and they stay off for every step.
- [ ] The vehicle is disarmed, or the bench air unit has no flight controller.
- [ ] The air unit is connected to the ground station over the bench Ethernet cable.
- [ ] The panel runs as the normal user, without `sudo`.
- [ ] The local configuration (`*.local.toml`, not tracked) sets `air_unit.host`,
      `air_unit.identity_file`, and `air_unit.known_hosts_file`. The tracked defaults are unchanged.
- [ ] The owner has chosen the channel and power values for this check from the allowlists in the
      local configuration (rule 8).

Date (UTC): ____________  Panel commit: ____________

## Part A: by hand, before the panel

The operator runs these in a terminal. The panel is not used yet.

| # | Step | Expected | Result | Observed |
|---|---|---|---|---|
| A1 | Connect to the air unit by `ssh` with the key named in the local configuration and the known-hosts file named there, with password authentication off. | The login succeeds with the key, without a password prompt | [ ] | |
| A2 | Compare the host key that the client reports with the one the owner pinned. | They match. On a mismatch, stop | [ ] | |
| A3 | Connect once with a different, empty known-hosts file. | The client refuses the unknown host key | [ ] | |
| A4 | List the factory backup files beside the two configuration files, with their sizes and times. Write them in the private copy only. | Recorded | [ ] | |
| A5 | Save a copy of both configuration files off the air unit, in `docs/private/`. | Saved | [ ] | |

## Part B: through the panel

Result is PASS, FAIL, or NOT RUN. Write what was seen, not what was expected.

| # | Step | Expected | Result | Observed |
|---|---|---|---|---|
| B1 | Without the stage 4 stamp, open the Bench page. | LOCKED with the lock text, and no read, change, or restore control | [ ] | |
| B2 | Add the stage 4 stamp in the local configuration, restart the panel, and open the Bench page. | One read. The connection shows CONNECTED, and the display keys appear with their age | [ ] | |
| B3 | Compare the shown values with the saved copy from A5. | They match. No key outside the display list and no secret appears | [ ] | |
| B4 | Wait more than 3 s without a read. | The values are dimmed and marked STALE | [ ] | |
| B5 | Before confirming that the propellers are off, look at the change buttons. | Disabled, with the reason | [ ] | |
| B6 | Confirm that the propellers are off. Change one allowlisted value through the dialog and hold. | Each step is shown in turn: read, backup, write, check file, restart, wait, check file again, ground link | [ ] | |
| B7 | After the restart, read the result. | The file value is the primary number. A channel change ends CONFIRMED when the ground side receives on the new channel. A power change shows the ground note, which is information and not proof of the index | [ ] | |
| B8 | Check the value on the ground side in the link monitor (frequency for a channel change). | It agrees with B7 | [ ] | |
| B9 | Press Restore backup and hold. | The earlier value returns, read back from the file, and the ground side receives again | [ ] | |
| B10 | Repeat A4 by hand. | The factory backups are unchanged in name, size, and time. Only the panel's own backup (suffix `.gcspanel.bak`) is new | [ ] | |
| B11 | Look at the action log in the panel's data directory. | `bench_intent`, `bench_step`, and `bench_result` lines for B6 and B9, with the key name and numbers only, and no address | [ ] | |
| B12 | If a flight controller is on the bench: arm it (propellers off) and look at the page. | BLOCKED with "vehicle is ARMED", and every control is disabled | [ ] | |

If the connection shows HOST KEY MISMATCH or AUTH FAILED, stop and repeat part A. If a change ends
NOT CONFIRMED, NO READ-BACK, or FAILED, restore the saved copy from A5 by hand and stop.

## Outcome

- [ ] Key authentication and the pinned host key were confirmed by hand (G13)
- [ ] The factory backups were untouched before and after
- [ ] One read, one change with read-back and the ground-side check, and the restore passed
- [ ] The [PROPOSED] items of `docs/m4-acceptance.md` were observed or corrected
- [ ] This sheet and its files were checked for private values before anything left `docs/private/`

Open points:
