"""Reader of the air unit's temperature page.

The page answers an HTTP GET with one JSON object, `{"soc": <number|null>, "radio": <number|null>}`.
Requests run on one daemon thread so that the engine never waits for the radio link. No text
produced here holds the address of the page.
"""

from __future__ import annotations

import http.client
import json
import math
import socket
import threading
from collections import deque
from collections.abc import Callable
from urllib.parse import urlsplit

from gcspanel.clock import Clock
from gcspanel.thermal.types import PageReading

MAX_BODY_BYTES = 1024
MAX_READINGS = 16
_LOW_C = -40.0
_HIGH_C = 200.0

DETAIL_WAITING = "waiting"
DETAIL_ANSWERING = "answering"
DETAIL_NO_ANSWER = "no answer"
DETAIL_UNREADABLE = "unreadable answer"

type Fetch = Callable[[str, float], bytes]


def _temperature(value: object) -> float | None:
    # bool is a subclass of int, and `true` is not a temperature.
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if isinstance(value, int) and not _LOW_C < value < _HIGH_C:
        return None  # a huge integer would overflow float()
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(number) or number == 0 or not _LOW_C < number < _HIGH_C:
        return None
    return number


def parse_page(body: bytes, t_mono: float) -> PageReading | None:
    """A reading from one answer, or `None` when it is not a JSON object. Never raises."""
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception:  # not UTF-8, not JSON, too deep, or not bytes at all
        return None
    if not isinstance(data, dict):
        return None
    try:
        return PageReading(
            t_mono=t_mono,
            soc_temp_c=_temperature(data.get("soc")),
            radio_temp_c=_temperature(data.get("radio")),
        )
    except Exception:
        return None


def http_fetch(url: str, timeout_s: float) -> bytes:
    """One GET. Status 200 and at most 1024 bytes, within `timeout_s` in all; else `OSError`.

    The standard `http.client` follows no redirect and uses no proxy. The error text never holds
    the address.
    """
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port or 80
    except ValueError:
        raise OSError("page address cannot be read") from None
    if parts.scheme != "http" or not host:
        raise OSError("page address cannot be read")
    path = parts.path or "/"

    expired = threading.Event()
    conn = http.client.HTTPConnection(host, port, timeout=timeout_s)

    def expire() -> None:
        # Ends a request that is still running at the deadline, whatever it is waiting for.
        expired.set()
        sock = conn.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    timer = threading.Timer(timeout_s, expire)
    timer.daemon = True
    timer.start()
    try:
        conn.connect()
        if expired.is_set():
            raise OSError("page did not answer in time")
        conn.request("GET", path, headers={"Accept": "application/json", "Connection": "close"})
        response = conn.getresponse()
        if response.status != 200:
            raise OSError(f"page answered with status {response.status}")
        body = response.read(MAX_BODY_BYTES + 1)
        if len(body) > MAX_BODY_BYTES:
            raise OSError("page answer is too long")
        if expired.is_set():
            raise OSError("page did not answer in time")
        return body
    except OSError:
        if expired.is_set():
            raise OSError("page did not answer in time") from None
        raise OSError("page did not answer") from None
    except Exception:
        raise OSError("page did not answer") from None
    finally:
        timer.cancel()
        conn.close()


class TemperaturePage:
    """Asks the page every `interval_s` and keeps the answers until `poll`.

    The first request starts at the first `poll`. The next starts `interval_s` after the start of
    the last one, or at once when that one took longer. Requests never overlap, and a failure
    does not change the pace. With `threaded=False`, `poll` makes a due request itself.
    """

    def __init__(
        self,
        url: str,
        *,
        clock: Clock,
        interval_s: float,
        timeout_s: float,
        fetch: Fetch | None = None,
        threaded: bool = True,
    ) -> None:
        if interval_s <= 0 or timeout_s <= 0:
            raise ValueError("interval and timeout must be above zero")
        self._url = url
        self._clock = clock
        self._interval_s = interval_s
        self._timeout_s = timeout_s
        self._fetch: Fetch = fetch if fetch is not None else http_fetch
        self._threaded = threaded
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._readings: deque[PageReading] = deque(maxlen=MAX_READINGS)
        self._ok = False
        self._detail = DETAIL_WAITING
        self._closed = False
        self._due: float | None = None
        self._thread: threading.Thread | None = None

    @property
    def ok(self) -> bool:
        with self._lock:
            return self._ok

    @property
    def detail(self) -> str:
        with self._lock:
            return self._detail

    def poll(self) -> list[PageReading]:
        try:
            if self._threaded:
                self._ensure_thread()
            else:
                self._request_if_due()
            with self._lock:
                readings = list(self._readings)
                self._readings.clear()
            return readings
        except Exception:
            return []

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._readings.clear()
        self._wake.set()

    def _ensure_thread(self) -> None:
        with self._lock:
            if self._closed or self._thread is not None:
                return
            self._thread = threading.Thread(target=self._run, name="temperature-page", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        due = self._clock.monotonic()
        while True:
            with self._lock:
                if self._closed:
                    return
            wait_s = due - self._clock.monotonic()
            if wait_s > 0:
                self._wake.wait(wait_s)
                continue
            started = self._clock.monotonic()
            try:
                self._request()
            except Exception:  # no fault may end the thread; only `close` does
                self._store(None, DETAIL_NO_ANSWER)
            due = started + self._interval_s

    def _request_if_due(self) -> None:
        now = self._clock.monotonic()
        with self._lock:
            if self._closed:
                return
            if self._due is None:
                self._due = now
            if now < self._due:
                return
            self._due = now + self._interval_s
        self._request()

    def _request(self) -> None:
        try:
            body = self._fetch(self._url, self._timeout_s)
        except Exception:
            self._store(None, DETAIL_NO_ANSWER)
            return
        try:
            reading = parse_page(body, self._clock.monotonic())
        except Exception:
            reading = None
        self._store(reading, DETAIL_ANSWERING if reading is not None else DETAIL_UNREADABLE)

    def _store(self, reading: PageReading | None, detail: str) -> None:
        with self._lock:
            if self._closed:
                return
            self._ok = reading is not None
            self._detail = detail
            if reading is not None:
                self._readings.append(reading)
