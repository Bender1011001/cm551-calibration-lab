"""Exhaustive input sweeps: run the real code, compare with an independent model.

The pattern behind most verification scripts: take every combination of a few
input domains, set them up, run the code under test, and demand the result
equal what a separately written model predicts. This module is that loop.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

Case = dict


@dataclass
class SweepResult:
    cases: int = 0
    failures: list[dict] = field(default_factory=list)
    failure_count: int = 0
    rows: list[dict] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.failure_count == 0

    def assert_ok(self) -> None:
        if self.ok:
            return
        first = self.failures[0]
        raise AssertionError(f'{self.failure_count} of {self.cases} cases failed; first: {first}')


def sweep(
    domains: Mapping[str, Sequence[Any]],
    run: Callable[[Case], Any],
    model: Callable[[Case], Any],
    *,
    where: Callable[[Case], bool] | None = None,
    record: Callable[[Case, Any], dict] | bool = False,
    keep_failures: int = 20,
    stop_on_first: bool = False,
) -> SweepResult:
    """Compare ``run(case)`` with ``model(case)`` over the product of ``domains``.

    ``run`` and ``model`` each receive a dict mapping domain name to value.
    A case where ``run`` raises is a failure (the error is recorded), so a
    crash in the code under test cannot pass silently. ``where`` skips cases.
    ``record=True`` keeps ``{**case, 'result': observed}`` rows; pass a callable
    to shape the row yourself.
    """
    names = list(domains)
    result = SweepResult()
    for values in itertools.product(*(domains[name] for name in names)):
        case = dict(zip(names, values))
        if where is not None and not where(case):
            continue
        result.cases += 1
        try:
            observed = run(dict(case))
            expected = model(dict(case))
            failed = observed != expected
            detail = {'case': case, 'observed': observed, 'expected': expected}
        except Exception as error:  # a crash is a failed case, not a skipped one
            failed = True
            detail = {'case': case, 'error': f'{type(error).__name__}: {error}'}
        if failed:
            result.failure_count += 1
            if len(result.failures) < keep_failures:
                result.failures.append(detail)
            if stop_on_first:
                break
        elif record:
            row = record(case, observed) if callable(record) else {**case, 'result': observed}
            result.rows.append(row)
    return result


def subset_masks(bits: Iterable[int]) -> list[int]:
    """Every OR-combination of ``bits``: ``subset_masks((1, 2, 16))`` -> 8 masks."""
    bits = list(bits)
    return [sum(bit for i, bit in enumerate(bits) if n >> i & 1) for n in range(1 << len(bits))]


def probe_points(
    knots: Sequence[int], *, low: int = 0, high: int = 0xFFFF, midpoints: bool = True
) -> list[int]:
    """Sorted unique test points for an axis: ends, every knot, optional midpoints.

    Boundaries and interval interiors are where interpolation code goes wrong.
    """
    points = {low, high, *knots}
    if midpoints:
        points.update((a + b) // 2 for a, b in zip(knots, knots[1:]))
    return sorted(p for p in points if low <= p <= high)
