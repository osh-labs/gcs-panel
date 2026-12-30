from __future__ import annotations

import json
from typing import Any

import pytest

from gcspanel.wfb.model import (
    AntennaEntry,
    ParseError,
    RxMetrics,
    RxRecord,
    RxState,
    SettingsRecord,
    TxRecord,
    UnknownRecord,
    antenna_views,
    best_antenna,
    channel_to_freq_mhz,
    is_gap,
    linear_mean_db,
    parse_line,
    resolve_interval,
    rx_metrics,
    rx_state,
)

SESSION = {"fec_type": "VDM_RS", "fec_k": 8, "fec_n": 12}


def encode(obj: object) -> bytes:
    return json.dumps(obj).encode()


def parse_rx(packets: object, **extra: Any) -> RxRecord:
    line = {"type": "rx", "id": "video rx", "packets": packets, "session": SESSION, **extra}
    rec = parse_line(encode(line))
    assert isinstance(rec, RxRecord)
    return rec


def counts(**interval: int) -> dict[str, list[int]]:
    return {key: [value, value * 10] for key, value in interval.items()}


def metrics(rec: RxRecord, interval_s: float = 1.0) -> RxMetrics:
    return rx_metrics(rec, interval_s=interval_s, interval_assumed=False)


def state(rec: RxRecord) -> RxState:
    return rx_state(connected=True, record=rec, age_s=0.0, stale_after_s=3.0, metrics=metrics(rec))


def antenna(ant: int, pkt_recv: int | None, rssi_avg: int | None) -> AntennaEntry:
    return AntennaEntry(ant, 5825, 1, 20, pkt_recv, None, rssi_avg, None, None, None, None)


def with_antennas(*entries: AntennaEntry) -> RxRecord:
    return RxRecord("video rx", None, {}, {}, entries, None, False)


# Parsing


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        (b"", "not valid JSON"),
        (b"{", "not valid JSON"),
        (b"[" * 100_000, "not valid JSON"),
        (b'{"type":"rx","id":' + b"9" * 5000 + b"}", "not valid JSON"),
        (b'{"type":"\xff"}', "not valid UTF-8"),
        (b"[]", "not a JSON object"),
        (b"null", "not a JSON object"),
        (b"1", "not a JSON object"),
        (b'{"type":"rx"}', "rx record without a stream id"),
        (b'{"type":"tx","id":5}', "tx record without a stream id"),
        (b"x" * 65536, "not valid JSON"),
    ],
    ids=range(11),
)
def test_unusable_line_gives_parse_error(line: bytes, reason: str) -> None:
    assert parse_line(line) == ParseError(reason)


@pytest.mark.parametrize(
    ("line", "record_type"),
    [(b'{"type":"new"}', "new"), (b"{}", None), (b'{"type":[]}', None)],
)
def test_unknown_type(line: bytes, record_type: str | None) -> None:
    assert parse_line(line) == UnknownRecord(record_type)


def test_unknown_keys_are_ignored() -> None:
    rec = parse_rx(counts(all=1, novel=7), extra={"a": 1}, rx_ant_stats=[{"ant": 1, "novel": 2}])
    assert rec.interval == {"all": 1, "novel": 7}
    assert rec.antennas == (AntennaEntry(1, *[None] * 10),)


def test_long_line_is_parsed() -> None:
    assert parse_rx(counts(all=1), padding="x" * 65536).interval == {"all": 1}


def test_missing_keys_give_none() -> None:
    rx = parse_line(b'{"type":"rx","id":"video rx"}')
    assert rx == RxRecord("video rx", None, {}, {}, (), None, False)
    tx = parse_line(b'{"type":"tx","id":"video tx"}')
    assert tx == TxRecord("video tx", None, {}, {}, ())
    settings = parse_line(b'{"type":"settings"}')
    assert settings == SettingsRecord({"type": "settings"}, None, None, None, None)


@pytest.mark.parametrize(
    "pair",
    [
        5,
        None,
        "ab",
        [],
        [1],
        [1, 2, 3],
        {"0": 1},
        [None, 1],
        ["1", 2],
        [True, 1],
        [-1, 1],
        [1.5, 2],
    ],
    ids=str,
)
def test_malformed_pair_is_dropped(pair: object) -> None:
    rec = parse_rx({"all": [3, 4], "out": pair})
    assert rec.interval == {"all": 3}
    assert rec.total == {"all": 4}


@pytest.mark.parametrize("value", [None, 5, "x", [], [1]], ids=str)
def test_wrong_container_types_are_tolerated(value: object) -> None:
    rec = parse_rx(value, rx_ant_stats=value, timestamp="x")
    assert (rec.interval, rec.antennas, rec.timestamp) == ({}, (), None)
    tx = parse_line(encode({"type": "tx", "id": "a tx", "packets": value, "tx_ant_stats": value}))
    assert tx == TxRecord("a tx", None, {}, {}, ())
    settings = parse_line(encode({"type": "settings", "settings": {"common": value}}))
    assert isinstance(settings, SettingsRecord)
    assert settings.version is None


@pytest.mark.parametrize("text", [b"NaN", b"Infinity", b"1" + b"0" * 400, b"true"])
def test_unusable_timestamp_is_none(text: bytes) -> None:
    rec = parse_line(b'{"type":"rx","id":"video rx","timestamp":' + text + b"}")
    assert isinstance(rec, RxRecord)
    assert rec.timestamp is None


def test_settings_repr_hides_the_configuration() -> None:
    assert "secret-value" not in repr(parse_line(b'{"type":"settings","x":"secret-value"}'))


# Counters and metrics


def test_frags_is_the_expected_count() -> None:
    # 10 blocks of fec_n = 12 give 120 expected fragments; 30 of them did not arrive.
    m = metrics(parse_rx(counts(all=90, frags=120, frags_lost=30, out=80, lost=0, fec_rec=20)))
    assert m.loss_before_fec == 0.25  # not 30 / (120 + 30)
    assert m.loss_after_fec == 0.0


def test_dead_link_is_no_signal_and_not_zero_loss() -> None:
    rec = parse_rx(counts(all=0, frags=0, frags_lost=0, out=0, lost=0, out_bytes=0))
    m = metrics(rec)
    assert (m.loss_before_fec, m.loss_after_fec, m.out_bitrate_bps) == (None, None, 0.0)
    assert state(rec) is RxState.NO_SIGNAL


def test_absent_counters_give_none() -> None:
    assert metrics(parse_rx({})) == RxMetrics(None, None, None, None, None, 1.0, False)


@pytest.mark.parametrize(
    ("present", "errors"),
    [({"dec_err": 2}, 2), ({"bad": 3}, 3), ({"dec_err": 2, "bad": 3}, 5), ({"bad": 0}, 0)],
)
def test_errors(present: dict[str, int], errors: int) -> None:
    assert metrics(parse_rx(counts(**present))).errors == errors


def test_25_01_has_no_loss_before_fec_and_no_session_state() -> None:
    packets = counts(all=9, all_bytes=9, dec_err=0, dec_ok=9, fec_rec=0, lost=0, bad=0, out=8)
    rec = parse_rx(packets, session=None)
    assert metrics(rec).loss_before_fec is None
    assert state(rec) is RxState.OK


@pytest.mark.parametrize(
    ("session", "expected"),
    [(None, RxState.NO_SESSION), (SESSION, RxState.OK), ("odd", RxState.OK)],
)
def test_session_with_packets(session: object, expected: RxState) -> None:
    rec = parse_rx(counts(all=9, out=8, lost=0, frags=12, frags_lost=0), session=session)
    assert state(rec) is expected


@pytest.mark.parametrize(
    ("log_interval", "expected"),
    [(500, (0.5, False)), (None, (1.0, True)), (0, (1.0, True)), ("500", (1.0, True))],
)
def test_interval_from_settings(log_interval: object, expected: tuple[float, bool]) -> None:
    line = {"type": "settings", "settings": {"common": {"log_interval": log_interval}}}
    settings = parse_line(encode(line))
    assert isinstance(settings, SettingsRecord)
    assert resolve_interval(settings, 1000) == expected


def test_interval_without_settings_is_assumed() -> None:
    assert resolve_interval(None, 1000) == (1.0, True)
    assert rx_metrics(parse_rx({}), interval_s=1.0, interval_assumed=True).interval_assumed


def test_bitrate_uses_the_interval() -> None:
    assert metrics(parse_rx(counts(out_bytes=1000)), interval_s=0.5).out_bitrate_bps == 16000.0


def test_rates_do_not_depend_on_totals_or_timestamps() -> None:
    def at(timestamp: float | None, total: int) -> RxMetrics:
        packets = {
            key: [value, total]
            for key, value in (("out", 99), ("lost", 1), ("out_bytes", 1000), ("fec_rec", 2))
        }
        return metrics(parse_rx(packets, timestamp=timestamp))

    first = at(None, 5000)
    assert first.loss_after_fec == 0.01
    assert at(100.0, 5000) == first
    assert at(102.0, 10) == first  # a dropped record, then a counter reset
    assert at(50.0, 10) == first  # a backward timestamp


@pytest.mark.parametrize(
    ("previous", "current", "gap"),
    [
        (None, 10.0, False),
        (10.0, None, False),
        (10.0, 10.5, False),
        (10.0, 10.75, False),
        (10.0, 11.0, True),
        (10.0, 5.0, False),
    ],
)
def test_is_gap(previous: float | None, current: float | None, gap: bool) -> None:
    assert is_gap(previous, current, 0.5) is gap


# Antennas


def test_antenna_id_with_remote_address() -> None:
    # 127.0.0.1 as an integer, adapter 2, antenna 1.
    entry = antenna((0x7F000001 << 32) | (2 << 8) | 1, 1, -50)
    assert (entry.remote_addr, entry.adapter_index, entry.antenna_index) == (0x7F000001, 2, 1)


def test_view_uses_the_entry_with_most_packets() -> None:
    low, high = antenna(256, 5, -40), antenna(256, 50, -60)
    other, silent = antenna(0, None, -70), antenna(0, 0, -71)
    views = antenna_views(with_antennas(low, high, other, silent))
    assert [(v.adapter_index, v.antenna_index, v.remote_addr, v.entry) for v in views] == [
        (0, 0, 0, silent),
        (1, 0, 0, high),
    ]


def test_same_index_on_two_nodes_gives_two_views() -> None:
    views = antenna_views(with_antennas(antenna(1 << 32, 1, -50), antenna(0, 1, -60)))
    assert [v.remote_addr for v in views] == [0, 1]


def test_no_antennas() -> None:
    assert antenna_views(with_antennas()) == ()
    assert best_antenna(()) is None


def test_best_antenna_needs_packets_and_a_value() -> None:
    views = antenna_views(
        with_antennas(
            antenna(0, 0, -10),
            antenna(1, None, -20),
            antenna(2, 9, None),
            antenna(3, 9, -60),
            antenna(4, 1, -50),
        )
    )
    best = best_antenna(views)
    assert best is not None
    assert best.antenna_index == 4
    assert best_antenna(views[:3]) is None


def test_snr_zero_is_not_reported() -> None:
    rec = parse_rx({}, rx_ant_stats=[{"ant": 0, "snr_min": 0, "snr_avg": 12, "snr_max": 20}])
    entry = rec.antennas[0]
    assert (entry.snr_min, entry.snr_avg, entry.snr_max) == (None, 12, 20)


def test_linear_mean() -> None:
    # 1e-5 mW and 1e-6 mW average to 5.5e-6 mW.
    assert linear_mean_db([-50, -60]) == pytest.approx(-52.5964, abs=1e-4)
    assert linear_mean_db(iter([-50.0])) == -50.0
    assert linear_mean_db([]) is None
    assert linear_mean_db([1e6, -1e6]) == pytest.approx(1e6, abs=4)


@pytest.mark.parametrize(
    ("channel", "freq"),
    [
        (0, None),
        (1, 2412),
        (13, 2472),
        (14, 2484),
        (15, None),
        (31, None),
        (32, 5160),
        (165, 5825),
        (177, 5885),
        (178, None),
    ],
)
def test_channel_to_freq(channel: int, freq: int | None) -> None:
    assert channel_to_freq_mhz(channel) == freq
