# Stage 1 operator sheet: read-only monitor

Status: DRAFT [PROPOSED]. Not yet run on hardware. The steps follow `docs/build-plan.md` section
6.2.

**Sanitize before sharing.** Fill in a copy in `docs/private/`, never this file. This repository is
public: a completed sheet must not reach it with host names, user names, home paths, addresses,
interface names that hold a MAC address, link ids, keys, or locations. The same applies to
screenshots, exports, and session logs. The owner approves the sanitized version first.

## Before the start

- [ ] Stage 0 (capture and compare) is done.
- [ ] The vehicle is disarmed, and the propellers are off.
- [ ] The panel runs as the normal user, without `sudo`.

Date (UTC): ____________  Panel commit: ____________

## Steps

Result is PASS, FAIL, or NOT RUN. Write what was seen, not what was expected.

| # | Step | Expected | Result | Observed |
|---|---|---|---|---|
| 1 | Start the link and the air unit. Wait for video. | Video is visible in QGroundControl | [ ] | |
| 2 | Run `wfb-cli gs` in one terminal and start the panel beside it. | Both show live data; the panel asks for no password | [ ] | |
| 3 | For about one minute, compare the video stream: packets received, lost, FEC recovered, RSSI per antenna. (A7) | Counters equal within one interval of alignment; RSSI within 1 dB | [ ] | |
| 4 | Shield or move the air unit's antenna briefly to force FEC recovery. | Both displays respond in the same second or the next | [ ] | |
| 5 | Power off the air unit. | NO SIGNAL, not 0 % loss | [ ] | |
| 6 | Vehicle disarmed: stop the service, then start it again. | DISCONNECTED, then a reconnect within 5 s of the restart | [ ] | |
| 7 | Open the Preflight page. | Every check has a result; list each UNKNOWN below | [ ] | |
| 8 | Use every control with a finger, also outdoors. | All reachable, nothing clipped, readable outdoors | [ ] | |
| 9 | Run 10 minutes with video in QGroundControl. Press Mark Flicker at each flicker, then export. (A8) | The CSV and the session log hold every marker | [ ] | |
| 10 | Note the panel's CPU use while QGroundControl shows video. Repeat a few minutes with the panel closed. (N-5, K5) | Under 5 % of one core; the flicker rate is the same with the panel closed | [ ] | |
| 11 | Tap "Hold to close" briefly, then hold it for one second. | The tap does nothing; the hold closes the panel, and the session log ends with `session_end` | [ ] | |

## Step 3: readings

| Value | `wfb-cli gs` | Panel | Difference |
|---|---|---|---|
| Packets received | | | |
| Packets lost | | | |
| FEC recovered | | | |
| RSSI, antenna 1 (dBm) | | | |
| RSSI, antenna 2 (dBm) | | | |

## Step 7: checks that report UNKNOWN

| Check | Text shown |
|---|---|
| | |

## Step 9: markers

- Markers pressed: ______  Markers in the CSV: ______
- Read the markers against `docs/prd.md` section 12. Conclusion:

## Step 10: CPU and flicker

- CPU, percent of one core: ______
- Flickers per minute, panel open: ______  panel closed: ______

## Outcome

- [ ] A7 met
- [ ] A8 met
- [ ] A6 observed again: no `sudo`, and no system setting changed by the panel
- [ ] This sheet and its files were checked for private values before anything left `docs/private/`

Open points:
