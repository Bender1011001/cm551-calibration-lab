"""Byte-level image comparison and edit-locality checks.

A modified image should differ from its source only inside the regions an edit
is allowed to touch. These helpers make that statement checkable.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class Change:
    offset: int
    before: bytes
    after: bytes

    @property
    def length(self) -> int:
        return len(self.before)

    @property
    def end(self) -> int:
        return self.offset + self.length


def diff_ranges(a: bytes, b: bytes, *, merge_gap: int = 0) -> list[Change]:
    """Contiguous differing ranges. Differences closer than ``merge_gap`` merge."""
    if len(a) != len(b):
        raise ValueError(f'Images differ in length: {len(a)} vs {len(b)}')
    if merge_gap < 0:
        raise ValueError('merge_gap must be non-negative')
    changes: list[Change] = []
    start = None
    last = None
    for index, (x, y) in enumerate(zip(a, b)):
        if x == y:
            continue
        if start is not None and index - last - 1 <= merge_gap:
            last = index
            continue
        if start is not None:
            changes.append(Change(start, a[start : last + 1], b[start : last + 1]))
        start = last = index
    if start is not None:
        changes.append(Change(start, a[start : last + 1], b[start : last + 1]))
    return changes


def classify(changes: list[Change], regions: Mapping[str, tuple[int, int]]) -> dict[str, list[Change]]:
    """Group changes by the named ``(start, length)`` region they touch.

    Changes touching no region are filed under ``'<unmapped>'``; a change that
    spans several regions appears under each of them.
    """
    spans = {name: (start, start + length) for name, (start, length) in regions.items()}
    grouped: dict[str, list[Change]] = {}
    for change in changes:
        hit = False
        for name, (lo, hi) in spans.items():
            if change.offset < hi and change.end > lo:
                grouped.setdefault(name, []).append(change)
                hit = True
        if not hit:
            grouped.setdefault('<unmapped>', []).append(change)
    return grouped


def outside(changes: list[Change], allowed: Mapping[str, tuple[int, int]]) -> list[Change]:
    """Changes with at least one byte outside every allowed ``(start, length)`` region."""
    spans = sorted((start, start + length) for start, length in allowed.values())
    violations = []
    for change in changes:
        cursor = change.offset
        for lo, hi in spans:
            if hi <= cursor:
                continue
            if lo > cursor:
                break
            cursor = hi
            if cursor >= change.end:
                break
        if cursor < change.end:
            violations.append(change)
    return violations


def assert_only_within(a: bytes, b: bytes, allowed: Mapping[str, tuple[int, int]]) -> list[Change]:
    """Return all changes, raising ``ValueError`` if any falls outside ``allowed``."""
    changes = diff_ranges(a, b)
    bad = outside(changes, allowed)
    if bad:
        shown = ', '.join(f'0x{c.offset:X}+{c.length}' for c in bad[:5])
        raise ValueError(f'{len(bad)} change(s) outside the allowed regions: {shown}')
    return changes
