# MT acceptance

Accepted against the simulator only; the hardware check is part of M5 stage 2.

Plan: `docs/plans/mt-thermal/PLAN.md` section 6.3. No thermal test is part of the acceptance.

| # | Item | Evidence | Result | SHA |
|---|---|---|---|---|
| AT1 | One row per interval, every column present, missing data blank | S5, S7 tests | Pass: full suite, `gui` and `core` groups | e7a0ab2 |
| AT2 | Air-unit and flight-controller temperatures never merged; page and MAVLink values in separate columns | S4, S7 tests | Pass: full suite, `gui` and `core` groups | e7a0ab2 |
| AT3 | Dropouts detected within one sample of the threshold, written, and drawn on both plots | S4, S7, S8, S13 tests | Pass: full suite, `gui` and `core` groups | e7a0ab2 |
| AT4 | Peak and temperature at first dropout equal hand-computed values | S5 tests | Pass: full suite, `gui` and `core` groups | e7a0ab2 |
| AT5 | The temperature page is read without holding up the engine, and only when its address is set | S6, S12 tests | Pass: full suite, `gui` and `core` groups | e7a0ab2 |
| AT6 | No state change: rule tests pass with one new write entry and one confined network client; no MAVLink send, bind, or process added | S1 tests | Pass: full suite, `gui` and `core` groups | e7a0ab2 |
| AT7 | Core suite passes without PySide6 | Final integration, `core` group | Pass: `core` group (scan, lint, types, 2161 tests) in an environment without PySide6 | e7a0ab2 |
| AT8 | End to end through the GUI against the simulators | S13 test | Pass: full suite, `gui` and `core` groups | e7a0ab2 |
| AT9 | Bounded buffers | S7 tests | Pass: full suite, `gui` and `core` groups | e7a0ab2 |

## Final integration

Tested against simulator. Full suite at e7a0ab2, as the two CI jobs:

- `gui` group (types-gui, test-gui, 677 tests): pass, wall time 301 s. This is over the 3 minute budget of `docs/build-plan.md` 5.4 and at the 5 minute CI limit; reported to the owner.
- `core` group (scan, lint, types-core, test-core, 2161 tests) without PySide6: pass, wall time 38 s.

Manual loopback check, 127.0.0.1 only, with a temporary data directory and free ports for `wfb.port` and `mavlink.listen_port`: `sim wfb`, `sim temperature`, and `sim mavlink --scenario thermal_dropout`, then `thermal log --label check --duration 90` and `thermal stats --latest`.
Result: 92 samples over 90.2 s; 4 dropouts, 11.1 s in total; first dropout at 67.9 s with air temperature 63.00 C; peak air temperature 74.00 C; lowest 5 V 5.000 V; no flight controller restarts.
