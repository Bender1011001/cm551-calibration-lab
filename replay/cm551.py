"""Offline CM551 application execution on a bare CPU32, using local user inputs only."""
from __future__ import annotations

from array import array
from collections import Counter
from hashlib import sha256
import struct
import sys

from rom_profile import NV_SIZE, ModelError, check, inspect_rom

# The profiles share these bus-level fixtures. No adapter or host transport exists here.
RAM = ((0x800000, 65536), (0x900000, 8192), (0xFF0000, 65536))
IRQS = {"edge": (74, 4), "tick": (82, 1), "bus": (29, 5)}
AUX_ADC = {0xFFF2DC: 853, 0xFFF2E0: 852, 0xFFF2BA: 853, 0xFFF2B4: 1023, 0xFFF2FC: 737}
LIMIT = 5_000_000
# Relative receive positions derived from the saved comparison, without packet contents.
RECEIVE_TICKS = (
    321, 323, 324, 326, 327, 329, 331, 332, 334, 335, 337, 338, 340, 341, 343, 345,
    346, 348, 349, 351, 352, 354, 355, 357, 358, 360, 362, 363, 365, 366, 368, 369,
    371, 372, 374, 375, 377, 379, 380, 382, 383, 385, 386, 388, 389, 391, 392, 394,
    395, 397, 398, 400, 402, 403, 405, 406, 408, 409, 411, 412, 414, 415, 417, 418,
    420, 422, 423, 425, 426, 428, 429, 431, 432, 434, 435, 437, 438, 440, 441, 443,
    444, 446, 447,
)


def address_bytes(values):
    packed = array("I", values)
    check(packed.itemsize == 4, "This platform requires 32-bit unsigned integers.")
    if sys.byteorder == "little":
        packed.byteswap()
    return packed.tobytes()


class Controller:
    """Single-use, private CPU and peripheral state for one ROM and one scenario."""

    def __init__(self, rom: bytes, nv: bytes | None):
        inspection = inspect_rom(rom)
        check(inspection.profile is not None, inspection.reason)
        check(nv is None or len(nv) == NV_SIZE, "The optional configuration must be 4,096 bytes.")
        try:
            import mc683xx
        except ImportError as exc:
            raise ModelError("Install mc683xx from requirements.txt to execute a supported image.") from exc
        self.rom = rom
        self.nv = nv if nv is not None else bytes(NV_SIZE)
        self.source = "user data, pairing unverified" if nv is not None else "synthetic zeros"
        self.info = inspection.report()
        self.p = inspection.profile
        m = self.m = mc683xx.Machine(address_bits=24)
        m.map(0, len(rom), contents=rom, permissions="rx")
        m.protect(0x4000, 0x4000, "r")
        for start, length in RAM:
            m.map(start, length, permissions="rw")
        m.set_stop_on_fault(True)
        self.stage = "startup"
        self.trace = []
        self.returns = []
        self.pending = []
        self.ports = {}
        self.mail_writes = set()
        self.replies = Counter()
        self.counts = Counter()
        self.instruction_counts = Counter()
        self.run_digest = sha256()
        self.adc_reads = Counter()
        self.levels = dict(zip(self.p.transitions, (0, 0x8000, 0)))
        self.rows = []
        self.mail = []
        self.tick = 0
        self.wait = self.p.wait + 0x34
        self.hooks = [
            m.add_code_hook(self._instruction),
            m.add_pre_read_hook(self._port, 0xFF0000, 0xFFFFFF),
            m.add_write_hook(self._write, 0xFF0000, 0xFFFFFF),
            m.add_exception_return_hook(self._returned),
        ]

    def close(self):
        while self.hooks:
            self.m.remove_hook(self.hooks.pop())

    def _instruction(self, e):
        # Page protection alone cannot express the unaligned calibration boundary.
        if e.pc >= self.p.cal_start or 0x4000 <= e.pc < 0x8000:
            raise ModelError("Instruction outside the recognized code regions. Check the image.")
        self.trace.append(e.pc)

    def _returned(self, e):
        self.returns.append((e.vector, e.pc, e.sr, e.stack))

    def _write(self, e):
        for a in range(e.address, e.address + e.size):
            self.ports.pop(a, None)
            if self.stage == "bus" and 0xFFD820 <= a < 0xFFD850:
                self.mail_writes.add(a)

    def _port(self, e, b):
        a = e.address
        boot = self.stage == "startup"
        if a == 0xFFF404:
            value = (int.from_bytes(self.ports.get(a, b), "big") + 512) & 0xFFFF
        elif boot and a == 0xFFFC1F and e.pc == self.p.nv_poll:
            value = 143
            self.replies["config"] += 1
        elif boot and a == 0xFFFFD2 and e.pc in self.levels:
            value = self.levels[e.pc]
        elif a == 0xFFD000:
            value = 1 if boot else 129
        elif not boot and a == 0xFFD007:
            value = (e.peek_bytes(0xFFD006, 1)[0] ^ 0xFE) & 6
        elif self.stage == "bus" and a == 0xFFD85F:
            check(bool(self.pending), "Unexpected extra controller status poll.")
            value = self.pending.pop(0)
        elif self.stage == "bus" and a in (0xFFD810, 0xFFD830) and e.pc == self.p.object_read:
            value = b[0] & ~0x20
        elif a in self.ports and len(self.ports[a]) == e.size:
            b[:] = self.ports[a]
            return
        else:
            if not boot and a in (0xFFF2C4, 0xFFF2D6):
                self.adc_reads[hex(a)] += 1
            return
        b[:] = self.ports[a] = value.to_bytes(e.size, "big")

    def read(self, a, n=2):
        return int.from_bytes(self.m.peek_bytes(a, n), "big")

    def put(self, a, value, n=2):
        self.m.poke_bytes(a, value.to_bytes(n, "big"))

    def _reach(self, target, budget=90_000):
        m = self.m
        remaining = LIMIT - m.instructions
        check(remaining > 0, "Execution budget exhausted. Shorten the scenario.")
        result = m.run_limited(reach=target, instructions=min(remaining, budget))
        if str(result.end) != "reached" or m.read_register("PC") != target:
            raise ModelError(f"{self.stage} stopped at {m.read_register('PC'):#x} ({result.end}). "
                             "Check the ROM and configuration. This path is outside the current model.")

    def _commit_ports(self):
        for a, value in self.ports.items():
            self.m.poke_bytes(a, value)
        self.ports.clear()

    def startup(self):
        m, p = self.m, self.p
        check(m.instructions == 0, "Start a new simulation before booting again.")
        m.poke_bytes(0xFFF2B0, struct.pack(">H", 500) * 40)
        for address, v in {0xFFF2B8:915, 0xFFF2D4:100, 0xFFF2D6:100}.items():
            self.put(address, v)
        if p.key == "sw4":
            for address, v in AUX_ADC.items():
                self.put(address, v)
        m.write_register("SR", 0x2700)
        m.write_register("A7", 0x901000)
        self.put(0x901000, 0x300000, 4)
        m.write_register("PC", p.entry)
        # Read the installed configuration descriptor. Supply only requested external bytes.
        self._reach(p.nv_read, 500_000)
        start = self.read(p.cursor + 6, 4)
        length = self.read(p.cursor + 12) + 1
        check(length == (3056 if p.key == "factory" else 3054) and 0x800000 <= start <= 0x810000 - length,
              "Unrecognized configuration descriptor.")
        for offset in range(0, length, 24):
            if offset:
                self._reach(p.nv_read)
            check(self.read(p.cursor) == offset, "Unexpected NV request order.")
            m.poke_bytes(0xFFFD08, self.nv[offset:offset + 24])
            next_step = m.run_limited(instructions=1)
            check(m.read_register("PC") != p.nv_read, f"Configuration transfer stalled ({next_step.end}).")
        self._reach(p.nv_done, 500_000)
        check(self.replies["config"] == 128 and m.peek_bytes(start, length) == self.nv[:length],
              "The application did not install the supplied configuration.")
        self._reach(p.adc_done, 500_000)
        self.put(0xFFF2B8, p.late)
        self._reach(p.wait, 500_000)
        self._commit_ports()
        vbr = m.read_register("VBR")
        installed = {k:self.read(vbr + 4 * v, 4) for k, (v, _) in IRQS.items()}
        check(vbr == p.vbr and tuple(installed.values()) == p.handlers,
              "Application interrupt registration differs from profile.")
        self.vectors = installed
        self.targets = [p.table + off for off in struct.unpack_from(">40h", self.rom, p.table)]
        check(all(0x8000 <= t < p.cal_start and not t % 2 for t in self.targets),
              "Scheduler table has an unrecognized target.")
        report = dict(entry=hex(p.entry), wait=hex(p.wait), instructions=len(self.trace),
                      path_sha256=sha256(address_bytes(self.trace)).hexdigest(),
                      config_mode=self.source, installed_config_bytes=length,
                      nv_reads=self.replies["config"], vector_base=hex(vbr),
                      handlers={k: hex(v) for k,v in installed.items()}, scheduler_slots=len(self.targets))
        self.stage = "foreground"
        self.trace.clear()
        self._reach(self.wait, 64)
        check(self.trace == [p.wait], "Unexpected first foreground transition.")
        self.trace.clear()
        return report


    def _record(self, role):
        self._commit_ports()
        self.run_digest.update(address_bytes(self.trace))
        self.counts[role] += 1
        self.instruction_counts[role] += len(self.trace)

    def _interrupt(self, role):
        self.stage = role
        m = self.m
        self.trace.clear()
        self.returns.clear()
        v, level = IRQS[role]
        pc, sr, sp = (m.read_register(k) for k in ("PC", "SR", "A7"))
        check(pc == self.wait and (sr >> 8 & 7) < level, f"{role} unavailable at tick {self.tick}.")
        m.take_exception(v, level)
        check(m.read_register("PC") == self.vectors[role], "Different interrupt handler.")
        check(m.peek_bytes(sp - 8, 8) == struct.pack(">HIH", sr, pc, v * 4),
              "Unexpected CPU32 frame.")
        self._reach(pc)
        check(self.returns == [(v, pc, sr, sp - 8)] and m.read_register("A7") == sp,
              f"Unbalanced {role} return.")
        self._record(role)

    def _idle(self):
        self.stage = "idle"
        for target in (self.p.wait + 2, self.wait):
            self.trace.clear()
            self._reach(target, 64)
            self._record("idle")

    def _capture(self, width):
        check(0 < width <= 65535, "Capture outside the modeled width.")
        self.put(0xFFFFA8, width, 4)
        self.put(0xFFFE20, self.read(0xFFFE20) | 0x400)
        self._interrupt("edge")
        check(not self.read(0xFFFE20) & 0x400, "Capture was not acknowledged.")

    def _dispatch(self):
        ix = self.tick % 40
        check(self.read(self.p.phase) == ix, "Lost scheduler phase.")
        self._interrupt("tick")
        self.tick += 1
        check(self.targets[ix] in self.trace and self.read(self.p.phase) == self.tick % 40,
              "Unexpected scheduler target or phase advance.")

    def _message(self, pair=None):
        p, m = self.p, self.m
        if pair is None:
            # Synthetic feedback, with the current conversion speed reflected to the firmware.
            rate = self.read(p.speed) // 4
            pair = (struct.pack("<4H", 12, 0, rate, 4787), struct.pack("<4H", 0, 0, 0, 688))
        check(len(pair) == 2, "Expected exactly two feedback objects per event.")
        for slot, msg in zip((1, 3), pair):
            check(len(msg) == 8, "Expected two eight-byte simulated feedback objects.")
            m.poke_bytes(0xFFD807 + slot * 16, msg)
        self.pending = [3, 5, 0]
        self.mail_writes.clear()
        self._interrupt("bus")
        check(not self.pending and self.trace.count(p.assemble) == self.trace.count(p.parse) == 1
              and self.trace.index(p.assemble) < self.trace.index(p.parse),
              "Missing command assembly or feedback consumption.")
        primary = set(range(0xFFD820, 0xFFD82F))
        auxiliary = set(range(0xFFD840, 0xFFD84F))
        check(auxiliary <= self.mail_writes and
              (primary <= self.mail_writes or primary.isdisjoint(self.mail_writes)),
              "Incomplete command submission.")
        fresh = primary <= self.mail_writes
        payload = m.peek_bytes(0xFFD827, 8) if fresh else None
        if fresh:
            check(payload == m.peek_bytes(p.payload, 8), "Mailbox differs from staged command.")
        self.mail.append([self.tick, payload.hex() if fresh else None, m.peek_bytes(0xFFD847, 8).hex()])
        fuel, _, timing, speed = struct.unpack("<HHhH", payload) if fresh else (None,) * 4
        self.rows.append(dict(
            tick=self.tick, submitted=fresh, mode=self.read(p.mode),
            pedal_adc=self.read(0xFFF2C4), pressure_adc=self.read(0xFFF2D6),
            selected_load=self.read(p.load), converted=self.read(p.converted),
            fuel=fuel, timing=timing, speed_word=speed,
        ))

    def _inputs(self, pedal, pressure):
        self.put(0xFFF2C4, pedal)
        self.put(0xFFF2D4, pressure)
        self.put(0xFFF2D6, pressure)

    def condition(self):
        """Two 160-tick input levels from the checked comparison's warm prefix."""
        self.put(0xFFF2B8, 146)
        self.put(0xFFF2E2, 428)
        self.put(0xFFD001, 12, 1)
        for i in range(320):
            if i == 0:
                self._inputs(125, 140)
            if i == 160:
                self._inputs(397, 460)
            period = 12500 if i < 160 else 3833
            self._capture(period // 4 + int(i % 4 < period % 4))
            self._dispatch()
            if i % 20 == 17:
                self._message()
            self._idle()
        return self.statistics()

    def scenario(self, pedal=655, pressure=460, *, feedback=None):
        """Continue at the first post-warmup tick. Optional local pairs support regression tests."""
        check(self.tick == 320, "Condition a fresh controller before running the ramp.")
        check(all(type(v) is int and 0 <= v <= 1023 for v in (pedal, pressure)),
              "Pedal and pressure must be raw 10-bit counts from 0 to 1023.")
        if feedback is None:
            feedback = (None,) * len(RECEIVE_TICKS)
        check(len(feedback) == len(RECEIVE_TICKS), "Expected one feedback pair per receive event.")
        edge = 0
        width = next_edge = 959
        for target, pair in zip(RECEIVE_TICKS, feedback):
            while self.tick < target:
                at = self.tick + 1
                adc = 397 + round((pedal - 397) * max(0, at - 361) / 86)
                self._inputs(adc, pressure)
                while next_edge <= (at - 320) * 2496:
                    self._capture(width)
                    edge += 1
                    width = 958 + int(edge % 4 == 0)
                    next_edge += width
                self._dispatch()
                self._idle()
            self._message(pair)
        return self.statistics()

    def statistics(self):
        check(self.m.peek_bytes(0, len(self.rom)) == self.rom, "Unexpected ROM change.")
        return dict(ticks=self.tick, segments=dict(self.counts), path_sha256=self.run_digest.hexdigest(),
                    instructions=dict(self.instruction_counts),
                    returns=sum(self.counts[k] for k in IRQS),
                    messages=len(self.rows), submitted=sum(q["submitted"] for q in self.rows),
                    adc_reads=dict(self.adc_reads))
