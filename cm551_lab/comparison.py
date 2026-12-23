"""Consistency checks for the published VP44 Tune sample report, schema 1."""

from collections import Counter
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "research" / "capture_comparison.json"
CHART = ROOT / "assets" / "capture_comparison.svg"
# This small report is specific to the published A/B pair. Shape is (rows, columns).
SHAPES = {
    "5DFL00ZA": (4, 18),
    "5DFL01ZA": (4, 18),
    "4DTA00ZA": (11, 18),
    "4DTA01ZA": (11, 18),
    "FLFLTBZA": (15, 15),
}
COUNTS = {"fields_per_capture", "excluded_fields", "equal", "different"}


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _keys(obj, names, label):
    _require(type(obj) is dict and obj.keys() == set(names), f"Unexpected fields in {label}")


def _count(value, name, minimum=0):
    _require(type(value) is int and value >= minimum, f"Invalid count for {name}: {value!r}")
    return value


def _records(data, name):
    _keys(data, COUNTS | ({"groups"} if name == "files" else set()), name)
    for field in COUNTS:
        _count(data[field], f"{name}.{field}")
    _require(data["fields_per_capture"] == data["excluded_fields"] + data["equal"] + data["different"],
             f"{name} totals do not balance")


def check(report):
    """Check counts against finer-grained groups and masks, without any raw data."""
    _keys(report, {"schema", "captures", "files", "editor", "map_records", "comparison_status",
                   "changed_cells", "cell_masks"}, "report")
    _require(type(report["schema"]) is int and report["schema"] == 1
             and report["captures"] == ["A", "B"], "Expected schema 1 and captures A, B")
    raw, editor = report["files"], report["editor"]
    _records(raw, "files")
    _records(editor, "editor")
    _require(raw["excluded_fields"] == 2 and editor["excluded_fields"] == 0
             and editor["equal"] == raw["equal"] - 1 and editor["different"] == raw["different"],
             "Expected two redactions and one equal empty reference removed by the loader")

    totals = Counter()
    seen = set()
    _require(type(raw["groups"]) is list, "Expected a list of length groups")
    for group in raw["groups"]:
        _keys(group, {"bytes_a", "bytes_b", "status", "count"}, "length group")
        a = _count(group["bytes_a"], "bytes_a", 1)
        b = _count(group["bytes_b"], "bytes_b", 1)
        n = _count(group["count"], "count", 1)
        status = group["status"]
        _require(status in ("equal", "different"), f"Unexpected group status {status!r}")
        _require((a, b, status) not in seen, f"Repeated length group {a}, {b}, {status}")
        seen.add((a, b, status))
        totals[status] += n
        if a != b:
            _require(status == "different", "Equal records must be the same length")
            totals["length_changed"] += n
    for status in ("equal", "different"):
        _require(totals[status] == raw[status], f"Length groups disagree with files.{status}")

    states = report["comparison_status"]
    _keys(states, {"aligned", "unaligned", "unavailable"}, "comparison_status")
    for name, n in states.items():
        _count(n, name)
    _require(sum(states.values()) == _count(report["map_records"], "map_records", 1),
             "Comparison statuses do not add up to map_records")
    masks = report["cell_masks"]
    _keys(masks, SHAPES, "cell_masks")
    _require(len(masks) <= states["aligned"], "More masks than comparable tables")
    changed, rows = {}, {}
    for name, (height, width) in SHAPES.items():
        mask = masks[name]
        _require(type(mask) is list and len(mask) == height and all(
            type(row) is str and len(row) == width and set(row) <= {".", "x"} for row in mask
        ), f"Invalid {height} x {width} difference mask for {name}")
        count = sum(row.count("x") for row in mask)
        if count:
            changed[name] = count
            rows[name] = [i + 1 for i, row in enumerate(mask) if "x" in row]
    _keys(report["changed_cells"], changed, "changed_cells")
    for name, n in report["changed_cells"].items():
        _require(_count(n, name, 1) == changed[name], f"Mask count disagrees with {name}")

    return {
        "equal": totals["equal"],
        "changed_same_length": totals["different"] - totals["length_changed"],
        "changed_length": totals["length_changed"],
        "excluded": raw["excluded_fields"],
        "map_records": report["map_records"],
        "aligned_maps": states["aligned"],
        "changed_cells": changed,
        "changed_rows_one_based": rows,
    }


def load(path=REPORT):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    return data, check(data)


def chart(data):
    """Render only the two request tables. Text and cell markers encode the result."""
    summary = check(data)
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 340" role="img" aria-labelledby="title desc">',
        '<title id="title">Where do the sample request tables differ?</title>',
        '<desc id="desc">Two four-row grids. Each marked cell differs between captures A and B.</desc>',
        '<rect width="920" height="340" rx="16" fill="#0e202c"/>',
        '<g font-family="Segoe UI,Arial,sans-serif" fill="#ebf4f9">',
        '<text x="34" y="42" font-size="24" font-weight="700">Two captures, compared cell by cell</text>',
        '<text x="34" y="70" font-size="15" fill="#b0c5d3">Each grid follows the original row and column order.</text>',
        '<rect x="656" y="30" width="15" height="15" rx="3" fill="#365363"/>',
        '<text x="680" y="43" font-size="15">Equal</text>',
        '<rect x="745" y="30" width="15" height="15" rx="3" fill="#44dfc5"/>',
        '<path d="M749 34l7 7m-7 0 7-7" stroke="#0e202c" stroke-width="2"/>',
        '<text x="770" y="43" font-size="15">Different</text>',
    ]
    for idx, name in enumerate(("5DFL00ZA", "5DFL01ZA")):
        x = 34 + 444 * idx
        mask = data["cell_masks"][name]
        different = summary["changed_cells"].get(name, 0)
        size = sum(map(len, mask))
        parts.extend([
            f'<text x="{x}" y="112" font-size="19" font-weight="700">{name}</text>',
            f'<text x="{x}" y="305" font-size="17" fill="#44dfc5">{different} of {size} cells differ</text>',
        ])
        for r, row in enumerate(mask):
            top = 132 + r * 36
            parts.append(f'<text x="{x}" y="{top + 21}" font-size="15" fill="#b0c5d3">{r + 1}</text>')
            for c, value in enumerate(row):
                left = x + 22 + c * 21
                fill = "#44dfc5" if value == "x" else "#365363"
                parts.append(f'<rect x="{left}" y="{top}" width="18" height="31" rx="3" fill="{fill}"/>')
                if value == "x":
                    parts.append(f'<path d="M{left+5} {top+11}l8 8m-8 0 8-8" stroke="#0e202c" stroke-width="2"/>')
    parts.append("</g></svg>")
    return "\n".join(parts) + "\n"
