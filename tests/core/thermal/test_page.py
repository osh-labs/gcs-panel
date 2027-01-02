from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from gcspanel.clock import FakeClock, SystemClock
from gcspanel.sim.temperature_page import TemperaturePageServer, page_body
from gcspanel.thermal.page import TemperaturePage, http_fetch, parse_page
from gcspanel.thermal.types import PageReading

TIMEOUT_S = 0.6
SLACK_S = 0.5

# --- parser ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "soc", "radio"),
    [
        (b'{"soc":46,"radio":39}', 46.0, 39.0),
        (b'{"soc":46.5,"radio":-12}', 46.5, -12.0),
        (b'{"soc":null,"radio":39}', None, 39.0),
        (b'{"soc":46,"radio":null}', 46.0, None),
        (b'{"soc":0,"radio":0}', None, None),
        (b'{"soc":-40,"radio":200}', None, None),
        (b'{"soc":-39.9,"radio":199.9}', -39.9, 199.9),
        (b'{"soc":1e400,"radio":-1e400}', None, None),
        (b'{"soc":"46","radio":"hot"}', None, None),
        (b'{"soc":true,"radio":false}', None, None),
        (b'{"soc":[46],"radio":{"a":1}}', None, None),
        (b'{"soc":46}', 46.0, None),
        (b"{}", None, None),
        (b'{"soc":46,"radio":39,"fan":1}', 46.0, 39.0),
    ],
)
def test_parse_page_values(body: bytes, soc: float | None, radio: float | None) -> None:
    assert parse_page(body, 5.0) == PageReading(t_mono=5.0, soc_temp_c=soc, radio_temp_c=radio)


@pytest.mark.parametrize(
    "body",
    [b"", b"not json", b"[46, 39]", b"46", b'"soc"', b"null", b"\xff\xfe{}", b"{" * 100_000],
)
def test_parse_page_refuses_other_forms(body: bytes) -> None:
    assert parse_page(body, 5.0) is None


# --- reader with a fake fetch ---------------------------------------------------------------


class FakeFetch:
    def __init__(self, clock: FakeClock, *, takes_s: float = 0.0) -> None:
        self.clock = clock
        self.takes_s = takes_s
        self.calls: list[float] = []
        self.answer: bytes | Exception = page_body(46, 39)

    def __call__(self, url: str, timeout_s: float) -> bytes:
        self.calls.append(self.clock.monotonic())
        self.clock.advance(self.takes_s)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


URL = "http://127.0.0.1:9/t"
type Sim = tuple[TemperaturePageServer, list[bytes | None], list[int]]


def make(clock: FakeClock, fetch: FakeFetch, interval_s: float = 2.0) -> TemperaturePage:
    return TemperaturePage(
        URL, clock=clock, interval_s=interval_s, timeout_s=1.5, fetch=fetch, threaded=False
    )


def test_one_request_per_interval_and_none_between() -> None:
    clock = FakeClock(mono=100.0)
    fetch = FakeFetch(clock)
    page = make(clock, fetch)
    assert page.detail == "waiting"
    assert not page.ok
    assert fetch.calls == []
    assert len(page.poll()) == 1
    for _ in range(15):
        clock.advance(0.125)
        assert page.poll() == []
    clock.advance(0.125)
    assert len(page.poll()) == 1
    assert fetch.calls == [100.0, pytest.approx(102.0)]
    assert page.ok
    assert page.detail == "answering"


def test_a_failure_gives_no_reading_and_keeps_the_pace() -> None:
    clock = FakeClock(mono=100.0)
    fetch = FakeFetch(clock)
    fetch.answer = OSError(f"{URL} refused")
    page = make(clock, fetch)
    assert page.poll() == []
    assert not page.ok
    assert page.detail == "no answer"
    clock.advance(1.875)
    page.poll()
    clock.advance(0.125)
    page.poll()
    assert fetch.calls == [100.0, pytest.approx(102.0)]
    fetch.answer = page_body(50, 40)
    clock.advance(2.0)
    assert len(page.poll()) == 1
    assert page.ok


def test_an_unreadable_answer_is_not_a_reading() -> None:
    clock = FakeClock()
    fetch = FakeFetch(clock)
    fetch.answer = b"<html>"
    page = make(clock, fetch)
    assert page.poll() == []
    assert not page.ok
    assert page.detail == "unreadable answer"


def test_the_reading_has_the_time_the_answer_was_complete() -> None:
    clock = FakeClock(mono=100.0)
    fetch = FakeFetch(clock, takes_s=0.75)
    page = make(clock, fetch)
    [reading] = page.poll()
    assert reading.t_mono == pytest.approx(100.75)
    # The next request is due two seconds after the start of the last one.
    clock.advance(1.25)
    assert len(page.poll()) == 1
    assert fetch.calls == [100.0, pytest.approx(102.0)]


def test_nothing_after_close() -> None:
    clock = FakeClock()
    fetch = FakeFetch(clock)
    page = make(clock, fetch)
    page.poll()
    page.close()
    clock.advance(10.0)
    assert page.poll() == []
    assert len(fetch.calls) == 1


def test_detail_never_holds_the_address() -> None:
    clock = FakeClock()
    fetch = FakeFetch(clock)
    page = make(clock, fetch)
    for answer in (page_body(1, 2), OSError(URL), b"{", ValueError(URL)):
        fetch.answer = answer
        page.poll()
        assert "127.0.0.1" not in page.detail
        assert page.detail in {"waiting", "answering", "no answer", "unreadable answer"}
        clock.advance(2.0)


# --- real fetch against loopback servers ----------------------------------------------------


@pytest.fixture
def sim() -> Iterator[Sim]:
    answers: list[bytes | None] = [page_body(46, 39)]
    hits = [0]

    def answer() -> bytes | None:
        hits[0] += 1
        return answers[0]

    srv = TemperaturePageServer(0, answer)
    srv.start()
    yield srv, answers, hits
    srv.stop()


def test_fetch_reads_the_simulated_page(sim: Sim) -> None:
    srv, _, _ = sim
    assert http_fetch(srv.url, TIMEOUT_S) == b'{"soc":46,"radio":39}'
    page = TemperaturePage(
        srv.url, clock=SystemClock(), interval_s=1.0, timeout_s=TIMEOUT_S, threaded=False
    )
    [reading] = page.poll()
    assert (reading.soc_temp_c, reading.radio_temp_c) == (46.0, 39.0)


def test_fetch_refuses_status_503(sim: Sim) -> None:
    srv, answers, _ = sim
    answers[0] = None
    with pytest.raises(OSError) as info:
        http_fetch(srv.url, TIMEOUT_S)
    assert "127.0.0.1" not in str(info.value)


def test_fetch_refuses_a_body_over_1024_bytes(
    sim: Sim,
) -> None:
    srv, answers, _ = sim
    answers[0] = b" " * 1024 + b"{}"
    with pytest.raises(OSError):
        http_fetch(srv.url, TIMEOUT_S)
    answers[0] = b" " * 1022 + b"{}"
    assert len(http_fetch(srv.url, TIMEOUT_S)) == 1024


class _Serve:
    """A loopback HTTP server with a given handler, for the redirect test."""

    def __init__(self, handler: type[BaseHTTPRequestHandler]) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = int(self.server.server_address[1])
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def test_a_redirect_is_not_followed(sim: Sim) -> None:
    target, _, hits = sim

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(302)
            self.send_header("Location", target.url)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    redirect = _Serve(Redirect)
    try:
        with pytest.raises(OSError):
            http_fetch(f"http://127.0.0.1:{redirect.port}/", TIMEOUT_S)
    finally:
        redirect.close()
    assert hits[0] == 0


class _RawServer:
    """Accepts connections and hands each to `serve`, on its own thread."""

    def __init__(self, serve: Callable[[socket.socket], None]) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.port = int(self.sock.getsockname()[1])
        self.stopping = threading.Event()
        self._serve = serve
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while not self.stopping.is_set():
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn: socket.socket) -> None:
        with closing(conn):
            try:
                self._serve(conn)
            except OSError:
                pass

    def close(self) -> None:
        self.stopping.set()
        self.sock.close()


def _silent(stopping: threading.Event) -> Callable[[socket.socket], None]:
    def serve(conn: socket.socket) -> None:
        stopping.wait(10.0)

    return serve


def _byte_at_a_time(stopping: threading.Event) -> Callable[[socket.socket], None]:
    def serve(conn: socket.socket) -> None:
        conn.recv(4096)
        head = b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n"
        for i in range(10_000):
            if stopping.is_set():
                return
            conn.sendall(head[i : i + 1] if i < len(head) else b"X")
            time.sleep(0.02)

    return serve


@pytest.mark.parametrize("behavior", [_silent, _byte_at_a_time])
def test_slow_servers_end_within_the_timeout(
    behavior: Callable[[threading.Event], Callable[[socket.socket], None]],
) -> None:
    stopping = threading.Event()
    raw = _RawServer(behavior(stopping))
    try:
        started = time.monotonic()
        with pytest.raises(OSError):
            http_fetch(f"http://127.0.0.1:{raw.port}/", TIMEOUT_S)
        assert time.monotonic() - started < TIMEOUT_S + SLACK_S
    finally:
        stopping.set()
        raw.close()


def test_a_closed_port_is_no_answer() -> None:
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as probe:
        probe.bind(("127.0.0.1", 0))
        port = int(probe.getsockname()[1])
    started = time.monotonic()
    with pytest.raises(OSError):
        http_fetch(f"http://127.0.0.1:{port}/", TIMEOUT_S)
    assert time.monotonic() - started < TIMEOUT_S + SLACK_S
    page = TemperaturePage(
        f"http://127.0.0.1:{port}/",
        clock=SystemClock(),
        interval_s=1.0,
        timeout_s=TIMEOUT_S,
        threaded=False,
    )
    assert page.poll() == []
    assert page.detail == "no answer"


def test_poll_does_not_wait_while_a_request_hangs() -> None:
    stopping = threading.Event()
    raw = _RawServer(_silent(stopping))
    page = TemperaturePage(
        f"http://127.0.0.1:{raw.port}/", clock=SystemClock(), interval_s=1.0, timeout_s=2.0
    )
    try:
        for _ in range(10):
            started = time.monotonic()
            assert page.poll() == []
            assert time.monotonic() - started < 0.05
            time.sleep(0.03)
        assert page.detail == "waiting"
    finally:
        page.close()
        stopping.set()
        raw.close()


def test_at_most_16_readings_are_kept(sim: Sim) -> None:
    srv, _, hits = sim
    page = TemperaturePage(srv.url, clock=SystemClock(), interval_s=0.005, timeout_s=TIMEOUT_S)
    try:
        assert page.poll() == []
        deadline = time.monotonic() + 10.0
        while hits[0] < 20 and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.05)
        readings = page.poll()
    finally:
        page.close()
    assert hits[0] >= 20
    assert len(readings) == 16
    times = [r.t_mono for r in readings]
    assert times == sorted(times)
    assert page.poll() == []


# --- faults that must not end the reader -----------------------------------------------------

HUGE = "9" * 400


@pytest.mark.parametrize(
    "body",
    [
        f'{{"soc":{HUGE},"radio":-{HUGE}}}'.encode(),
        f'{{"soc":{HUGE}.5,"radio":1{"0" * 400}e-398}}'.encode(),
    ],
)
def test_parse_page_huge_numbers_give_no_value(body: bytes) -> None:
    assert len(body) <= 1024
    reading = parse_page(body, 5.0)
    assert reading is not None
    assert reading.soc_temp_c is None


def test_parse_page_never_raises_for_a_body_of_the_wrong_type() -> None:
    assert parse_page(object(), 5.0) is None  # type: ignore[arg-type]


def _wait_for(condition: Callable[[], bool], timeout_s: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def test_the_reader_thread_survives_a_huge_number(sim: Sim) -> None:
    srv, answers, hits = sim
    answers[0] = f'{{"soc":{HUGE},"radio":{HUGE}}}'.encode()
    page = TemperaturePage(srv.url, clock=SystemClock(), interval_s=0.02, timeout_s=TIMEOUT_S)
    try:
        page.poll()
        assert _wait_for(lambda: hits[0] >= 2)
        [first, *_] = page.poll()
        assert (first.soc_temp_c, first.radio_temp_c) == (None, None)
        answers[0] = page_body(46, 39)
        assert _wait_for(lambda: any(r.soc_temp_c == 46.0 for r in page.poll()))
        assert page.ok
        assert page.detail == "answering"
    finally:
        page.close()


def test_the_reader_thread_survives_any_fault() -> None:
    calls: list[int] = []
    answer: list[object] = [object()]

    def fetch(url: str, timeout_s: float) -> bytes:
        calls.append(1)
        if isinstance(answer[0], BaseException):
            raise answer[0]
        return answer[0]  # type: ignore[return-value]

    page = TemperaturePage(
        URL, clock=SystemClock(), interval_s=0.02, timeout_s=TIMEOUT_S, fetch=fetch
    )
    try:
        page.poll()
        assert _wait_for(lambda: len(calls) >= 2 and page.detail == "unreadable answer")
        assert not page.ok
        answer[0] = RuntimeError(URL)
        assert _wait_for(lambda: page.detail == "no answer")
        assert not page.ok
        assert "127.0.0.1" not in page.detail
        answer[0] = page_body(50, 40)
        assert _wait_for(lambda: page.ok and page.detail == "answering")
        assert any(r.soc_temp_c == 50.0 for r in page.poll())
    finally:
        page.close()
