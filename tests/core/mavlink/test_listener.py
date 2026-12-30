from __future__ import annotations

import errno
import os
import socket
import time
from collections.abc import Iterator
from contextlib import closing

import pytest

from gcspanel.clock import FakeClock
from gcspanel.mavlink.listener import Datagram, MavListener

HOST = "127.0.0.1"


@pytest.fixture
def sender() -> Iterator[socket.socket]:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        yield sock


def receive(listener: MavListener, count: int) -> list[Datagram]:
    received: list[Datagram] = []
    deadline = time.monotonic() + 5
    while len(received) < count and time.monotonic() < deadline:
        received += listener.poll()
    return received


@pytest.mark.parametrize("host", ["0.0.0.0", "", "localhost", "::1"])
def test_other_hosts_are_refused(host: str, fake_clock: FakeClock) -> None:
    with pytest.raises(ValueError, match="loopback"):
        MavListener(host, 0, clock=fake_clock)


def test_binds_loopback(fake_clock: FakeClock) -> None:
    with closing(MavListener(HOST, 0, clock=fake_clock)) as listener:
        assert listener._socket is not None
        assert listener._socket.getsockname() == (HOST, listener.port)
        assert listener.ok
        assert str(listener.port) in listener.detail


def test_one_poll_drains_every_datagram(fake_clock: FakeClock, sender: socket.socket) -> None:
    with closing(MavListener(HOST, 0, clock=fake_clock)) as listener:
        assert listener.poll() == []
        payloads = [b"a", b"", b"c" * 60_000]
        for payload in payloads:
            sender.sendto(payload, (HOST, listener.port))
        # Loopback delivery on Linux is complete when `sendto` returns.
        received = listener.poll()
        assert [d.data for d in received] == payloads
        assert {(d.t_mono, d.t_utc) for d in received} == {(1000.0, 1_800_000_000.0)}


def test_port_in_use_recovers(fake_clock: FakeClock, sender: socket.socket) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
        other.bind((HOST, 0))
        port = other.getsockname()[1]
        listener = MavListener(HOST, port, clock=fake_clock)
        assert not listener.ok
        assert str(port) in listener.detail
        fake_clock.advance(2.0)
        assert listener.poll() == []
        assert not listener.ok
    with closing(listener):
        fake_clock.advance(1.9)
        listener.poll()
        assert not listener.ok
        fake_clock.advance(0.2)
        listener.poll()
        assert listener.ok
        sender.sendto(b"x", (HOST, port))
        assert [d.data for d in receive(listener, 1)] == [b"x"]


def test_receive_error_is_reported_and_retried(fake_clock: FakeClock) -> None:
    with closing(MavListener(HOST, 0, clock=fake_clock)) as listener:
        assert listener._socket is not None
        listener._socket.close()
        assert listener.poll() == []
        assert not listener.ok
        fake_clock.advance(2.0)
        listener.poll()
        assert listener.ok


def test_close_is_final(fake_clock: FakeClock) -> None:
    listener = MavListener(HOST, 0, clock=fake_clock)
    listener.close()
    listener.close()
    fake_clock.advance(10.0)
    assert listener.poll() == []
    assert not listener.ok
    assert "closed" in listener.detail


def test_socket_creation_error_is_reported_and_retried(
    fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_socket(*args: object) -> socket.socket:
        raise OSError(errno.EMFILE, "x")

    with monkeypatch.context() as patch:
        patch.setattr("gcspanel.mavlink.listener.socket.socket", no_socket)
        listener = MavListener(HOST, 0, clock=fake_clock)
        assert os.strerror(errno.EMFILE) in listener.detail
        fake_clock.advance(2.0)
        assert listener.poll() == []
        assert not listener.ok
    with closing(listener):
        fake_clock.advance(2.0)
        listener.poll()
        assert listener.ok
