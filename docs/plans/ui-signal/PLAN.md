# PLAN: UI redesign, "Signal Analysis" theme

Status: written 2027-01-01 by the planner. The owner approved the design direction on the design canvas and asked for this plan. The owner accepted every default of section 1.2 on 2027-01-01. No code for this plan exists.

Base: `main` at `f2f523c`, which holds the M1 to M4 builds and the unbuilt MT plan (`docs/plans/mt-thermal/`).

## Bottom line

- 13 slices in 6 waves, then one final integration. It rebuilds the view layer of `gcspanel_app`: theme, widgets, shell, and all six pages.
- It changes no behavior of the core. `engine.py`, `session.py`, the interlock, the helper, and the air unit service are not touched. One default in `defaults.toml` changes (O2).
- It changes no safety rule. The checks that guard an action stay in the pages and keep their tests (section 1.3).
- The new theme and font go in first, in place, and the pages follow one at a time. A throwaway trial on 2027-01-01 supports this order: with the new font and colors in the old layout, the shell, session, end-to-end, Link, Telemetry, Controls, and Bench tests all passed. Two Preflight tests failed only because they read the font size in points.
- It fixes four layout faults seen in the running app at 1280 x 800 with Noto Sans: plots about 20 px high while the marker notes show, overlapping text in the Stop link row, overlapping telemetry rows, and a clipped last line in the message detail.
- Everything is accepted as "tested against simulator". Outdoor readability and touch on the target stay open for M5 stage 1 (gap G4).

## 1. How to use this plan

A slice agent reads `CLAUDE.md`, its own slice in section 4, and the reference sections that slice names under "Read first". A slice that modifies a file also reads that file. Reference sections are the contract between slices. A slice that cannot meet a signature stops and reports blocked. It does not change the signature.

The design canvas is private to the owner and is not linked here. Slice agents do not need it: section 3 gives every color, size, and rule. Where the canvas and section 3 differ, section 3 governs.

### 1.1 Preconditions (orchestrator, before wave 1)

| # | Step | Check |
|---|---|---|
| P0 | The integration branch is cut from `main` and contains this plan | `test -f docs/plans/ui-signal/PLAN.md && test -f src/gcspanel_app/pages/bench.py` |
| P1 | `apt-get update && apt-get install -y --no-install-recommends libegl1 libxkbcommon0 libfontconfig1 libdbus-1-3` | PySide6 imports offscreen |
| P2 | `uv sync --locked` succeeds | Exit code 0 |
| P3 | The font release can be fetched | `curl -sSfL -o /dev/null https://github.com/JetBrains/JetBrainsMono/releases/download/v2.304/JetBrainsMono-2.304.zip` exits 0. It did on 2027-01-01 |
| P4 | PROGRESS.md under Decisions holds the owner's answers to O1 to O7 | Every item has an answer. An answer that differs from the default is written into the brief of each slice it touches |
| P5 | The MT plan is not built | `test -d src/gcspanel/thermal` fails. If it exists, stop and ask for this plan to be revised (O5) |

### 1.2 Owner decisions

The owner accepted every default as written on 2027-01-01. An accepted item is a design decision, not a hardware observation. S13 records the items in `docs/decisions.md`.

| # | Item | Default used | Why it was asked |
|---|---|---|---|
| O1 | Where the state of each stream is shown | On the Link page only. The status line on every page shows the primary stream | It changes accepted difference D2 of the PRD, which put the stream row under the status strip on every page |
| O2 | Range of the RSSI plot and meter | -90 to -30 dBm, in `defaults.toml`. It replaces -100 to -20. The canvas drew -80 to -40 | A narrower range shows a dip better, but a signal below it leaves the plot. -90 is a compromise, not a measured limit |
| O3 | Text size | 16 px body, 14 px smallest. Today's body text is 14 pt, about 18.7 px | It is smaller than what was accepted for outdoor use. Recommended: look at the canvas full screen on the ground station outdoors before wave 1. A larger size later means a new layout for every page |
| O4 | Font | JetBrains Mono 2.304, Regular and Bold, shipped inside the package with its SIL Open Font License 1.1 text. About 540 kB | It adds binary files under a second license to a public GPL-3.0 repository. It also makes text widths equal on every machine, which is the cause of the CI layout failure of 2027-01-01 (m3-m4 INT-3) |
| O5 | Order with the MT plan | This plan first. MT's planner then revises its GUI slices (MT S2, S8, S10) against this build | MT adds a page, a tab, and plot features to the files that this plan rewrites. In the other order, the thermal page is built twice |
| O6 | Mark Flicker | On every page, in the navigation bar, and the note prompt appears on every page | Today it is on the Link page only. The operator can then mark an event without leaving the page in use |
| O7 | Old appearance | Replaced. There is no theme switch | A switch would keep two layouts to test |

### 1.3 Things a slice must not do

- Edit anything under `src/gcspanel/`. Exception: S2 edits `defaults.toml`, as listed.
- Edit `src/gcspanel_app/session.py`, `pyproject.toml`, `uv.lock`, or `tools/check.sh`. No dependency is added.
- Weaken a guard. These stay, with their tests: the second check at the end of a hold (`_usable`), the dialog that closes when a permit or a shown value changes, one action per dialog, the override offered only for start, restart, and reload, no keyboard activation, buttons that show the snapshot and not the press, and no control on the page while the group is locked.
- Delete a test, or remove an assertion about a state, permit, reason, signal, age, missing value, or dimming. Only expected texts, object names, geometry, and font units may change. A test whose subject no longer exists is replaced by one for its successor, and the report names both.
- Define a color, font, or size outside `theme.py`, or import pyqtgraph outside `widgets/plot.py`.
- Show an address, interface name, path, or host key in a page, or the units dBm or mW beside a transmit power index. The Settings page shows file paths, as it does today.
- Commit a screenshot, a mockup, or a link to the canvas.

## 2. Slice map

| ID | Title | Wave | Depends on | Model | Tier |
|---|---|---|---|---|---|
| S1 | Theme tokens and bundled font | 1 | none | opus | R2 |
| S2 | RSSI display range | 1 | none | sonnet | R0 |
| S3 | Buttons, segments, icons, pager, dialog | 2 | S1 | opus | R2 |
| S4 | Panels, labels, banner | 2 | S1 | opus | R2 |
| S5 | Plot panel and signal meter | 2 | S1 | opus | R2 |
| S6 | Shell: navigation, status line, footer, marker sheet | 3 | S3, S4 | opus | R2 |
| S7 | Settings page and export dialog | 3 | S3, S4 | opus | R1 |
| S8 | Link page | 4 | S5, S6 | opus | R1 |
| S9 | Preflight page | 4 | S6 | opus | R1 |
| S10 | Telemetry page | 4 | S6 | opus | R1 |
| S11 | Controls page | 5 | S6 | opus | R2 |
| S12 | Bench page | 5 | S6 | opus | R2 |
| S13 | Cleanup and project documents | 6 | S7 to S12 | opus | R1 |

R2 reasons. S1, S3, S4, S5: shared interfaces. S6: shared shell, over 400 lines. S11, S12: the view of safety controls. No slice asks for `R2-fable`.

## 3. Reference sections

### Ref A: conventions

- Ref A of `docs/plans/m1-m2/PLAN.md` applies. `None` means "no value": it is shown as an em dash without a unit, never as 0.
- All sizes are logical px. Fonts are set with `setPixelSize`. `QFont.pointSize()` is then -1, so a test reads `pixelSize()`.
- The minimum window is 1280 x 800. At that size: navigation 56, status line 36, page 676, footer 32. Every page must also work in a larger window. Extra height goes to the plot, the table, or the middle row, never to a gap between a label and its control.
- Page margin 8, gap between panels 8, panel padding 12 unless a page says otherwise.
- Every button is at least 48 x 48. No hover, no scrolling, no text entry.
- Names, titles, and buttons are in capitals. Sentences, reasons, and details are in sentence case, as the core supplies them. Write capitals in the string. Do not transform core text in code.
- State is shown by text and shape first, and then by color.
- Text that comes from outside (stream id, reason, host, file name, field value) never widens its parent: use `ElidedLabel`, or word wrap with a fixed number of lines.
- Measured advance of JetBrains Mono in Qt (trial, 2027-01-01): 8 px at size 14, 9 px at 15, 10 px at 16, 25 px at 42. Use these numbers to check a fit before you build it.

### Ref B: theme (S1)

```python
# gcspanel_app/theme.py. Existing names stay, with new values, unless listed here.
TOUCH_PX = 48; SPACING_PX = 8
SMALL_PX = 14; LABEL_PX = 15; BODY_PX = 16; TITLE_PX = 17; VALUE_PX = 42; VALUE_MID_PX = 30
HOLD_PX = 52      # height of a hold button
RADIUS_PX = 4
# BODY_PT and VALUE_PT are removed.

BACKGROUND = "#0a120e"      # page and plot
SURFACE = "#0f1a15"         # panel body
SURFACE_RAISED = "#1b2724"  # button
CHROME = "#1e272a"          # navigation, panel header, footer
DIVIDER = "#2b3833"         # line inside a panel, border of a disabled button
BORDER = "#46564f"          # border of a panel
EDGE = "#62756c"            # border of an enabled button
GRID = "#5f8570"            # plot grid, drawn at half opacity
TEXT = "#edf4ef"; TEXT_DIM = "#a3b5ab"; TEXT_OFF = "#8fa197"   # TEXT_OFF: disabled button
ACTION = "#1a78c2"; ON_ACTION = "#ffffff"   # selected, and hold progress. Never a state
INFO = "#58e0e0"            # neutral state, and loss after FEC
GREEN = "#7df0a0"; YELLOW = "#ffbf2b"; ORANGE = "#ff9f4a"; RED = "#ff7468"; MAGENTA = "#ff8ae6"
MARKER = YELLOW
BADGE = "#9fd8ad"           # panel number, with BACKGROUND text
FAIL_TINT = "#2c1614"; WARN_TINT = "#2a2210"; SELECTED_ROW = "#173a55"; ROW_ALT = "#14211b"
# ACCENT stays as an alias of ACTION until S13 removes it.

def load_fonts() -> None: ...            # raises RuntimeError without a QApplication, or if a file does not load. Idempotent
def body_font(*, bold: bool = False) -> QFont: ...        # 16
def small_font(*, bold: bool = False) -> QFont: ...       # 14
def label_font(*, bold: bool = False) -> QFont: ...       # 15
def title_font() -> QFont: ...                            # 17 bold
def value_font() -> QFont: ...                            # 42 bold
def value_mid_font() -> QFont: ...                        # 30 bold
def series_style(role: Literal["loss_before", "loss_after", "fec_rec"]) -> SeriesStyle: ...
```

- Color roles. Green: good state, main signal. Info: neutral state. Yellow: caution, marker, loss before FEC. Orange: loss, blocked, risky action. Red: failure, recording. Magenta: armed, security fault. In the state table, every state that used `ACCENT` uses `INFO`. Shapes do not change, and the test that no two states share a shape and color pair stays.
- Checked contrast on `BACKGROUND`, `SURFACE`, and `CHROME`: every text color is at least 5.6:1, and white on `ACTION` is 4.7:1. S1 adds a test that computes the ratios and requires 4.5:1.
- Series. `series_pen(0)` is green and solid, `series_pen(1)` is yellow with dash (6, 4), and later indexes keep the existing dash list with the colors INFO, MAGENTA, ORANGE, RED. `series_style`: `loss_before` yellow with dash (6, 4), `loss_after` INFO solid, `fec_rec` GREEN solid.
- Fonts. Files `src/gcspanel_app/fonts/JetBrainsMono-Regular.ttf`, `JetBrainsMono-Bold.ttf`, and `OFL.txt`, all from the 2.304 release archive (`fonts/ttf/` for the fonts). Do not use the distribution package: its copyright file names a different license. Only Regular and Bold are shipped, because the SemiBold file registers as a second family name.
- `QFontDatabase.addApplicationFont` crashes the process when no `QApplication` exists (seen in the trial). `apply_theme` calls `load_fonts`. The `_font` helpers only name the family and never load a file.
- The application style sheet in `theme.py` has the button rules for every state, and for the dynamic property `tone` with the values `caution` (ORANGE border) and `mark` (YELLOW border and text). S3 sets the property.
- A test that never calls `apply_theme` would measure another font without notice. S1 adds an automatic fixture to `tests/gui/conftest.py` that takes `qapp` and calls `load_fonts`.
- If a font file is missing or does not load, `load_fonts` raises. It does not fall back in silence, because every layout depends on the widths.

### Ref C: widgets

```python
# widgets/buttons.py (S3)
type Tone = Literal["normal", "caution", "mark"]   # caution: ORANGE border. mark: YELLOW border and text
class TouchButton(QPushButton):
    def __init__(self, text: str = "", parent: QWidget | None = None, *, icon: str = "", tone: Tone = "normal") -> None: ...
class HoldButton(TouchButton):        # minimum height HOLD_PX
    held = Signal()
    def __init__(self, text: str, hold_ms: int, parent: QWidget | None = None, *, tone: Tone = "normal") -> None: ...
    def progress(self) -> float: ...
def no_keyboard(button: QPushButton) -> None: ...  # NoFocus and no auto default. Replaces three private copies

# widgets/segments.py (S3): buttons joined in one frame, of which exactly one is checked
class Segments(QWidget):
    chosen = Signal(int)              # only after a press by the user
    def __init__(self, labels: Sequence[str], parent: QWidget | None = None) -> None: ...
    def set_current(self, index: int) -> None: ...     # no signal
    def current(self) -> int: ...
    def button(self, index: int) -> TouchButton: ...

# widgets/icons.py (S3)
ICONS: Mapping[str, tuple[str, ...]]  # name -> SVG path data, 24 x 24, stroke 2. The project's own drawings
def icon_pixmap(name: str, px: int, color: str, *, ratio: float = 1.0) -> QPixmap: ...   # QSvgRenderer, cached

# widgets/pager.py (S3): API unchanged. PREV and NEXT become icon buttons of 48 px with the accessible names
#   "previous page" and "next page". The label keeps the form "1 / 3". Total width at most 170 px.
# widgets/confirm.py (S3): API and behavior unchanged. New look only.

# widgets/labels.py (S4)
class ElidedLabel(QLabel):            # replaces the private copies in the three pages
    full_text: str
    def __init__(self, *, dim: bool = False, bold: bool = False, font: QFont | None = None) -> None: ...
    def show_text(self, text: str) -> None: ...
    def set_color(self, color: str) -> None: ...
def text_label(text: str = "", *, dim: bool = False, bold: bool = False, font: QFont | None = None) -> QLabel: ...
def set_dim(label: QLabel, dim: bool) -> None: ...
def age_text(age_s: float) -> str: ...   # the existing rules of controls.py: "0.8 s ago", "14 min ago", "age unknown"

# widgets/panel.py (S4)
class Panel(QFrame):                  # border, header of 44 px with number and title, body
    body: QVBoxLayout
    def __init__(self, number: int | None, title: str, *, padding: int = 12) -> None: ...
    def add_header_widget(self, widget: QWidget) -> None: ...      # right side of the header
class KeyValueRows(QWidget):          # key at the left, dim; value at the right; a divider under each row
    def __init__(self, max_rows: int, *, row_px: int = 34) -> None: ...
    def set_rows(self, rows: Sequence[tuple[str, str]], *, dim: bool = False) -> None: ...
    def texts(self) -> tuple[tuple[str, str], ...]: ...            # full texts of the rows shown
class ValueCell(QWidget):             # label of 14 px over a value. Replaces Tile on the Controls page
    def __init__(self, label: str, *, value_font: QFont | None = None) -> None: ...
    def set_value(self, text: str | None, *, dim: bool = False) -> None: ...

# widgets/banner.py (S4): the interlock banner of the Controls and Bench pages
class Banner(QFrame):
    def __init__(self) -> None: ...
    def show_state(self, state: str, lines: Sequence[str], *, notice: str = "", alarm: str = "") -> None: ...

# widgets/badge.py (S4): API unchanged. Icon 18 px. New method set_small(bool) uses 14 px text.

# widgets/plot.py (S5): every existing method keeps its signature, because the MT plan uses them.
class PlotPanel(QWidget):
    def __init__(self, title: str, y_label: str, parent: QWidget | None = None, *,
                 strip: bool = False, flags: bool = True, time_axis: bool = True) -> None: ...
    def set_series(..., style: SeriesStyle | None = None) -> None: ...        # a style wins over style_index
    def set_marker_labels(self, labels: Mapping[int, str]) -> None: ...       # marker number -> flag text

# widgets/meter.py (S5)
class SegmentMeter(QWidget):          # 20 segments, height 10. Same API as BarMeter: set_value, fraction, text
```

- `Segments` buttons are 48 px high. The canvas drew 46 px inside a frame. 48 px governs.
- Checked buttons use `ACTION` and `ON_ACTION`. A disabled button has no fill, a `DIVIDER` border, and `TEXT_OFF` text.
- `HoldButton` progress fills the whole button from the left in `ACTION`, behind the text. The base class paints the button text, so draw the fill and then the text again. `held` and the cancel rules do not change.
- `KeyValueRows`: when there are more rows than `max_rows`, the last row reads "+n more", and `texts()` returns the rows shown.
- `Banner`: height 80. Left: the state badge. Middle: at most three lines in `LABEL_PX`, the first in `TEXT`, the others dim, each elided. Right: `notice` (demo) in an ORANGE frame. A non-empty `alarm` replaces the first line, in RED. Border: RED with an alarm, MAGENTA for ARMED, YELLOW for UNKNOWN, `BORDER` otherwise.
- `PlotPanel(strip=True)`: no title row and no series labels, because the rail beside the plot is the legend. The unit is a small dim text at the top left. The left axis is 64 px and the right margin 20 px, fixed, so that stacked strips line up. `time_axis=False` hides the time labels and keeps the grid. With `strip=False` the look follows the theme and the layout stays as it is.
- Markers: a dashed vertical line in `MARKER`. With `flags=True` a framed flag at the top shows the label text, or "M01" for marker 1 if there is no label. The flag sits right of the line, and left of it in the last 12 % of the window, so that a new marker is never cut off.
- Time labels read "-5:00" to "-1:00" and "NOW".

### Ref D: shell (S6)

```python
# shell/window.py
class MainWindow(QMainWindow):
    markRequested = Signal()          # from the navigation bar
    noteChosen = Signal(int, str)     # from the marker sheet
    # Unchanged: strip, footer, stack, page_buttons, close_button, settings_view, export_dialog, apply,
    # show_failure, check_feed, open_export. New: mark_button, marker_sheet. Removed: stream_row

# shell/marker_sheet.py (new)
class MarkerSheet(QFrame):
    noteChosen = Signal(int, str)
    def __init__(self, notes: Sequence[str], parent: QWidget) -> None: ...
    def apply(self, link: LinkSnapshot) -> None: ...   # the rules of LinkPage._apply_note_row, moved here
```

- Navigation bar, 56 px, `CHROME`: one tab per page with an icon and the title in capitals, font `LABEL_PX` bold, the selected tab filled with `ACTION`. Then "MARK FLICKER" (tone `mark`) and "HOLD: CLOSE" (hold 1000 ms, as today). Six tabs need 639 px and 936 px are free, so a seventh tab for MT fits.
- `PageSpec.title` stays in normal case ("Link"). The button shows `title.upper()`. This is the one place where code changes the case of a text.
- A press on Mark Flicker shows "MARKED" for 1.5 s in the same width. The number of the marker appears in the sheet only after the snapshot holds it (rule 4).
- Status line, 36 px, `BACKGROUND`, font 16: primary state, vehicle state (absent when telemetry is disabled), "CH 165", "5825 MHz", "BW 20 MHz", "VIDEO 3.58 Mbit/s", "SNR 30 dB", and the UTC clock at the right. Rules for stale, disconnected, and missing values stay as in `StatusStrip`. The label attributes of `StatusStrip` keep their names.
- Channel mismatch: the WARN badge with the detail "CH 165, RX 5745 MHz" replaces the channel and frequency. Today's sentence does not fit: it would need about 1400 px.
- If the line does not fit, hide BW first, then VIDEO. Never hide a state, a warning, the SNR, or the clock. Measured worst cases: 1189 px for a stale link with no heartbeat, and about 1250 px for a mismatch with a stale heartbeat.
- Footer, 32 px, `CHROME`, font `LABEL_PX`: a red dot and "REC 0:05:17", or "NOT RECORDING" in YELLOW; the file name; the host; the age. The failure text stays as it is, in RED.
- Marker sheet, 74 px, placed over the lowest part of the page above the footer, across the whole width less 8 px on each side, with a YELLOW border. It is not in the page layout, so nothing moves. It holds "M02", "What did you see?", one button per configured note, and a close button with the accessible name "skip the note". It disappears after `NOTE_ROW_S` (10 s), as today. Skip hides it for that marker and emits nothing.
- The sheet may cover only display content, or a control that can wait 10 s. No hold button and no override button may lie in the lowest 82 px of a page. S11 and S12 test this.
- Between the merge of S6 and the merge of S8, no page shows the state of each stream, and the Link page still has its own mark button and note row. That is accepted on the integration branch only.

### Ref E: pages

Each page is 1280 x 676 at the minimum window. Heights below add up to that with the margins of Ref A.

**E.1 Link (S8).** One panel for the plots and one band of 74 px below it.

- Toolbar, 56 px: PAUSE, EXPORT, then a yellow tag with "PAUSED", or the state and its age ("STALE 11 s"), when it applies. At the right: LOSS SCALE with segments "AUTO" and "0-20 %" (the text follows `loss_fixed_pct`), and WINDOW with one segment per configured window.
- Three rows, each with a rail of 264 px and a `PlotPanel(strip=True)`, in the height ratio 200 : 176 : 104. They share one time axis, and only the last shows time labels, in a row of 30 px. Only the first shows marker flags.
  - 01 RSSI. Rail: the best value and "dBm"; `SegmentMeter`; one line per antenna with its line sample, the best one first, at most three lines, where the last reads "+n more antennas" if there are more; "MIN AVG MAX" of the window. Plot range from `plots.rssi_min_dbm` and `rssi_max_dbm`. The number is shown even when it is outside the plot range.
  - 02 PACKET LOSS. Rail: loss after FEC as the large value with "%"; then a small table with the rows POST and PRE and the columns now, PEAK, and AVG; then "n errors" in RED when there are any. Plot: `loss_before` and `loss_after`, one scale, automatic with the floor `loss_floor_pct`, or fixed.
  - 03 FEC RECOVERED. Rail: value and PEAK. Plot: `fec_rec`, automatic, lower limit 0. It replaces the second y axis.
- Text rules for loss (`_loss_text`), stale, disconnected, no signal, and a remote antenna node stay as they are. With "no value" the "%" is hidden.
- Band, upper row 40 px: one small `StateBadge` per stream, five to a page, with a `Pager` and four to a page when there are more. Stream ids are elided. Lower row 32 px: "SESSION", MCS, FEC type, K, N, the best antenna, "interval assumed" when it applies, and at the right, dim and elided first, "1 sample per second; shorter events may leave no trace".
- Frequency, bandwidth, bitrate, and SNR leave the page, because the status line shows them.
- Marker flags read "M01" or "M01 FLICKER", from `LinkSnapshot.markers`.
- Removed from the page: the Mark Flicker button, `markRequested`, the note row, and `noteChosen`.

**E.2 Preflight (S9).**

- Summary bar, 64 px: counts for FAIL, WARN, STALE, UNKNOWN, and PASS, in that order, each with its badge. A count of 0 is dim. At the right, "oldest result 1 s ago". It is a count of results. It never says "ready" or "go".
- Three panels side by side, four rows each. 01 RADIO: `adapter`, `network_manager`, `mode_channel`, `power_index`. 02 WFB-NG: `worker_service`, `services_enabled`, `stats_api`, `wfb_version`. 03 GROUND STATION: `kernel`, `battery`, `disk`, `sleep`. A check id that is in `CHECK_IDS` and in no group goes to panel 03, and a test fails so that somebody places it.
- Row: name and badge; the value, wrapped to at most two lines; the detail in `SMALL_PX`, dim, at most two lines. Vertical padding 6. FAIL has the background `FAIL_TINT`, and WARN `WARN_TINT`. The row shows its own age, in place of the detail's second line, when the result is stale or more than 1 s older than the newest one. The order never changes with the results.
- Bar 04 ANTENNAS, 64 px: "attached and tight, checked by hand" and the toggle, "TAP TO CONFIRM" or "CONFIRMED". It shows the snapshot, not the press.

**E.3 Telemetry (S10).**

- Three cells of 104 px. VEHICLE: armed badge, heartbeat age, received count and gaps of the vehicle source. LISTENER: badge, detail, datagrams, and the other sources, one at a time, with a next button when there is more than one. WFB-NG RADIO: age, received count and gaps, RSSI and noise, then link lost, jammed, and the two counters. A set "link lost" or "jammed" flag is in ORANGE with "YES".
- Panel 01 MAVLINK INSPECTOR. Toolbar: segments for the source filter (ALL, VEHICLE, RADIO, OTHER), segments TYPES and LOG, PAUSE. Table columns: MESSAGE, SOURCE, RATE, AGE, FIELDS, or MESSAGE, SOURCE, TIME, FIELDS in the log view. Rows are buttons of 50 px. `ROWS_PER_PAGE` becomes 7. A selected row has the background `SELECTED_ROW`; a stale row is dim and its fields start with "STALE". Below the table: the count and a `Pager`, 56 px.
- Detail, 380 px wide: name, source and age, then one row per field (34 px), 10 rows to a page, with a `Pager` when needed. A value that does not fit beside its name takes the next rows, wrapped. No digit is cut.
- The labels for the injected radio fields ("raw byte", "flag bits") stay.

**E.4 Controls (S11).** Heights: banner 80, read-back 60, middle 362, bottom 126.

- Banner: the armed state. Lines: the reasons, and the last known state with its age. When every action has the same reason, one line gives it. Otherwise one line per distinct reason starts with the actions it holds for, for example "START, RESTART, RELOAD: no heartbeat; recovery only through the override". Reasons are the texts of `Decision.reason`, unchanged. Demo is the notice. An action log that cannot be written is the alarm.
- Read-back: SERVICE, ADAPTERS, MODE, and CHANNEL as `ValueCell`, and "READ BACK" with the age. Stale values are dim and the age cell reads "STALE".
- 01 LINK SERVICE: four cards in two columns, in the order Start, Restart, Reload driver, Stop. Card: name, permit badge, a line for a note, and the control across the full width: a hold button, or "OVERRIDE..." with the tone `mark`, or a disabled button. Stop has the tone `caution` and the note "Can trigger the vehicle's failsafe".
- 02 TRANSMIT POWER: permit badge, the index read from the system as the large value, "A driver index. Applied now, not saved.", and one hold button per preset, "HOLD TO SET INDEX 1". Two columns, at most four presets; with more, two to a page with a `Pager`. While a change runs, "requested: index 5" replaces the note.
- 03 LAST ACTION: badge, title, detail, and the before and after lines. Before the first action it reads "No action in this session.", without a badge.
- 04 APPLICATIONS, at the right of panel 03, only when launchers exist: one button per launcher, and under it the reason when it is not available.
- Locked: the banner and the read-back stay. In place of the middle row: the LOCKED badge, the lock text, and "unlocked by the M5 stage 3 validation". No hold button exists.
- Dialog: unchanged content. Texts "VEHICLE IS DISARMED, PROPS CLEAR" and "HOLD TO OVERRIDE".

**E.5 Bench (S12).** Heights: banner 80, middle 386, bottom 178.

- Banner: the gate, as in E.4. Its lines also say why changes or reading are disabled (`_change_block`, `_read_block`). "Not configured" uses two lines.
- 01 AIR UNIT, with the connection badge in the header: `KeyValueRows(7)` with the display keys, the count of hidden keys, and the backup; then the age ("STALE" after 3 s) and READ.
- 02 CHANGE SETTINGS: the toggle "TAP: PROPELLERS ARE OFF" or "CONFIRMED: PROPELLERS ARE OFF"; then the rows Channel, TX power index, and Restore backup. A row shows the value read from the file in 34 px, then one button per allowlisted value ("TO 165..."), at most five, or three to a page with a `Pager`. An empty allowlist shows the existing text. "requested: n" appears only while the change runs.
- 03 LAST OPERATION: badge, title, detail; up to nine steps in three columns; then the file value and the ground note. Before the first one it reads "No operation in this session."
- Dialog: unchanged content, and "HOLD TO APPLY".

**E.6 Settings and export (S7).**

- 01 HARDWARE VALIDATION: one row per feature group with the text of `validation_status` and the LOCKED badge. 02 CONFIGURATION FILES: the paths, then the warnings, with a `Pager` when they do not fit. 03 SETTINGS: one button per section of `config_rows`, six to a row, and the keys of the chosen section, 14 rows to a page with a `Pager`. A long value wraps and is never cut. A new section, such as the one MT adds, appears without a code change.
- Export dialog: same function. The current session is the first button.

## 4. Slices

Common to every slice: GUI tests run with `QT_QPA_PLATFORM=offscreen`. Lint and types run with the commands in `CLAUDE.md` for the listed paths. Acceptance always includes both, and `tools/check.sh scan` for a slice that adds a file. "Same test subjects" means section 1.3, fourth item.

### S1: Theme tokens and bundled font

- Goal: switch the whole app to the new colors and font in the old layout.
- Read first: Ref A, Ref B.
- Files: create `src/gcspanel_app/fonts/JetBrainsMono-Regular.ttf`, `src/gcspanel_app/fonts/JetBrainsMono-Bold.ttf`, `src/gcspanel_app/fonts/OFL.txt`. Modify `src/gcspanel_app/theme.py`, `src/gcspanel_app/widgets/plot.py` (only the three uses of `BODY_PT`), `src/gcspanel_app/widgets/meter.py` (fill color GREEN), `tests/gui/conftest.py`, `tests/gui/test_theme.py`, `tests/gui/widgets/test_widgets.py`, `tests/gui/pages/test_preflight.py` (font units).
- Interfaces exposed: Ref B.
- Depends on: none. Wave: 1. Model: opus. Review tier: R2 (shared interface).
- Test targets: `uv run pytest tests/gui/test_theme.py tests/gui/widgets tests/gui/pages -q`
- Contract tests: `tests/gui/test_theme.py`.
- Tests: contrast as in Ref B; no two states share shape and color; every state keeps its shape; `load_fonts` twice is harmless; `load_fonts` without an application raises and does not crash (in a subprocess); a missing file raises; after `apply_theme`, `QFontInfo(body_font()).family()` is "JetBrains Mono" and the pixel size is 16; the font files and the license are found through `importlib.resources`.
- Acceptance: test targets pass. `uv build --wheel -o <scratch>` gives a wheel that holds the three font files. `sha256sum` of each font equals the file in the release archive, and the report states both.
- Out of scope: layout of any page.

### S2: RSSI display range

- Goal: apply O2.
- Read first: section 1.2, O2.
- Files: modify `src/gcspanel/defaults.toml`, and `tests/core/test_config.py` if it states the old values.
- Interfaces exposed: none. The keys `plots.rssi_min_dbm` and `rssi_max_dbm` keep their meaning.
- Depends on: none. Wave: 1. Model: sonnet. Review tier: R0.
- Test targets: `uv run pytest tests/core/test_config.py tests/gui/pages/test_link.py -q`
- Contract tests: none.
- Acceptance: `uv run python -c "from gcspanel.config import load_config; p = load_config().config.plots; print(p.rssi_min_dbm, p.rssi_max_dbm)"` prints `-90 -30`.
- Out of scope: every other key.

### S3: Buttons, segments, icons, pager, dialog

- Goal: the controls of Ref C.
- Read first: Ref A, Ref B, Ref C.
- Files: modify `src/gcspanel_app/widgets/buttons.py`, `widgets/pager.py`, `widgets/confirm.py`, `tests/gui/widgets/test_confirm.py`, `tests/gui/pages/test_bench.py` (one test finds the pager button by its text "Next"; it uses the accessible name instead). Create `widgets/segments.py`, `widgets/icons.py`, `tests/gui/widgets/test_controls_kit.py`. Import new names from their modules. `widgets/__init__.py` is not changed in this wave (note I-2).
- Interfaces exposed: Ref C, the S3 parts. The style of `TouchButton` moves from the application style sheet to a rule in `theme.py` that S1 has already given its colors. S3 does not edit `theme.py`; tone is a dynamic property that S1's style sheet handles (`tone="caution"`, `tone="mark"`).
- Depends on: S1. Wave: 2. Model: opus. Review tier: R2 (shared interface; the hold button guards every action).
- Test targets: `uv run pytest tests/gui/widgets/test_controls_kit.py tests/gui/widgets/test_confirm.py tests/gui/widgets/test_widgets.py tests/gui/pages -q`
- Contract tests: `tests/gui/widgets/test_controls_kit.py`, `tests/gui/widgets/test_confirm.py`.
- Tests: every existing hold and dialog test. A hold that ends early, slides off, or loses its button emits nothing. The text stays readable at half progress (pixels of `ON_ACTION` over the fill). `Segments` keeps exactly one checked, `set_current` emits nothing, and a second press on the checked one emits nothing. Every icon name renders some pixels at ratios 1 and 2. Every button is at least 48 x 48, the pager is at most 170 px wide.
- Acceptance: test targets pass.
- Out of scope: `theme.py`, any page.

### S4: Panels, labels, banner

- Goal: the containers of Ref C.
- Read first: Ref A, Ref B, Ref C.
- Files: modify `src/gcspanel_app/widgets/badge.py`. Create `widgets/labels.py`, `widgets/panel.py`, `widgets/banner.py`, `tests/gui/widgets/test_containers.py`.
- Interfaces exposed: Ref C, the S4 parts.
- Depends on: S1. Wave: 2. Model: opus. Review tier: R2 (shared interface).
- Test targets: `uv run pytest tests/gui/widgets/test_containers.py tests/gui/widgets/test_widgets.py -q`
- Contract tests: `tests/gui/widgets/test_containers.py`.
- Tests: a text of 500 characters in each label, row, and banner line does not change the width of the parent, and `full_text` holds all of it. `KeyValueRows` with one row too many. `ValueCell(None)` shows the em dash. The banner's border color for each state, and the alarm in place of the first line. `age_text` for the cases that the Controls and Bench tests use. Dimming.
- Acceptance: test targets pass.
- Out of scope: the private copies in the pages. Each page slice removes its own.

### S5: Plot panel and signal meter

- Goal: the plot look of Ref C, with strips that line up.
- Read first: Ref A, Ref B, Ref C.
- Files: modify `src/gcspanel_app/widgets/plot.py`, `widgets/meter.py`, `tests/gui/widgets/test_plot.py`. Create `tests/gui/widgets/test_meter.py`.
- Interfaces exposed: Ref C, the S5 parts. `BarMeter` stays until S13.
- Depends on: S1. Wave: 2. Model: opus. Review tier: R2 (shared interface, also used by the MT plan).
- Test targets: `uv run pytest tests/gui/widgets/test_plot.py tests/gui/widgets/test_meter.py tests/gui/test_plot_smoke.py tests/gui/pages/test_link.py -q`
- Contract tests: `tests/gui/widgets/test_plot.py`.
- Tests: every existing plot test, with new time texts. Three stacked strips of different heights have the same left and right edge of the plot area. A marker at x = 0 has its flag inside the panel. A marker without a label reads "M07". A gap stays a gap. A strip of 70 px height shows at least its lowest and highest y label without overlap. `SegmentMeter` lights 0 segments at the minimum, 20 at the maximum, and clamps outside values.
- Acceptance: test targets pass.
- Out of scope: `pages/link.py`.

### S6: Shell

- Goal: the frame of Ref D around the old pages.
- Read first: Ref A to Ref D.
- Files: modify `src/gcspanel_app/shell/window.py`, `shell/status_strip.py`, `shell/footer.py`, `src/gcspanel_app/app.py`, `tests/gui/shell/test_window.py`, `tests/gui/test_app_e2e.py`, `tests/gui/test_app_e2e_telemetry.py`. Create `shell/marker_sheet.py`, `tests/gui/shell/test_marker_sheet.py`.
- Interfaces exposed: Ref D. In `app.py`, `build_window` connects `window.markRequested` to `session.mark` and `window.noteChosen` to `session.set_note`. The connections of the Link page stay until S8.
- Depends on: S3, S4. Wave: 3. Model: opus. Review tier: R2.
- Test targets: `uv run pytest tests/gui/shell/test_window.py -q`, and, at the same time, `uv run pytest tests/gui/shell/test_marker_sheet.py tests/gui/test_app_e2e.py tests/gui/test_app_e2e_telemetry.py -q`
- Contract tests: `tests/gui/shell/test_window.py`.
- Tests: same test subjects. The tests of the stream row move to S8, which the report says. Navigation, status line, and footer are 56, 36, and 32 px, and the stack is at least 676 px high at 1280 x 800. The worst cases of Ref D fit without cut text. Mark from each page posts one `Mark`. The sheet appears for a marker without a note, emits its number and note once, and disappears after 10 s, after a note, and after skip. Showing the sheet moves no child of the page. A seventh page with the title "Thermal" still fits. Aging and failure behave as before.
- Acceptance: test targets pass. `QT_QPA_PLATFORM=offscreen uv run gcspanel-gui --demo --windowed --exit-after 2` exits 0 as a user other than root.
- Out of scope: every file under `pages/`, `settings_view.py`, `export_dialog.py`.

### S7: Settings page and export dialog

- Goal: E.6.
- Read first: Ref A to Ref C, E.6.
- Files: modify `src/gcspanel_app/shell/settings_view.py`, `shell/export_dialog.py`, `tests/gui/shell/test_settings_export.py`.
- Interfaces exposed: `SettingsView(cfg)` and `ExportDialog` keep their constructors. `SettingsView.lines` stays as the full text content, because `test_window.py` reads the settings through it. If that test reads another attribute, keep that one too.
- Depends on: S3, S4. Wave: 3. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/shell/test_settings_export.py -q`
- Contract tests: none.
- Tests: same test subjects. Every key of `config_rows` is reachable through sections and pages. The air unit address and key files still read "(set)". A path of 300 characters wraps and keeps every character. A configuration with an extra section shows it. The page fits in 1280 x 581 and in 1280 x 676, because S6 may merge after it.
- Acceptance: test target passes.
- Out of scope: `window.py`.

### S8: Link page

- Goal: E.1.
- Read first: Ref A to Ref C, E.1, Ref D (marker sheet).
- Files: modify `src/gcspanel_app/pages/link.py`, `src/gcspanel_app/app.py` (remove the two connections of the Link page), `tests/gui/pages/test_link.py`, `tests/gui/test_app_e2e.py`.
- Interfaces exposed: `LinkPage` keeps `windowChanged`, `exportRequested`, `export_button`, and `apply`.
- Depends on: S5, S6. Wave: 4. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/pages/test_link.py tests/gui/test_app_e2e.py -q`
- Contract tests: none.
- Tests: same test subjects. At 1280 x 676 the plot areas are at least 150, 125, and 60 px high, and showing the marker sheet does not change them. Streams: 0, 5, 6, and 64. Antennas: none, 1, 3, 8, and one with a remote address, which is not displayed. A best RSSI of -97 dBm shows its number. The line sample in the rail equals the pen of its series. Every state of `RxState` renders, with the loss texts of today.
- Acceptance: test targets pass.
- Out of scope: `widgets/`, `shell/`.

### S9: Preflight page

- Goal: E.2.
- Read first: Ref A to Ref C, E.2.
- Files: modify `src/gcspanel_app/pages/preflight.py`, `tests/gui/pages/test_preflight.py`.
- Interfaces exposed: `PreflightPage` keeps its signals, `rows`, `antennas_button`, and `apply`.
- Depends on: S6. Wave: 4. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/pages/test_preflight.py -q`
- Contract tests: none.
- Tests: same test subjects. The counts add up to the number of checks for mixed, missing, and stale results, and a stale PASS counts as STALE. Every check id is in exactly one group. The longest texts of the existing size test fit. The words "ready" and "go" do not appear.
- Acceptance: test target passes.
- Out of scope: the checks.

### S10: Telemetry page

- Goal: E.3.
- Read first: Ref A to Ref C, E.3.
- Files: modify `src/gcspanel_app/pages/telemetry.py`, `tests/gui/pages/test_telemetry.py`, `tests/gui/test_app_e2e_telemetry.py`.
- Interfaces exposed: `TelemetryPage` keeps `apply_telemetry`. `ROWS_PER_PAGE` is 7.
- Depends on: S6. Wave: 4. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/pages/test_telemetry.py tests/gui/test_app_e2e_telemetry.py -q`
- Contract tests: none.
- Tests: same test subjects. No two rows overlap, and the last field of a full detail page is completely visible. A message with 40 fields and one with a 300-character value are reachable in full. Five other sources can be stepped through. Pause freezes table, log, and detail, while the three cells stay live.
- Acceptance: test targets pass.
- Out of scope: the inspector.

### S11: Controls page

- Goal: E.4, with the logic of the page unchanged.
- Read first: section 1.3, Ref A to Ref C, E.4. Ref E.2 of `docs/plans/m3-m4/PLAN.md` for the permits.
- Files: modify `src/gcspanel_app/pages/controls.py`, `tests/gui/pages/test_controls.py`, `tests/gui/test_app_e2e_controls.py`.
- Interfaces exposed: `ControlsPage` keeps its signals and `apply_controls`.
- Depends on: S6. Wave: 5. Model: opus. Review tier: R2.
- Test targets: `uv run pytest tests/gui/pages/test_controls.py tests/gui/test_app_e2e_controls.py -q`
- Contract tests: none.
- Tests: same test subjects, with these in particular unchanged in meaning: a blocked action has no hold button; the override is offered only for the three recovery actions and only with the permit OVERRIDE ONLY; a permit change during a hold or an open dialog gives no action; locked means no control. New: every distinct reason of a mixed set of permits is visible in full, with the actions it holds for. The log alarm hides no reason. No hold or override button lies in the lowest 82 px. 1, 4, and 20 presets. Two launchers, one with a long reason. Stop is the last card and has the tone `caution`.
- Report: the diff of `_usable`, `_request`, `_open_override`, `_on_override_confirmed`, `_close_dialog_if_invalid`, `_drop_dialog`, `_kind`, and `_decision`. Expected: none, apart from imports and constants.
- Acceptance: test targets pass.
- Out of scope: `control/`, `widgets/`.

### S12: Bench page

- Goal: E.5, with the logic of the page unchanged.
- Read first: section 1.3, Ref A to Ref C, E.5. Ref F.4 of `docs/plans/m3-m4/PLAN.md` for the gate.
- Files: modify `src/gcspanel_app/pages/bench.py`, `tests/gui/pages/test_bench.py`, `tests/gui/test_app_e2e_bench.py`.
- Interfaces exposed: `BenchPage` keeps its signals and `apply_bench`.
- Depends on: S6. Wave: 5. Model: opus. Review tier: R2.
- Test targets: `uv run pytest tests/gui/pages/test_bench.py tests/gui/test_app_e2e_bench.py -q`
- Contract tests: none.
- Tests: same test subjects. New: nine steps with long details fit. 0, 1, 5, and 12 allowlisted values. 3 and 10 display keys. The reason for a disabled change and for a disabled read are both visible when they differ. No change, restore, or read button lies in the lowest 82 px. The texts hold no address, path, or unit.
- Report: the diff of `_usable`, `_still_valid`, `_open_change`, `_open_restore`, `_open_dialog`, `_on_confirmed`, `_close_dialog_if_invalid`, `_drop_dialog`, `_on_props_clicked`, and the three `_block` functions. Expected: none, apart from imports and constants.
- Acceptance: test targets pass.
- Out of scope: `airunit/`, `widgets/`.

### S13: Cleanup and project documents

- Goal: remove what nothing uses, and record the change.
- Read first: section 1.2 with the owner's answers, Ref B, Ref C.
- Files: modify `src/gcspanel_app/theme.py` (remove `ACCENT`), `widgets/__init__.py` (export the new names), `widgets/meter.py` (remove `BarMeter`), `shell/status_strip.py` (remove `StreamRow` if S6 left it), `tests/gui/widgets/test_widgets.py`, `README.md`, `docs/decisions.md`, `docs/prd.md`, `docs/build-plan.md`. Delete `widgets/tile.py`.
- Interfaces exposed: none.
- Content: `docs/decisions.md` gets one row per item O1 to O7, with the source "Owner" for an answer. No old row is edited, apart from the dated "(Superseded ...)" note that the file's own rule asks for. `docs/prd.md`: one dated sentence each at D2, F-107 (three plots), F-108 (mark on every page), and N-2 (text size), only for confirmed items. `docs/build-plan.md` section 3.1: the `fonts/` line and the new files. `README.md`: the font and its license.
- Depends on: S7 to S12. Wave: 6. Model: opus. Review tier: R1.
- Test targets: `uv run pytest tests/gui/test_theme.py tests/gui/widgets -q`
- Contract tests: none.
- Tests: a rule test reads every file under `src/gcspanel_app` except `theme.py`, and fails on a hex color, `setPointSize`, `setPixelSize`, or `QFont(`.
- Acceptance: test targets pass. `grep -rn "ACCENT\|BarMeter\|StreamRow\|import Tile\|class _ElidedLabel" src/gcspanel_app` finds nothing.
- Out of scope: new behavior. `docs/plans/mt-thermal/`: its planner revises it.

## 5. Requirement coverage

| Requirement | Where |
|---|---|
| F-105, state per stream | S6 (primary), S8 (all streams) |
| F-106, per antenna values, frequency, MCS, bandwidth, FEC values | S6, S8 |
| F-107, synchronized plots with gaps | S5, S8 |
| F-108, F-119, marker and note | S6, S8 (flags) |
| F-113, preflight results with the time of the run | S9 |
| F-117, status strip and footer | S6 |
| F-121, F-502, settings and validation state | S7 |
| F-202 to F-206, inspector and armed state | S6, S10 |
| F-304 to F-309, F-312, ground controls | S11 |
| F-402 to F-408, bench page | S12 |
| N-1, N-2, N-10, touch, contrast, fit | every slice; whole window in S6 and the final integration |
| Rules 2 to 5 and 8 of `CLAUDE.md` | S11, S12, section 1.3 |

## 6. Orchestration and integration notes

### 6.1 Run notes for the orchestrator

- Waves: 1 (S1, S2). 2 (S3, S4, S5). 3 (S6, S7). 4 (S8, S9, S10). 5 (S11, S12). 6 (S13).
- Merge order inside a wave: S6 before S7. In wave 4, S8 first, because it restores the display of each stream.
- Contract test runs at wave ends: wave 1 `tests/gui/test_theme.py`. Wave 2 `tests/gui/widgets`. Waves 3, 4, and 5 `tests/gui/shell/test_window.py`. That file builds the whole window with every page, and it finds a page that does not fit. It took 83 s in the trial, so run it beside other work.
- A page slice whose page does not fit is routed back to that slice. Nobody lowers a size in `test_window.py` or a minimum in `theme.py` to get green.
- Each wave leaves a working app. A session may stop after any wave from wave 4 on. Until S13, the old and new widgets exist side by side.
- Each worktree needs its own `uv sync --locked`.

### 6.2 Cross-slice touchpoints

| # | Touchpoint | Slices | What the integrator checks |
|---|---|---|---|
| I-1 | `theme.py` | S1, then S13 | No other slice changed it. A missing token was requested under Deferred |
| I-2 | `widgets/__init__.py` | S13 only | Wave 2 slices do not touch it, so they cannot conflict. Until S13, new names are imported from their modules |
| I-3 | `app.py` | S6, then S8 | One press of Mark Flicker posts exactly one `Mark`, and one note exactly one `SetNote` |
| I-4 | `tests/gui/test_app_e2e.py` | S6, then S8 | Both markers and the session file are still checked |
| I-5 | `tests/gui/test_app_e2e_telemetry.py` | S6, then S10 | The link badge and the armed badge are still checked separately |
| I-6 | Marker sheet over the pages | S6, S11, S12 | No hold, override, change, or read button under the sheet |
| I-7 | Guard functions of Controls and Bench | S11, S12 | `git diff <base> -- src/gcspanel_app/pages/controls.py src/gcspanel_app/pages/bench.py`, read for the functions that the two reports list |
| I-8 | `PlotPanel` API | S5, S8, and the MT plan | `set_window`, `set_y_range`, `set_y_auto`, `link_x`, `set_series`, `set_markers`, `remove_missing`, `series_names`, `marker_numbers`, `x_range`, and `y_range` keep their signatures |
| I-9 | The core | all | `git diff --stat <base> -- src/gcspanel` shows `defaults.toml` only |
| I-10 | Font files | S1 | The checksums match the release archive, and the license text is beside them |

### 6.3 Final integration (integrator, mode `final`)

1. Apply Deferred items.
2. Full suite, once, as the two CI jobs: `FULL_SUITE_OK=1 tools/check.sh gui`, then the core group in an environment without PySide6, with the commands of section 6.3 of the m3-m4 plan. Record the wall times. The GUI group took 211 s before this plan, which is above the 3-minute budget (m3-m4 D7). This plan must not add to that. A higher time is a finding for the owner, not a reason to remove a test.
3. Pictures for the owner. With a script outside the repository, run the app against the simulators at 1280 x 800 and save each page, and these states: a marker just set, loss, stale, disconnected, armed controls, no heartbeat, the override dialog, locked controls, armed bench, and the change dialog. Look at each one for cut, overlapping, or unreadable text. Send them to the owner. Do not commit them.
4. Run the same pages at 1368 x 912 and look for stretched gaps.
5. Time one snapshot through `window.apply` with each page open, before and after this plan, on the same machine. Report both numbers as information. It is not evidence for N-5.
6. Read every string on the Controls and Bench pages for an address, a path, "dBm", or "mW".
7. Read `git diff --cached` for the items in the "Public repository" section of `CLAUDE.md` before the final commit, including the font files.
8. Stop for owner review. Open a pull request only if the owner has asked for one.

### 6.4 Risks

| # | Risk | What limits it |
|---|---|---|
| K1 | 16 px is too small outdoors on a glossy screen | The owner accepted 16 px (O3). Whether it was looked at outdoors is not recorded. It stays open until M5 stage 1, and a look at the canvas on the ground station before wave 1 is still the cheapest check |
| K2 | A change of the view weakens a safety guard | Section 1.3, R2 reviews of S11 and S12, check I-7 |
| K3 | A page fits alone and not in the window | The contract run of `test_window.py` at the end of waves 3, 4, and 5 |
| K4 | Three plots redraw where there were two | Same data and redraw rule; step 5 of 6.3; N-5 is measured at M5 stage 1 |
| K5 | The display scale of the target gives less than 1280 x 800 logical px | Gap G4 stays open. It is not new |
| K6 | The theme mixes with the desktop's own style on Wayland | The app sets Fusion and its own palette, as today. Seen only at M5 stage 1 |

### 6.5 What this plan does not deliver

- Any observation on the target: readability, touch, display scale, and processor load stay open.
- New functions, apart from Mark Flicker on every page and the counts on the Preflight page.
- A thermal page. MT delivers it after its plan is revised.
- A light theme or a theme switch.
