"""The importer run from start to end with a fake broker: what goes to which topic, the summary line and the exit code.

Until now only the parts of the importer were tested without Docker; the main loop ran only in the stack tests.
Test plan: UT-27 (F01, F10, F15, SEC-02).
"""

import importlib
import json
import pathlib
import re
import sys
import time

import pytest

BASE = pathlib.Path(__file__).resolve().parents[2] / "services" / "importer"
sys.path.insert(0, str(BASE))
importer = importlib.import_module("importer")
fixtures = importlib.import_module("make_scan_fixtures")
topics = importlib.import_module("netguard_common.topics")
broker = importlib.import_module("netguard_common.broker")

SUMMARY = re.compile(r"^\[importer\] accepted=(\d+) rejected=(\d+) reasons=(.*) warnings=(.*) error=(.*)$", re.M)
HEADER = "ts_start,duration_ms,src_ip,dst_ip,src_port,dst_port,protocol,packets,bytes,tcp_flags,label\n"
GOOD_ROW = "1700000000.0,10,10.0.0.1,10.0.0.2,40000,{port},TCP,2,120,SA,normal\n"
BAD_ROW = "1700000000.0,10,not-an-ip,10.0.0.2,40000,80,TCP,2,120,SA,normal\n"


class FakeProducer:
    def __init__(self, fail_after: int | None = None):
        self.sent: list[tuple[str, str | None, bytes]] = []
        self.fail_after = fail_after
        self.flushed = False

    def produce(self, topic, value, key=None, **_):
        if self.fail_after is not None and len(self.sent) >= self.fail_after:
            raise RuntimeError("broker queue is full")
        self.sent.append((topic, key, value))

    def poll(self, _timeout):
        return 0

    def flush(self, _timeout=None):
        self.flushed = True
        return 0

    def on(self, topic: str) -> list[dict]:
        return [json.loads(v) for t, _, v in self.sent if t == topic]


@pytest.fixture
def run(monkeypatch, capsys, tmp_path):
    """run(file_content or path, name, **env) -> (exit code, summary groups, fake producer)"""
    monkeypatch.delenv("REPLAY_SPEED", raising=False)
    monkeypatch.delenv("REPLAY_MAX_GAP_S", raising=False)

    def _run(content: str | pathlib.Path, name: str = "in.csv", fail_after: int | None = None, **env):
        if isinstance(content, str):
            path = tmp_path / name
            path.write_text(content, encoding="utf-8")
        else:
            path = content
        producer = FakeProducer(fail_after)
        monkeypatch.setattr(broker, "make_producer", lambda **_: producer)
        monkeypatch.setattr(broker, "ensure_topics", lambda *a, **k: None)
        monkeypatch.setenv("FLOW_FILE", str(path))
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        with pytest.raises(SystemExit) as stop:
            importer.main()
        match = SUMMARY.search(capsys.readouterr().out)
        assert match, "the summary line is always printed"
        return stop.value.code, match.groups(), producer

    return _run


def test_good_file_goes_to_flows_raw_keyed_by_source_with_own_trace_ids(run):
    content = HEADER + "".join(GOOD_ROW.format(port=1000 + i) for i in range(5))

    code, (accepted, rejected, _, _, error), producer = run(content)

    flows = producer.on(topics.FLOWS_RAW)
    assert (code, accepted, rejected, error) == (0, "5", "0", "None")
    assert len(flows) == 5 and producer.on(topics.DEAD_LETTER) == []
    assert {key for t, key, _ in producer.sent} == {"10.0.0.1"}  # keyed by src_ip: one source, one partition
    assert len({f["trace_id"] for f in flows}) == 5 and len({f["flow_id"] for f in flows}) == 5
    assert {f["source"] for f in flows} == {"flowfile"} and producer.flushed


def test_same_file_twice_gives_the_same_flow_ids(run):
    content = HEADER + "".join(GOOD_ROW.format(port=1000 + i) for i in range(3))

    _, _, first = run(content)
    _, _, second = run(content)

    assert [f["flow_id"] for f in first.on(topics.FLOWS_RAW)] == [f["flow_id"] for f in second.on(topics.FLOWS_RAW)]


def test_bad_row_is_rejected_with_reason_and_sent_to_dead_letter_and_the_rest_is_imported(run):
    content = HEADER + GOOD_ROW.format(port=1) + BAD_ROW + GOOD_ROW.format(port=2)

    code, (accepted, rejected, reasons, _, _), producer = run(content)

    dead = producer.on(topics.DEAD_LETTER)
    assert (code, accepted, rejected) == (0, "2", "1")
    assert len(producer.on(topics.FLOWS_RAW)) == 2
    assert len(dead) == 1 and dead[0]["row"] == 1 and dead[0]["reason"]
    assert dead[0]["reason"][:40] in reasons


def test_many_bad_rows_are_counted_but_only_the_first_ones_are_reported(run):
    content = HEADER + BAD_ROW * 30

    code, (accepted, rejected, _, warnings, _), producer = run(content)

    assert (code, accepted, rejected) == (0, "0", "30")
    assert len(producer.on(topics.DEAD_LETTER)) == importer.MAX_LOGGED_REJECTIONS
    assert "10 more rejected rows were counted but not logged" in warnings


def test_missing_file_gives_exit_code_1_and_nothing_is_sent(run, tmp_path):
    code, (accepted, rejected, _, _, error), producer = run(tmp_path / "nope.csv")

    assert (code, accepted, rejected) == (1, "0", "0")
    assert "file not found" in error
    assert producer.sent == []


def test_unsupported_file_type_and_pcapng_give_exit_code_1(run):
    code, (_, _, _, _, error), producer = run("x", name="data.txt")
    assert code == 1 and "unsupported file type" in error and producer.sent == []

    code, (_, _, _, _, error), _ = run("x", name="capture.pcapng")
    assert code == 1 and "pcapng is not supported" in error


def test_file_without_records_is_a_warning_not_an_error(run):
    code, (accepted, rejected, _, warnings, error), producer = run(HEADER)

    assert (code, accepted, rejected, error) == (0, "0", "0", "None")
    assert "input contained no records" in warnings and producer.sent == []


def test_broker_failure_in_the_middle_still_prints_the_summary_and_exits_1(run):
    content = HEADER + "".join(GOOD_ROW.format(port=1000 + i) for i in range(5))

    code, (accepted, _, _, _, error), producer = run(content, fail_after=2)

    assert code == 1 and accepted == "2"
    assert "RuntimeError: broker queue is full" in error
    assert len(producer.sent) == 2 and producer.flushed  # what was sent is flushed


def test_replay_moves_the_timestamps_to_the_present(run, tmp_path):
    path = tmp_path / "scan.csv"
    fixtures.write_csv(path)

    code, (accepted, _, _, _, _), producer = run(path, REPLAY_SPEED="100000")

    stamps = [f["ts_start"] for f in producer.on(topics.FLOWS_RAW)]
    assert code == 0 and int(accepted) == len(stamps) == 316
    assert all(abs(ts - time.time()) < 60 for ts in stamps)  # the file is from 2023
    assert stamps == sorted(stamps)


def test_pcap_file_is_imported_with_source_pcap(run, tmp_path):
    pytest.importorskip("dpkt")
    path = tmp_path / "scan.pcap"
    fixtures.write_pcap(path)

    code, (accepted, rejected, _, _, _), producer = run(path)

    flows = producer.on(topics.FLOWS_RAW)
    assert (code, accepted, rejected) == (0, "316", "0")
    assert {f["source"] for f in flows} == {"pcap"}
    assert len({f["dst_port"] for f in flows if f["src_ip"] == fixtures.ATTACKER}) == 300
