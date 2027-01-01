"""The parts of demo mode (O15): the ground controls run against `FakeGroundSystem`.

Demo mode lets the owner review the controls before stage 3 validation. Nothing here can start a
process: the helper client's launcher runs the root helper's `main` in this process, against the
fake's backend. The configuration is the given one with the fake's names, so the read-back reads
the fake through the same code that reads the real system.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from gcspanel.airunit.types import Transport
from gcspanel.clock import Clock
from gcspanel.config import Config
from gcspanel.control import helper
from gcspanel.control.client import HelperClient
from gcspanel.sim.ground import (
    DRIVER,
    INTERFACE_GLOB,
    MODULE,
    POWER_PARAM,
    WORKER_SERVICE,
    FakeGroundSystem,
)
from gcspanel.system.readers import Readers


@dataclass(frozen=True)
class DemoParts:
    cfg: Config  # the given configuration with the fake's names
    readers: Readers
    client: HelperClient
    transport: Transport | None  # the air unit bench (S20) adds one; None here


def demo_parts(cfg: Config, *, clock: Clock) -> DemoParts:
    """A fresh simulated ground system, and the configuration, readers, and client that use it."""
    system = FakeGroundSystem(clock=clock)
    demo_cfg = replace(
        cfg,
        preflight=replace(
            cfg.preflight,
            worker_service=WORKER_SERVICE,
            module=MODULE,
            driver=DRIVER,
            power_param=POWER_PARAM,
            interface_glob=INTERFACE_GLOB,
        ),
    )
    client = HelperClient(
        cfg.controls.launch,
        launcher=system.launcher(helper.main),
        timeout_s=cfg.controls.helper_timeout_s,
    )
    return DemoParts(cfg=demo_cfg, readers=system.readers, client=client, transport=None)
