"""Contract for every consumer of `gcspanel.wfb.model`.

The lines are written by hand from the documented wire format [SOURCE]. They are not captures.
"""

from __future__ import annotations

import pytest

from gcspanel.wfb.model import (
    AntennaEntry,
    RxMetrics,
    RxRecord,
    RxState,
    SessionInfo,
    SettingsRecord,
    TxAntennaEntry,
    TxRecord,
    TxState,
    parse_line,
    rx_metrics,
    rx_state,
    tx_state,
)

RX_26 = (
    b'{"type":"rx","timestamp":1800000000.12,"id":"video rx","tx_wlan":0,"packets":{'
    b'"all":[480,9600],"all_bytes":[600000,12000000],"dec_err":[1,2],"session":[3,60],'
    b'"data":[476,9538],"uniq":[470,9400],"fec_rec":[4,40],"lost":[2,5],"bad":[0,1],'
    b'"out":[318,6300],"out_bytes":[400000,8000000],"frags":[480,9600],"frags_lost":[12,90]},'
    b'"rx_ant_stats":['
    b'{"ant":256,"freq":5825,"mcs":1,"bw":20,"pkt_recv":480,"rssi_min":-52,"rssi_avg":-50,'
    b'"rssi_max":-48,"snr_min":28,"snr_avg":30,"snr_max":33},'
    b'{"ant":257,"freq":5825,"mcs":1,"bw":20,"pkt_recv":470,"rssi_min":-62,"rssi_avg":-60,'
    b'"rssi_max":-58,"snr_min":0,"snr_avg":0,"snr_max":0}],'
    b'"session":{"fec_type":"VDM_RS","fec_k":8,"fec_n":12,"epoch":0}}\n'
)
TX_26 = (
    b'{"type":"tx","timestamp":1800000000.31,"id":"mavlink tx","packets":{"incoming":[10,100],'
    b'"incoming_bytes":[500,5000],"injected":[20,200],"injected_bytes":[1200,12000],'
    b'"dropped":[0,3],"truncated":[0,0],"fec_timeouts":[1,9]},'
    b'"tx_ant_stats":[{"ant":255,"pkt_sent":20,"pkt_drop":0,"lat_min":120,"lat_avg":300,'
    b'"lat_max":900}],"rf_temperature":{}}\n'
)
SETTINGS_26 = (
    b'{"type":"settings","profile":"gs","is_cluster":false,"wlans":["sim0"],"settings":{'
    b'"common":{"version":"26.11","log_interval":1000,"wifi_channel":165,"wifi_region":"US"},'
    b'"gs_video":{"fec_k":8,"fec_n":12}}}\n'
)
RX_25 = (
    b'{"type":"rx","timestamp":1800000001,"id":"video rx","tx_wlan":null,"packets":{'
    b'"all":[480,9600],"all_bytes":[600000,12000000],"dec_err":[0,2],"dec_ok":[479,9500],'
    b'"fec_rec":[0,40],"lost":[0,5],"bad":[0,1],"out":[320,6300],"out_bytes":[400000,8000000]},'
    b'"rx_ant_stats":[{"ant":0,"freq":5825,"mcs":1,"bw":20,"pkt_recv":480,"rssi_min":-52,'
    b'"rssi_avg":-50,"rssi_max":-48,"snr_min":28,"snr_avg":30,"snr_max":33}],"session":null}\n'
)


def test_rx_line_26_11() -> None:
    rec = parse_line(RX_26)
    assert isinstance(rec, RxRecord)
    assert rec.stream_id == "video rx"
    assert rec.timestamp == 1800000000.12
    assert rec.interval == {
        "all": 480,
        "all_bytes": 600000,
        "dec_err": 1,
        "session": 3,
        "data": 476,
        "uniq": 470,
        "fec_rec": 4,
        "lost": 2,
        "bad": 0,
        "out": 318,
        "out_bytes": 400000,
        "frags": 480,
        "frags_lost": 12,
    }
    assert rec.total == {
        "all": 9600,
        "all_bytes": 12000000,
        "dec_err": 2,
        "session": 60,
        "data": 9538,
        "uniq": 9400,
        "fec_rec": 40,
        "lost": 5,
        "bad": 1,
        "out": 6300,
        "out_bytes": 8000000,
        "frags": 9600,
        "frags_lost": 90,
    }
    assert rec.antennas == (
        AntennaEntry(256, 5825, 1, 20, 480, -52, -50, -48, 28, 30, 33),
        AntennaEntry(257, 5825, 1, 20, 470, -62, -60, -58, None, None, None),
    )
    assert [(a.adapter_index, a.antenna_index, a.remote_addr) for a in rec.antennas] == [
        (1, 0, 0),
        (1, 1, 0),
    ]
    assert rec.session == SessionInfo("VDM_RS", 8, 12)
    assert rec.session_reported is True


def test_rx_metrics_26_11() -> None:
    rec = parse_line(RX_26)
    assert isinstance(rec, RxRecord)
    assert rx_metrics(rec, interval_s=1.0, interval_assumed=False) == RxMetrics(
        loss_before_fec=12 / 480,
        loss_after_fec=2 / 320,
        fec_recovered=4,
        errors=1,
        out_bitrate_bps=3_200_000.0,
        interval_s=1.0,
        interval_assumed=False,
    )


def test_tx_line_26_11() -> None:
    rec = parse_line(TX_26)
    assert isinstance(rec, TxRecord)
    assert rec.stream_id == "mavlink tx"
    assert rec.timestamp == 1800000000.31
    assert rec.interval == {
        "incoming": 10,
        "incoming_bytes": 500,
        "injected": 20,
        "injected_bytes": 1200,
        "dropped": 0,
        "truncated": 0,
        "fec_timeouts": 1,
    }
    assert rec.total == {
        "incoming": 100,
        "incoming_bytes": 5000,
        "injected": 200,
        "injected_bytes": 12000,
        "dropped": 3,
        "truncated": 0,
        "fec_timeouts": 9,
    }
    assert rec.antennas == (TxAntennaEntry(255, 20, 0, 120, 300, 900),)


def test_settings_line_26_11() -> None:
    rec = parse_line(SETTINGS_26)
    assert isinstance(rec, SettingsRecord)
    assert rec.version == "26.11"
    assert rec.log_interval_ms == 1000
    assert rec.channel == 165
    assert rec.region == "US"
    # The whole record: the recorder allowlist uses paths from its top level.
    assert rec.raw == {
        "type": "settings",
        "profile": "gs",
        "is_cluster": False,
        "wlans": ["sim0"],
        "settings": {
            "common": {
                "version": "26.11",
                "log_interval": 1000,
                "wifi_channel": 165,
                "wifi_region": "US",
            },
            "gs_video": {"fec_k": 8, "fec_n": 12},
        },
    }


def test_rx_line_25_01() -> None:
    rec = parse_line(RX_25)
    assert isinstance(rec, RxRecord)
    assert rec.stream_id == "video rx"
    assert rec.timestamp == 1800000001.0
    assert rec.interval == {
        "all": 480,
        "all_bytes": 600000,
        "dec_err": 0,
        "dec_ok": 479,
        "fec_rec": 0,
        "lost": 0,
        "bad": 0,
        "out": 320,
        "out_bytes": 400000,
    }
    assert rec.total == {
        "all": 9600,
        "all_bytes": 12000000,
        "dec_err": 2,
        "dec_ok": 9500,
        "fec_rec": 40,
        "lost": 5,
        "bad": 1,
        "out": 6300,
        "out_bytes": 8000000,
    }
    assert rec.antennas == (AntennaEntry(0, 5825, 1, 20, 480, -52, -50, -48, 28, 30, 33),)
    assert rec.session is None
    assert rec.session_reported is False


SESSION = SessionInfo("VDM_RS", 8, 12)


def rx(*, session: SessionInfo | None = SESSION, reported: bool = True, **counts: int) -> RxRecord:
    return RxRecord("video rx", None, counts, counts, (), session, reported)


# Each row also satisfies the condition of a later row, so a changed order fails.
RX_TABLE = [
    ("disconnected, also stale", False, None, None, RxState.DISCONNECTED),
    ("disconnected, record is good", False, 0.0, rx(all=9, out=9, lost=0), RxState.DISCONNECTED),
    ("stale, also no record", True, 3.1, None, RxState.STALE),
    ("stale, age unknown", True, None, rx(all=9, out=9, lost=0), RxState.STALE),
    ("stale, also no signal", True, 3.1, rx(all=0, out=0, lost=0), RxState.STALE),
    ("no record yet", True, 3.0, None, RxState.UNKNOWN),
    ("all absent, also no session", True, 0.0, rx(session=None, out=0), RxState.UNKNOWN),
    ("no signal, also no session", True, 0.0, rx(session=None, all=0, out=0), RxState.NO_SIGNAL),
    (
        "no session, also errors",
        True,
        0.0,
        rx(session=None, all=9, dec_err=9, out=0),
        RxState.NO_SESSION,
    ),
    (
        "session not reported, errors",
        True,
        0.0,
        rx(session=None, reported=False, all=9, dec_err=9, out=0),
        RxState.ERRORS,
    ),
    ("errors, also no output", True, 0.0, rx(all=9, bad=1, out=0, lost=2), RxState.ERRORS),
    ("no output, also loss", True, 0.0, rx(all=9, bad=0, out=0, lost=2), RxState.NO_OUTPUT),
    ("no output, errors absent", True, 0.0, rx(all=9, out=0), RxState.NO_OUTPUT),
    ("loss, also FEC", True, 0.0, rx(all=9, out=8, lost=1, fec_rec=3), RxState.LOSS),
    ("loss, errors with output", True, 0.0, rx(all=9, bad=4, out=8, lost=1), RxState.LOSS),
    ("FEC recovered", True, 0.0, rx(all=9, out=8, lost=0, fec_rec=3), RxState.FEC_ACTIVE),
    (
        "FEC, parity fragments lost only",
        True,
        0.0,
        rx(all=9, out=8, lost=0, fec_rec=0, frags=12, frags_lost=1),
        RxState.FEC_ACTIVE,
    ),
    (
        "ok",
        True,
        3.0,
        rx(all=9, out=8, lost=0, fec_rec=0, frags=12, frags_lost=0),
        RxState.OK,
    ),
    ("out absent", True, 0.0, rx(all=9, lost=0, fec_rec=3), RxState.UNKNOWN),
    ("lost absent", True, 0.0, rx(all=9, out=8), RxState.UNKNOWN),
]


@pytest.mark.parametrize(
    ("connected", "age_s", "record", "expected"),
    [row[1:] for row in RX_TABLE],
    ids=[row[0] for row in RX_TABLE],
)
def test_rx_state_table(
    connected: bool, age_s: float | None, record: RxRecord | None, expected: RxState
) -> None:
    metrics = None
    if record is not None:
        metrics = rx_metrics(record, interval_s=1.0, interval_assumed=False)
    state = rx_state(
        connected=connected, record=record, age_s=age_s, stale_after_s=3.0, metrics=metrics
    )
    assert state is expected


def tx(**counts: int) -> TxRecord:
    return TxRecord("mavlink tx", None, counts, counts, ())


TX_TABLE = [
    ("disconnected, also stale", False, None, None, TxState.DISCONNECTED),
    ("stale, also dropping", True, 3.1, tx(injected=0, dropped=1), TxState.STALE),
    ("stale, age unknown", True, None, tx(injected=1, dropped=0), TxState.STALE),
    ("no record yet", True, 0.0, None, TxState.UNKNOWN),
    ("dropping, also idle", True, 0.0, tx(injected=0, dropped=1), TxState.DROPPING),
    ("dropping, injected absent", True, 0.0, tx(dropped=1), TxState.DROPPING),
    ("idle", True, 0.0, tx(injected=0, dropped=0), TxState.IDLE),
    ("idle, dropped absent", True, 0.0, tx(injected=0), TxState.IDLE),
    ("ok", True, 3.0, tx(injected=1, dropped=0), TxState.OK),
    ("dropped absent", True, 0.0, tx(injected=1), TxState.UNKNOWN),
    ("injected absent", True, 0.0, tx(dropped=0), TxState.UNKNOWN),
]


@pytest.mark.parametrize(
    ("connected", "age_s", "record", "expected"),
    [row[1:] for row in TX_TABLE],
    ids=[row[0] for row in TX_TABLE],
)
def test_tx_state_table(
    connected: bool, age_s: float | None, record: TxRecord | None, expected: TxState
) -> None:
    state = tx_state(connected=connected, record=record, age_s=age_s, stale_after_s=3.0)
    assert state is expected


def test_state_values_are_the_display_text() -> None:
    assert [str(s) for s in RxState] == [
        "DISCONNECTED",
        "STALE",
        "NO SIGNAL",
        "NO SESSION",
        "ERRORS",
        "NO OUTPUT",
        "LOSS",
        "FEC ACTIVE",
        "OK",
        "UNKNOWN",
    ]
    assert [str(s) for s in TxState] == [
        "DISCONNECTED",
        "STALE",
        "DROPPING",
        "IDLE",
        "OK",
        "UNKNOWN",
    ]
