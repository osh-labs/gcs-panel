"""Loopback UDP listener for MAVLink. It only receives: the class has no send path."""

from __future__ import annotations

import ipaddress
import os
import socket
from dataclasses import dataclass

from gcspanel.clock import Clock

_RETRY_S = 2.0
_RECEIVE_BUFFER_BYTES = 1_048_576
_MAX_DATAGRAM_BYTES = 65_536
# Keeps one `poll` finite when datagrams arrive faster than they are read.
_MAX_PER_POLL = 4_096


@dataclass(frozen=True)
class Datagram:
    t_mono: float
    t_utc: float
    data: bytes


class MavListener:
    """Receives datagrams on one loopback port. Binds at once, and again later if that fails.

    Call `poll` in a loop from one thread.
    """

    def __init__(self, host: str, port: int, *, clock: Clock) -> None:
        if not _is_ipv4_loopback(host):
            raise ValueError("the MAVLink listener binds only to an IPv4 loopback address")
        self._address = (host, port)
        self._clock = clock
        self._socket: socket.socket | None = None
        self._closed = False
        self._detail = ""
        self._next_attempt = 0.0
        self._bind()

    @property
    def ok(self) -> bool:
        return self._socket is not None

    @property
    def detail(self) -> str:
        """What the listener is doing, or why it is not listening. Names the port."""
        return self._detail

    @property
    def port(self) -> int:
        """The bound port, which differs from the requested one only when that was 0."""
        return self._address[1] if self._socket is None else self._socket.getsockname()[1]

    def poll(self) -> list[Datagram]:
        """Return the waiting datagrams without blocking. Never raises for network errors."""
        if self._closed:
            return []
        if self._socket is None and self._clock.monotonic() >= self._next_attempt:
            self._bind()
        if self._socket is None:
            return []
        received: list[Datagram] = []
        while len(received) < _MAX_PER_POLL:
            try:
                data = self._socket.recv(_MAX_DATAGRAM_BYTES)
            except BlockingIOError:
                break
            except OSError as error:
                self._fail(self._socket, error)
                break
            received.append(Datagram(self._clock.monotonic(), self._clock.utc(), data))
        return received

    def close(self) -> None:
        """Release the port for good."""
        self._closed = True
        sock, self._socket = self._socket, None
        if sock is not None:
            sock.close()
        self._detail = f"UDP port {self._address[1]}: closed"

    def _bind(self) -> None:
        sock: socket.socket | None = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setblocking(False)
            # The kernel silently applies its own limit when that is lower.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, _RECEIVE_BUFFER_BYTES)
            # No SO_REUSEADDR: for UDP it would let two listeners share the port unnoticed.
            sock.bind(self._address)
        except OSError as error:
            self._fail(sock, error)
            return
        self._socket = sock
        self._detail = f"listening on UDP port {self.port}"

    def _fail(self, sock: socket.socket | None, error: OSError) -> None:
        if sock is not None:
            sock.close()
        self._socket = None
        reason = type(error).__name__ if error.errno is None else os.strerror(error.errno)
        self._detail = f"UDP port {self._address[1]}: {reason}"
        self._next_attempt = self._clock.monotonic() + _RETRY_S


def _is_ipv4_loopback(host: str) -> bool:
    try:
        return ipaddress.IPv4Address(host).is_loopback
    except ValueError:
        return False
