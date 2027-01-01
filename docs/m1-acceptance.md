# M1 acceptance

Accepted against the simulator only; A7 and A8 close at M5 stage 1.

The items are those of `docs/build-plan.md` section 5.3. The integrator fills in Result and SHA in
final integration. A result line says "tested against simulator". An empty Result is not a pass.

| # | Acceptance item | Evidence | Result | SHA |
|---|---|---|---|---|
| A1 | All simulator scenarios have tests, including both counter traps | `tests/core/sim/test_scenarios.py`, `tests/core/sim/test_wfb_server.py`, `tests/core/wfb/test_model.py`, `tests/core/wfb/test_client.py`, `tests/core/test_engine.py` | Pass, tested against simulator | 1354b9c |
| A2 | Server restart: no crash, no negative rates, reconnect within 5 s | `tests/core/wfb/test_client.py`, `tests/core/wfb/test_model.py`, `tests/core/test_engine.py`, `tests/gui/test_app_e2e.py` | Pass, tested against simulator | 1354b9c |
| A3 | A lost source is visible within 3 s (plus one evaluation tick); zero-packet records show NO SIGNAL | `tests/core/test_monitor.py`, `tests/gui/shell/test_window.py`, `tests/gui/test_app_e2e.py` | Pass, tested against simulator | 1354b9c |
| A4 | 60-minute run, memory growth under the N-4 limit (1 MB per hour after a 10-minute warm-up) | Log of `tools/soak.py` in `docs/validation/`; the tool itself: `tests/gui/test_soak_tool.py` | PASS, tested against simulator: 0.069 MB per hour, limit below 1.0 | 0fbceea |
| A5 | Core suite passes without PySide6 | `tools/check.sh core` in an environment without the `gui` group; `tests/core/test_repo_rules.py` | Pass, tested against simulator: core group green, PySide6 not installed | 1354b9c |
| A6 | No state-changing code; no root needed | `tests/core/test_repo_rules.py`, `tests/gui/test_app_e2e.py` (the panel refuses root) | Pass, tested against simulator: rule tests green; the panel refuses root and runs as an unprivileged user | 1354b9c |
| A7 | Values agree with `wfb-cli gs` beside it: per-interval counters equal within one interval of alignment; RSSI within 1 dB | Owner check, `docs/validation/stage1-operator-sheet.md` step 3 | Open: owner check at M5 stage 1. Not tested against simulator | |
| A8 | 10-minute bench run with flicker markers recorded and exported | Owner check, `docs/validation/stage1-operator-sheet.md` step 9 | Open: owner check at M5 stage 1. Not tested against simulator | |

## Notes

- Full suite on 2026-12-30, tested against simulator: `tools/check.sh gui`, then `tools/check.sh core`
  in an environment without the `gui` group. Every stage passed (201 GUI tests, 738 core tests).
- A4 passed on the second run. Log: `docs/validation/m1-soak-2026-12-31.log`. The first run, at
  ab99260, failed at 1.364 MB per hour (`docs/validation/m1-soak-2026-12-30.log`). Most of that
  growth was plot history filling its buffer; the buffer is now reserved at start.
- The layout fix merged after 0fbceea was not part of the soak.
- The basis for accepting M1 is A1 to A6, which now all have a result. Acceptance is the owner's
  decision. A7 and A8 stay open until M5 stage 1 and do not hold up M2.
- A6 is observed again at M5 stage 1, on the ground station.
- The CPU figure in a soak log comes from the build container. It is not evidence for N-5, which is
  measured on the target machine.
