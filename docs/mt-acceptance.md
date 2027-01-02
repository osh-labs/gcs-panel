# MT acceptance

Accepted against the simulator only; the hardware check is part of M5 stage 2.

Plan: `docs/plans/mt-thermal/PLAN.md` section 6.3. No thermal test is part of the acceptance.

| # | Item | Evidence | Result | SHA |
|---|---|---|---|---|
| AT1 | One row per interval, every column present, missing data blank | S5, S7 tests | | |
| AT2 | Air-unit and flight-controller temperatures never merged; page and MAVLink values in separate columns | S4, S7 tests | | |
| AT3 | Dropouts detected within one sample of the threshold, written, and drawn on both plots | S4, S7, S8, S13 tests | | |
| AT4 | Peak and temperature at first dropout equal hand-computed values | S5 tests | | |
| AT5 | The temperature page is read without holding up the engine, and only when its address is set | S6, S12 tests | | |
| AT6 | No state change: rule tests pass with one new write entry and one confined network client; no MAVLink send, bind, or process added | S1 tests | | |
| AT7 | Core suite passes without PySide6 | Final integration, `core` group | | |
| AT8 | End to end through the GUI against the simulators | S13 test | | |
| AT9 | Bounded buffers | S7 tests | | |
