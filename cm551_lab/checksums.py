"""Big-endian 16-bit word sums, the integrity primitive used by these images.

Convention: ``end`` is the address of the *last word* in the range, so
``sum16(data, 0x4000, 0x5F96)`` adds the words at 0x4000, 0x4002 ... 0x5F96.
"""

from __future__ import annotations

MASK = 0xFFFF


def _check_range(data: bytes, start: int, end: int) -> None:
    if start < 0 or end < start:
        raise ValueError('Range must satisfy 0 <= start <= end')
    if start % 2 or end % 2:
        raise ValueError('Word sums need even start and end addresses')
    if end + 2 > len(data):
        raise ValueError('Range extends past the end of the data')


def sum16(data: bytes, start: int, end: int) -> int:
    """Sum big-endian words from ``start`` through the word at ``end``, mod 2**16."""
    _check_range(data, start, end)
    total = 0
    for offset in range(start, end + 2, 2):
        total += (data[offset] << 8) | data[offset + 1]
    return total & MASK


def find_sum_ends(data: bytes, start: int, target: int, *, last: int | None = None) -> list[int]:
    """Every word address ``end`` such that ``sum16(data, start, end) == target``.

    Useful when the stored checksum is known but its covered range is not: the
    true end of the range is always among the results.
    """
    if start % 2 or start < 0:
        raise ValueError('Start must be a non-negative even address')
    limit = len(data) - 2 if last is None else min(last, len(data) - 2)
    ends = []
    total = 0
    for offset in range(start, limit + 1, 2):
        total = (total + ((data[offset] << 8) | data[offset + 1])) & MASK
        if total == target & MASK:
            ends.append(offset)
    return ends


def find_sum_starts(data: bytes, end: int, target: int, *, first: int = 0) -> list[int]:
    """Every word address ``start`` such that ``sum16(data, start, end) == target``."""
    if end % 2 or end < 0 or end + 2 > len(data):
        raise ValueError('End must be an even address inside the data')
    starts = []
    total = 0
    for offset in range(end, first - 1, -2):
        total = (total + ((data[offset] << 8) | data[offset + 1])) & MASK
        if total == target & MASK:
            starts.append(offset)
    return starts


def stored_word(data: bytes, offset: int) -> int:
    """Read a stored big-endian 16-bit checksum."""
    if offset < 0 or offset + 2 > len(data):
        raise ValueError('Stored checksum lies outside the data')
    return (data[offset] << 8) | data[offset + 1]


def verify_stored_sum(data: bytes, start: int, end: int, stored_offset: int) -> tuple[bool, int, int]:
    """Compare a range's word sum with the word stored at ``stored_offset``.

    Returns ``(matches, computed, stored)``. A stored word inside its own
    range is the caller's responsibility, as many layouts exclude it.
    """
    computed = sum16(data, start, end)
    stored = stored_word(data, stored_offset)
    return computed == stored, computed, stored
