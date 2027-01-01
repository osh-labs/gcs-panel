"""TCP client for the WFB-ng statistics socket. It only receives."""

from __future__ import annotations

import os
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass

from gcspanel.clock import Clock

_RECONNECT_FIRST_S = 0.25
_RECV_BYTES = 262_144


@dataclass(frozen=True)
class Connected:
    t_mono: float
    t_utc: float


@dataclass(frozen=True)
class Disconnected:
    """An established connection ended. A failed connect attempt produces no event."""

    t_mono: float
    t_utc: float
    reason: str


@dataclass(frozen=True)
class Line:
    t_mono: float
    t_utc: float
    data: bytes  # one line without the delimiter


@dataclass(frozen=True)
class Overflow:
    t_mono: float
    t_utc: float
    discarded: int


ClientEvent = Connected | Disconnected | Line | Overflow


class LineFramer:
    """Splits a byte stream into lines and holds at most `max_line_bytes` of an unfinished one."""

    def __init__(self, max_line_bytes: int) -> None:
        if max_line_bytes < 1:
            raise ValueError("max_line_bytes must be positive")
        self._max = max_line_bytes
        self._partial = bytearray()
        self._discarded = 0  # not 0 while skipping the rest of an overlong line

    def feed(self, data: bytes) -> list[bytes | int]:
        """Return the lines completed by `data`, in order.

        A line over the limit is replaced by its length, once, when its delimiter arrives.
        """
        *endings, rest = data.split(b"\n")
        items: list[bytes | int] = []
        for ending in endings:
            self._add(ending)
            items.append(self._finish())
        self._add(rest)
        return items

    def _add(self, part: bytes) -> None:
        if self._discarded:
            self._discarded += len(part)
        elif len(self._partial) + len(part) > self._max:
            self._discarded = len(self._partial) + len(part)
            self._partial.clear()
        else:
            self._partial += part

    def _finish(self) -> bytes | int:
        if self._discarded:
            discarded, self._discarded = self._discarded, 0
            return discarded
        line = bytes(self._partial)
        self._partial.clear()
        return line


def _connect(address: tuple[str, int], timeout_s: float) -> socket.socket:
    return socket.create_connection(address, timeout_s)


class StatsClient:
    """Reads lines from the statistics service and reconnects when the connection is lost.

    Call `poll` in a loop from one thread. A silent server is not an error here: staleness is
    judged from the age of the records.

    `connect_timeout_s` limits the TCP connect to each address of `host`. It does not limit a name
    lookup, which can block `poll` for longer, so use a numeric address when that matters.
    """

    def __init__(
        self,
        host: str,
        port: int,
        *,
        clock: Clock,
        max_line_bytes: int = 1_048_576,
        reconnect_max_s: float = 2.0,
        connect_timeout_s: float = 1.0,
        connect: Callable[[tuple[str, int], float], socket.socket] | None = None,
    ) -> None:
        self._address = (host, port)
        self._clock = clock
        self._max_line_bytes = max_line_bytes
        self._reconnect_max_s = reconnect_max_s
        self._connect_timeout_s = connect_timeout_s
        self._connect = connect or _connect
        self._framer = LineFramer(max_line_bytes)
        self._socket: socket.socket | None = None
        self._closed = False
        self._delay_s = min(_RECONNECT_FIRST_S, reconnect_max_s)
        self._next_attempt = clock.monotonic()

    @property
    def connected(self) -> bool:
        return self._socket is not None

    def poll(self, timeout_s: float = 0.1) -> list[ClientEvent]:
        """Do one bounded step: a connect attempt when one is due, otherwise a wait for data.

        Never raises for network errors or for a malformed host. After `close` it returns an
        empty list.
        """
        if self._closed:
            return []
        if self._socket is not None:
            return self._receive(self._socket, timeout_s)
        remaining = self._next_attempt - self._clock.monotonic()
        if remaining > 0:
            time.sleep(max(0.0, min(timeout_s, remaining)))  # keeps the caller's loop from spinning
            return []
        return self._attempt()

    def close(self) -> None:
        """Close the connection for good, without an event."""
        self._closed = True
        self._drop()

    def _attempt(self) -> list[ClientEvent]:
        try:
            self._socket = self._connect(self._address, self._connect_timeout_s)
        except (OSError, ValueError):  # a malformed host is a ValueError, mostly a UnicodeError
            self._schedule()
            return []
        self._framer = LineFramer(self._max_line_bytes)
        return [Connected(self._clock.monotonic(), self._clock.utc())]

    def _receive(self, sock: socket.socket, timeout_s: float) -> list[ClientEvent]:
        try:
            sock.settimeout(max(0.0, timeout_s))
            data = sock.recv(_RECV_BYTES)
        except (BlockingIOError, TimeoutError) as error:
            # ETIMEDOUT is also a TimeoutError, but it means that the connection is dead.
            if isinstance(error, TimeoutError) and error.errno is not None:
                return self._lost(error)
            return []
        except OSError as error:
            return self._lost(error)
        if not data:
            return self._lost(None)
        # Reset here and not on connect, so that a server that accepts and closes is not hammered.
        self._delay_s = min(_RECONNECT_FIRST_S, self._reconnect_max_s)
        t_mono, t_utc = self._clock.monotonic(), self._clock.utc()
        return [
            Overflow(t_mono, t_utc, item) if isinstance(item, int) else Line(t_mono, t_utc, item)
            for item in self._framer.feed(data)
        ]

    def _lost(self, error: OSError | None) -> list[ClientEvent]:
        self._drop()
        self._schedule()
        if error is None:
            reason = "closed by the server"
        elif error.errno is not None:
            reason = os.strerror(error.errno)
        else:
            reason = type(error).__name__
        return [Disconnected(self._clock.monotonic(), self._clock.utc(), reason)]

    def _drop(self) -> None:
        sock, self._socket = self._socket, None
        if sock is not None:
            sock.close()

    def _schedule(self) -> None:
        self._next_attempt = self._clock.monotonic() + self._delay_s
        self._delay_s = min(self._delay_s * 2, self._reconnect_max_s)
