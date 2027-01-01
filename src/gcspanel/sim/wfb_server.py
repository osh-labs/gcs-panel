"""A loopback TCP server that plays a statistics scenario."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable, Iterator
from typing import Literal

from gcspanel.sim.scenarios import Restart, Send, Step, settings_line

HOST = "127.0.0.1"
# The ports of the real statistics services. The simulator must never stand in for one of them.
REFUSED_PORTS: frozenset[int] = frozenset({8002, 8003, 8102, 8103})

_SETTINGS_PAD_BYTES = 5_120  # a real settings line carries the full configuration
_SEND_TIMEOUT_S = 0.5
_JOIN_TIMEOUT_S = 5.0


class SimServer:
    """Plays `steps` once, to every connected client.

    Playback starts with `start` and does not wait for a client. When the steps run out, the
    connections stay open and silent until `stop`. A client that connects in the middle of a line
    gets records from the next line on. Unlike the real server, which drops records to a slow
    client, this one disconnects a client that stops reading.
    """

    def __init__(
        self,
        port: int,
        steps: Iterator[Step],
        *,
        key_set: Literal["26.11", "25.01"] = "26.11",
        sleep: Callable[[float], None] = time.sleep,
        speed: float = 1.0,
    ) -> None:
        if port in REFUSED_PORTS:
            raise ValueError(f"port {port} is reserved for the real WFB-ng statistics service")
        if speed <= 0:
            raise ValueError("speed must be positive")
        self._port = port
        self._steps = steps
        self._settings = settings_line(key_set, pad_bytes=_SETTINGS_PAD_BYTES)
        self._sleep = sleep
        self._speed = speed
        self._stopping = threading.Event()
        self._error: OSError | None = None
        self._player: threading.Thread | None = None
        self._acceptor: threading.Thread | None = None
        # Guards the fields below, and keeps the settings line ahead of any record.
        self._lock = threading.Lock()
        self._listener: socket.socket | None = None
        self._clients: dict[socket.socket, bool] = {}  # value: has reached a line start
        self._at_line_start = True

    @property
    def port(self) -> int:
        """The bound port. With port 0 it is known after `start`."""
        return self._port

    @property
    def error(self) -> OSError | None:
        """Why playback ended early: the port could not be bound again after a `Restart`.

        The player thread also raises it, so `threading.excepthook` reports it at once.
        """
        return self._error

    def start(self) -> None:
        """Listen, then play in the background. Raises OSError when the port is taken."""
        if self._player is not None:
            raise RuntimeError("the simulator can be started only once")
        self._open()
        self._player = threading.Thread(target=self._play, name="sim-wfb-play", daemon=True)
        self._player.start()

    def stop(self) -> None:
        self._stopping.set()
        if self._player is not None:
            self._player.join(_JOIN_TIMEOUT_S)
        self._close()

    def _open(self) -> None:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # Without this, a restart cannot bind while old connections are in TIME_WAIT.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((HOST, self._port))
            listener.listen()
        except BaseException:
            listener.close()
            raise
        self._port = listener.getsockname()[1]
        with self._lock:
            self._listener = listener
            self._at_line_start = True
        self._acceptor = threading.Thread(
            target=self._accept, args=(listener,), name="sim-wfb-accept", daemon=True
        )
        self._acceptor.start()

    def _close(self) -> None:
        with self._lock:
            listener, self._listener = self._listener, None
            clients, self._clients = self._clients, {}
        for client in clients:
            client.close()
        if listener is None:
            return
        try:
            listener.shutdown(socket.SHUT_RDWR)  # wakes the blocked accept on Linux
        except OSError:
            pass
        if self._acceptor is not None:
            self._acceptor.join(_JOIN_TIMEOUT_S)
        listener.close()

    def _accept(self, listener: socket.socket) -> None:
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                return
            with self._lock:
                if self._listener is not listener:
                    client.close()
                    return
                client.settimeout(_SEND_TIMEOUT_S)
                self._clients[client] = False
                self._send(client, self._settings)

    def _send(self, client: socket.socket, data: bytes) -> None:
        """Send to one client and forget it on failure. The lock must be held."""
        try:
            client.sendall(data)
        except OSError:
            del self._clients[client]
            client.close()

    def _broadcast(self, data: bytes) -> None:
        with self._lock:
            for client, ready in list(self._clients.items()):
                if ready or self._at_line_start:
                    self._clients[client] = True
                    self._send(client, data)
            self._at_line_start = data.endswith(b"\n")

    def _pause(self, seconds: float) -> None:
        if self._sleep is time.sleep:
            self._stopping.wait(seconds / self._speed)  # lets `stop` return at once
        else:
            self._sleep(seconds / self._speed)

    def _play(self) -> None:
        for step in self._steps:
            if self._stopping.is_set():
                return
            if isinstance(step, Send):
                self._broadcast(step.data)
            elif isinstance(step, Restart):
                self._close()
                self._pause(step.down_seconds)
                if self._stopping.is_set():
                    return
                try:
                    self._open()
                except OSError as error:
                    self._error = error
                    raise
            else:
                self._pause(step.seconds)
