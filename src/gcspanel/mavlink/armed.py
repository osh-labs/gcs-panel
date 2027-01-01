"""Armed state from the vehicle heartbeat, and the last known state across restarts.

An unknown state is never reported as disarmed. A stored state that cannot be trusted loads as
ARMED, so that a damaged file cannot release a control that an armed vehicle must block.

The first save also creates a marker beside the state file (its name plus `.seen`). A missing
state file next to a marker loads as ARMED with `store_error`, so a removed file does not read
as "never seen".

Known gap: on a disk that became read-only, an old DISARMED file can be neither replaced nor
invalidated. The view reports `store_error` while the panel runs, but a restart loads that file.
"""

from __future__ import annotations

import json
import math
import os
from contextlib import suppress
from dataclasses import replace
from pathlib import Path

from gcspanel.config import MavlinkConfig
from gcspanel.mavlink.types import ArmedState, ArmedView, LastKnown, MavMessage

SAVE_INTERVAL_S = 10.0

_ARMED_BIT = 128  # MAV_MODE_FLAG_SAFETY_ARMED
# A stored time further ahead of the clock than this means the clock was stepped back.
_UTC_TOLERANCE_S = 1.0

_NEVER_SEEN = LastKnown(ArmedState.UNKNOWN, None)
_UNTRUSTED = LastKnown(ArmedState.ARMED, None, store_error=True)


class LastKnownStore:
    """One small JSON file with the last state a vehicle heartbeat reported."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._marker = path.with_name(path.name + ".seen")

    def load(self) -> LastKnown:
        """Never raises. Only a missing file means "never seen"."""
        try:
            data = json.loads(self._path.read_bytes())
            state = ArmedState(data["state"])
            t_utc = data["t_utc"]
            if state is ArmedState.UNKNOWN or type(t_utc) not in (int, float):
                return _UNTRUSTED
            t_utc = float(t_utc)
        except FileNotFoundError:
            return self._missing()
        except (OSError, ValueError, TypeError, LookupError, OverflowError, RecursionError):
            return _UNTRUSTED
        return LastKnown(state, t_utc) if math.isfinite(t_utc) else _UNTRUSTED

    def _missing(self) -> LastKnown:
        """A missing state file is "never seen" only when no save ever created the marker."""
        try:
            os.lstat(self._marker)
        except FileNotFoundError:
            return _NEVER_SEEN
        except (OSError, ValueError):
            pass  # The marker cannot be checked, so the missing file cannot be trusted.
        return _UNTRUSTED

    def save(self, state: ArmedState, t_utc: float) -> None:
        """Replace the file atomically. Raises `OSError` on failure and keeps the old file.

        The marker is created first, when it is absent, so that no state file exists without it.
        """
        if state is ArmedState.UNKNOWN:
            raise ValueError("UNKNOWN is not a state a heartbeat can report")
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if not os.path.lexists(self._marker):
            self._marker.touch()
        temporary = self._path.with_name(self._path.name + ".tmp")
        with temporary.open("w", encoding="utf-8") as file:
            json.dump({"state": state.value, "t_utc": t_utc}, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, self._path)

    def invalidate(self) -> None:
        """Make sure the file cannot load as DISARMED. Raises `OSError` when that fails.

        For use after a failed save of ARMED. The file is emptied in place, which needs no free
        space, and an empty file loads as ARMED. A file that already says ARMED is kept.
        """
        stored = self.load()
        if stored.state is ArmedState.ARMED and not stored.store_error:
            return
        try:
            with self._path.open("wb") as file:
                os.fsync(file.fileno())
        except OSError:
            # Removal is second best: a missing file loads as ARMED only while the marker exists.
            if self.load().state is ArmedState.DISARMED:
                self._path.unlink()


class ArmedTracker:
    """Follows `HEARTBEAT` from the configured vehicle. Every other message is ignored."""

    def __init__(self, cfg: MavlinkConfig, *, store: LastKnownStore | None) -> None:
        self._source = (cfg.vehicle_sysid, cfg.vehicle_compid)
        self._timeout_s = cfg.heartbeat_timeout_s
        self._store = store
        self._last_known = store.load() if store is not None else _NEVER_SEEN
        # Monotonic time of the newest heartbeat in this run. While it is `None`,
        # `_last_known` comes from the store and says nothing about the present.
        self._heartbeat_mono: float | None = None
        self._save_mono = -math.inf

    def on_message(self, msg: MavMessage) -> bool:
        """Return True when the current state changed, including a return from UNKNOWN."""
        if msg.name != "HEARTBEAT" or (msg.sysid, msg.compid) != self._source:
            return False
        base_mode = msg.fields.get("base_mode")
        if type(base_mode) is not int:
            return False  # Not evidence of either state. The previous heartbeat ages out.
        state = ArmedState.ARMED if base_mode & _ARMED_BIT else ArmedState.DISARMED
        changed = state is not self._state(msg.t_mono)
        self._heartbeat_mono = msg.t_mono
        self._last_known = replace(self._last_known, state=state, t_utc=msg.t_utc)
        # Until ARMED is on disk, a restart could load an older state, so it is not throttled.
        unsaved_armed = state is ArmedState.ARMED and self._last_known.store_error
        if changed or unsaved_armed or msg.t_mono - self._save_mono >= SAVE_INTERVAL_S:
            self._save(msg.t_mono)
        return changed

    def view(self, now_mono: float, now_utc: float) -> ArmedView:
        return ArmedView(
            state=self._state(now_mono),
            heartbeat_age_s=self._heartbeat_age(now_mono),
            last_known=self._last_known,
            last_known_age_s=self._last_known_age(now_utc),
        )

    def _state(self, now_mono: float) -> ArmedState:
        age = self._heartbeat_age(now_mono)
        if age is None or age > self._timeout_s:
            return ArmedState.UNKNOWN
        return self._last_known.state

    def _heartbeat_age(self, now_mono: float) -> float | None:
        if self._heartbeat_mono is None:
            return None
        return max(0.0, now_mono - self._heartbeat_mono)

    def _last_known_age(self, now_utc: float) -> float | None:
        if self._last_known.t_utc is None:
            return None
        age = now_utc - self._last_known.t_utc
        # An old state must not look fresh because the clock was stepped back.
        return max(0.0, age) if age >= -_UTC_TOLERANCE_S else None

    def _save(self, now_mono: float) -> None:
        known = self._last_known
        if self._store is None or known.t_utc is None:
            return
        self._save_mono = now_mono
        try:
            self._store.save(known.state, known.t_utc)
        except (OSError, ValueError):
            self._last_known = replace(known, store_error=True)
            if known.state is ArmedState.ARMED:
                # A failure here leaves `store_error` set, and the next heartbeat tries again.
                with suppress(OSError):
                    self._store.invalidate()
        else:
            self._last_known = replace(known, store_error=False)
