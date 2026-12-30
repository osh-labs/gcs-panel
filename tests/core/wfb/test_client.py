from __future__ import annotations

import errno
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator

import pytest

from gcspanel.clock import FakeClock
from gcspanel.sim.scenarios import SCENARIOS, Restart, Send, Step, scenario
from gcspanel.sim.wfb_server import SimServer
from gcspanel.wfb.client import (
    ClientEvent,
    Connected,
    Disconnected,
    Line,
    LineFramer,
    Overflow,
    StatsClient,
)
from gcspanel.wfb.model import ParseError, RxRecord, SettingsRecord, parse_line

HOST = "127.0.0.1"
REAL_BUDGET_S = 10.0
LAST_LINE = b'{"type":"sim_end"}'


class Player:
    """A server whose playback waits for `go`, so that no record is sent before the client."""

    def __init__(self, steps: Iterator[Step]) -> None:
        self.go = threading.Event()
        self.server = SimServer(0, self._gated(steps), speed=50.0)
        self.server.start()

    def _gated(self, steps: Iterator[Step]) -> Iterator[Step]:
        self.go.wait()
        yield from steps

    def stop(self) -> None:
        self.go.set()
        self.server.stop()


@pytest.fixture
def play() -> Iterator[Callable[[Iterator[Step]], Player]]:
    players = []

    def start(steps: Iterator[Step]) -> Player:
        player = Player(steps)
        players.append(player)
        return player

    yield start
    for player in players:
        player.stop()


@pytest.fixture
def listener() -> Iterator[socket.socket]:
    with socket.create_server((HOST, 0)) as sock:
        sock.settimeout(5)
        yield sock


@pytest.fixture
def make_client(fake_clock: FakeClock) -> Iterator[Callable[..., StatsClient]]:
    clients = []

    def make(port: int, **options: object) -> StatsClient:
        client = StatsClient(HOST, port, clock=fake_clock, **options)  # type: ignore[arg-type]
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.close()


def poll_until(
    client: StatsClient, clock: FakeClock, done: Callable[[ClientEvent], bool]
) -> list[ClientEvent]:
    """Poll, with 0.1 s of fake time per step, up to and including an event that is `done`."""
    events: list[ClientEvent] = []
    deadline = time.monotonic() + REAL_BUDGET_S
    while time.monotonic() < deadline:
        new = client.poll(0.01)
        events += new
        if any(done(event) for event in new):
            return events
        clock.advance(0.1)
    raise AssertionError(f"not seen in time, got {[type(event).__name__ for event in events]}")


def is_line(event: ClientEvent) -> bool:
    return isinstance(event, Line)


def is_disconnected(event: ClientEvent) -> bool:
    return isinstance(event, Disconnected)


def lines(events: list[ClientEvent]) -> list[bytes]:
    return [event.data for event in events if isinstance(event, Line)]


# LineFramer


def test_framer_joins_a_line_split_over_three_feeds() -> None:
    framer = LineFramer(100)
    assert framer.feed(b"ab") == []
    assert framer.feed(b"cd") == []
    assert framer.feed(b"ef\n") == [b"abcdef"]


def test_framer_splits_several_lines_and_keeps_the_rest() -> None:
    framer = LineFramer(100)
    assert framer.feed(b"one\ntwo\n\nthr") == [b"one", b"two", b""]
    assert framer.feed(b"ee\n") == [b"three"]


@pytest.mark.parametrize("size", [5_000, 65_536])
def test_framer_passes_a_long_line(size: int) -> None:
    framer = LineFramer(1_048_576)
    data = b"x" * size + b"\n"
    items = [item for i in range(0, len(data), 1_000) for item in framer.feed(data[i : i + 1_000])]
    assert items == [b"x" * size]


def test_framer_limit_excludes_the_delimiter() -> None:
    assert LineFramer(4).feed(b"abcd\nabcde\n") == [b"abcd", 5]


def test_framer_overflow_discards_to_the_next_delimiter_and_recovers() -> None:
    framer = LineFramer(10)
    assert framer.feed(b"x" * 8) == []
    assert framer.feed(b"x" * 8) == []
    assert framer.feed(b"x" * 8) == []
    assert framer.feed(b"xx\ngood\n") == [26, b"good"]


def test_framer_refuses_a_limit_below_one() -> None:
    with pytest.raises(ValueError):
        LineFramer(0)


# StatsClient against the simulator


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_scenario_end_to_end(
    name: str,
    play: Callable[[Iterator[Step]], Player],
    make_client: Callable[..., StatsClient],
    fake_clock: FakeClock,
) -> None:
    # After a restart the playback does not wait for the client, so the final line is sent only
    # when the client is known to be back.
    back = threading.Event()

    def steps() -> Iterator[Step]:
        yield from scenario(name, cycles=2)
        back.wait(REAL_BUDGET_S)
        yield Send(LAST_LINE + b"\n")

    player = play(steps())
    client = make_client(player.server.port)

    events = poll_until(client, fake_clock, is_line)
    assert isinstance(events[0], Connected)
    assert isinstance(parse_line(lines(events)[0]), SettingsRecord)
    player.go.set()
    if name == "restart":
        events += poll_until(client, fake_clock, is_disconnected)
        events += poll_until(client, fake_clock, is_line)
    back.set()
    events += poll_until(
        client, fake_clock, lambda event: isinstance(event, Line) and event.data == LAST_LINE
    )

    received = lines(events)
    parsed = [parse_line(line) for line in received]
    connections = 2 if name == "restart" else 1
    assert sum(isinstance(event, Connected) for event in events) == connections
    assert sum(isinstance(item, SettingsRecord) for item in parsed) == connections
    assert any(isinstance(item, RxRecord) for item in parsed)
    errors = sum(isinstance(item, ParseError) for item in parsed)
    if name == "malformed":
        assert errors == 6  # invalid JSON, an array, and invalid UTF-8, in each of two cycles
        assert max(map(len, received)) > 65_000
    else:
        assert errors == 0
        for line in received:
            json.loads(line)


def test_reconnects_after_a_restart(
    play: Callable[[Iterator[Step]], Player],
    make_client: Callable[..., StatsClient],
    fake_clock: FakeClock,
) -> None:
    player = play(iter([Restart(1.0)]))  # 20 ms at this speed
    client = make_client(player.server.port)
    poll_until(client, fake_clock, is_line)
    player.go.set()

    lost = poll_until(client, fake_clock, is_disconnected)[-1]
    assert not client.connected
    events = poll_until(client, fake_clock, is_line)

    assert client.connected
    assert isinstance(events[0], Connected)
    assert events[0].t_mono - lost.t_mono <= 5.0
    assert isinstance(parse_line(lines(events)[0]), SettingsRecord)


def test_server_stop_gives_one_disconnected(
    play: Callable[[Iterator[Step]], Player],
    make_client: Callable[..., StatsClient],
    fake_clock: FakeClock,
) -> None:
    player = play(iter([]))
    client = make_client(player.server.port)
    poll_until(client, fake_clock, is_line)
    player.stop()

    events = poll_until(client, fake_clock, is_disconnected)
    assert len(events) == 1
    assert isinstance(events[0], Disconnected) and events[0].reason
    assert not client.connected
    for _ in range(20):  # the port is now refused, which is neither an error nor an event
        fake_clock.advance(0.5)
        assert client.poll(0) == []


# StatsClient against a plain socket


def test_silent_server_gives_no_event(
    listener: socket.socket, make_client: Callable[..., StatsClient], fake_clock: FakeClock
) -> None:
    client = make_client(listener.getsockname()[1])
    assert client.poll() == [Connected(fake_clock.monotonic(), fake_clock.utc())]
    peer, _ = listener.accept()
    with peer:
        for timeout_s in (0.0, 0.01, 0.01):
            fake_clock.advance(60)
            assert client.poll(timeout_s) == []
        assert client.connected


def test_client_sends_nothing(
    listener: socket.socket, make_client: Callable[..., StatsClient], fake_clock: FakeClock
) -> None:
    client = make_client(listener.getsockname()[1])
    client.poll()
    peer, _ = listener.accept()
    with peer:
        peer.settimeout(5)
        peer.sendall(b"one\ntwo\n")
        poll_until(client, fake_clock, is_line)
        client.poll(0)
        client.close()
        assert peer.recv(1024) == b""  # end of stream, with no byte before it


def test_overflow_is_an_event_and_the_next_line_arrives(
    listener: socket.socket, make_client: Callable[..., StatsClient], fake_clock: FakeClock
) -> None:
    client = make_client(listener.getsockname()[1], max_line_bytes=10)
    client.poll()
    peer, _ = listener.accept()
    with peer:
        peer.sendall(b"x" * 50 + b"\ngood\n")
        events = poll_until(client, fake_clock, is_line)
    assert [e.discarded for e in events if isinstance(e, Overflow)] == [50]
    assert lines(events) == [b"good"]


def test_partial_line_does_not_survive_a_reconnect(
    listener: socket.socket, make_client: Callable[..., StatsClient], fake_clock: FakeClock
) -> None:
    client = make_client(listener.getsockname()[1])
    client.poll()
    peer, _ = listener.accept()
    with peer:
        peer.sendall(b"half")
    assert lines(poll_until(client, fake_clock, is_disconnected)) == []
    poll_until(client, fake_clock, lambda event: isinstance(event, Connected))
    peer, _ = listener.accept()
    with peer:
        peer.sendall(b"whole\n")
        assert lines(poll_until(client, fake_clock, is_line)) == [b"whole"]


# Backoff


def attempt_offsets(client: StatsClient, clock: FakeClock, attempts: list[float]) -> list[float]:
    start = clock.monotonic()
    for _ in range(64):  # 8 s in exact binary steps
        client.poll(0)
        clock.advance(0.125)
    return [attempt - start for attempt in attempts]


def test_no_attempt_before_the_backoff_is_due(
    make_client: Callable[..., StatsClient], fake_clock: FakeClock
) -> None:
    attempts: list[float] = []

    def refuse(address: tuple[str, int], timeout_s: float) -> socket.socket:
        assert (address, timeout_s) == ((HOST, 1), 1.0)
        attempts.append(fake_clock.monotonic())
        raise ConnectionRefusedError(errno.ECONNREFUSED, "refused")

    client = make_client(1, connect=refuse)
    offsets = attempt_offsets(client, fake_clock, attempts)
    assert offsets == [0.0, 0.25, 0.75, 1.75, 3.75, 5.75, 7.75]
    assert not client.connected


def test_backoff_grows_when_the_server_accepts_and_closes(
    make_client: Callable[..., StatsClient], fake_clock: FakeClock
) -> None:
    attempts: list[float] = []

    def accept_and_close(address: tuple[str, int], timeout_s: float) -> socket.socket:
        attempts.append(fake_clock.monotonic())
        ours, theirs = socket.socketpair()
        theirs.close()
        return ours

    offsets = attempt_offsets(make_client(1, connect=accept_and_close), fake_clock, attempts)
    gaps = [later - earlier for earlier, later in zip(offsets, offsets[1:], strict=False)]
    assert gaps == [0.375, 0.625, 1.125, 2.125, 2.125]  # one step to see the close, then the delay


def test_received_data_resets_the_backoff(
    make_client: Callable[..., StatsClient], fake_clock: FakeClock
) -> None:
    attempts: list[float] = []

    def third_time_lucky(address: tuple[str, int], timeout_s: float) -> socket.socket:
        attempts.append(fake_clock.monotonic())
        if len(attempts) != 3:
            raise ConnectionRefusedError(errno.ECONNREFUSED, "refused")
        ours, theirs = socket.socketpair()
        with theirs:
            theirs.sendall(b"line\n")
        return ours

    offsets = attempt_offsets(make_client(1, connect=third_time_lucky), fake_clock, attempts)
    # The third connects at 0.75, delivers at 0.875, and is lost at 1.0.
    assert offsets[:5] == [0.0, 0.25, 0.75, 1.25, 1.75]


@pytest.mark.parametrize(
    "error", [ConnectionResetError(errno.ECONNRESET, "x"), TimeoutError(errno.ETIMEDOUT, "x")]
)
def test_receive_error_is_a_disconnect(
    error: OSError, make_client: Callable[..., StatsClient]
) -> None:
    class Broken(socket.socket):
        def recv(self, bufsize: int, flags: int = 0, /) -> bytes:
            raise error

    client = make_client(1, connect=lambda address, timeout_s: Broken())
    client.poll(0)
    (event,) = client.poll(0)
    assert isinstance(event, Disconnected)
    assert not client.connected


def test_close_is_final(
    listener: socket.socket, make_client: Callable[..., StatsClient], fake_clock: FakeClock
) -> None:
    client = make_client(listener.getsockname()[1])
    client.poll()
    client.close()
    client.close()
    fake_clock.advance(60)
    assert client.poll(0) == []
    assert not client.connected


@pytest.mark.parametrize("host", ["a..b", "x" * 64, "a\0b"])
def test_malformed_host_is_a_failed_attempt(host: str, fake_clock: FakeClock) -> None:
    client = StatsClient(host, 1, clock=fake_clock)
    for _ in range(3):
        assert client.poll(0) == []
        assert not client.connected
        fake_clock.advance(2.0)
