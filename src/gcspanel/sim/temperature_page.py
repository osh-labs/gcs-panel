"""A loopback stand-in for the air unit's temperature page.

Written from the plan's description of the page (one JSON object with the processor and the
radio temperature, `null` for a sensor that cannot be read). It is not a copy of the owner's
script, and it binds 127.0.0.1 only.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PATH = "/"

_START_C = 40
_RISE_C_PER_MIN = 20
_MAX_C = 95
_RADIO_BELOW_C = 7
_JOIN_TIMEOUT_S = 5.0


def page_body(soc: int | None, radio: int | None) -> bytes:
    """The answer of the page: `{"soc":<int|null>,"radio":<int|null>}`."""
    return json.dumps({"soc": soc, "radio": radio}, separators=(",", ":")).encode("utf-8")


def ramp(elapsed_s: float) -> bytes:
    """Processor 40 C rising 20 C per minute to 95 C at most, in whole degrees; radio 7 C lower."""
    elapsed = max(0.0, elapsed_s)
    soc = min(_MAX_C, _START_C + int(elapsed * _RISE_C_PER_MIN // 60))
    return page_body(soc, soc - _RADIO_BELOW_C)


class TemperaturePageServer:
    """Answers every GET with status 200 and `answer()`, or status 503 when it gives `None`.

    Port 0 picks a free port. The server binds 127.0.0.1 only.
    """

    def __init__(self, port: int, answer: Callable[[], bytes | None]) -> None:
        if not 0 <= port <= 65535:
            raise ValueError("port must be 0 to 65535")
        self._port = port
        self._answer = answer
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        if self._server is None:
            return self._port
        return int(self._server.server_address[1])

    @property
    def url(self) -> str:
        return f"http://{HOST}:{self.port}{PATH}"

    def start(self) -> None:
        if self._server is not None:
            raise RuntimeError("the server is already running")
        answer = self._answer

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - name fixed by the standard library
                try:
                    body = answer()
                except Exception:  # a failing answer is a server fault, not a crash
                    body = None
                if body is None:
                    self.send_response(503)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

        server = ThreadingHTTPServer((HOST, self._port), Handler)
        server.daemon_threads = True
        self._server = server
        self._thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        server, thread = self._server, self._thread
        if server is None:
            return
        server.shutdown()
        server.server_close()
        if thread is not None:
            thread.join(_JOIN_TIMEOUT_S)
        self._port = int(server.server_address[1])
        self._server = None
        self._thread = None
