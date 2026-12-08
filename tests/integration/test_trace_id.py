"""One trace_id from an imported file to the detection, through the running stack (`make up`, then `make test-stack`).

The importer gives every flow its own trace_id (F15, NFR08). The test imports a port scan with an attacker address that
is new in every run and follows the trace_id of the first flow behind the detection:
stored flow -> log line of the detection in the processor -> stored detection -> API (details and flows).
"""

import importlib
import json
import os
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.stack]

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "importer"))
fixtures = importlib.import_module("make_scan_fixtures")

API = os.getenv("API_URL", "http://localhost:8000")
TIMEOUT_S = 90


def new_attacker() -> str:
    n = uuid.uuid4().int
    return f"10.99.{n % 250 + 1}.{(n // 250) % 250 + 1}"


def eventually(read, timeout=TIMEOUT_S):
    """Call read() every 2 s until it gives something (not None, not empty) or the time is up."""
    deadline = time.time() + timeout
    while True:
        value = read()
        if value or time.time() > deadline:
            return value
        time.sleep(2)


def api_get(path: str) -> dict:
    with urllib.request.urlopen(API + path, timeout=10) as response:
        return json.loads(response.read())


def processor_detection_log(detection_id: str) -> dict | None:
    """The processor's log line "detection" for this detection, or None."""
    out = subprocess.run(
        ["docker", "compose", "logs", "--no-log-prefix", "--since", "30m", "processor"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    for line in out.stdout.splitlines():
        if not line.startswith("{"):
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("msg") == "detection" and entry.get("detection_id") == detection_id:
            return entry
    return None


def test_trace_id_follows_a_flow_from_the_file_to_the_detection(run_importer, import_dir, stack_db):
    """IT-06: the trace_id of a flow is found in the stored flow, the processor log, the detection and the API."""
    attacker = new_attacker()
    file = import_dir / f"trace-{uuid.uuid4().hex[:8]}.csv"  # flow_id comes from the file name: a new name in every run
    fixtures.write_csv(file, attacker)

    result = run_importer(file)
    assert result.returncode == 0, result.stdout

    query = "SELECT detection_id, trace_ids FROM detections WHERE host(src_ip) = %s AND type = 'port_scan'"
    detection = eventually(lambda: stack_db.execute(query, (attacker,)).fetchone())
    assert detection, f"no port_scan detection for {attacker} within {TIMEOUT_S} s"
    detection_id, trace_ids = str(detection[0]), detection[1]
    trace_id = trace_ids[0]

    flows_query = "SELECT host(src_ip), source FROM network_flows WHERE trace_id = %s"
    flows = eventually(lambda: stack_db.execute(flows_query, (trace_id,)).fetchall())
    assert flows == [(attacker, "flowfile")], "the flow behind the detection is not stored with its trace_id"

    log_line = eventually(lambda: processor_detection_log(detection_id), timeout=30)
    assert log_line, "no log line of the detection in the processor"
    assert log_line["trace_id"] == trace_id

    details = api_get(f"/api/v1/detections/{detection_id}")
    assert trace_id in details["trace_ids"]
    evidence = api_get(f"/api/v1/detections/{detection_id}/flows?page_size=500")
    assert trace_id in {item["trace_id"] for item in evidence["items"]}
