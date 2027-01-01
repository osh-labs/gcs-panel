"""Contract for every consumer of `gcspanel.mavlink.types`."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import FrozenInstanceError

import pytest

from gcspanel.mavlink.types import (
    ArmedState,
    ArmedView,
    InspectorRow,
    InspectorSnapshot,
    LastKnown,
    MavMessage,
    RadioStatusView,
    SourceStats,
    TelemetrySnapshot,
)


def test_armed_state_values() -> None:
    assert [state.value for state in ArmedState] == ["ARMED", "DISARMED", "UNKNOWN"]
    assert isinstance(ArmedState.ARMED, str)


def test_every_dataclass_takes_the_documented_fields() -> None:
    last_known = LastKnown(state=ArmedState.UNKNOWN, t_utc=None)
    assert last_known.store_error is False
    assert LastKnown(state=ArmedState.ARMED, t_utc=1.0, store_error=True).store_error is True
    armed = ArmedView(
        state=ArmedState.UNKNOWN,
        heartbeat_age_s=None,
        last_known=last_known,
        last_known_age_s=None,
    )
    message = MavMessage(
        t_mono=1.0,
        t_utc=2.0,
        sysid=1,
        compid=1,
        seq=0,
        msg_id=0,
        name="HEARTBEAT",
        fields={"base_mode": 0},
    )
    row = InspectorRow(
        sysid=1,
        compid=1,
        name="HEARTBEAT",
        msg_id=0,
        count=1,
        rate_hz=1.0,
        age_s=0.0,
        fields=message.fields,
    )
    source = SourceStats(
        sysid=1, compid=1, role="vehicle", received=1, gap_events=0, gap_messages=0
    )
    radio = RadioStatusView(
        rssi_dbm=-50,
        remrssi_dbm=None,
        noise_dbm=None,
        link_lost=False,
        link_jammed=False,
        rxerrors=0,
        fixed=0,
        age_s=0.0,
    )
    inspector = InspectorSnapshot(
        rows=(row,), sources=(source,), log=(message,), radio=radio, bad_bytes=0, dropped_rows=0
    )
    telemetry = TelemetrySnapshot(
        armed=armed, inspector=inspector, listener_ok=True, listener_detail="", datagrams=1
    )
    assert telemetry.inspector.rows[0].fields == {"base_mode": 0}
    with pytest.raises(FrozenInstanceError):
        telemetry.datagrams = 2  # type: ignore[misc]


def test_types_do_not_load_the_parser() -> None:
    code = "import sys, gcspanel.mavlink.types; sys.exit('pymavlink' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], timeout=60).returncode == 0
