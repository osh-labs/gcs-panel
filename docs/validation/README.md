# Validation records

| File | Content |
|---|---|
| `m1-soak-<UTC date>.log` | Memory soak for A4 and N-4, tested against simulator |
| `m2-soak-<UTC date>.log` | Informational memory soak with `--mavlink`, tested against simulator |
| `stage1-operator-sheet.md` | Draft checklist for the owner's check of the read-only monitor, M5 stage 1 |
| `stage2-operator-sheet.md` | Draft checklist for the owner's check of telemetry, M5 stage 2 |
| `stage3-operator-sheet.md` | Draft checklist for the owner's check of the ground controls, M5 stage 3 |
| `stage4-operator-sheet.md` | Draft checklist for the owner's check of the air unit bench page, M5 stage 4 |
| `n5-cpu-operator-sheet.md` | Draft checklist for the owner's reading of the panel's CPU use, N-5 |

The MT milestone has its own acceptance record, `docs/mt-acceptance.md`. Its hardware check is rows 10 to 13 of `stage2-operator-sheet.md`.

## Thermal page

The Thermal page shows the air unit's temperatures beside link health, with dropouts marked. `gcspanel thermal` starts, stops, and summarizes a run, and `gcspanel sim temperature` serves a simulated temperature page. Both are tested against simulator only. The panel reads the real page only when the owner sets its address in local configuration, for example:

```toml
[thermal]
page_url = "<temperature-page-url>"
```

Use the owner's own value; never commit it. A run file is written outside the repository and stays in `docs/private/` until it is sanitized and the owner has approved it. In demo mode the panel reads no page.

## Demo mode

`gcspanel-gui --demo` runs the Controls page and the Bench page against the fakes, behind a
permanent "DEMO" banner (O15 of `docs/plans/m3-m4/PLAN.md`). It cannot reach the root helper or an
air unit, and it changes nothing on the system. Use it to review both pages before the stage 3 and
stage 4 checks. A demo run is not evidence for either stage.

## What may be stored here

This repository is public. Logs from `tools/soak.py` come from simulated data and hold no host name,
user name, or path, so they may be committed after a look at the content. A completed operator sheet,
a capture, a session log, an export, or a screenshot from real hardware stays in `docs/private/`
until it is sanitized and the owner has approved the sanitized file.

Before a commit, run `tools/check.sh scan` and read the staged diff. The scan finds only some kinds
of private values.

## Running the soak

```
uv run python tools/soak.py --minutes 60 --warmup 10 --out <path>
```

The tool starts its own simulator on a free loopback port and shows the panel offscreen. It needs no
display and does not touch the radio link or the user's session logs.

Add `--mavlink` to include telemetry in the measurement. The tool then also starts the `disarmed`
MAVLink simulator on a free loopback port, and the run is an error when the panel gets no heartbeat.
See `docs/m2-acceptance.md`.

The panel never runs as root, and the tool refuses root too (exit code 2). In a container where the
login is root, run it as an unprivileged user from the checkout:

```
uv sync --locked
install -d -o 65534 -g 65534 <out dir>
setpriv --reuid=65534 --regid=65534 --clear-groups \
  .venv/bin/python tools/soak.py --minutes 60 --warmup 10 --out <out dir>/m1-soak.log
```

It calls the interpreter in `.venv` directly, because `uv` is often installed in root's home
directory, which that user cannot read. The user must also be able to read the checkout and to enter
every parent directory of `<out dir>`.

| Exit code | Last line of the log | Meaning |
|---|---|---|
| 0 | `RESULT: PASS` | Resident memory grew by less than 1.0 MB per hour after the warm-up |
| 1 | `RESULT: FAIL` | It grew by 1.0 MB per hour or more |
| 2 | `RESULT: ERROR`, or no log | The run is not a valid measurement, for example because the simulator stopped |

A run shorter than 60 minutes, or with a warm-up shorter than 10, says so in its log. Its result is
not evidence for N-4. The CPU line describes the machine that ran the soak, not the target machine.

## Measuring CPU use

```
uv run python tools/cpu_probe.py [--pid PID] [--seconds 60] [--limit 5.0]
```

The probe reads the panel's CPU time from `/proc` at the start and after `--seconds`, and prints
the total and the largest threads in % of one core, three display variables of the panel's
environment, and `N-5: PASS` or `N-5: FAIL`. Without `--pid` it finds the one running panel
(`gcspanel-gui` or `python -m gcspanel_app.app`, not the `uv` process that started it). It uses
the standard library only, changes nothing, and needs no root access. Its output names no host,
user, path, or process id, so it may be published after a look; readings from real hardware still
stay in `docs/private/` until the owner approves them. The figure describes the machine that ran
the probe. Use `n5-cpu-operator-sheet.md` for the owner's readings.

| Exit code | Meaning |
|---|---|
| 0 | The total is under the limit |
| 1 | The total is at or over the limit |
| 2 | No measurement: no panel process, more than one, the process ended, or a bad argument |
