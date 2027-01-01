"""Demo parts: the fake's names, a client that runs the helper in-process, and a fake air unit."""

from __future__ import annotations

import subprocess
from dataclasses import fields
from pathlib import Path

import pytest

from gcspanel.airunit.types import Connection, ReadFiles
from gcspanel.clock import FakeClock
from gcspanel.config import load_config
from gcspanel.control.readback import read_ground_state
from gcspanel.control.types import Action
from gcspanel.sim import ground
from gcspanel.sim.airunit import FakeAirUnit
from gcspanel.sim.demo import DemoParts, demo_parts


def test_demo_parts(tmp_path: Path, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("demo parts must not start a process")

    monkeypatch.setattr(subprocess, "run", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)
    cfg = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config
    parts = demo_parts(cfg, clock=fake_clock)

    assert [f.name for f in fields(DemoParts)] == ["cfg", "readers", "client", "transport"]
    assert isinstance(parts.transport, FakeAirUnit)
    result = parts.transport.run(ReadFiles())
    assert (result.connection, result.exit_status) == (Connection.CONNECTED, 0)
    pre = parts.cfg.preflight
    assert (pre.worker_service, pre.module, pre.driver, pre.power_param, pre.interface_glob) == (
        ground.WORKER_SERVICE,
        ground.MODULE,
        ground.DRIVER,
        ground.POWER_PARAM,
        ground.INTERFACE_GLOB,
    )
    assert parts.cfg.controls == cfg.controls and parts.cfg.validation == cfg.validation

    before = read_ground_state(parts.cfg, parts.readers, fake_clock)
    assert (before.service, before.adapters, before.power_index) == ("active", 1, 1)
    reply = parts.client.call(Action.LINK_STOP)
    assert (reply.ok, reply.code) == (True, "OK")
    after = read_ground_state(parts.cfg, parts.readers, fake_clock)
    assert after.service == "inactive"
