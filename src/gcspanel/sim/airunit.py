"""A fake air unit that stands in for the SSH transport (F-407).

It interprets operations, not command strings. S14 checks the real command strings against real
`sh`, `cat`, `cp`, and `sed`, so the fake and the templates cannot share one wrong idea unseen.
The effect of each operation follows the commands of Ref F.2 of the M3-M4 plan:

- `ReadFiles` gives the uptime, the WFB file, the telemetry file, and the backup of the WFB file,
  each followed by a marker line, as the real command prints them.
- `Backup` copies the WFB file to the backup (`cp -p`).
- `SetKey` replaces every line that starts with `<key>=`, as `sed -i 's/^<key>=.*/.../'` does.
  An absent key changes nothing and the exit status is 0, as with `sed`.
- `Apply` restarts the unit: the uptime starts again at zero and the file values take effect.
- `Restore` copies the backup to the WFB file. Without a backup it fails, as `cp` does.

Every value here is synthetic. The files hold one `link_id` line that must never reach a view.
Tested against this simulator only; it claims nothing about the real air unit.
"""

from __future__ import annotations

import re

from gcspanel.airunit.ops import KEY_CHANNEL, KEY_POWER, MARKER
from gcspanel.airunit.types import (
    Apply,
    Backup,
    Connection,
    ReadFiles,
    RemoteOp,
    RemoteResult,
    Restore,
    SetKey,
)
from gcspanel.clock import Clock

SYNTHETIC_LINK_ID_LINE = "link_id=SYNTHETIC-NOT-A-REAL-ID"

_WHOLE = re.compile(r"[0-9]{1,6}")
_CP_FAILED = 1  # exit status of `cp` when the source file does not exist
# A real unit takes time to shut down before it boots, so after a restart the uptime stays below
# the time since `Apply`. The uptime reads zero until this delay has passed. Synthetic value.
SHUTDOWN_S = 1.0


def _wfb_text(channel: int, power_index: int) -> str:
    return (
        "# synthetic WFB configuration for tests\n"
        f"{KEY_CHANNEL}={channel}\n"
        f"{KEY_POWER}={power_index}\n"
        "bandwidth=20\n"
        "stbc=1\n"
        "ldpc=1\n"
        "mcs_index=1\n"
        "fec_k=8\n"
        "fec_n=12\n"
        f"{SYNTHETIC_LINK_ID_LINE}\n"
    )


_TELEMETRY_TEXT = (
    "# synthetic telemetry configuration for tests\n"
    "router=mavfwd\n"
    "channels=8\n"
    "speed=115200\n"
)


def _file_value(text: str, key: str) -> int | None:
    """The last whole-number value of `key`, read with the file syntax of Ref F.2."""
    value: int | None = None
    for raw in text.split("\n"):
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, rest = line.split("=", 1)
        if name.strip() != key:
            continue
        rest = rest.strip()
        if len(rest) >= 2 and rest[0] == rest[-1] and rest[0] in "\"'":
            rest = rest[1:-1]
        value = int(rest) if _WHOLE.fullmatch(rest) else None
    return value


class FakeAirUnit:
    """Satisfies `Transport`. Tests set the public attributes to script failures."""

    def __init__(
        self,
        *,
        clock: Clock,
        channel: int = 132,
        power_index: int = 58,
        uptime_s: float = 500.0,
    ) -> None:
        self._clock = clock
        self._boot_mono = clock.monotonic() - uptime_s
        self.ops: list[RemoteOp] = []
        self.connection: Connection = Connection.CONNECTED
        self.write_ignored = False
        self.restart_ignored = False
        self.down_reads = 2
        self.never_returns = False
        self.wfb_text = _wfb_text(channel, power_index)
        self.telemetry_text = _TELEMETRY_TEXT
        self.backup_text: str | None = None
        self.radio_channel: int | None = channel
        self.radio_power_index: int | None = power_index
        self._down_left = 0
        self._gone = False

    @property
    def uptime_s(self) -> float:
        return max(0.0, self._clock.monotonic() - self._boot_mono)

    def remove_key(self, key: str) -> None:
        """Remove every line of `key` from the WFB file, for tests of a missing key."""
        kept = []
        for line in self.wfb_text.split("\n"):
            stripped = line.strip()
            if "=" in stripped and not stripped.startswith("#"):
                if stripped.split("=", 1)[0].strip() == key:
                    continue
            kept.append(line)
        self.wfb_text = "\n".join(kept)

    def run(self, op: RemoteOp) -> RemoteResult:
        self.ops.append(op)
        if self._gone:
            return RemoteResult(Connection.UNREACHABLE, None, b"")
        if self._down_left > 0:
            if isinstance(op, ReadFiles):
                self._down_left -= 1
            return RemoteResult(Connection.UNREACHABLE, None, b"")
        if self.connection is not Connection.CONNECTED:
            return RemoteResult(self.connection, None, b"")
        if isinstance(op, ReadFiles):
            return RemoteResult(Connection.CONNECTED, 0, self._read_output())
        if isinstance(op, Backup):
            self.backup_text = self.wfb_text
            return RemoteResult(Connection.CONNECTED, 0, b"")
        if isinstance(op, SetKey):
            if not self.write_ignored:
                self.wfb_text = self._sed(op.key, op.value)
            return RemoteResult(Connection.CONNECTED, 0, b"")
        if isinstance(op, Apply):
            if not self.restart_ignored:
                self._restart()
            return RemoteResult(Connection.CONNECTED, 0, b"")
        if isinstance(op, Restore):
            if self.backup_text is None:
                return RemoteResult(Connection.CONNECTED, _CP_FAILED, b"")
            self.wfb_text = self.backup_text
            return RemoteResult(Connection.CONNECTED, 0, b"")
        return RemoteResult(Connection.ERROR, None, b"")  # pragma: no cover - not a RemoteOp

    def _read_output(self) -> bytes:
        # cat /proc/uptime; echo M; cat <wfb>; echo; echo M; cat <tel>; echo; echo M;
        # cat <wfb>.gcspanel.bak 2>/dev/null; echo; echo M
        uptime = self.uptime_s
        text = (
            f"{uptime:.2f} {uptime * 3:.2f}\n"
            f"{MARKER}\n"
            f"{self.wfb_text}\n"
            f"{MARKER}\n"
            f"{self.telemetry_text}\n"
            f"{MARKER}\n"
            f"{self.backup_text or ''}\n"
            f"{MARKER}\n"
        )
        return text.encode()

    def _sed(self, key: str, value: int) -> str:
        prefix = f"{key}="
        lines = self.wfb_text.split("\n")
        return "\n".join(f"{prefix}{value}" if line.startswith(prefix) else line for line in lines)

    def _restart(self) -> None:
        self._boot_mono = self._clock.monotonic() + SHUTDOWN_S
        self.radio_channel = _file_value(self.wfb_text, KEY_CHANNEL)
        self.radio_power_index = _file_value(self.wfb_text, KEY_POWER)
        if self.never_returns:
            self._gone = True
        else:
            self._down_left = self.down_reads
