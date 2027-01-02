from __future__ import annotations

import http.client
import json
from collections.abc import Iterator

import pytest

from gcspanel.sim.temperature_page import TemperaturePageServer, page_body, ramp


@pytest.fixture
def server() -> Iterator[TemperaturePageServer]:
    answers: list[bytes | None] = [page_body(46, 39)]
    srv = TemperaturePageServer(0, lambda: answers[0])
    srv.answers = answers  # type: ignore[attr-defined]
    srv.start()
    yield srv
    srv.stop()


def get(srv: TemperaturePageServer, path: str = "/") -> tuple[int, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def test_page_body_is_the_json_object_of_the_page() -> None:
    assert page_body(46, 39) == b'{"soc":46,"radio":39}'
    assert json.loads(page_body(None, None)) == {"soc": None, "radio": None}


@pytest.mark.parametrize(
    ("elapsed_s", "soc", "radio"),
    [(0.0, 40, 33), (60.0, 60, 53), (600.0, 95, 88), (-5.0, 40, 33), (30.0, 50, 43)],
)
def test_ramp(elapsed_s: float, soc: int, radio: int) -> None:
    assert json.loads(ramp(elapsed_s)) == {"soc": soc, "radio": radio}


def test_binds_loopback_only_and_picks_a_free_port(server: TemperaturePageServer) -> None:
    assert server._server is not None
    assert server._server.server_address[0] == "127.0.0.1"
    assert server.port > 0
    assert server.url == f"http://127.0.0.1:{server.port}/"


def test_answers_every_get_with_the_body(server: TemperaturePageServer) -> None:
    assert get(server) == (200, b'{"soc":46,"radio":39}')
    assert get(server, "/any/path") == (200, b'{"soc":46,"radio":39}')


def test_answers_503_for_none(server: TemperaturePageServer) -> None:
    server.answers[0] = None  # type: ignore[attr-defined]
    status, _ = get(server)
    assert status == 503


def test_refuses_a_port_out_of_range() -> None:
    with pytest.raises(ValueError):
        TemperaturePageServer(70000, lambda: None)
