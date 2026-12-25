"""Audit the small published dataset and render the offline case study."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parent
PAGE = ROOT.parent / "docs" / "index.html"
DATA = ROOT / "data" / "trace.json"
EXPECTED = "0a05768a3115bf0dc80f83dfb7ea838f8a13b969e6fb280a1dc458b8e50c5fc7"
DEGREES_PER_COUNT = 3 / 256
BASE_TERM = 331  # Local to the selected interval on the studied path.
CEILING = 4087


def require(condition: bool, detail: str) -> None:
    if not condition:
        raise ValueError(detail)


def read_data() -> dict:
    raw = DATA.read_bytes().replace(b"\r\n", b"\n")
    require(hashlib.sha256(raw).hexdigest() == EXPECTED,
            "Trace changed. Restore data/trace.json from the project package.")
    return json.loads(raw)


def timing_word(correction: int) -> int:
    """Reconstruct the rounded command from a supplied correction for this event."""
    total = BASE_TERM + correction
    return total - total % 3


def audit(data: dict) -> dict:
    """Check the excerpt and reduced state transitions, without invoking a ROM."""
    require(data["version"] == 1, "Unsupported schema")
    rows = data["packets"]
    require(len(rows) == 28, "Expected the complete 28-packet window")
    require(rows[0]["ms"] == 0 and rows[-1]["ms"] == 206, "Unexpected event endpoints")
    for i, row in enumerate(rows, 1):
        if i > 1:
            require(row["ms"] > rows[i - 2]["ms"], f"Packet {i} is out of order")
        require(row["fuel"] == CEILING, f"Packet {i} left the recorded fuel plateau")
        require(row["test_converted"] >= CEILING, f"Control is below the cap at packet {i}")
        require(row["load_age"] in (0, 4), f"Unexpected input age at packet {i}")
        require(row["held_correction"] == rows[0]["test_correction"],
                f"Correction drift in the frozen case at packet {i}")
        for name, column in (("simulated", "correction"), ("active", "test_correction"),
                             ("held", "held_correction")):
            require(timing_word(row[column]) == row[name], f"{name} arithmetic at packet {i}")

    def drop(column: str) -> int:
        return rows[0][column] - rows[-1][column]

    require(drop("recorded") == 600 and drop("simulated") == 582, "Unexpected command deltas")
    require(drop("active") == 585 and drop("held") == 0, "Control no longer isolates correction")
    errors = [abs(r["simulated"] - r["recorded"]) for r in rows]
    positions = 0
    for sweep in data["arrivals"]:
        packet = sweep["packet"]
        require(1 < packet <= len(rows), "Invalid packet in interrupt summary")
        before, current = rows[packet - 2], rows[packet - 1]
        require((before["recorded"], current["recorded"]) == (sweep["previous"], sweep["observed"]),
                "Recorded interrupt comparison changed")
        require((before["simulated"], current["simulated"]) == (sweep["old"], sweep["new"]),
                "Simulated interrupt comparison changed")
        require(0 < sweep["blocked"] < sweep["resumed"] < sweep["threshold"] < sweep["positions"],
                "Inconsistent interrupt interval")
        positions += sweep["positions"]
    require(positions == 2188, "Incomplete set of reported interrupt positions")
    return {
        "packets": len(rows),
        "span_ms": rows[-1]["ms"],
        "fuel_word": CEILING,
        "recorded_drop_deg": drop("recorded") * DEGREES_PER_COUNT,
        "replay_drop_deg": drop("simulated") * DEGREES_PER_COUNT,
        "mean_absolute_error_deg": round(mean(errors) * DEGREES_PER_COUNT, 6),
        "worst_absolute_error_deg": max(errors) * DEGREES_PER_COUNT,
        "different_selection_ages": sum(r["load_age"] != 0 for r in rows),
        "paired_control_drop_counts": [drop("active"), drop("held")],
        "reported_arrival_positions": positions,
    }


def render(data: dict) -> str:
    site = ROOT / "site"
    template = (site / "template.html").read_text(encoding="utf-8")
    for marker, filename in (("@@CSS@@", "style.css"), ("@@JS@@", "replay.js")):
        require(template.count(marker) == 1, f"Expected one slot for {filename}")
        template = template.replace(marker, (site / filename).read_text(encoding="utf-8"))
    require(template.count("@@TRACE@@") == 1, "Missing or duplicate data slot")
    encoded = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    require(template.count("@@INTERVALS@@") == 1, "Missing or duplicate cadence slot")
    evidence = json.loads((ROOT / "data" / "cadence.json").read_bytes())
    samples = evidence["return_intervals"]
    require(all(type(v) is int for v in samples), "Only integer time intervals are allowed")
    return template.replace("@@TRACE@@", encoded).replace(
        "@@INTERVALS@@", json.dumps(samples, separators=(",", ":"))
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="Regenerate docs/index.html from the saved data")
    parser.add_argument("--json", action="store_true", help="Return compact JSON")
    args = parser.parse_args()
    try:
        evidence = read_data()
        result = audit(evidence)
        page = render(evidence)
        dest = PAGE
        if args.build:
            dest.write_text(page, encoding="utf-8", newline="\n")
        require(dest.read_text(encoding="utf-8") == page, "Stale page. Run python review.py --build")
    except (KeyError, ValueError, OSError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(result))
    else:
        print("CM551 | derived trace and published arithmetic verified")
        for name, value in result.items():
            print(f"  {name:30} {value}")
        print("Offline page matches the trace. No vehicle firmware executed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
