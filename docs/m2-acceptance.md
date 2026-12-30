# M2 acceptance

Accepted against the simulator only; hardware check at M5 stage 2.

The items are the requirements of `docs/prd.md` section 6.5. The integrator fills in Result and SHA
in final integration. A result line says "tested against simulator". An empty Result is not a pass.

| ID | Requirement | Evidence | Result | SHA |
|---|---|---|---|---|
| F-201 | Listen on a loopback UDP port; parse several frames per datagram | `tests/core/mavlink/test_listener.py`, `tests/core/mavlink/test_decoder.py`, `tests/core/test_engine_telemetry.py` | Pass, tested against simulator | 1354b9c |
| F-202 | Inspector: one row per message type and source, latest values, rate, filter, pause | `tests/core/mavlink/test_inspector.py`, `tests/gui/pages/test_telemetry.py`, `tests/gui/test_app_e2e_telemetry.py` | Pass, tested against simulator | 1354b9c |
| F-203 | Time-ordered log view of recent messages | `tests/core/mavlink/test_inspector.py`, `tests/gui/pages/test_telemetry.py`, `tests/gui/test_app_e2e_telemetry.py` | Pass, tested against simulator | 1354b9c |
| F-204 | Sequence gaps per source, labeled as MAVLink gaps; the injected radio source is kept apart | `tests/core/mavlink/test_inspector.py`, `tests/core/test_engine_telemetry.py`, `tests/gui/pages/test_telemetry.py`, `tests/gui/test_app_e2e_telemetry.py` | Pass, tested against simulator | 1354b9c |
| F-205 | ARMED, DISARMED, or UNKNOWN after 5 s without a heartbeat; the last known state is saved | `tests/core/mavlink/test_armed.py`, `tests/core/test_engine_telemetry.py`, `tests/gui/shell/test_window.py`, `tests/gui/test_app_e2e_telemetry.py` | Pass, tested against simulator | 1354b9c |
| F-206 | Injected `RADIO_STATUS` decoded with its WFB-ng meanings | `tests/core/mavlink/test_decoder.py`, `tests/gui/pages/test_telemetry.py`, `tests/gui/test_app_e2e_telemetry.py` | Pass, tested against simulator | 1354b9c |
| F-207 | MAVLink traffic in the session log, without position values by default | `tests/core/test_recorder.py`, `tests/core/test_engine_telemetry.py` | Pass, tested against simulator | 1354b9c |
| F-208 | The panel never sends MAVLink | `tests/core/test_repo_rules.py` | Pass, tested against simulator | 1354b9c |
| F-209 | MAVLink simulator with synthetic position values | `tests/core/sim/test_mavlink_sender.py`, `tests/core/test_cli.py` | Pass, tested against simulator | 1354b9c |

The results come from the full suite of 2026-12-30, described in `docs/m1-acceptance.md`.

## Memory with telemetry (N-4)

`tests/gui/test_app_e2e_telemetry.py` checks that the inspector rows and the message log stay within
`max_rows` and `log_ring` after 10 000 messages. For a measurement, add `--mavlink` to the soak
command in `docs/validation/README.md`. The tool then also starts the `disarmed` MAVLink simulator
on a free loopback port. The run is an error, not a pass, when the panel gets no heartbeat.

```
.venv/bin/python tools/soak.py --mavlink --minutes 60 --warmup 10 --out <out dir>/m2-soak.log
```

A shorter run shows that the tool works. It is not evidence for N-4, and its log says so.

Informational run of 2026-12-30 at 55150f2, tested against simulator: 15 minutes with a 5-minute
warm-up and `--mavlink`. The slope was 14.085 MB per hour, and the tool reports `RESULT: FAIL`. This
is not an acceptance threshold and not evidence for N-4. The history buffers hold 15 minutes, so
they were still filling for the whole run. The cause of the growth is not established. Log:
`docs/validation/m2-soak-2026-12-30.log`.

## Open items

These close at M5 stage 2 with `docs/validation/stage2-operator-sheet.md`.

| Gap | Open question | Assumption until then |
|---|---|---|
| G8 | Vehicle system and component ids, and the MAVLink stream rates | System 1, component 1; both configurable [PROPOSED] |
| G9 | pymavlink throughput on the target CPU | Adequate [PROPOSED]; not measured on the target |

The WFB-ng meanings of the injected `RADIO_STATUS` fields are [SOURCE], not observed on hardware.
