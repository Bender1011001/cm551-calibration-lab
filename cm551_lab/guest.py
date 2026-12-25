"""Run original 68k/CPU32-family code in a private emulated address space.

``FirmwareGuest`` replaces the hand-built emulator fixture each verification
script used to contain: map the image read-only, add RAM and peripheral
windows, set inputs, run a routine until it returns, read outputs. Nothing
here touches hardware; the image and every write stay in host memory.

Needs the optional ``unicorn`` package (``pip install unicorn``).

Memory model
------------
``stack_top`` holds the return slot. :meth:`FirmwareGuest.run` pushes
``stop_address`` there and points A7 at it, so a routine ending in ``rts`` returns
to ``stop_address`` and the run finishes cleanly. Choose a ``stop_address`` that
no real code uses.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

try:
    import unicorn
    from unicorn import m68k_const as _m
except ImportError:  # the rest of the package works without it
    unicorn = None
    _m = None

PAGE = 0x1000
_GROUPS = [f'd{i}' for i in range(8)] + [f'a{i}' for i in range(8)] + ['pc', 'sr']


class GuestFault(RuntimeError):
    """The guest stopped abnormally (bad access, illegal instruction, left the allowed code)."""

    def __init__(self, message: str, pc: int | None = None):
        super().__init__(message if pc is None else f'{message} (pc=0x{pc:X})')
        self.pc = pc


class InstructionLimit(GuestFault):
    """The routine did not return within ``max_instructions``."""


@dataclass(frozen=True)
class Region:
    base: int
    size: int
    name: str = ''

    def __post_init__(self):
        if self.base % PAGE or self.size % PAGE or self.size <= 0:
            raise ValueError(f'Region {self.name or hex(self.base)} must be 0x{PAGE:X}-aligned and non-empty')

    @property
    def end(self) -> int:
        return self.base + self.size


@dataclass(frozen=True)
class Access:
    pc: int
    address: int
    size: int
    value: int


@dataclass
class RunResult:
    reason: str  # 'returned' or 'until'
    instructions: int
    pc: int
    trace: list[int] = field(default_factory=list)


def _require_unicorn():
    if unicorn is None:
        raise RuntimeError('FirmwareGuest needs the optional "unicorn" package: pip install unicorn')


def _reg(name: str) -> int:
    key = name.lower()
    key = 'a7' if key == 'sp' else key
    if key not in _GROUPS:
        raise ValueError(f'Unknown register {name!r}')
    return getattr(_m, f'UC_M68K_REG_{key.upper()}')


def _round_up(n: int) -> int:
    return (n + PAGE - 1) // PAGE * PAGE


class FirmwareGuest:
    def __init__(
        self,
        image: bytes,
        *,
        image_base: int = 0,
        ram: Sequence[Region] = (),
        io: Sequence[Region] = (),
        stack_top: int,
        stop_address: int,
        allowed_spans: Mapping[str, tuple[int, int]] | None = None,
        status_register: int = 0x2700,
    ):
        """``allowed_spans`` maps names to ``(start, end_exclusive)`` code ranges; if given,
        executing outside them raises :class:`GuestFault`. This pins which code a result depends on.
        """
        _require_unicorn()
        if not image:
            raise ValueError('An image is required')
        self.image_region = Region(image_base, _round_up(len(image)), 'image')
        self.ram, self.io = tuple(ram), tuple(io)
        self.stack_top, self.stop_address = stack_top, stop_address
        self._uc = unicorn.Uc(unicorn.UC_ARCH_M68K, unicorn.UC_MODE_BIG_ENDIAN)
        self._uc.ctl_set_cpu_model(_m.UC_CPU_M68K_M68020)
        regions = [self.image_region, *self.ram, *self.io]
        stop_page = Region(stop_address // PAGE * PAGE, PAGE, 'stop')
        if not any(r.base <= stop_page.base < r.end for r in regions):
            regions.append(stop_page)
        self._check_layout(regions)
        for region in regions:
            self._uc.mem_map(region.base, region.size)
        self._uc.mem_write(image_base, bytes(image))
        self._uc.mem_protect(
            self.image_region.base, self.image_region.size, unicorn.UC_PROT_READ | unicorn.UC_PROT_EXEC
        )
        if not any(r.base <= stack_top and stack_top + 4 <= r.end for r in self.ram):
            raise ValueError('stack_top (plus its 4-byte return slot) must lie inside a RAM region')
        self._spans = None if allowed_spans is None else tuple(allowed_spans.values())
        self._uc.reg_write(_m.UC_M68K_REG_SR, status_register)
        self._sealed: list[tuple[int, int]] = []
        self._tracing = True
        self._active_until: int | None = None
        self._reason: str | None = None
        self._fault: str | None = None
        self._count = 0
        self._trace: list[int] = []
        self.io_writes: list[Access] = []
        self._uc.hook_add(unicorn.UC_HOOK_CODE, self._on_code)
        for region in self.io:
            self.watch_writes(region.base, region.end, into=self.io_writes)

    @staticmethod
    def _check_layout(regions: Iterable[Region]) -> None:
        ordered = sorted(regions, key=lambda r: r.base)
        for a, b in zip(ordered, ordered[1:]):
            if a.end > b.base:
                raise ValueError(f'Regions overlap: {a.name or hex(a.base)} and {b.name or hex(b.base)}')

    # --- memory ------------------------------------------------------------------

    def read(self, address: int, length: int) -> bytes:
        return bytes(self._uc.mem_read(address, length))

    def write(self, address: int, data: bytes) -> None:
        """Host-side write. Refused inside any range passed to :meth:`seal`."""
        for lo, hi in self._sealed:
            if address < hi and address + len(data) > lo:
                raise GuestFault(f'Host write to sealed range 0x{lo:X}..0x{hi:X}')
        self._uc.mem_write(address, bytes(data))

    def r8(self, address: int) -> int:
        return self.read(address, 1)[0]

    def r16(self, address: int) -> int:
        return int.from_bytes(self.read(address, 2), 'big')

    def r32(self, address: int) -> int:
        return int.from_bytes(self.read(address, 4), 'big')

    def w8(self, address: int, value: int) -> None:
        self.write(address, (value & 0xFF).to_bytes(1, 'big'))

    def w16(self, address: int, value: int) -> None:
        self.write(address, (value & 0xFFFF).to_bytes(2, 'big'))

    def w32(self, address: int, value: int) -> None:
        self.write(address, (value & 0xFFFFFFFF).to_bytes(4, 'big'))

    def seal(self, lo: int, hi: int) -> None:
        """Forbid host writes to ``[lo, hi)`` so only the guest's own code can change it."""
        self._sealed.append((lo, hi))

    # --- registers ---------------------------------------------------------------

    def reg(self, name: str) -> int:
        return self._uc.reg_read(_reg(name))

    def set_reg(self, name: str, value: int) -> None:
        self._uc.reg_write(_reg(name), value & 0xFFFFFFFF)

    # --- observation -------------------------------------------------------------

    def watch_writes(self, lo: int, hi: int, *, into: list[Access] | None = None) -> list[Access]:
        """Record guest writes to ``[lo, hi)`` as :class:`Access` entries (live list)."""
        log = [] if into is None else into

        def hook(uc, access, address, size, value, _):
            log.append(Access(uc.reg_read(_m.UC_M68K_REG_PC), address, size, value & ((1 << 8 * size) - 1)))

        self._uc.hook_add(unicorn.UC_HOOK_MEM_WRITE, hook, begin=lo, end=hi - 1)
        return log

    def snapshot(self) -> dict:
        """Capture all RAM/IO contents and registers, for cheap resets between sweep cases."""
        memory = {r.base: self.read(r.base, r.size) for r in (*self.ram, *self.io)}
        return {'memory': memory, 'registers': {n: self.reg(n) for n in _GROUPS}}

    def restore(self, state: dict) -> None:
        for base, data in state['memory'].items():
            self._uc.mem_write(base, data)
        for name, value in state['registers'].items():
            self.set_reg(name, value)
        self.io_writes.clear()

    # --- execution ---------------------------------------------------------------

    def _on_code(self, uc, address, size, _):
        if address == self.stop_address:
            self._reason = 'returned'
            uc.emu_stop()
            return
        if address == self._active_until:
            self._reason = 'until'
            uc.emu_stop()
            return
        if self._spans is not None and not any(
            lo <= address and address + size <= hi for lo, hi in self._spans
        ):
            self._fault = f'Executed outside the allowed code spans at 0x{address:X}'
            uc.emu_stop()
            return
        self._count += 1
        if self._tracing:
            self._trace.append(address)

    def run(
        self,
        entry: int,
        *,
        until: int | None = None,
        max_instructions: int = 100_000,
        registers: Mapping[str, int] | None = None,
        trace: bool = True,
    ) -> RunResult:
        """Call the routine at ``entry`` and run until it returns (or reaches ``until``)."""
        self._reason = self._fault = None
        self._count = 0
        self._trace = []
        self._tracing = trace
        self._active_until = until
        self._uc.mem_write(self.stack_top, self.stop_address.to_bytes(4, 'big'))
        self.set_reg('a7', self.stack_top)
        for name, value in (registers or {}).items():
            if name.lower() in ('sp', 'a7'):
                raise ValueError('The stack pointer is managed by run()')
            self.set_reg(name, value)
        try:
            self._uc.emu_start(entry, 0xFFFFFFFF, count=max_instructions + 1)
        except unicorn.UcError as error:
            raise GuestFault(str(error), self.reg('pc')) from error
        if self._fault:
            raise GuestFault(self._fault, self.reg('pc'))
        if self._reason is None:
            raise InstructionLimit(f'No return within {max_instructions} instructions', self.reg('pc'))
        return RunResult(self._reason, self._count, self.reg('pc'), self._trace)
