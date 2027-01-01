"""Contract of gcspanel.airunit.types. Later slices must keep these tests passing."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, fields
from enum import StrEnum
from typing import Any, get_args, get_type_hints

import pytest

from gcspanel.airunit.types import (
    AirFiles,
    Apply,
    Backup,
    BenchOp,
    BenchOutcome,
    BenchResult,
    BenchSnapshot,
    Connection,
    JobStep,
    ReadFiles,
    RemoteOp,
    RemoteResult,
    Restore,
    SetKey,
    Transport,
)
from gcspanel.control.types import Decision, Permit

REMOTE_RESULT = RemoteResult(connection=Connection.CONNECTED, exit_status=0, stdout=b"raw-text")
FILES = AirFiles(
    wfb={"wifi_channel": "165"},
    telemetry={},
    hidden=3,
    channel=165,
    power_index=None,
    has_backup=False,
    backup_channel=None,
    backup_power_index=None,
    uptime_s=None,
    read_mono=10.0,
    read_utc=1000.0,
)
STEP = JobStep(name="Back up", state="done", detail="")
RESULT = BenchResult(
    number=1,
    op=BenchOp.SET_CHANNEL,
    value=165,
    outcome=BenchOutcome.CONFIRMED,
    detail="",
    steps=(STEP,),
    started_utc=1000.0,
    finished_utc=None,
    file_value=165,
    ground_note="",
)
SNAPSHOT = BenchSnapshot(
    locked=False,
    lock_text="",
    demo=True,
    configured=True,
    gate=Decision(permit=Permit.ALLOWED, reason=""),
    props_off=True,
    connection=Connection.CONNECTED,
    connection_age_s=0.5,
    files=FILES,
    files_age_s=0.5,
    files_stale=False,
    busy=None,
    last=RESULT,
    channel_allowlist=(165,),
    power_allowlist=(10, 20),
    log_ok=True,
)

FIELD_NAMES: list[tuple[Any, str]] = [
    (SetKey(key="wifi_channel", value=165), "key value"),
    (REMOTE_RESULT, "connection exit_status stdout"),
    (
        FILES,
        "wfb telemetry hidden channel power_index has_backup backup_channel backup_power_index"
        " uptime_s read_mono read_utc",
    ),
    (STEP, "name state detail"),
    (
        RESULT,
        "number op value outcome detail steps started_utc finished_utc file_value ground_note",
    ),
    (
        SNAPSHOT,
        "locked lock_text demo configured gate props_off connection connection_age_s files"
        " files_age_s files_stale busy last channel_allowlist power_allowlist log_ok",
    ),
]


@pytest.mark.parametrize(
    ("enum", "expected"),
    [
        (
            Connection,
            {
                "NOT_CONFIGURED": "NOT CONFIGURED",
                "CONNECTED": "CONNECTED",
                "UNREACHABLE": "UNREACHABLE",
                "AUTH_FAILED": "AUTH FAILED",
                "HOST_KEY": "HOST KEY MISMATCH",
                "ERROR": "ERROR",
            },
        ),
        (
            BenchOp,
            {
                "READ": "read",
                "SET_POWER": "set-power",
                "SET_CHANNEL": "set-channel",
                "RESTORE": "restore",
            },
        ),
        (
            BenchOutcome,
            {
                "RUNNING": "RUNNING",
                "CONFIRMED": "CONFIRMED",
                "FILE_ONLY": "FILE ONLY",
                "NOT_CONFIRMED": "NOT CONFIRMED",
                "NO_READBACK": "NO READ-BACK",
                "FAILED": "FAILED",
                "REFUSED": "REFUSED",
            },
        ),
    ],
)
def test_enum_values_are_the_display_text(enum: type[StrEnum], expected: dict[str, str]) -> None:
    assert {member.name: str(member) for member in enum} == expected


@pytest.mark.parametrize(("instance", "names"), FIELD_NAMES, ids=lambda v: type(v).__name__)
def test_fields_and_frozen(instance: Any, names: str) -> None:
    assert [f.name for f in fields(instance)] == names.split()
    first = names.split()[0]
    with pytest.raises(FrozenInstanceError):
        setattr(instance, first, getattr(instance, first))


def test_remote_op_is_five_fixed_operations() -> None:
    assert get_args(RemoteOp) == (ReadFiles, Backup, SetKey, Apply, Restore)


@pytest.mark.parametrize("op_type", [ReadFiles, Backup, Apply, Restore])
def test_operations_without_arguments(op_type: Any) -> None:
    op = op_type()
    assert fields(op) == ()
    assert op == op_type()
    with pytest.raises(FrozenInstanceError):
        op.extra = 1


def test_job_step_states() -> None:
    state = get_type_hints(JobStep)["state"]
    assert get_args(state) == ("pending", "running", "done", "failed", "skipped")


def test_remote_result_repr_leaves_out_stdout() -> None:
    assert "raw-text" not in repr(REMOTE_RESULT)


def test_transport_signature() -> None:
    class Fake:
        def run(self, op: RemoteOp) -> RemoteResult:
            return REMOTE_RESULT

    transport: Transport = Fake()
    assert transport.run(ReadFiles()) is REMOTE_RESULT
