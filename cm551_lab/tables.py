"""Calibration tables: locate, decode, interpolate, export.

Layout handled here (big-endian 16-bit throughout):

* **Axis**: a length word (``2 * count`` bytes), then ``count`` strictly
  increasing knots.
* **Table**: an X axis, a Y axis directly after it, then ``len(y) * len(x)``
  cells, row-major (one row per Y knot).

The layout is a convention observed in one image family, not a standard. Use
:func:`find_tables` to list *candidates*, then confirm each against code or a
catalog before trusting it; a short run of increasing words can look like an axis.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from typing import Sequence


def _u16(image: bytes, offset: int) -> int:
    return (image[offset] << 8) | image[offset + 1]


@dataclass(frozen=True)
class Axis:
    offset: int
    knots: tuple[int, ...]

    @property
    def count(self) -> int:
        return len(self.knots)

    @property
    def byte_length(self) -> int:
        return 2 + 2 * len(self.knots)

    @property
    def end(self) -> int:
        return self.offset + self.byte_length


def read_axis(image: bytes, offset: int, *, min_count: int = 2, max_count: int = 256) -> Axis:
    """Decode the axis at ``offset`` or raise ``ValueError`` explaining why it is not one."""
    if offset < 0 or offset % 2 or offset + 2 > len(image):
        raise ValueError(f'0x{offset:X}: not a readable even offset')
    header = _u16(image, offset)
    if header % 2:
        raise ValueError(f'0x{offset:X}: odd length word {header}')
    count = header // 2
    if not min_count <= count <= max_count:
        raise ValueError(f'0x{offset:X}: knot count {count} outside {min_count}..{max_count}')
    if offset + 2 + header > len(image):
        raise ValueError(f'0x{offset:X}: axis runs past the end of the image')
    knots = tuple(_u16(image, offset + 2 + 2 * i) for i in range(count))
    if any(a >= b for a, b in zip(knots, knots[1:])):
        raise ValueError(f'0x{offset:X}: knots are not strictly increasing')
    return Axis(offset, knots)


def find_axes(
    image: bytes, *, min_count: int = 3, max_count: int = 64, start: int = 0, end: int | None = None
) -> list[Axis]:
    """Every offset that decodes as an axis. Expect false positives in dense data."""
    stop = len(image) if end is None else min(end, len(image))
    found = []
    for offset in range(start + (start % 2), stop - 3, 2):
        try:
            found.append(read_axis(image, offset, min_count=min_count, max_count=max_count))
        except ValueError:
            continue
    return found


@dataclass(frozen=True)
class Table:
    x: Axis
    y: Axis
    grid_offset: int
    cells: tuple[int, ...]

    @property
    def rows(self) -> int:
        return self.y.count

    @property
    def cols(self) -> int:
        return self.x.count

    @property
    def byte_length(self) -> int:
        return 2 * len(self.cells)

    def cell(self, row: int, col: int) -> int:
        if not (0 <= row < self.rows and 0 <= col < self.cols):
            raise IndexError(f'cell ({row}, {col}) outside {self.rows} x {self.cols}')
        return self.cells[row * self.cols + col]

    def row(self, row: int) -> tuple[int, ...]:
        return self.cells[row * self.cols : (row + 1) * self.cols]

    def to_csv(self, *, signed: bool = False, bias: int = 0) -> str:
        """CSV with X knots across the top and Y knots down the side.

        ``signed`` reinterprets cells as two's-complement 16-bit; ``bias`` is
        added afterwards (for example a stored offset of 10000).
        """

        def value(cell: int) -> int:
            if signed and cell >= 0x8000:
                cell -= 0x10000
            return cell + bias

        out = io.StringIO()
        writer = csv.writer(out, lineterminator='\n')
        writer.writerow(['y\\x', *self.x.knots])
        for r in range(self.rows):
            writer.writerow([self.y.knots[r], *(value(c) for c in self.row(r))])
        return out.getvalue()


def read_table(image: bytes, x_offset: int, y_offset: int, grid_offset: int) -> Table:
    """Decode a table from explicit offsets (the unambiguous route)."""
    x = read_axis(image, x_offset)
    y = read_axis(image, y_offset)
    size = 2 * x.count * y.count
    if grid_offset < 0 or grid_offset % 2 or grid_offset + size > len(image):
        raise ValueError(f'grid at 0x{grid_offset:X} ({size} bytes) does not fit the image')
    cells = tuple(_u16(image, grid_offset + 2 * i) for i in range(x.count * y.count))
    return Table(x, y, grid_offset, cells)


def find_tables(
    image: bytes, *, min_count: int = 2, max_count: int = 64, orders: Sequence[str] = ('xy', 'yx')
) -> list[Table]:
    """Candidate tables: two directly adjacent axes followed by a grid that fits.

    Both axis orders occur in one image (X then Y, and Y then X), and the bytes
    alone cannot say which is which, so by default each adjacent pair yields
    both readings. Pass ``orders=('xy',)`` to keep one. ``min_count=2`` admits
    2 x 2 tables at the cost of more false candidates.
    """
    if not set(orders) <= {'xy', 'yx'}:
        raise ValueError("orders may contain 'xy' and 'yx'")
    axes = {a.offset: a for a in find_axes(image, min_count=min_count, max_count=max_count)}
    found = []
    for first in axes.values():
        second = axes.get(first.end)
        if second is None:
            continue
        grid_offset = second.end
        if grid_offset + 2 * first.count * second.count > len(image):
            continue
        for order in orders:
            x, y = (first, second) if order == 'xy' else (second, first)
            found.append(read_table(image, x.offset, y.offset, grid_offset))
    return found


def lerp(a: int, b: int, n: int, d: int) -> int:
    """Integer interpolation from ``a`` toward ``b`` by ``n / d``, truncating toward ``a``."""
    if d <= 0:
        raise ValueError('Interpolation span must be positive')
    return a + (b - a) * n // d if b >= a else a - (a - b) * n // d


def _interval(knots: Sequence[int], value: int) -> int:
    """Index i of the interval (knots[i], knots[i + 1]] containing ``value``."""
    return next((i for i in range(len(knots) - 1) if value <= knots[i + 1]), len(knots) - 2)


def interpolate_1d(knots: Sequence[int], values: Sequence[int], x: int) -> int:
    """Clamped linear lookup."""
    if len(knots) != len(values) or len(knots) < 2:
        raise ValueError('Need at least two knots with one value each')
    x = max(knots[0], min(x, knots[-1]))
    i = _interval(knots, x)
    return lerp(values[i], values[i + 1], x - knots[i], knots[i + 1] - knots[i])


def interpolate(table: Table, x: int, y: int) -> int:
    """Clamped bilinear lookup with integer arithmetic.

    This is an independent *model*, written from the observable behavior of a
    table-lookup routine: clamp to the axes, pick the interval ``(k[i], k[i+1]]``,
    interpolate along X on the two bracketing rows, then along Y. Use it to check
    code under test, not as proof of what any particular firmware does.
    """
    xs, ys = table.x.knots, table.y.knots
    x = max(xs[0], min(x, xs[-1]))
    y = max(ys[0], min(y, ys[-1]))
    ix, iy = _interval(xs, x), _interval(ys, y)
    rows = [
        lerp(table.cell(r, ix), table.cell(r, ix + 1), x - xs[ix], xs[ix + 1] - xs[ix]) for r in (iy, iy + 1)
    ]
    return lerp(rows[0], rows[1], y - ys[iy], ys[iy + 1] - ys[iy])
