# N-5 operator sheet: CPU use of the panel

Status: DRAFT [PROPOSED]. Not yet run on hardware. The probe is tested against a fake `/proc`
tree only, and the render interval by offscreen GUI tests in a container. A container figure is not
evidence for N-5.

**Sanitize before sharing.** Fill in a copy in `docs/private/`, never this file. This repository is
public: a completed sheet must not reach it with host names, user names, home paths, addresses,
interface names that hold a MAC address, link ids, keys, or locations. The same applies to probe
output, profiles, and screenshots. The owner approves the sanitized version first.

## Before the start

- [ ] The vehicle is disarmed, and the propellers are off.
- [ ] The panel runs as the normal user, without `sudo`.
- [ ] The panel is started as it is for a flight: full screen, not `--windowed`.
- [ ] The link is in the state of the failed reading (air unit on, video stream received).
- [ ] `gcspanel.local.toml` has no `render_interval_ms` under `[ui]`, so the default (250 ms) is in
      use, unless the row says otherwise.

Date (UTC): ____________  Panel commit: ____________

## How to take one reading

1. Open the page named in the row, and wait 10 s.
2. In a second terminal, from the checkout, run:

   ```
   uv run python tools/cpu_probe.py --seconds 60
   ```

3. Note the `Total` line and the first thread row (the largest thread). Keep the full output in
   `docs/private/` only.

The probe exits with 0 under the limit, 1 at or over it, and 2 when it cannot measure (no panel
process, more than one, or the process ended). See `docs/validation/README.md`.

## Readings

Result is PASS, FAIL, or NOT RUN. Write what was seen, not what was expected.

| # | `render_interval_ms` | QGroundControl video | Page | Total, % of one core | Largest thread | Result |
|---|---|---|---|---|---|---|
| 1 | 250 (default) | off | Link | | | [ ] |
| 2 | 250 (default) | off | Preflight | | | [ ] |
| 3 | 250 (default) | on | Link | | | [ ] |
| 4 | 250 (default) | on | Preflight | | | [ ] |
| 5 | 500 | off | Link | | | [ ] |
| 6 | 500 | off | Preflight | | | [ ] |
| 7 | 500 | on | Link | | | [ ] |
| 8 | 500 | on | Preflight | | | [ ] |
| 9 | 0 | off | Link | | | [ ] |
| 10 | 0 | off | Preflight | | | [ ] |
| 11 | 0 | on | Link | | | [ ] |
| 12 | 0 | on | Preflight | | | [ ] |

For rows 5 to 12, set the value under `[ui]` in `gcspanel.local.toml`, for example
`render_interval_ms = 500`, and start the panel again. 0 draws every snapshot: it gives the figure
of the skipped style sheets alone, without render pacing. Remove the line afterwards.

## A run without the compositor

This run gives the factor between this machine and the container figures. Close the normal panel
first, so that the probe finds one panel only. Then start:

```
QT_QPA_PLATFORM=offscreen uv run gcspanel-gui --windowed --page preflight --exit-after 90
```

and, within 20 s, run the probe from a second terminal. Repeat with `--page link`.

| # | Page | Total, % of one core | Largest thread | `QT_QPA_PLATFORM` line of the probe |
|---|---|---|---|---|
| 13 | Preflight | | | |
| 14 | Link | | | |

## Environment facts, noted by hand

| Fact | Value |
|---|---|
| Session type (X11 or Wayland) | |
| Display scale | |
| Graphics renderer (for example from `glxinfo -B`) | |
| CPU model | |

Do not paste command output that holds a host name, user name, or path.

## Verdict

N-5 passes only when every full-screen reading at the interval in use (rows 1 to 4 for the
default) is under 5 % of one core. Rows 5 to 14 explain the figure; they do not decide it.

- [ ] N-5 PASS   - [ ] N-5 FAIL

Notes:
