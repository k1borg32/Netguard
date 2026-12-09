"""Rules vs. the z-score method on the same data (spec 9.2: the second method must be compared with the rules).

Runs the detection engine of the processor offline, like sweep.py, with `statistical.skip_when_rule_fired` off, so
the z-score also scores the windows a rule already explained. Per attack file and method:

* episodes noticed: episodes hit by at least one detection of the method, whatever its class (the z-score cannot
  name a class, so "did the method see the attack at all" is the fair question)
* detections on attacks / false: detections that hit an episode / that hit none
* first detection: seconds from the episode start to the first detection of the method, median over the episodes

With --normal, the false detections per hour of each method on a normal-only file.

    python tests/quality/compare_methods.py data/flows/cic-friday-portscan.csv data/flows/cic-tuesday-bruteforce.csv \
        data/flows/cic-friday-ddos.csv --normal data/flows/cic-monday-normal.csv --min-flows 10

The z-score needs 10 minutes of history per source (warm-up): an attacker that is new in the file is invisible to
it until then, which is part of the comparison.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/quality"))

from evaluate import hits  # noqa: E402
from sweep import as_detection, detect, minutes_of, read_flows, with_value  # noqa: E402

METHODS = ("rule", "statistical")


def compare(found: list[dict], episodes: list[dict], min_flows: int) -> dict:
    scored = [e for e in episodes if e.get("params", {}).get("flows", min_flows) >= min_flows]
    out = {}
    for method in METHODS:
        mine = [d for d in found if d["method"] == method]
        dets = [as_detection(d) for d in mine]
        on_attack = [any(hits(d, e) for e in episodes) for d in dets]
        noticed, delays = 0, []
        for e in scored:
            starts = [d.start for d in dets if hits(d, e)]
            if starts:
                noticed += 1
                delays.append(max(0.0, min(starts) - e["start"]))
        out[method] = {
            "episodes": len(scored),
            "noticed": noticed,
            "detections": len(dets),
            "on_attacks": sum(on_attack),
            "false": len(dets) - sum(on_attack),
            "types": sorted({d["type"] for d in mine}),
            "first_detection_s": statistics.median(delays) if delays else None,
        }
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Rules vs. z-score method on the same labelled flow files.")
    parser.add_argument("flows", type=Path, nargs="+", help="labelled flow CSVs with their .manifest.json")
    parser.add_argument("--normal", type=Path, help="normal-only flow CSV for the false alarms per hour")
    parser.add_argument("--min-flows", type=int, default=0, help="leave episodes with fewer flows out")
    args = parser.parse_args()

    raw = yaml.safe_load((ROOT / "config/detection.yaml").read_text(encoding="utf-8"))
    raw = with_value(raw, "statistical.skip_when_rule_fired", False)

    print("\n| File | Method | Episodes noticed | Detections | On attacks | False | Types | First detection (median) |")
    print("|---|---|---|---|---|---|---|---|")
    results: dict[str, dict] = {}
    for path in args.flows:
        manifest = json.loads(Path(f"{path}.manifest.json").read_text(encoding="utf-8"))
        found = detect(read_flows(path), raw)
        results[path.name] = compare(found, manifest["episodes"], args.min_flows)
        for method, r in results[path.name].items():
            first = "-" if r["first_detection_s"] is None else f"{r['first_detection_s']:.0f} s"
            print(
                f"| {path.name} | {method} | {r['noticed']} / {r['episodes']} | {r['detections']} | "
                f"{r['on_attacks']} | {r['false']} | {', '.join(r['types']) or '-'} | {first} |"
            )

    if args.normal:
        found = detect(read_flows(args.normal), raw)
        hours = minutes_of(args.normal) / 60
        results[args.normal.name] = {}
        print(f"\nNormal file {args.normal.name} ({hours * 60:.0f} min): false detections per hour")
        for method in METHODS:
            n = sum(d["method"] == method for d in found)
            alerts = sum(d["method"] == method and d["alert"] for d in found)
            per_hour = n / hours if hours else 0.0
            results[args.normal.name][method] = {"detections": n, "per_hour": per_hour, "alerts": alerts}
            print(f"- {method}: {n} detections, {per_hour:.1f} per hour, {alerts} alerts")

    out = ROOT / "results" / "quality"
    out.mkdir(parents=True, exist_ok=True)
    (out / "compare-methods.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
