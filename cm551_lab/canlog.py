"""CAN receive-log analysis: load frames, summarize IDs, find gaps, spot changing bytes.

The questions asked of captures are always the same: which IDs appear, how
regularly, were there silences around an event, and which payload bytes move.
Timestamps in a host receive log are *host* times, not bus times; nothing here
turns them into physical timing claims.
"""

from __future__ import annotations

import json
import re
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence


@dataclass(frozen=True)
class Frame:
    timestamp: float
    can_id: int
    data: bytes
    extended: bool = False
    channel: str = ''


_CANDUMP = re.compile(r'^\((?P<ts>[\d.]+)\)\s+(?P<ch>\S+)\s+(?P<id>[0-9A-Fa-f]+)#(?P<data>[0-9A-Fa-f]*)\s*$')


def parse_candump(lines: Iterable[str]) -> list[Frame]:
    """Parse ``candump -L`` lines: ``(1620000000.123456) can0 123#DEADBEEF``."""
    frames = []
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        match = _CANDUMP.match(line)
        if not match:
            raise ValueError(f'line {number}: not a candump -L record')
        raw_id = match['id']
        frames.append(
            Frame(
                float(match['ts']),
                int(raw_id, 16),
                bytes.fromhex(match['data']),
                extended=len(raw_id) > 3,
                channel=match['ch'],
            )
        )
    return frames


def parse_csv(lines: Iterable[str]) -> list[Frame]:
    """Parse ``timestamp,id,data_hex`` rows (a header row is skipped; ids may be 0x-prefixed)."""
    frames = []
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(',')]
        if len(parts) < 3:
            raise ValueError(f'line {number}: expected timestamp,id,data')
        try:
            timestamp = float(parts[0])
        except ValueError:
            if number == 1:
                continue
            raise ValueError(f'line {number}: bad timestamp {parts[0]!r}') from None
        frames.append(Frame(timestamp, int(parts[1], 0), bytes.fromhex(parts[2].replace(' ', ''))))
    return frames


def parse_jsonl(lines: Iterable[str], extract: Callable[[dict], Frame | None]) -> list[Frame]:
    """Parse JSON-lines with a caller-supplied ``extract(record) -> Frame | None``.

    Capture tools each wrap frames differently, so the envelope decoding stays
    with the caller; ``None`` skips a record.
    """
    frames = []
    for line in lines:
        if line.strip():
            frame = extract(json.loads(line))
            if frame is not None:
                frames.append(frame)
    return frames


def load_frames(path: str | Path, fmt: str = 'auto') -> list[Frame]:
    """Load ``candump`` or CSV logs by extension or explicit ``fmt`` ('candump' | 'csv')."""
    path = Path(path)
    lines = path.read_text(encoding='utf-8').splitlines()
    if fmt == 'auto':
        fmt = 'csv' if path.suffix.lower() == '.csv' else 'candump'
    if fmt == 'candump':
        return parse_candump(lines)
    if fmt == 'csv':
        return parse_csv(lines)
    raise ValueError(f'Unknown format {fmt!r}')


@dataclass(frozen=True)
class IdStats:
    can_id: int
    count: int
    first: float
    last: float
    min_gap: float | None
    median_gap: float | None
    max_gap: float | None

    @property
    def periodic(self) -> bool:
        """Steady cadence: at least 4 frames, and the largest gap within 2x the median."""
        return (
            self.count >= 4
            and self.median_gap is not None
            and self.median_gap > 0
            and self.max_gap <= 2 * self.median_gap
        )


def window(frames: Sequence[Frame], start: float, end: float) -> list[Frame]:
    """Frames with ``start <= timestamp <= end``."""
    return [f for f in frames if start <= f.timestamp <= end]


def id_stats(frames: Sequence[Frame]) -> dict[int, IdStats]:
    by_id: dict[int, list[float]] = {}
    for frame in sorted(frames, key=lambda f: f.timestamp):
        by_id.setdefault(frame.can_id, []).append(frame.timestamp)
    stats = {}
    for can_id, times in by_id.items():
        gaps = [b - a for a, b in zip(times, times[1:])]
        stats[can_id] = IdStats(
            can_id,
            len(times),
            times[0],
            times[-1],
            min(gaps) if gaps else None,
            statistics.median(gaps) if gaps else None,
            max(gaps) if gaps else None,
        )
    return dict(sorted(stats.items()))


def silences(frames: Sequence[Frame], can_id: int, threshold: float) -> list[tuple[float, float]]:
    """``(start, end)`` pairs where ``can_id`` went quiet for more than ``threshold`` seconds."""
    times = sorted(f.timestamp for f in frames if f.can_id == can_id)
    return [(a, b) for a, b in zip(times, times[1:]) if b - a > threshold]


def byte_activity(frames: Sequence[Frame], can_id: int) -> list[dict]:
    """Per payload byte position: how many distinct values it takes.

    Constant bytes (1 value) are fixed fields; many values suggests a counter,
    sensor or checksum. Short frames are tallied only where they have the byte.
    """
    payloads = [f.data for f in frames if f.can_id == can_id]
    width = max((len(p) for p in payloads), default=0)
    report = []
    for position in range(width):
        values = [p[position] for p in payloads if len(p) > position]
        report.append(
            {
                'byte': position,
                'frames': len(values),
                'distinct': len(set(values)),
                'constant': len(set(values)) == 1,
                'min': min(values),
                'max': max(values),
            }
        )
    return report


def compare_ids(a: Sequence[Frame], b: Sequence[Frame]) -> dict[str, list[int]]:
    """IDs seen only in ``a``, only in ``b``, and in both."""
    ids_a, ids_b = {f.can_id for f in a}, {f.can_id for f in b}
    return {'only_a': sorted(ids_a - ids_b), 'only_b': sorted(ids_b - ids_a), 'both': sorted(ids_a & ids_b)}


def format_summary(frames: Sequence[Frame]) -> str:
    stats = id_stats(frames)
    if not stats:
        return 'no frames'
    span = max(f.timestamp for f in frames) - min(f.timestamp for f in frames)
    lines = [
        f'{len(frames)} frames, {len(stats)} IDs, {span:.3f} s',
        '',
        'id        count   median gap   max gap     periodic',
    ]
    for s in stats.values():
        median = f'{s.median_gap:.4f}' if s.median_gap is not None else '-'
        largest = f'{s.max_gap:.4f}' if s.max_gap is not None else '-'
        lines.append(
            f'0x{s.can_id:<7X} {s.count:<7} {median:<12} {largest:<11} {"yes" if s.periodic else "no"}'
        )
    return '\n'.join(lines)
