# gcs-panel

A touch-first desktop panel that runs beside QGroundControl on a Linux ground station. It monitors
a WFB-ng radio link and shows MAVLink telemetry state. It does not replace QGroundControl: it has
no map, mission planning, arming, or flight commands, and it never transmits MAVLink.

**Status: in development, tested against simulator only.** Nothing here has been validated on
radio hardware or an aircraft.

Requirements are in `docs/prd.md`, the plan in `docs/build-plan.md`, and decisions in
`docs/decisions.md`. This repository is public: read "Public repository" in `CLAUDE.md` before you
commit.

## Install

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 (uv can provide it).

```bash
uv sync --locked
uv run gcspanel        # command line
uv run gcspanel-gui    # panel
```

The panel has a Controls page (M3) and a Bench page (M4). Both are locked until M5 stages 3 and 4
validate them on hardware. `uv run gcspanel-gui --demo` shows both with simulated data behind a
DEMO banner; it cannot reach a helper or an air unit.

## Thermal page

The Thermal page records the air unit's temperatures beside link health, one file per run, and marks telemetry dropouts. Commands (tested against simulator only):

```bash
uv run gcspanel thermal log --label <label> --duration 90   # record a run
uv run gcspanel thermal stats --latest                      # summarize it
uv run gcspanel sim temperature                             # simulated temperature page
```

The panel reads the real temperature page only when `thermal.page_url` is set in local configuration (see below); the tracked default has no address, so nothing connects. Use `<temperature-page-url>` as the placeholder and keep the real value in your local file:

```toml
[thermal]
page_url = "<temperature-page-url>"
```

## Checks

`tools/check.sh` is the only entry point for checks. It uses the environment as synced, so run
`uv sync --locked` first.

```bash
tools/check.sh                  # every stage
tools/check.sh core             # scan, lint, types-core, test-core
tools/check.sh gui              # types-gui, test-gui
tools/check.sh scan lint        # single stages
uv run pytest tests/core/test_config.py -q    # single test files
```

GUI stages run offscreen. On a minimal system Qt also needs the `libegl1` package.

The core package must work without PySide6. To check that in a separate environment:

```bash
UV_PROJECT_ENVIRONMENT=.venv-core uv sync --locked --no-group gui
UV_PROJECT_ENVIRONMENT=.venv-core uv run --no-sync pytest tests/core/test_repo_rules.py -q
UV_PROJECT_ENVIRONMENT=.venv-core tools/check.sh core
```

The `scan` stage looks for private values in tracked files. To add names of your own site, list
them one per line in `.denylist.local`, which git ignores.

## Local configuration

Defaults are in `src/gcspanel/defaults.toml`. Do not edit them for a site. Put your values in one
of these files; later files win, and each file needs only the keys it changes:

1. `$XDG_CONFIG_HOME/gcspanel/config.toml` (or `~/.config/gcspanel/config.toml`)
2. `gcspanel.local.toml` in the working directory, which git ignores

An unknown key or a wrong value gives a warning and keeps the earlier value.

## License

GPL-3.0. See `LICENSE`.

The bundled font, JetBrains Mono 2.304 (Regular and Bold) in `src/gcspanel_app/fonts/`, is
licensed under the SIL Open Font License 1.1. See `src/gcspanel_app/fonts/OFL.txt`.
