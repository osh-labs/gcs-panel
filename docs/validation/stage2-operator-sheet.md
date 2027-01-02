# Stage 2 operator sheet: telemetry

Status: DRAFT [PROPOSED]. Not yet run on hardware. The steps follow `docs/build-plan.md` section
6.3.

**Sanitize before sharing.** Fill in a copy in `docs/private/`, never this file. This repository is
public: a completed sheet must not reach it with host names, user names, home paths, addresses,
interface names that hold a MAC address, link ids, keys, or locations. The same applies to
screenshots, exports, and session logs. The owner approves the sanitized version first.

## Before the start

- [ ] Stage 1 (read-only monitor) has passed.
- [ ] The propellers are off, and they stay off for every step.
- [ ] The vehicle is disarmed.
- [ ] A copy of the current WFB-ng configuration is saved, so that the change can be undone.
- [ ] The panel runs as the normal user, without `sudo`.
- [ ] `log_position` is false in the panel's configuration (the default).

Date (UTC): ____________  Panel commit: ____________

## Steps

The operator changes the WFB-ng configuration by hand. The panel changes nothing and sends no
MAVLink.

Result is PASS, FAIL, or NOT RUN. Write what was seen, not what was expected.

| # | Step | Expected | Result | Observed |
|---|---|---|---|---|
| 1 | Vehicle disarmed: add the mirror line to the WFB-ng configuration, with the panel's loopback port (default 14551) as its target. Restart the service. | The service starts, and the panel's link state recovers | [ ] | |
| 2 | Look at QGroundControl. | It connects and shows telemetry as before | [ ] | |
| 3 | Open the Telemetry page. | The listener shows OK, and the vehicle's messages appear with rates | [ ] | |
| 4 | Look at the source blocks. Write the ids below. (G8) | The injected `RADIO_STATUS` is a separate block, "WFB-ng injected", outside the vehicle's gap count | [ ] | |
| 5 | Propellers off: arm the vehicle. | The strip and the page show ARMED within one heartbeat | [ ] | |
| 6 | Disarm the vehicle. | The strip and the page show DISARMED within one heartbeat | [ ] | |
| 7 | Vehicle disarmed: power off the air unit. | UNKNOWN after 5 s, with the last known state and its age | [ ] | |
| 8 | Power on the air unit again. | The armed state returns without a restart of the panel | [ ] | |
| 9 | With full telemetry, note the panel's CPU use. (G9) | Recorded. For comparison, the M1 limit is 5 % of one core (N-5) | [ ] | |
| 10 | MT: set `thermal.page_url` (`<temperature-page-url>`) in local configuration and restart the panel. (GT3) | AIR TEMP and RADIO TEMP appear, and the hotter one agrees with the QGroundControl panel within 2 degrees | [ ] | |
| 11 | MT: look at QGroundControl with the panel's temperature reads on and off. (GT4) | It still shows telemetry and its own temperature. Note the link loss in both cases | [ ] | |
| 12 | MT: on the Telemetry page, note the system and component ids of every `RAW_IMU` source, and whether `POWER_STATUS`, `SYS_STATUS`, `MCU_STATUS`, and `SYSTEM_TIME` arrive. (GT1, GT2, GT5) | Recorded | [ ] | |
| 13 | MT: record one run of 10 minutes with the Thermal page open, and note the panel's CPU use. (GT6, GT7) | Every column with a source has values, and the power-on time is plausible | [ ] | |

Rows 10 to 13 are the hardware check of the MT milestone (`docs/mt-acceptance.md`). They are read-only for the panel. Stage 2 can pass for telemetry when only these rows fail.

If the vehicle's ids are not 1 and 1, the state stays UNKNOWN at step 5. Set `vehicle_sysid` and
`vehicle_compid` in the local configuration, restart the panel, and repeat from step 3.

If QGroundControl loses telemetry at step 2, restore the saved configuration and stop.

## Step 4: sources (G8)

| Source | System id | Component id | Messages per second | Gap events |
|---|---|---|---|---|
| Vehicle | | | | |
| WFB-ng injected | | | | |
| Other | | | | |

## Step 7: silence

- Seconds from power-off to UNKNOWN: ______
- Last known state shown: ______

## Step 9: throughput (G9)

- CPU, percent of one core: ______
- Bad bytes shown on the Telemetry page: ______

## Steps 10 to 13: MT gaps

- GT1, forwarder sends a temperature (yes or no): ______
- GT2, ids of the air unit's MAVLink source: ______
- GT3, page agrees with QGroundControl within 2 degrees: ______
- GT4, link loss with reads on and off: ______
- GT5, messages seen (`POWER_STATUS`, `SYS_STATUS`, `MCU_STATUS`, `SYSTEM_TIME`): ______
- GT6, mirror ran as in the simulator: ______
- GT7, seconds from power to first packet: ______

## Outcome

- [ ] The armed state was correct at every step
- [ ] QGroundControl was not affected
- [ ] G8 closed: ids and rates recorded
- [ ] G9 closed: CPU use measured on the target
- [ ] This sheet and its files were checked for private values before anything left `docs/private/`

Open points:
