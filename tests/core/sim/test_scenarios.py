from __future__ import annotations

import json
from itertools import islice
from typing import Any, Literal

import pytest

from gcspanel.sim.scenarios import (
    SCENARIOS,
    Restart,
    Send,
    Step,
    Truth,
    Wait,
    scenario,
    settings_line,
)

RX = ["video rx", "mavlink rx", "tunnel rx"]
TX = ["mavlink tx", "tunnel tx"]
WELL_FORMED = [name for name in SCENARIOS if name != "malformed"]
KEYS_2611 = set(
    "all all_bytes dec_err session data uniq fec_rec lost bad out out_bytes frags"
    " frags_lost".split()
)
KEYS_2501 = set("all all_bytes dec_err dec_ok fec_rec lost bad out out_bytes".split())


def run(name: str, cycles: int = 4, **options: Any) -> list[Step]:
    return list(scenario(name, cycles=cycles, **options))


def rx_records(steps: list[Step]) -> list[tuple[dict[str, Any], Truth]]:
    """Every receive record with its truth, joining lines that were split over sends."""
    found = []
    buffer = b""
    for step in steps:
        if isinstance(step, Send):
            buffer += step.data
            if buffer.endswith(b"\n"):
                if step.truth is not None:
                    found.append((json.loads(buffer), step.truth))
                buffer = b""
    assert buffer == b""
    return found


@pytest.mark.parametrize("key_set", ["26.11", "25.01"])
@pytest.mark.parametrize("name", WELL_FORMED)
def test_every_send_is_one_json_line(name: str, key_set: Literal["26.11", "25.01"]) -> None:
    ids = []
    for step in run(name, key_set=key_set):
        if isinstance(step, Send):
            assert step.data.endswith(b"\n") and step.data.count(b"\n") == 1
            record = json.loads(step.data)
            assert record["type"] == record["id"].split()[1]
            assert (step.truth is not None) == (record["type"] == "rx")
            ids.append(record["id"])
    assert ids == (RX + TX) * 4


@pytest.mark.parametrize("name", [n for n in SCENARIOS if n != "nosignal"])
def test_counters_follow_truth(name: str) -> None:
    records = rx_records(run(name))
    assert len(records) == 12
    for record, truth in records:
        packets = {key: pair[0] for key, pair in record["packets"].items()}
        assert record["id"] == truth.stream_id
        assert packets["frags"] == truth.blocks * truth.fec_n
        assert packets["frags_lost"] == truth.fragments_lost
        assert packets["lost"] == truth.data_lost
        assert packets["fec_rec"] == truth.fec_recovered
        assert packets["out"] == truth.out_packets
        assert packets["all"] == packets["data"] + packets["session"]
        assert record["session"]["fec_k"] == truth.fec_k
        assert record["session"]["fec_n"] == truth.fec_n
        assert not truth.link_dead
        assert [entry["ant"] for entry in record["rx_ant_stats"]] == [0, 1]


@pytest.mark.parametrize("name", ["clean", "fec", "loss"])
def test_fragments_are_counted_one_block_late(name: str) -> None:
    for index, (record, truth) in enumerate(rx_records(run(name))):
        open_blocks = 1 if index < len(RX) else 0
        assert truth.out_packets == (truth.blocks + open_blocks) * truth.fec_k - truth.data_lost
        received = record["packets"]["data"][0]
        frags, lost = record["packets"]["frags"][0], record["packets"]["frags_lost"][0]
        assert received == frags - lost + open_blocks * truth.fec_n


def test_scenarios_differ_in_loss() -> None:
    for _, truth in rx_records(run("clean")):
        assert (truth.fragments_lost, truth.data_lost, truth.fec_recovered) == (0, 0, 0)
    for _, truth in rx_records(run("fec")):
        assert truth.fragments_lost >= truth.fec_recovered > 0
        assert truth.data_lost == 0
    for _, truth in rx_records(run("loss")):
        assert truth.fragments_lost >= truth.data_lost + truth.fec_recovered
        assert truth.data_lost > 0


def test_no_signal_reports_zero_counters_and_no_antennas() -> None:
    records = rx_records(run("nosignal"))
    assert len(records) == 12
    for record, truth in records:
        assert truth.link_dead
        assert truth.fragments_lost == truth.blocks * truth.fec_n > 0
        assert all(pair == [0, 0] for pair in record["packets"].values())
        assert record["rx_ant_stats"] == []
        assert record["session"] is None
        assert record["tx_wlan"] is None


@pytest.mark.parametrize("name", SCENARIOS)
def test_totals_accumulate_and_reset_on_restart(name: str) -> None:
    totals: dict[tuple[str, str], int] = {}
    buffer = b""
    for step in run(name):
        if isinstance(step, Restart):
            totals.clear()
        if not isinstance(step, Send):
            continue
        buffer += step.data
        if not buffer.endswith(b"\n"):
            continue
        line, buffer = buffer, b""
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or "packets" not in record:
            continue
        for key, (delta, total) in record["packets"].items():
            totals[record["id"], key] = totals.get((record["id"], key), 0) + delta
            assert total == totals[record["id"], key]
    assert totals


def test_restart_sits_between_clean_records() -> None:
    steps = run("restart", cycles=2)
    [index] = [i for i, step in enumerate(steps) if isinstance(step, Restart)]
    assert len(rx_records(steps[:index])) == len(rx_records(steps[index:])) == 3
    endless = islice(scenario("restart"), 200)
    assert sum(isinstance(step, Restart) for step in endless) >= 2


@pytest.mark.parametrize("name", SCENARIOS)
def test_timestamps_match_the_waits(name: str) -> None:
    now = 500.0
    stamps = {}
    buffer = b""
    for step in run(name, cycles=3, start_utc=500.0, interval_s=0.5):
        if isinstance(step, Wait):
            assert step.seconds >= 0
            now += step.seconds
        elif isinstance(step, Restart):
            now += step.down_seconds
        else:
            if not buffer:
                line_started = now
            buffer += step.data
            if buffer.endswith(b"\n"):
                if step.truth is not None:
                    timestamp = json.loads(buffer)["timestamp"]
                    assert timestamp == pytest.approx(line_started, abs=1e-5)
                    stamps[timestamp] = step.truth.stream_id
                buffer = b""
    assert len(stamps) == 9  # no two streams share a timestamp


def test_malformed_contains_each_kind_every_cycle() -> None:
    sends = [step for step in run("malformed", cycles=1) if isinstance(step, Send)]
    assert sum(not send.data.endswith(b"\n") for send in sends) == 1
    lines = b"".join(send.data for send in sends).split(b"\n")
    assert lines.pop() == b""

    seen = {"invalid utf-8": 0, "invalid json": 0, "array": 0, "unknown type": 0, "valid": 0}
    padded = unknown_key = 0
    for line in lines:
        try:
            record = json.loads(line.decode("utf-8"))
        except UnicodeDecodeError:
            seen["invalid utf-8"] += 1
            continue
        except json.JSONDecodeError:
            seen["invalid json"] += 1
            continue
        if isinstance(record, list):
            seen["array"] += 1
        elif record["type"] not in ("rx", "tx"):
            seen["unknown type"] += 1
        else:
            seen["valid"] += 1
            padded += len(line) + 1 == 65_536
            unknown_key += "sim_unknown_key" in record
    assert seen == {
        "invalid utf-8": 1,
        "invalid json": 1,
        "array": 1,
        "unknown type": 1,
        "valid": 5,
    }
    assert (padded, unknown_key) == (1, 1)


def test_key_sets() -> None:
    for record, _ in rx_records(run("loss")):
        assert set(record["packets"]) == KEYS_2611
    for record, truth in rx_records(run("loss", key_set="25.01")):
        assert set(record["packets"]) == KEYS_2501
        assert "session" not in record
        assert record["packets"]["lost"][0] == truth.data_lost


def test_transmit_records() -> None:
    records = [json.loads(s.data) for s in run("nosignal") if isinstance(s, Send)]
    transmit = [record for record in records if record["type"] == "tx"]
    assert len(transmit) == 8
    for record in transmit:
        assert record["tx_ant_stats"][0]["ant"] == 255
        assert record["tx_ant_stats"][0]["pkt_sent"] == record["packets"]["injected"][0] > 0
        assert record["rf_temperature"] == {}


def test_short_intervals_keep_counters_consistent() -> None:
    for record, truth in rx_records(run("loss", interval_s=0.01)):
        assert 0 < truth.out_packets
        assert record["packets"]["frags"][0] > record["packets"]["frags_lost"][0]


def test_scenarios_are_deterministic() -> None:
    for name in SCENARIOS:
        assert run(name) == run(name)


def test_settings_line() -> None:
    line = settings_line()
    assert line.endswith(b"\n") and line.count(b"\n") == 1
    record = json.loads(line)
    assert record["type"] == "settings"
    assert record["wlans"] == ["sim0"]
    assert record["settings"]["common"]["version"] == "26.11"
    assert record["settings"]["gs_video"] == {"fec_k": 8, "fec_n": 12}
    assert json.loads(settings_line("25.01"))["settings"]["common"]["version"] == "25.01"
    assert len(settings_line(pad_bytes=5000)) > 5000
    json.loads(settings_line(pad_bytes=5000))


def test_bad_arguments_fail_at_the_call() -> None:
    with pytest.raises(ValueError, match="unknown scenario"):
        scenario("missing")
    with pytest.raises(ValueError, match="at least 2"):
        scenario("restart", cycles=1)
    with pytest.raises(ValueError, match="interval_s"):
        scenario("clean", interval_s=0)
