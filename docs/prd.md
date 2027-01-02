# GCS Panel: product requirements

Status: accepted by the owner, 2026-12-27 (license and recommendations; see section 10). Revised after independent review R-01 to R-15 (`docs/reviews/2026-12-27-plan-review.md`) and for the owner's change of sequence (hardware validation last). No code exists yet.

## Bottom line

GCS Panel is a touch-first desktop panel for a Surface Pro 6 ground control station. It runs beside QGroundControl (QGC) and covers what QGC does not: WFB-ng link health, raw MAVLink inspection, and the small set of routine link operations now done at the command line. The first release (M1) is a read-only link monitor whose job is to find the cause of an occasional bench video flicker. Controls that can affect the link arrive only in M3 and M4, behind an armed-state interlock and a root helper with a fixed command list. The aircraft is not operational during the build, so M1 to M4 are built and accepted against simulators only. All hardware validation happens in one final milestone (M5) before a release candidate is cut, and link-affecting controls stay locked until their validation stage passes. The owner's mockup shows M1 through M4 on one screen; this document assigns each region to its milestone.

Sources: the owner's handoff and mockup (private, not in this repository; the handoff is the authority where documents differ) and `docs/research/2026-12-27-findings.md`.

Evidence tags: **[CONFIRMED]** observed on the owner's hardware, **[SOURCE]** read in upstream source, **[PROPOSED]** design recommendation not yet approved.

## 1. Problem

| # | Problem |
|---|---|
| P1 | An occasional video flicker on the bench has no known cause. The only link data is `wfb-cli gs`, which has no history, no markers, and no export. |
| P2 | Routine link work is command-line only on a tablet: service status, adapter mode and channel, driver check, driver reload, power changes. |
| P3 | QGC shows decoded vehicle state but not raw MAVLink rates, sequence gaps, or the WFB-ng injected `RADIO_STATUS`. |
| P4 | Ground power is set by editing a modprobe file and reloading the driver. There is no runtime control and no guard against changing it with the vehicle armed. |
| P5 | Air-unit changes are manual `ssh` and `sed` edits with a manual read-back. |

P1, P2, P4, and P5 are stated by the owner (handoff and runbook).

## 2. Users and operating context

- One operator (the owner), who is also the pilot. In flight the pilot's hands are on the RC transmitter, so the panel must be readable at a glance and must not need interaction.
- Surface Pro 6, touch only in the field, outdoors, glossy screen. Kubuntu 26.04, Plasma 6.6 on Wayland [SOURCE: Kubuntu release notes].
- QGC owns the map, the mission, parameters, and (normally) the video. The panel shares the screen with it; the arrangement is an open question (Q5).
- RC control is a separate radio link. The panel never touches it.

## 3. Goals and non-goals

### Goals

1. Show link health with history, so a flicker can be attributed to the radio link, to a weak link that FEC is covering, or to something downstream of the link.
2. Record every session so an event can be examined afterward.
3. Replace the read-only command-line checks with one preflight page.
4. Later: inspect raw MAVLink (M2), perform a fixed set of ground link operations safely (M3), and manage the air unit's bench configuration over Ethernet (M4).
5. Reach a release candidate through one staged hardware validation (M5) of everything built before it.
6. Record the air unit's temperatures beside link health in one file per run (MT), so that a telemetry dropout can be set against heat, supply voltage, and radio state.

### Non-goals

- No map, mission planning, parameter editing, arming, or flight commands.
- No MAVLink transmission of any kind. The panel only listens.
- No change to the RC link, to the air unit's RC channel monitoring setting, or to key files.
- No advice on radio operating rules in the UI.
- No channel other than the allowlisted one and no flight power preset until the owner decides.
- No embedded video before the release candidate (it is M6 scope).

## 4. Mockup mapping

The mockup is the visual target. It combines four milestones, so each region ships when its backing feature exists. A control with no backing feature is omitted, not shown disabled.

| Mockup region | Milestone | Notes |
|---|---|---|
| Toolbar: Pause, Mark Flicker, Export, 1/5/15 min window | M1 | Pause freezes the plots only; recording continues. |
| Toolbar: Settings | M1 | Read-only view of the configuration in M1 (F-121). |
| Status strip: WFB-ng state, channel, frequency, bandwidth, video bitrate, SNR, UTC clock | M1 | |
| Status strip: DISARMED | M2 | Needs the MAVLink copy. Absent in M1. |
| RSSI tile, bar meter, and plot | M1 | Per antenna (D1). The bar meter range comes from configuration. |
| Packet loss tile and plot, flicker marker on a shared time axis | M1 | |
| MAVLink Inspector | M2 | |
| Transmit Power: Ground TX | M3 | Interlocked. |
| Transmit Power: Air VTX, Ethernet state, Apply | M4 | Bench page only. |
| Footer: REC, elapsed, host, "updated N s ago" | M1 | |

### 4.1 Differences between the mockup and the requirements

These need an owner decision (Q2). The recommendation is stated in each row.

| # | Mockup | Requirement or finding | Recommendation |
|---|---|---|---|
| D1 | One RSSI trace | The adapter reports per antenna, and WFB-ng can report several entries per antenna [SOURCE] | One trace per antenna; the tile shows the best antenna and lists the others. |
| D2 | No FEC-recovered count, session FEC values, MCS, or per-stream state | Required for M1 | Add an FEC-recovered trace (secondary axis) and a per-stream row (video, mavlink, tunnel) under the status strip. 2027-01-01 (plan ui-signal O1): the per-stream state is shown on the Link page only; the status line on every page shows the primary stream. |
| D3 | Healthy case only | Stale and no-signal presentation is required | Use the states in 6.2. |
| D4 | Series distinguished by color alone | State must not be signaled by color alone | Different line styles and direct labels; state indicators carry text and an icon shape. |
| D5 | Spin boxes with small arrows; small text | 48 px touch targets | Preset buttons and large steppers; no free-text entry on power controls. |
| D6 | One Transmit Power panel with one Apply for ground and air | Ground power is a field action behind the interlock (M3). Air power is a bench action over Ethernet with props off (M4). | Two controls on two pages, each with its own apply and read-back. |
| D7 | Transmit Power shows the requested value | Display the state read from the system | The read-back value is the primary number; the requested value is transient. |
| D8 | Inspector is a time-ordered log | M2 needs rates, latest values, sequence gaps, filter, pause | Default view is one row per message type per source; the time-ordered log is a second view. |
| D9 | Loss axis is linear 0 to 20 % | Post-FEC loss of 0.1 % matters and is invisible at that scale | Auto-range with a floor of 0 to 2 %, and a toggle to a fixed scale. |
| D10 | No preflight page | Required for M1 | Two pages in M1: Link and Preflight, switched by a large tab bar. |

## 5. Rules

These come from the owner's handoff unchanged and bind every milestone.

| ID | Rule |
|---|---|
| R1 | The GUI never runs as root. Privileged actions go through one root-owned helper with a fixed command list, which validates again. |
| R2 | Interlock: block link-affecting controls when the vehicle is armed or its state is unknown (no vehicle heartbeat for 5 s). |
| R3 | Recovery override: press-and-hold, logged, never offered while the last known state is armed. |
| R4 | Read back every change. Display the state read from the system. |
| R5 | No secrets in the repository, logs, fixtures, or screenshots. The repository is public; see `CLAUDE.md`. |
| R6 | Values older than 3 s are marked stale. |
| R7 | The core package is Qt-free and testable without hardware. |
| R8 | Do not claim hardware behavior that was not observed. |
| R9 | The channel allowlist has one entry (165). |

## 6. Functional requirements

Priority uses MoSCoW: M (must), S (should), C (could).

### 6.1 M1: read-only link monitor

| ID | Requirement | Pri |
|---|---|---|
| F-101 | Connect to the WFB-ng JSON statistics API (default TCP `127.0.0.1:8103`), reconnect without user action within 5 s, and accept lines of at least 64 kB. | M |
| F-102 | Parse `settings`, `rx`, and `tx` records. Ignore unknown record types and unknown keys; treat missing keys as "no value". Accept both the 25.01 and 26.11 counter sets. | M |
| F-103 | Discover streams from record ids; do not hard-code the list. One stream is the primary stream (default `video rx`, configurable). | M |
| F-104 | Compute per stream and per interval the metrics in section 7. | M |
| F-105 | Show a state per stream using 6.2. The status strip shows the state of the primary stream. | M |
| F-106 | Show RSSI and SNR (min, average, max) per antenna, plus frequency, MCS, bandwidth, and session FEC type, k, and n, using the antenna rules in 6.4. | M |
| F-107 | Rolling plots: RSSI, and loss before and after FEC, on one synchronized time axis. Window 1, 5 (default), or 15 minutes. A missing interval draws a gap, not an interpolated line. 2027-01-01 (plan ui-signal): the Link page shows three stacked plots on one time axis: RSSI, packet loss before and after FEC, and FEC recovered. | M |
| F-108 | Mark Flicker: one press writes a timestamped, numbered marker to the log and draws it on every plot. 2027-01-01 (plan ui-signal O6): the Mark Flicker button is in the navigation bar on every page, and the note prompt appears on every page. | M |
| F-109 | Pause: freeze the plots for inspection. Recording and state indicators continue. | S |
| F-110 | Session log: one JSONL file per session holding raw `rx` and `tx` records, connection events, and markers. Starts automatically; the footer shows REC and elapsed time. | M |
| F-111 | The `settings` record is stored through an allowlist: only named keys are kept (WFB-ng version, log interval, channel, region, per-stream FEC values). Every other value is replaced by its type name. | M |
| F-112 | Export: CSV of derived metrics and markers for the current or a chosen session. | M |
| F-113 | Preflight page, read-only, per 6.3. Each check reports PASS, WARN, FAIL, or UNKNOWN and the time it last ran. A check that cannot run reports UNKNOWN. Checks re-run on a configured interval while the page is visible; a result older than the stale threshold is shown as stale, not as PASS. | M |
| F-114 | Expected values (kernel, service names, driver, channel, ports, thresholds) come from a TOML configuration file. Site-specific values live in a local file that is not tracked. | M |
| F-115 | CLI with the same core functions: `gcspanel monitor`, `gcspanel preflight`, `gcspanel sim`, `gcspanel export`. | M |
| F-116 | Simulator serving the 26.11 record format with scenarios: clean, FEC recovering, loss after FEC, no signal, server restart, malformed and partial lines. It binds to loopback only, defaults to a port other than the WFB-ng ports, and refuses to bind 8003 or 8103. | M |
| F-117 | Status strip and footer per the mockup: link state, channel, frequency, bandwidth, video bitrate, SNR, UTC clock, host, and time since the last record. | M |
| F-118 | Tile summaries: current, min, max, and average over the window; peak loss before and after FEC. | S |
| F-119 | Marker note: optional short label chosen from preset buttons after a press (no keyboard). | C |
| F-120 | M1 changes no system state and needs no root access. It runs no subprocess outside a fixed list of read-only commands, writes only under its data directory, and opens no listening socket (the simulator is the one exception and is a separate command). | M |
| F-121 | Settings view: read-only display of the active configuration and its file paths. It also shows the validation status of the build (F-501). | S |
| F-122 | A small CI suite runs on every pull request, as specified in `docs/build-plan.md` section 5.4. | M |

### 6.2 Stream state

Age is measured from the local monotonic time at which a record was received, never from the record's own timestamp. State is re-evaluated at least four times per second. The stale threshold is `stale_after_s` in configuration (default 3.0).

Receive streams, first match wins. Every state shows text and an icon, not color alone.

| State | Condition | Values shown |
|---|---|---|
| DISCONNECTED | No TCP connection to the statistics API | None |
| STALE | Connected; no record for this stream for longer than the threshold | Last values dimmed, with their age |
| NO SIGNAL | `all` = 0 for the interval | Loss shown as no value, never 0 % |
| NO SESSION | Packets arriving; `session` is null | No loss values |
| ERRORS | `dec_err + bad` > 0 and `out` = 0 | Error count |
| NO OUTPUT | `all` > 0 and `out` = 0 | No loss values |
| LOSS | Loss after FEC > 0 | All |
| FEC ACTIVE | Loss after FEC = 0 and (FEC recovered > 0 or loss before FEC > 0) | All |
| OK | `out` > 0 and loss after FEC is computed and equals 0 | All |
| UNKNOWN | Anything else, including a record missing `all` | Whatever was parsed |

OK is a positive condition. Absence of evidence is UNKNOWN.

Transmit streams use a shorter table: DISCONNECTED and STALE as above; DROPPING when `dropped` > 0; IDLE when `injected` = 0; OK when `injected` > 0 and `dropped` = 0; UNKNOWN otherwise.

DISCONNECTED and STALE both satisfy the acceptance requirement that a lost source is visible within 3 s: in both, live values are no longer presented as live. Whether a low-rate stream such as the tunnel legitimately reports `all` = 0 while idle is unverified (gap G15), so only the primary stream drives the status strip.

### 6.3 Preflight checks (M1)

| Check | Pass condition | Read from |
|---|---|---|
| Kernel | Matches the configured release | `uname` |
| Worker service | `wifibroadcast@gs` active | `systemctl is-active` |
| Both services | Parent and worker enabled | `systemctl is-enabled` |
| Adapter | Exactly one `wlx*` interface bound to the configured driver | `/sys/class/net/*/device/driver` |
| NetworkManager | Adapter is unmanaged | `nmcli` (UNKNOWN if absent) |
| Mode and channel | Monitor, configured channel | `iw dev <if> info` |
| Ground power index | Show value; WARN if 0 | Module parameter in sysfs |
| Statistics API | A record received within 3 s | Client |
| WFB-ng version | Show value; WARN if it differs from the configured one | `settings` record |
| Battery and disk | Show values; WARN below configured thresholds | `/sys/class/power_supply`, `statvfs` |
| Sleep setting | Show whether automatic suspend is enabled; WARN if it is | Desktop power settings (UNKNOWN if unreadable) |
| Antennas | Manual tick box; resets each session; logged | Operator |

These reads are expected to work without root [PROPOSED; observed in M5 stage 1].

### 6.4 Antenna data

Rules follow the upstream source reading in the research file [SOURCE].

- A series is keyed on `(stream id, ant, freq, mcs, bw)`.
- The antenna id is decoded as adapter index `(ant >> 8) & 0xff` and antenna index `ant & 0xff`. The upper 32 bits (a remote receiver address) are expected to be 0 and are shown if not.
- The display groups by `(adapter index, antenna index)` for the primary stream. If one antenna has several entries in an interval, the entry with the highest `pkt_recv` is used.
- Best antenna is the highest `rssi_avg` among entries with `pkt_recv` > 0.
- An empty `rx_ant_stats` list gives no value and a plot gap.
- SNR 0 means "not reported" and is excluded from averages. Window averages of RSSI and SNR are computed in the linear domain.
- Frequency and bandwidth in the status strip come from received-packet statistics; the channel comes from the `settings` record. A mismatch between them is shown as a warning.

### 6.5 M2: telemetry

| ID | Requirement | Pri |
|---|---|---|
| F-201 | Listen on a loopback UDP port (default 14551) for the one-way MAVLink copy. Parse several frames per datagram. | M |
| F-202 | Inspector: one row per message type per `(sysid, compid)` with latest field values and rate. Filter and pause. | M |
| F-203 | Time-ordered log view of recent messages. | S |
| F-204 | Sequence gaps per `(sysid, compid)`, labeled as MAVLink gaps, separate from WFB-ng loss. The injected `RADIO_STATUS` source (default system 3, component 68) is excluded from vehicle gap counts. | M |
| F-205 | Armed state from the vehicle `HEARTBEAT` (`base_mode & 128`), with a third state UNKNOWN after 5 s without a heartbeat. The last known state and its time are saved to disk. | M |
| F-206 | Decode the injected `RADIO_STATUS` with its WFB-ng meanings (`remnoise` is a flag field, not noise). | S |
| F-207 | MAVLink traffic added to the session log. Position fields are a privacy concern for any log that leaves the machine (see `CLAUDE.md`). | M |
| F-208 | The panel never sends MAVLink. | M |

| F-209 | MAVLink simulator: sends heartbeats (disarmed, armed, silent), several frames per datagram, sequence gaps, and the injected `RADIO_STATUS`, with synthetic position values. | M |

Built and accepted against the simulator. Hardware check in M5 stage 2: the owner adds the mirror line to the WFB-ng configuration and QGC still works.

### 6.6 M3: ground controls

| ID | Requirement | Pri |
|---|---|---|
| F-301 | Root helper with a fixed command list: `link-start`, `link-stop`, `link-restart`, `set-power <index>`, `reload-driver`. Installed root-owned outside any user-writable path. | M |
| F-302 | The helper takes no interface, unit, module, or path argument. It finds the single adapter itself and refuses if there is not exactly one. The power index override is module-global, so it applies to every adapter using that driver. (2027-01-01, owner: `reload-driver` refuses when there is more than one adapter and requires exactly one after the reload; `link-stop` needs none.) | M |
| F-303 | The helper validates the power index against a root-owned allowlist file, shipped with the bench index only. It rejects 0 and anything outside 1 to 63. | M |
| F-304 | Interlock per R2 on every link-affecting control, with the reason shown, following the matrix below. | M |
| F-305 | Recovery override per R3 and the rules below. | M |
| F-306 | Ground power is labeled "index", never dBm or mW. It is applied at runtime and not persisted. | M |
| F-307 | Read-back after every action from the system (service state, module parameter, `iw`). The read-back is what is displayed. | M |
| F-308 | Launch QGC and the video viewer. Refuse to start a second consumer of the video port. | S |
| F-309 | Action log: every helper call, its arguments, result, and read-back. | M |
| F-310 | A written proposal (not applied without approval) for a firewall rule limiting the WFB-ng statistics ports to loopback. They listen on all interfaces without authentication [SOURCE]. | S |

Interlock matrix [PROPOSED; owner to confirm, Q6]:

| Command | Disarmed, heartbeat current | Armed | Unknown, last known disarmed or never seen | Unknown, last known armed |
|---|---|---|---|---|
| `link-start`, `link-restart`, `reload-driver` | Allowed | Blocked | Override only | Blocked |
| `link-stop` | Allowed | Blocked | Blocked | Blocked |
| `set-power` | Allowed | Blocked | Blocked | Blocked |

Override rules [PROPOSED]:

- One action per press-and-hold. The operator confirms "vehicle is disarmed, props clear" each time.
- The dialog shows the last known state and its age (for example "last heartbeat: DISARMED, 14 min ago").
- Last known ARMED persists across application restarts until a DISARMED heartbeat is seen.
- Every use is logged.
- (2027-01-01, owner) A missing last-known file beside an existing marker file loads as ARMED, so the override is not offered; both files are removed by hand to clear it.

Known limitation: arming happens over the separate RC link, so a last-known DISARMED state can be out of date when the telemetry link is down. The override therefore depends on the operator's confirmation. The helper cannot see armed state, so the interlock is enforced in the unprivileged application only; the helper enforces the command list, the allowlist, and the adapter check.

| F-311 | The helper has a test backend: the system commands it would run are replaced by a recorded fake, so every command, refusal, and read-back path is tested without root and without hardware. | M |
| F-312 | Ground controls are locked by default (F-501). | M |

Built and accepted against the simulator and the fake backend. The runtime power command has never been run on the target hardware (gap G7); it is tagged [SOURCE] until M5 stage 3.

### 6.7 M4: air unit bench page

| ID | Requirement | Pri |
|---|---|---|
| F-401 | Reach the air unit over Ethernet by SSH with key authentication and a pinned host key. The address, key location, and host key come from local configuration. The panel stores no password. | M |
| F-402 | Remote operations are a fixed list: read two configuration files, write one allowlisted key by a templated edit, restart or reboot by one fixed command, restore the panel's own backup. (2027-01-01, owner: restore is refused when the backup holds a channel or power value outside the allowlists.) | M |
| F-403 | Display values from an allowlist of keys. The reader never returns key material. | M |
| F-404 | Change transmit power index and channel (allowlist only) with backup, apply, read-back, and verify. Verify is a re-read of the file plus the link parameter observed on the ground side. | M |
| F-405 | Never write the RC channel monitoring setting, never overwrite factory backups, never read or move key files. | M |
| F-406 | Available only on the bench: the operator confirms props off, and the page is blocked if a vehicle heartbeat reports ARMED. A bench air unit with no flight controller has no heartbeat, so UNKNOWN is permitted here with the confirmation. (2027-01-01, owner: also blocked while there is no heartbeat and the last known state is ARMED, or when telemetry is disabled; with no heartbeat and a last known state of DISARMED or never seen, changes need the propellers-off confirmation.) | M |

| F-407 | Tested against a fake air unit: an SSH server in a container or a fake transport holding copies of the two configuration files in synthetic form. | M |
| F-408 | The bench page is locked by default (F-501). | M |

Built and accepted against the fake air unit. Hardware check in M5 stage 4, owner present, props off.

### 6.8 M5: hardware validation and release candidate

| ID | Requirement | Pri |
|---|---|---|
| F-501 | Validation lock: each link-affecting feature group (ground controls, air unit page) is disabled in the tracked default configuration and is enabled only by a local configuration entry that names the validation stage it passed. A locked feature is not shown as a usable control. | M |
| F-502 | The Settings view states, per feature group, "tested against simulator" or the date its hardware stage passed. | M |
| F-503 | Staged validation protocol with an operator sheet and a log per stage, in the order given in `docs/build-plan.md` section 6. A failed step is a finding to fix at the desk, then the stage is rerun. | M |
| F-504 | A release candidate is tagged only after every stage has passed and its log is saved. | M |

Until M5, every statement about behavior on the target hardware is tagged [SOURCE] or [PROPOSED], and software acceptance is reported as "tested against simulator".

### 6.9 M6: after the release candidate

Embedded video, a second (thermal) stream, and installer scripts. Owner decision required before any of it is planned.

### 6.10 MT: air-unit temperature log

Requirements [PROPOSED]. MT is built before M5 stage 2 and is accepted against the simulator only (`docs/mt-acceptance.md`). Its points OP1 (the panel reads the temperature page over the radio link, one small read every 2 s, also while armed, only when the address is set locally) and OP2 (overlay of saved runs is deferred with the thermal tests) are decided by the owner; see `docs/decisions.md`.

| ID | Requirement | Pri |
|---|---|---|
| F-T01 | Read the air unit's processor temperature from the MAVLink copy that M2 already receives, if the forwarder sends it: `RAW_IMU.temperature` (degrees C times 100) from the air unit's source. Keep it separate from the flight controller's own `RAW_IMU`, by system and component id. Never merge the two | S |
| F-T02 | Read the temperature page: processor and radio temperature in degrees C. Read-only, one request at a time, bounded in time and size, and only when its address is set in local configuration | M |
| F-T03 | Sample at a configured interval of 1 s or slower. A value older than a configured age is recorded as blank, never as zero and never as the last value | M |
| F-T04 | One CSV file per run, written as it happens and flushed per row, with: time; seconds since power-on and how that was determined; temperatures and their source; heartbeat age and count for the flight controller, message age and count for the air unit, and the age of the page answer, separately; WFB-ng state, packets, loss before and after FEC, RSSI, SNR; the flight controller's 5 V rail and the battery voltage when reported; armed state | M |
| F-T05 | A run has an explicit start and stop, from the GUI and from the CLI. A run stops by itself at a configured maximum length. A label is optional and given on the command line only | M |
| F-T06 | Mark dropouts: detect them from the heartbeat age, write them in the CSV, and draw them on the same time axis as the temperature | M |
| F-T07 | Live plot of temperature against time with a linked plot of link health | M |
| F-T08 | Overlay of saved runs. Deferred with the thermal tests (OP2) | - |
| F-T09 | Per run: peak temperature, temperature at the first dropout, number and total length of dropouts, lowest 5 V reading, and flight-controller restarts | M |
| F-T11 | Simulator: a temperature rise, a rise followed by dropouts, a supply sag with a flight-controller restart, and a temperature page | M |
| F-T12 | Monitoring only: no MAVLink transmit, no subprocess, no change of any setting, no warning limit. The one connection is the read of F-T02. In demo mode there is none | M |
| F-T14 | Stale display: a sample older than 3 s is shown as stale (rule 5) | M |
| F-T15 | Buffers are bounded: live history by the plot window, a run in memory by the maximum run length | M |

#### What a run can show

A reading aid, [PROPOSED]. It is why the columns in F-T04 exist.

|---|---|
| WFB-ng packets continue and the temperature page answers; flight-controller heartbeats and air-unit messages stop; 5 V steady until then | The telemetry path on the air unit (forwarder or serial link) |
| WFB-ng packets and the page stop as well | The air unit's radio or processor: heat or power |
| The 5 V reading sags first, or the flight controller's boot time restarts | The supply |

Limits: the MAVLink temperature rides on flight-controller traffic (Ref T-B item 3) and goes blank with it. The page keeps answering during such a dropout, but not when the radio link itself is down; nothing records the temperature then.



## 7. Derived metrics

Per stream, per interval, from the first element of each `packets` pair.

| Metric | Formula | No value when |
|---|---|---|
| Loss before FEC | `frags_lost / frags` | `frags` = 0 or key absent |
| Loss after FEC | `lost / (out + lost)` | `out + lost` = 0 |
| FEC recovered | `fec_rec` | Key absent |
| Decrypt or format errors | `dec_err + bad` | Both absent |
| Output bitrate | `out_bytes * 8 / interval_seconds` | Never; see interval |

Interval: the first element of each pair covers one WFB-ng `log_interval`. The interval is read from the `settings` record; if absent, the configured default of 1000 ms is used and flagged as assumed. Record timestamps are used only to detect gaps: a delta above 1.5 intervals draws a plot gap. A missing first delta or a backward timestamp cannot change a rate.

From upstream source at `release-26.11` [SOURCE]:

- `frags` is the number of fragments expected (data plus FEC), not the number received. Received is `frags - frags_lost`.
- `frags` is counted one block late, so loss before FEC can lag the other counters within an interval.
- `lost` counts data packets only, and only when later packets arrive. A dead link reports `lost` = 0.
- WFB-ng 25.01 has no `frags` or `frags_lost`; loss before FEC is then unavailable, not zero.
- The server drops records to a slow client instead of buffering them.
- Totals reset on service restart. Rates use only the per-interval element, so a reset cannot produce a negative rate.

## 8. Non-functional requirements

| ID | Requirement |
|---|---|
| N-1 | Touch targets at least 48 logical px. No hover, right-click, or keyboard needed for any M1 function. |
| N-2 | High-contrast theme for outdoor use. State is never signaled by color alone. 2027-01-01 (plan ui-signal O3): body text is 16 px and the smallest text 14 px, in the bundled JetBrains Mono font. |
| N-3 | The UI thread never blocks on a socket, a subprocess, or a file write. |
| N-4 | Memory: over a 60-minute run of the GUI and core at real rate, resident memory after a 10-minute warm-up grows by less than 1 MB per hour [PROPOSED threshold]. Plot and inspector buffers are bounded. |
| N-5 | CPU: under 5 % of one core at steady state in M1 on the target machine [PROPOSED threshold], measured at integration and in the owner's check. Plots redraw at the record rate, not faster. |
| N-6 | The core test suite passes with PySide6 not installed. |
| N-7 | Parsing takes bytes and time as parameters, so tests are repeatable. |
| N-8 | Session logs are written under the user's data directory, are append-only during a session, and survive an application crash up to the last flushed record. |
| N-9 | Timestamps are stored as UTC epoch seconds and displayed in UTC. |
| N-10 | The layout is usable at a stated minimum logical window size (Q5). A GUI test asserts no clipping at that size. |

## 9. Stack and constraints

| Item | Choice | Reason |
|---|---|---|
| Language | Python 3.12, `uv`-managed | Ubuntu 26.04 ships Python 3.14 as `python3` [SOURCE]. The system interpreter is not changed. |
| GUI | `PySide6-Essentials` pinned to 6.12.x, Qt Widgets | 6.12 is the current Qt LTS. Open-source patch wheels are expected to stop early; the pin is then frozen. |
| Plots | pyqtgraph behind a thin adapter | MIT, fits Qt Widgets. Qt Charts is deprecated; Qt Graphs is Quick-centric. Compatibility with PySide6 6.12 is unverified and is checked first. |
| MAVLink (M2) | pymavlink as a parser only | LGPL-3, used unmodified as a normal dependency. |
| Privilege (M3) | One root-owned helper. Launch method undecided: `pkexec` with a polkit action, or a sudoers rule on the single helper path [PROPOSED] | Chosen after checking what the target system provides (G10). |
| Install | Git checkout, `uv sync --locked`, `.desktop` launcher | One machine; the lockfile keeps it reproducible. |
| WFB-ng | Socket only | Owner's instruction: its code is not copied or imported without an owner decision. |
| License | GPL-3.0 | Owner's decision, 2026-12-27. |

## 10. Owner decisions

Owner answers, 2026-12-27: Q1 confirmed, GPL-3.0 is intended. Q2 to Q8 and Q11 accepted as recommended. Q9, Q10, and Q12 stay open; none blocks the build.

The table is kept as the record of what was asked.

| # | Question | Recommended | Blocks |
|---|---|---|---|
| Q1 | The repository is public (owner, 2026-12-27) and carries a GPL-3.0 `LICENSE`. The earlier default was proprietary. Is GPL-3.0 the intended license? | Confirm, or replace the file before code lands | First code commit |
| Q2 | Accept the mockup differences D1 to D10 as recommended? | Yes | M1 GUI slices |
| Q3 | Two pages in M1 (Link, Preflight), with Telemetry, Controls, and Bench pages added by later milestones? | Yes | M1 GUI slices |
| Q4 | May the panel inhibit display sleep while a session records? It is a user-level request, but it is a system state change, which M1 otherwise excludes. | Not in M1; the preflight page shows the sleep setting | No |
| Q5 | How does the panel share the screen with QGC: split, second virtual desktop, or full screen? This sets the minimum window size (N-10). | Full screen on its own virtual desktop | M1 GUI slices |
| Q6 | Accept the M3 interlock matrix, override rules, and the stated limitation that the helper cannot enforce the interlock? | Yes; alternatively require an interactive authorization prompt per helper call | M3 |
| Q7 | In "unplugging the source shows STALE within 3 s", is the source the air unit, the USB adapter, or the statistics socket? | Treat all three as cases, as in 6.2 | No |
| Q8 | Accept pymavlink (LGPL-3) as an M2 dependency? | Yes | M2 |
| Q9 | Live capture and installed package version. The ground station alone can produce a useful partial capture (the `settings` record, transmit records, and no-signal receive records) without the aircraft. | Optional before M5; required at M5 stage 0 | No |
| Q11 | Accept the validation lock (F-501): controls built in M3 and M4 stay disabled until their M5 stage passes? | Yes | M3 |
| Q12 | Is the ground station itself available during the build for checks that need no aircraft (touch behavior, preflight reads, partial capture)? | Not assumed. If it is, an optional early check is listed in the build plan, section 6.6 | No |
| Q10 | Earlier open decisions: missing routine commands, flight power index, operating rules, GCS-loss failsafe. | Unchanged | As previously stated |

## 11. Acceptance

M1 acceptance is the owner's eight-item checklist, restated with planned evidence in `docs/build-plan.md` section 5.3. Six items are software checks and close M1. The two owner checks on the ground station move to M5 stage 1 and do not hold up M2.

## 12. What M1 should answer

| At a flicker marker | Points to |
|---|---|
| Loss after FEC rises | Radio link |
| Only FEC recovered or loss before FEC rises | Weak link, FEC coping |
| No link change | Decoder, display, or camera cable |

Statistics arrive once per second per stream, and the streams are not synchronized with each other, so a marker matches to about one second. A disturbance shorter than that may leave no trace; "no link change" is a result, not a proof.
