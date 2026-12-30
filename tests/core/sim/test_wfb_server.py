from __future__ import annotations

import errno
import json
import queue
import socket
import threading
from collections.abc import Callable, Iterator
from contextlib import closing
from typing import BinaryIO

import pytest

from gcspanel.sim.scenarios import Restart, Send, Step, scenario
from gcspanel.sim.wfb_server import REFUSED_PORTS, SimServer

type Serve = Callable[..., SimServer]


class Script:
    """Steps fed by the test, so that playback never runs ahead of the clients."""

    def __init__(self) -> None:
        self._steps: queue.Queue[Step | None] = queue.Queue()

    def put(self, *steps: Step | None) -> None:
        for step in steps:
            self._steps.put(step)

    def __iter__(self) -> Iterator[Step]:
        while (step := self._steps.get()) is not None:
            yield step


@pytest.fixture
def script() -> Script:
    return Script()


@pytest.fixture
def serve(script: Script) -> Iterator[Serve]:
    servers = []

    def start(steps: Iterator[Step] | None = None, **options: object) -> SimServer:
        server = SimServer(0, iter(script) if steps is None else steps, **options)  # type: ignore[arg-type]
        servers.append(server)
        server.start()
        return server

    yield start
    script.put(None)
    for server in servers:
        server.stop()


def connect(server: SimServer) -> BinaryIO:
    """A reader for one client. Closing it closes the connection."""
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as sock:
        return sock.makefile("rb")


def test_binds_loopback_only(serve: Serve) -> None:
    server = serve()
    assert server.port != 0
    assert server._listener is not None
    assert server._listener.getsockname() == ("127.0.0.1", server.port)


@pytest.mark.parametrize("port", sorted(REFUSED_PORTS))
def test_refuses_the_real_service_ports(port: int) -> None:
    with pytest.raises(ValueError, match=str(port)):
        SimServer(port, iter(()))


def test_refused_ports_are_the_planned_ones() -> None:
    assert REFUSED_PORTS == {8002, 8003, 8102, 8103}


def test_taken_port_raises_from_start(serve: Serve) -> None:
    second = SimServer(serve().port, iter(()))
    with pytest.raises(OSError):
        second.start()


def test_two_clients_get_settings_then_records(serve: Serve, script: Script) -> None:
    server = serve(key_set="25.01")
    with closing(connect(server)) as one, closing(connect(server)) as two:
        for client in (one, two):
            line = client.readline()
            assert len(line) > 5000
            settings = json.loads(line)
            assert settings["type"] == "settings"
            assert settings["settings"]["common"]["version"] == "25.01"
        script.put(Send(b"one\n"), Send(b"two\n"))
        for client in (one, two):
            assert [client.readline(), client.readline()] == [b"one\n", b"two\n"]


def test_survives_a_client_that_disconnects(serve: Serve, script: Script) -> None:
    server = serve()
    with closing(connect(server)) as stays:
        stays.readline()
        leaves = connect(server)
        leaves.readline()
        leaves.close()
        for number in range(20):
            script.put(Send(b"%d\n" % number))
            assert stays.readline() == b"%d\n" % number


def test_client_that_joins_mid_line_starts_at_the_next_line(serve: Serve, script: Script) -> None:
    server = serve()
    with closing(connect(server)) as early:
        early.readline()
        script.put(Send(b"spl"))
        assert early.read(3) == b"spl"
        with closing(connect(server)) as late:
            assert json.loads(late.readline())["type"] == "settings"
            script.put(Send(b"it\n"), Send(b"next\n"))
            assert early.readline() == b"it\n"
            assert late.readline() == b"next\n"


def test_restart_closes_and_listens_again(serve: Serve, script: Script) -> None:
    down = threading.Event()
    resume = threading.Event()
    slept = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        down.set()
        resume.wait(5)

    server = serve(sleep=sleep, speed=2.0)
    port = server.port
    with closing(connect(server)) as client:
        client.readline()
        script.put(Restart(3.0))
        assert client.readline() == b""
    assert down.wait(5)
    with pytest.raises(ConnectionRefusedError):
        connect(server)

    script.put(Send(b"dropped\n"))
    resume.set()
    reopened = threading.Event()
    for _ in range(100):
        try:
            again = connect(server)
            break
        except ConnectionRefusedError:
            reopened.wait(0.02)
    else:
        pytest.fail("the server did not listen again")
    with closing(again):
        assert json.loads(again.readline())["type"] == "settings"
        assert server.port == port
        assert slept == [1.5]


def test_plays_a_scenario_at_speed(serve: Serve) -> None:
    server = serve(scenario("clean"), speed=100.0)
    with closing(connect(server)) as client:
        assert json.loads(client.readline())["type"] == "settings"
        ids = {json.loads(client.readline())["id"] for _ in range(5)}
    assert ids == {"video rx", "mavlink rx", "tunnel rx", "mavlink tx", "tunnel tx"}


def test_stop_interrupts_a_long_wait_and_closes_clients() -> None:
    server = SimServer(0, scenario("clean", interval_s=1000.0))
    server.start()
    with closing(connect(server)) as client:
        client.readline()
        server.stop()
        assert client.readline() == b""
    assert server._player is not None and not server._player.is_alive()


def test_connections_stay_open_after_the_last_step(serve: Serve, script: Script) -> None:
    server = serve()
    with closing(connect(server)) as client:
        client.readline()
        script.put(Send(b"last\n"), None)
        assert client.readline() == b"last\n"
        assert server._player is not None
        server._player.join(5)
        assert len(server._clients) == 1
        server.stop()
        assert client.readline() == b""


def test_rejects_a_speed_that_is_not_positive() -> None:
    with pytest.raises(ValueError, match="speed"):
        SimServer(0, iter(()), speed=0)


def test_failed_listen_after_a_restart_is_reported(
    serve: Serve, script: Script, monkeypatch: pytest.MonkeyPatch
) -> None:
    down = threading.Event()
    resume = threading.Event()
    raised = []
    monkeypatch.setattr(threading, "excepthook", lambda args: raised.append(args.exc_value))

    def sleep(seconds: float) -> None:
        down.set()
        resume.wait(5)

    server = serve(sleep=sleep)
    assert server.error is None
    script.put(Restart(1.0))
    assert down.wait(5)
    with socket.create_server(("127.0.0.1", server.port)):
        resume.set()
        assert server._player is not None
        server._player.join(5)
    assert isinstance(server.error, OSError)
    assert server.error.errno == errno.EADDRINUSE
    assert raised == [server.error]
