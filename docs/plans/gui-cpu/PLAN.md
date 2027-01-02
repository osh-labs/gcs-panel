# PLAN: GUI CPU use (N-5)

Status: written 2027-01-02 by the planner. No code for this plan exists. Two owner decisions are open (section 1.2).

Branch: `claude/gui-cpu-n5`. Base: `main` at `4fac789`.

## Bottom line

- N-5 (under 5 % of one core, on the target machine) failed in the owner's check: 60 % on the Link page and 86 % on the Preflight page. The panel ran full screen at 2736 x 1824 with 180 % display scale.
- Cause [CONFIRMED in a container, tested against simulator; code read by the planner at `4fac789`]: the GUI thread. Each snapshot (about 11 per second) sets a style sheet on many widgets, and nearly every call sets the sheet that the widget already has. Qt polishes the widget again on each call. The window also updates every page, hidden pages included, and a 200 ms timer draws everything again.
- 4 slices in 2 waves, then one final integration:
  - S1 stops the redundant style work and adds the regression test. It changes nothing that the operator sees.
  - S2 shows a new snapshot at most every 250 ms (owner decision O1).
  - S3 adds a tool and an operator sheet, so that the owner can repeat the measurement on the ground station.
  - S4 updates only the page in view (owner decision O2).
- 5 % on the target is not guaranteed. In the container the complete fix read 2.4 to 4.4 %. Before the fix, the target read 2.2 to 3.0 times the container at the same geometry. If that factor holds, the target reads about 6 to 13 % after this plan [PROPOSED, inference]. Section 6 says what happens then.
- No slice changes the engine, the interlock, the helper, or a page's safety checks.

## 1. How to use this plan

A slice agent reads `CLAUDE.md` and its own slice in section 4, with sections 1.3 and 3. A slice that modifies a file reads that file first. Line numbers are those of `4fac789`.

### 1.1 Preconditions (orchestrator, before wave 1)

| # | Step | Check |
|---|---|---|
| P1 | `apt-get update && apt-get install -y --no-install-recommends libegl1 libxkbcommon0 libfontconfig1 libdbus-1-3` | PySide6 imports with `QT_QPA_PLATFORM=offscreen` |
| P2 | `uv sync --locked` | Exit code 0 |
| P3 | PROGRESS.md, under Decisions, holds the owner's answers to O1 and O2 | Each item has an answer. The answer is written into the brief of each slice it touches |

### 1.2 Owner decisions

S2 and S4 change when the display is updated. Neither is dispatched without an answer. If an answer is "no", that slice is not built, its row in PROGRESS.md says so, and the other slices continue.

| # | Item | Recommended | What it changes for the operator |
|---|---|---|---|
| O1 | Show a new snapshot at most every `ui.render_interval_ms`. Default 250, allowed 0 to 500, and 0 shows every snapshot as today | Yes, 250 | A value on screen can be up to 250 ms older than the newest snapshot. "0.8 s ago" texts move in steps of about 0.25 s. The stale state can show up to 250 ms late (today: 200 ms). A change of the armed state is shown at once |
| O2 | Update only the page in view, with the status line, the footer, and the marker sheet. A page gets the newest data when it is opened, before it is drawn | Yes | Nothing visible. A hidden page holds old data until it is opened |

Why both are recommended: S1 alone read 7 to 14 % in the container, which is above the limit before the target factor is applied.

How the rules of `CLAUDE.md` are kept:

- Rule 2 (interlock). The engine makes the decision, with the armed view of its own step: `Engine._step_controls` and `Engine._step_bench` in `src/gcspanel/engine.py` [CONFIRMED by reading]. The display rate is not part of that decision. With O1, a button could look enabled for up to one interval after an arm event; for that reason S2 shows a change of the armed state at once. With O2, a hidden page cannot be touched, and it gets the newest snapshot before it can be touched. The second check at the end of a hold (`_usable`) stays as it is.
- Rule 4 (read back). Every page still shows only what a snapshot holds. No slice shows a requested state. With O1 the read-back appears up to one interval later.
- Rule 5 (stale after 3 s). The aging of a silent engine's last snapshot stays. With O1, the time between two updates of the display is never more than the larger of 200 ms and the interval.

### 1.3 Things a slice must not do

- Edit anything under `src/gcspanel/`. Exception: S2 edits `config.py` and `defaults.toml`, as listed.
- Edit `src/gcspanel_app/session.py`, a file under `src/gcspanel_app/pages/` other than the part of `preflight.py` given to S1, `pyproject.toml`, `uv.lock`, or `tools/check.sh`. No dependency is added.
- Change the engine's poll interval or snapshot rate.
- Weaken a guard: `_usable`, the dialog that closes when a permit or a shown value changes, buttons that show the snapshot and not the press, no control while a group is locked.
- Delete a test, or remove an assertion about a state, permit, reason, signal, age, missing value, or dimming. A test may get a page switch or a render interval of 0 in its fixture when this plan says so. The slice report names each test changed and why.
- Work on the two other findings of the owner's check (no packet counts on screen; an idle telemetry stream shown as NO SIGNAL). They are out of scope.
- Commit a measurement from the ground station, a profile, or a screenshot. They stay in `docs/private/`.

## 2. Slice map

| ID | Title | Wave | Depends on | Model | Tier | Needs |
|---|---|---|---|---|---|---|
| S1 | Skip unchanged style sheets, with the regression test | 1 | none | opus | R1 | |
| S2 | Render pacing | 1 | none | opus | R2 | O1 |
| S3 | CPU probe tool and operator sheet | 2 | S2 | opus | R1 | |
| S4 | Update only the page in view | 2 | S1, S2 | opus | R2 | O2 |

R2 reasons. S2 and S4: the shared shell, and the time at which safety state is displayed. No slice asks for `R2-fable`.

If O1 is "no": S2 is not built, S3 leaves the interval out of its sheet, and S4 depends on S1 only.

## 3. Reference

### Ref A: the cause, as read in the code

| Place | What it does on every snapshot |
|---|---|
| `widgets/labels.py:60` `set_dim`, `:37` `ElidedLabel.set_color` | `setStyleSheet` with no comparison |
| `widgets/badge.py:91` `StateBadge.set_state` | `setStyleSheet`, then `updateGeometry()` |
| `widgets/banner.py:119` `show_state` | `setStyleSheet` on the banner frame |
| `shell/status_strip.py:97` `apply` | `setStyleSheet` on five labels |
| `shell/footer.py:76` `_show_recording` | `setStyleSheet` on the recording label |
| `pages/preflight.py:171-192` `CheckRow.set_view` | Has a change check, but the tuple it compares holds the text "ran 0.8 s ago", which changes every 0.1 s. Then it sets the badge, three texts, and the row's sheet, for 12 rows |
| `shell/window.py:156` `check_feed`, `:186` `_show` | The 200 ms timer calls `_show` even when a snapshot has just been shown. `_show` updates every page |

`pages/telemetry.py:598` and `:716` already compare before they set a sheet. They are the model for S1 and are not edited.

Paths are under `src/gcspanel_app/`. The planner confirmed in this container (PySide6 6.12.1, offscreen) that `setStyleSheet` with an unchanged sheet still sends a style change to the widget, and that a test can count the calls by replacing `QWidget.setStyleSheet` with a counting function through pytest's `monkeypatch`.

### Ref B: container figures from the investigation

Tested against simulator, offscreen, 4 virtual CPUs, % of one core, Preflight / Link. They are not evidence for N-5. The planner did not repeat them.

| Build | Window 1920 x 1280, scale 1 | Target geometry, scale 1.8 |
|---|---|---|
| `4fac789` as it is | 31.9 to 37.2 / 14.5 to 15.6 | 39.6 / 18.0 |
| Unchanged sheets skipped (S1) | 10.2 to 13.6 / 7.2 | 11.0 / 8.0 |
| S1 and at most one render in 250 ms (S2) | 4.3 to 4.4 / 4.2 | 4.2 / 4.2 |
| S1, 500 ms, page in view only (S2 at 500, S4) | 2.4 / 3.2 | 2.5 / 3.3 |

The trials were patches applied at run time, not tested code. The engine thread and the checks together used under 1.5 %. The scale changed the offscreen figures little. The target read about 2.2 times (Preflight) and 3.0 times (Link) the as-is figure at its geometry. With that factor, the third row gives about 9 to 13 % on the target and the fourth about 6 to 10 % [PROPOSED, inference]. The container cannot show what part of the factor comes from the compositor, the graphics driver, or the CPU.

### Ref C: interfaces

```python
# src/gcspanel_app/widgets/labels.py (S1)
def set_sheet(widget: QWidget, sheet: str) -> None:
    """Set the style sheet only when it differs from the one the widget has."""

# src/gcspanel/config.py, class UiConfig (S2)
render_interval_ms: int          # defaults.toml [ui]: 250. Range 0 to 500.

# src/gcspanel_app/shell/window.py, class MainWindow (S2)
renders: int                     # number of times the window has drawn a snapshot
def apply(self, snap: EngineSnapshot) -> None: ...   # unchanged: draws at once
def offer(self, snap: EngineSnapshot) -> None: ...   # new: keeps the snapshot, draws when due
def check_feed(self) -> None: ...                    # unchanged when called: draws at once
```

```
# tools/cpu_probe.py (S3)
uv run python tools/cpu_probe.py [--pid PID] [--seconds 60] [--limit 5.0]
gcspanel-gui --page TITLE        # new option (S3): the page shown at start
```

## 4. Slices

### S1: Skip unchanged style sheets, with the regression test

- Goal: a snapshot that changes no state and no color does no style work. Only the age text of a check row changes when only its age changed.
- Files:
  - modify `src/gcspanel_app/widgets/labels.py`, `src/gcspanel_app/widgets/badge.py`, `src/gcspanel_app/widgets/banner.py`, `src/gcspanel_app/shell/status_strip.py`, `src/gcspanel_app/shell/footer.py`
  - modify `src/gcspanel_app/pages/preflight.py`, only `CheckRow.set_view` and `CheckRow.__init__`
  - create `tests/gui/test_restyle.py`
- Interfaces: exposes `set_sheet` (Ref C). Consumes nothing new.
- What to build:
  1. `set_sheet` in `labels.py`. `set_dim` and `ElidedLabel.set_color` call it.
  2. Each place in Ref A, rows 2 to 5, sets its sheet through `set_sheet`.
  3. `StateBadge.set_state` returns at once when the state and the detail are those it shows already. It then does not call `updateGeometry()`.
  4. `CheckRow.set_view` compares the age text apart from the rest. When only the age text changed, it calls `self.ran.setText` and nothing else. The row's own sheet goes through `set_sheet`.
- Depends on: none. Wave: 1. Model: opus. Review tier: R1.
- Test targets: `QT_QPA_PLATFORM=offscreen uv run pytest tests/gui/test_restyle.py tests/gui/widgets tests/gui/pages/test_preflight.py tests/gui/shell/test_window.py -q 2>&1 | tail -n 40` (`test_window.py` takes about 2 minutes).
- Contract tests: `tests/gui/test_restyle.py`. S2 and S4 must also pass it.
- The regression test, `tests/gui/test_restyle.py`:
  - It builds the window with `build_window`, as the `window` fixture of `tests/gui/shell/test_window.py` does, with telemetry enabled. It makes a snapshot with streams, telemetry, and a result for every check id.
  - It counts calls of `QWidget.setStyleSheet` (Ref A, last paragraph).
  - For each page tab: click the tab, then `window.apply(snap)`. Then:
    - `window.apply(snap)` again: 0 calls.
    - Apply a snapshot that differs only in ages, each 0.1 s greater and none across a stale limit: 0 calls.
    - Apply a snapshot with one changed state (for example the primary stream STALE, or one check FAIL): at least 1 call, and the page shows the new state. This proves that the guard does not freeze the display.
  - A `CheckRow` with its age shown: `set_view` with age 0.8 s and then 0.9 s changes the text of `ran` and makes 0 calls.
  - The test clicks each tab and uses `window.apply`, so that it stays valid after S2 and S4.
- Acceptance:
  - The test targets pass. On `4fac789` without the source changes, the new test fails on the unchanged-snapshot cases (state this in the report; one run is enough).
  - `uv run ruff check src/gcspanel_app tests/gui && uv run ruff format --check src/gcspanel_app tests/gui && QT_QPA_PLATFORM=offscreen uv run mypy src/gcspanel_app tests/gui` exits 0.
  - `grep -n "setStyleSheet" src/gcspanel_app/widgets/badge.py src/gcspanel_app/widgets/banner.py src/gcspanel_app/shell/status_strip.py` shows no call inside a method that runs per snapshot.
- Out of scope: `shell/window.py`; any other page; `pages/telemetry.py`; sheets set once in a constructor; replacing per-widget sheets with one application sheet.

### S2: Render pacing (needs O1)

- Goal: the window draws a new snapshot at most once per `ui.render_interval_ms`, and the 200 ms timer no longer draws when a snapshot was drawn a moment ago.
- Files:
  - modify `src/gcspanel/config.py`, `src/gcspanel/defaults.toml`, `tests/core/test_config.py`
  - modify `src/gcspanel_app/shell/window.py`, `src/gcspanel_app/app.py` (line 55 only)
  - create `tests/gui/shell/test_window_pacing.py`
  - modify, fixtures only and only if a test fails: `tests/gui/test_app_e2e.py`, `tests/gui/test_app_e2e_telemetry.py`, `tests/gui/test_app_e2e_controls.py`, `tests/gui/test_app_e2e_bench.py`, `tests/gui/shell/test_window.py`, `tests/gui/shell/test_settings_export.py`
  - modify `docs/decisions.md` (append one row)
- Interfaces: exposes `UiConfig.render_interval_ms`, `MainWindow.offer`, `MainWindow.renders` (Ref C). `MainWindow.apply` and `MainWindow.check_feed` keep their behavior when called.
- What to build:
  1. `ui.render_interval_ms`, integer, default 250, range 0 to 500 in `_RANGES`. A value out of range is handled like every other ranged value. The Settings page lists it by itself (`config_rows`).
  2. `offer(snap)` keeps the snapshot as the newest (`_last`, `_since_snapshot`, `_rec_file`, as `apply` does). It draws at once when one of these is true: nothing was drawn yet; the interval is 0; at least one interval has passed since the last draw; the armed state in `snap` differs from the armed state last drawn (this includes telemetry that appears or goes away). Otherwise a single-shot timer draws the newest snapshot when one interval has passed since the last draw.
  3. Every draw restarts the 200 ms feed timer. When the feed timer fires while a kept snapshot waits for its draw, it draws nothing. The result: while a snapshot exists, the time between two draws is never more than the larger of 200 ms and the interval.
  4. `show_failure` draws at once, as today, and stops a waiting draw.
  5. `app.py` connects `session.snapshot` to `window.offer`.
  6. `renders` counts the draws.
- Tests, in `test_window_pacing.py` (interval 250 unless stated):
  - Two offers with no wait: the display shows the first; within 400 ms it shows the second (`qtbot.waitUntil`).
  - About 20 offers over 1 s: `renders` grows by 6 or fewer. With interval 0: by 20.
  - Offer DISARMED, then at once offer ARMED: the armed badge shows ARMED with no wait. The same for a change to UNKNOWN.
  - An offer, then silence: a value at 2.9 s shows STALE within 1 s (as `test_the_window_notices_a_silent_engine_by_itself` does for `apply`).
  - An offer, then `show_failure`: everything is stale at once, and no later draw brings a value back.
  - One test drives `offer` through the session (`session.snapshot.emit` or a pump), to prove the connection of step 5.
- Existing tests: they call `window.apply` and stay valid. A test that sends snapshots through the session and asserts at once may set `render_interval_ms` to 0 in its fixture. No assertion is removed.
- Decision row (date of the owner's answer, source "Owner"): "Plan gui-cpu O1: The window shows a new snapshot at most every `ui.render_interval_ms` (default 250, range 0 to 500; 0 shows every snapshot). A change of the armed state, the first snapshot, and an engine failure are shown at once. A shown value can be up to one interval older than the newest snapshot, and the stale state can show up to the larger of 200 ms and one interval late. The engine decides the interlock with its own armed view, as before."
- Depends on: none. Wave: 1. Model: opus. Review tier: R2.
- Test targets: `uv run pytest tests/core/test_config.py -q 2>&1 | tail -n 40`, then `QT_QPA_PLATFORM=offscreen uv run pytest tests/gui/shell tests/gui/test_app_e2e.py tests/gui/test_app_e2e_telemetry.py tests/gui/test_app_e2e_controls.py tests/gui/test_app_e2e_bench.py tests/gui/test_soak_tool.py -q 2>&1 | tail -n 40`.
- Contract tests: `tests/gui/shell/test_window_pacing.py`. S4 must also pass it.
- Acceptance: the test targets pass. Lint and types as in S1, plus `uv run mypy src/gcspanel tests/core`. `git diff --stat` shows no file under `src/gcspanel_app/pages/` or `src/gcspanel_app/widgets/`.
- Out of scope: the files of S1; which pages are updated (S4); the engine and `session.py`; the `--page` option (S3).

### S3: CPU probe tool and operator sheet

- Goal: one command that the owner runs on the ground station, and that the integrator runs in the container, to read the panel's CPU use the same way each time.
- Files:
  - create `tools/cpu_probe.py`, `tests/core/test_cpu_probe.py`
  - modify `src/gcspanel_app/app.py` (the argument parser and `main`), create `tests/gui/test_app_page_option.py`
  - create `docs/validation/n5-cpu-operator-sheet.md`, modify `docs/validation/README.md`
- Interfaces: Ref C. Consumes `ui.render_interval_ms` from S2 in the sheet only.
- `tools/cpu_probe.py`:
  - Standard library only. It does not import Qt or `gcspanel_app`. It changes nothing and needs no root access.
  - Without `--pid` it finds the panel: the processes of `/proc` whose command line names `gcspanel-gui` or `gcspanel_app.app`. None, or more than one, is exit code 2 with one line on standard error.
  - It reads `/proc/<pid>/stat` and `/proc/<pid>/task/*/stat` at the start and after `--seconds`, and prints: the seconds measured; the process total in % of one core, one decimal; the same for each thread by name, largest first, at most 8 rows; the values of `QT_QPA_PLATFORM`, `QT_SCALE_FACTOR`, and `XDG_SESSION_TYPE` from the panel's environment ("not set" when absent, "not readable" when the file cannot be read); then `N-5: PASS` or `N-5: FAIL`, with the limit. The last line says that the figure describes the machine that ran the probe.
  - The output is meant to be published after a look: no host name, user name, path, process id, or other variable of the environment.
  - Exit codes: 0 under the limit, 1 at or over it, 2 when it cannot measure (no process, the process ended, a bad argument).
  - The parsers take bytes, and the computation takes the two readings, the elapsed time, and the clock ticks per second as arguments. The thread name in a `stat` record can hold spaces and parentheses: parse from the last `)`.
- `--page TITLE` for `gcspanel-gui`: the page shown at start, by its title, letter case ignored. An unknown title is an argparse error (exit code 2). It selects the page through the page buttons the window has (`window.page_buttons`), so that `shell/window.py` is not edited.
- `docs/validation/n5-cpu-operator-sheet.md`, a draft checklist for the owner, in the form of the other sheets:
  - Conditions: the panel as it is started for a flight, full screen, at the link state of the failed reading; once with QGroundControl video off and once with it on.
  - For each page (Link, Preflight): open the page, wait 10 s, run `uv run python tools/cpu_probe.py --seconds 60`, and note the total and the largest thread.
  - Repeat with `render_interval_ms = 500` and with `0`, set under `[ui]` in `gcspanel.local.toml`, and the panel started again. 0 gives the figure of S1 alone.
  - A run without the compositor, for the factor between this machine and the container: `QT_QPA_PLATFORM=offscreen uv run gcspanel-gui --windowed --page preflight --exit-after 90`, and the probe from a second terminal. Close the normal panel first.
  - Environment facts to note by hand: session type, display scale, graphics renderer, CPU model.
  - N-5 passes only when every full-screen reading at the interval in use is under 5 %. Completed sheets and probe output stay in `docs/private/` until sanitized.
- `docs/validation/README.md`: one table row for the sheet, and a short section "Measuring CPU use" with the probe command and its exit codes.
- Depends on: S2. Wave: 2. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/core/test_cpu_probe.py tests/core/test_scan_private.py tests/core/test_repo_rules.py -q 2>&1 | tail -n 40`, then `QT_QPA_PLATFORM=offscreen uv run pytest tests/gui/test_app_page_option.py tests/gui/test_app_e2e.py -q 2>&1 | tail -n 40`.
- Tests: `test_cpu_probe.py` builds a fake `/proc` tree under `tmp_path` (the probe takes the root directory as an argument) and covers: one process with two threads and known ticks gives the expected percentages; a thread name with a space and a `)`; a thread that ends between the readings is left out; none and two matching processes give exit code 2; the printed text holds no path and no process id; PASS and FAIL at the limit. It must pass with PySide6 not installed. `test_app_page_option.py`: `main(["--windowed", "--page", "preflight", "--exit-after", "0.2"])` shows the Preflight page (follow `test_main_exits_after_the_delay`); an unknown title exits with 2.
- Acceptance: the test targets pass. `uv run python tools/cpu_probe.py --pid 1 --seconds 1` prints a total and a PASS or FAIL line. `uv run python tools/scan_private.py` exits 0. Lint as in S1 for `tools src/gcspanel_app tests`, `uv run mypy tools tests/core`, and `QT_QPA_PLATFORM=offscreen uv run mypy src/gcspanel_app tests/gui`.
- Out of scope: `tools/soak.py`; `shell/window.py`; starting a simulator or a panel from the probe; any profile tool.

### S4: Update only the page in view (needs O2)

- Goal: a snapshot updates the status line, the footer, the marker sheet, and the current page only. A page gets the newest data when it becomes the current page.
- Files:
  - modify `src/gcspanel_app/shell/window.py`
  - modify `tests/gui/shell/test_window.py`; create `tests/gui/shell/test_window_visible.py`
  - modify, only where a test reads a page that is not the current one: `tests/gui/test_app_e2e.py`, `tests/gui/test_app_e2e_telemetry.py`, `tests/gui/test_app_e2e_controls.py`, `tests/gui/test_app_e2e_bench.py`
  - modify `docs/decisions.md` (append one row)
- Interfaces: consumes `MainWindow.apply`, `offer`, `check_feed`, `renders` from S2. Exposes nothing new.
- What to build:
  1. `_show` calls the page method only for `self.stack.currentWidget()`.
  2. When the current page changes (`QStackedWidget.currentChanged`), and a snapshot exists, the window draws at once what `check_feed()` would draw now: the newest snapshot, aged, and stale after a failure. This runs in the same call as the page switch, before the page is painted and before it can take a touch.
  3. Before the first snapshot nothing is drawn, as today.
- Before writing code, read the apply method of each page (`LinkPage.apply`, `PreflightPage.apply`, `TelemetryPage.apply_telemetry`, `ControlsPage.apply_controls`, `BenchPage.apply_bench`). If a page needs every snapshot to be correct (it adds up data between calls, or it must act while hidden), stop and report the slice as blocked, with the place. The planner saw that the Link plots take their whole history from the snapshot, and found no such page, but did not read every line.
- Tests, in `test_window_visible.py`:
  - With the Link page current, a snapshot with an ARMED state and check results: the Preflight rows and the Controls page still show their earlier content, and the status line shows ARMED.
  - Rule 2: apply DISARMED with the Controls page current, switch to Link, apply ARMED, switch back. With no further snapshot and no wait, the Controls page offers no control (use the helpers `controls_page` and `offers_controls` of `test_window.py`). The same for the Bench page.
  - Rule 5: apply a snapshot, let the engine be silent past the stale limit (as `SilentFor` does in `test_window.py`), then open a page that was hidden: it shows stale values, not the values of the old snapshot.
  - After `show_failure`, a page opened later shows no live value.
  - `tests/gui/test_restyle.py` and `tests/gui/shell/test_window_pacing.py` pass unchanged.
- Existing tests: a test that applies a snapshot and then reads a page that is not current gets a tab click before the snapshot or before the assertions. No assertion is removed. The report lists these tests.
- Decision row (date of the owner's answer, source "Owner"): "Plan gui-cpu O2: A snapshot updates the status line, the footer, the marker sheet, and the page in view only. A page gets the newest snapshot, aged, at the moment it is opened, before it is drawn."
- Depends on: S1, S2. Wave: 2. Model: opus. Review tier: R2.
- Test targets: `QT_QPA_PLATFORM=offscreen uv run pytest tests/gui/shell tests/gui/test_restyle.py tests/gui/test_app_e2e.py tests/gui/test_app_e2e_telemetry.py tests/gui/test_app_e2e_controls.py tests/gui/test_app_e2e_bench.py tests/gui/test_soak_tool.py -q 2>&1 | tail -n 40`.
- Acceptance: the test targets pass. Lint and types as in S1. `git diff --stat` shows no file under `src/gcspanel_app/pages/`, `src/gcspanel_app/widgets/`, or `src/gcspanel/`.
- Out of scope: `app.py`; the pages; the render interval; the signals a page sends when it is shown or hidden.

## 5. Integration notes

| Touchpoint | Slices | What the integrator checks |
|---|---|---|
| `src/gcspanel_app/shell/window.py` | S2, then S4 | One place draws (`_show`). `apply`, `offer`, the feed timer, the page switch, and `show_failure` all reach it. A page switch while a kept snapshot waits draws the newest one, not an older one |
| `src/gcspanel_app/app.py` | S2 (line 55), then S3 (parser, `main`) | `session.snapshot` is connected to `offer`. `--page` still works after S4: the page shown at start gets data from the first snapshot |
| `docs/decisions.md` | S2, S4 | Two rows appended, none edited, dates and wording as the owner answered |
| `tests/gui/test_restyle.py` | S1; contract for S2, S4 | Passes unchanged at the final commit |
| `tests/gui/test_app_e2e*.py` | S2 (fixtures), S4 (tab clicks) | No assertion was removed. At least one test still runs the default interval through the session (`test_window_pacing.py`) |
| `tools/soak.py` | none | Not edited. `tests/gui/test_soak_tool.py` passes: the soak builds the window with `build_window`, so it now runs with pacing |
| `ui.render_interval_ms` | S2, S3 | The key, its range, and the sheet's text agree |

Final integration:

1. Full suite once: `FULL_SUITE_OK=1 tools/check.sh`.
2. Container reading, for the record only. As an unprivileged user (see "Running the soak" in `docs/validation/README.md`), start `gcspanel sim wfb --scenario clean --port 8103`, then `gcspanel-gui --windowed --page preflight --exit-after 90` with `QT_QPA_PLATFORM=offscreen` and an empty directory as `HOME`, wait 10 s, and run `tools/cpu_probe.py --seconds 60`. Repeat with `--page link`. The planner did not run these commands; adjust them if needed and say so. Write the two figures in PROGRESS.md, tagged "tested against simulator", beside the figures of Ref B. The window size differs from the investigation's, so the figures compare only roughly.
3. `uv run python tools/scan_private.py`, and read the whole diff against `main` for the items of "Public repository".
4. Stop for owner review. Do not write anywhere that N-5 passes.

## 6. If the target still reads 5 % or more

N-5 stays failed until a reading on the ground station, taken with the sheet of S3, is under 5 %. Nothing in this plan can show that in a container. In order:

1. The owner sets `render_interval_ms = 500` in the local configuration and measures again. No build is needed. O1 allows the value.
2. If S4 was not built, the owner decides O2 again, and S4 is built from this plan.
3. If the reading is still at or over the limit, the owner takes a per-thread reading and a sampling profile of the real window on the ground station. They stay in `docs/private/`. A new plan follows from what they show. Candidates [PROPOSED], none measured on the target: state colors through one application style sheet in place of per-widget sheets; the cost of painting at 180 % scale under the compositor; the plot redraw rate on the Link page.
4. The 5 % limit is marked as a proposed threshold in the PRD. The owner may change it with a decision row. This plan does not propose a value.
