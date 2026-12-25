"""Re-estimate timing cadence on the first drive and test the rule on the second.

Only derived intervals and timing-change flags are inputs. Uses the standard library.
"""
from __future__ import annotations

import argparse
from cmath import exp, phase
from collections import deque
from hashlib import sha256
from itertools import accumulate
import json
from math import tau

from review import ROOT, read_data, require

DIGEST = "5ca17393b6fa29524e55bc628f1ba53c32d9927a4ac18997bbed68ed4f5f355b"
HISTORY = 512
CUTOFF = 19
MARGINS = (0, 0.5, 1)


def intervals() -> dict:
    raw = (ROOT / "data" / "cadence.json").read_bytes().replace(b"\r\n", b"\n")
    require(sha256(raw).hexdigest() == DIGEST, "Restore the original data/cadence.json")
    return json.loads(raw)


def fit_frequency(midpoints: list[int]) -> float:
    """Find the frequency that best aligns earlier changed intervals.

    Inputs are integer half-milliseconds. Search a 4 Hz band, then refine the best
    peak. Integer microhertz steps keep the search grid deterministic.
    """
    require(len(midpoints) > HISTORY, "Insufficient first-drive data")

    def score(microhz: int) -> float:
        factor = 1j * tau * microhz / 2_000_000_000
        return abs(sum(exp(factor * x) for x in midpoints))

    best = max(range(48_000_000, 52_000_001, 1000), key=score)
    for radius, step in ((1000, 25), (25, 1)):
        best = max(range(best - radius, best + radius + 1, step), key=score)
    return best / 1_000_000


def predict_groups(times: list[int], prior: list[int], period: float) -> list[int]:
    """Freeze phase before packet one. This function never receives timing words."""
    require(len(prior) == HISTORY and max(prior) < 0, "Phase window leaks into the event")
    angle = phase(sum(exp(1j * tau * t / (2 * period)) for t in prior))
    age = (-angle * period / tau) % period
    return [int((t + age) // period) for t in times]


def predictions(intervals: list[int], period: float, history: int = HISTORY):
    """Yield (index, predicted holds, observed change), scoped to contiguous groups.

    Zero means a broken group. Magnitudes over 19 advance time without a prediction.
    The sign of the current interval is used only after predicting its hold flags.
    """
    ring = deque()
    vector = 0j
    start = 0
    for i, sample in enumerate(intervals):
        if sample == 0:
            ring.clear()
            start, vector = 0, 0j
            continue
        dt = abs(sample)
        if dt <= CUTOFF:
            if len(ring) == history:
                offset = phase(vector) * period / tau
                until_update = (offset - start) % period or period
                holds = tuple(dt + m < until_update < period - m for m in MARGINS)
                yield i, holds, sample < 0
            if sample < 0:
                value = exp(1j * tau * (start + dt / 2) / period)
                ring.append(value)
                vector += value
                if len(ring) > history:
                    vector -= ring.popleft()
        start += dt


def score(samples: list[int], period: float) -> dict:
    n = 0
    metrics = {str(m): {"holds": 0, "contradictions": 0} for m in MARGINS}
    for _, flags, changed in predictions(samples, period):
        n += 1
        for m, hold in zip(MARGINS, flags):
            if hold:
                counts = metrics[str(m)]
                counts["holds"] += 1
                counts["contradictions"] += int(changed)
    return {"eligible": n, "by_margin_ms": metrics}


def run() -> dict:
    data, event = intervals(), read_data()
    frequency = fit_frequency(data["training_half_ms"])
    period = 1000 / frequency
    rows = event["packets"]
    groups = predict_groups([r["ms"] for r in rows], data["prior_half_ms"], period)
    labels = list(accumulate((a["recorded"] != b["recorded"] for a, b in zip(rows, rows[1:])), initial=0))
    missed = [i for i, (g, label) in enumerate(zip(groups, labels), 1) if g != label]
    measured = score(data["return_intervals"], period)
    nominal = score(data["return_intervals"], 19.968)
    ref = event["summary"]
    require(measured["eligible"] == ref["eligible"], "Different evaluation population")
    for margin, h, v in (("0", "strict", "misses"), ("1", "margin", "margin_misses")):
        count = measured["by_margin_ms"][margin]
        require((count["holds"], count["contradictions"]) == (ref[h], ref[v]),
                f"Stored counts disagree at margin {margin}")
    return {"fit_hz": frequency, "period_adapter_ms": round(period, 7), "missed_packet_numbers": missed,
            "return": measured, "nominal_control": nominal}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--json", action="store_true")
    args = p.parse_args()
    results = run()
    if args.json:
        print(json.dumps(results))
    else:
        print(f"First drive   {results['fit_hz']} Hz   {results['period_adapter_ms']} adapter ms")
        print("Event group mismatch at packet", results["missed_packet_numbers"])
        for label in ("return", "nominal_control"):
            print(label, results[label]["eligible"], "eligible intervals")
            for m, entry in results[label]["by_margin_ms"].items():
                print(f"  {m:>3} ms   {entry['contradictions']:>5} contradictions / {entry['holds']} predicted holds")
