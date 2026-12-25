"""Separate a missed observation from an observation lost before a callback."""
from __future__ import annotations

from hashlib import sha256
from itertools import product
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "research/pulse_observations.json"
DIGEST = "172a7c281e6416c85bd04b29fba6a3d2d013926052eb6e0c9f10dfc7463aa827"


def read_trials():
    raw = DATA.read_bytes().replace(b"\r\n", b"\n")
    if sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Restore research/pulse_observations.json from this revision")
    return json.loads(raw)


def summarize(data):
    """Recompute misses, requiring a live control at each placement in each version."""
    if data["schema"] != 1 or data["experiment"] != "independent-one-tick-pairs":
        raise ValueError("Expected version 1 of the one-tick observations")
    misses = {"before": [], "after": []}
    expected = set(product(range(0, 12, 2), (False, True)))
    for row in data["cases"]:
        tick, pulse = row["tick"], row["pulse"]
        if type(tick) is not int or type(pulse) is not bool or (tick, pulse) not in expected:
            raise ValueError(f"Unexpected or duplicate pair at tick {tick}")
        expected.remove((tick, pulse))
        for stage in misses:
            trial = row[stage]
            if set(trial) != {"observed", "latched", "extra_at_callback"} or any(
                type(v) is not bool for v in trial.values()
            ):
                raise ValueError(f"Expected three Boolean fields at tick {tick} ({stage})")
            if trial["observed"] != pulse:
                raise ValueError(f"Stimulus observation mismatch at tick {tick} ({stage})")
            if not pulse and (trial["latched"] or not trial["extra_at_callback"]):
                raise ValueError(f"Inactive or latched control at tick {tick} ({stage})")
            if pulse and trial["extra_at_callback"]:
                misses[stage].append(tick)
    if expected:
        raise ValueError(f"Missing pulse or control at tick {min(expected)[0]}")
    return {"placements": 6, "paired_trials": 12, "missed_ticks": misses}


def callbacks(samples, *, width=4, latch=True):
    """One result per complete window. A missing observation is represented by None."""
    if type(width) is not int or width < 1 or len(samples) % width:
        raise ValueError("Supply complete windows with a positive integer width")
    seen = False
    for i, value in enumerate(samples, start=1):
        if value is not None and type(value) is not bool:
            raise ValueError(f"Use True, False or None at position {i - 1}")
        if value is not None:
            seen = value or (latch and seen)
        if i % width == 0:
            yield seen
            seen = False


def synthetic():
    """Independent eight-sample model, not a reimplementation of the vehicle software."""
    totals = {"windows": 0, "positive": 0, "latest_only_misses": 0, "latch_misses": 0}
    for seq in product((False, True), repeat=8):
        truth = (any(seq[:4]), any(seq[4:]))
        for expected, latest, held in zip(
            truth, callbacks(seq, latch=False), callbacks(seq), strict=True
        ):
            if not expected and (latest or held):
                raise ValueError("False positive across a callback boundary")
            totals["windows"] += 1
            totals["positive"] += int(expected)
            totals["latest_only_misses"] += int(expected and not latest)
            totals["latch_misses"] += int(expected and not held)
    return totals


def run():
    return {"saved_trials": summarize(read_trials()), "synthetic": synthetic()}
