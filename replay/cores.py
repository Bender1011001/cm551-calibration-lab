"""A tiny, original 68k program for comparing interrupt timing on two emulators.

The writer calculates (input - 7) in a register, then publishes one word.
A higher-priority reader samples that word. Only local emulator RAM is used.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from struct import pack, unpack

ENTRY, READER = 0x1000, 0x1100
SOURCE, PUBLISHED, RESULT = 0x2000, 0x2002, 0x2004
STACK = 0x2F00
LEVEL, VECTOR = 3, 0x60
OLD, SENTINEL = 42, 0xFFFF
SR, MASKED = 0x2100, 0x2700


@dataclass(frozen=True)
class Program:
    instructions: tuple[bytes, ...]
    starts: tuple[int, ...]
    memory: bytes


def assemble(value: int, masked: bool) -> Program:
    """Small hand-encoded instruction set. No ROM, files, or assembler required."""
    if not 8 <= value <= 0x7FFF:
        raise ValueError("Use 8..32767 so all arithmetic stays positive and signed.")
    nop = pack(">H", 0x4E71)
    instructions = (
        pack(">H", 0x3010),                         # move.w (a0),d0
        pack(">H", 0x5F40),                         # subq.w #7,d0
        pack(">HH", 0x46FC, MASKED) if masked else nop,
        pack(">H", 0x3280),                         # move.w d0,(a1)
        pack(">HH", 0x46FC, SR) if masked else nop,
        nop,
    )
    memory = bytearray(0x3000)
    memory[VECTOR * 4:VECTOR * 4 + 4] = pack(">I", READER)
    starts = [ENTRY]
    for instruction in instructions:
        pc = starts[-1]
        memory[pc:pc + len(instruction)] = instruction
        starts.append(pc + len(instruction))
    # The interrupt copies the published word, then returns from exception.
    memory[READER:READER + 4] = pack(">HH", 0x3491, 0x4E73)  # move.w (a1),(a2) / rte
    memory[SOURCE:RESULT + 2] = pack(">HHH", value, OLD, SENTINEL)
    return Program(instructions, tuple(starts), bytes(memory))


@dataclass(frozen=True)
class Outcome:
    served: int
    sampled: int
    final: int
    path: tuple[int, ...]
    registers: tuple[int, ...]
    memory: bytes


def initial() -> dict[str, int]:
    return dict(SR=SR, A7=STACK, A0=SOURCE, A1=PUBLISHED, A2=RESULT, PC=ENTRY, D0=0)


def check(ok: bool, message: str) -> None:
    if not ok:
        raise RuntimeError(message)


def run_cpu32(program: Program, cut: int) -> Outcome:
    """Let the CPU32 implementation decide when the interrupt is admitted."""
    import mc683xx

    m = mc683xx.Machine(address_bits=24)
    m.map(0, len(program.memory), contents=program.memory)
    for name, value in initial().items():
        m.write_register(name, value)
    path, entries, returns = [], [], []
    m.add_code_hook(lambda e: path.append(e.pc))
    m.add_exception_hook(lambda e: entries.append((e.vector, e.pc)))
    m.add_exception_return_hook(lambda e: returns.append((e.vector, e.pc)))
    m.set_stop_on_fault(True)
    if cut:
        m.run_limited(instructions=cut)
    check(m.read_register("PC") == program.starts[cut], "CPU32 missed request point")
    m.request_interrupt(LEVEL, VECTOR)
    m.run_limited(reach=READER, instructions=20)
    m.clear_interrupt(LEVEL)
    check(len(entries) == 1 and entries[0][0] == VECTOR, "CPU32 did not enter reader")
    served = program.starts.index(entries[0][1])
    m.run_limited(reach=program.starts[-1], instructions=20)
    check(entries == returns, "Unbalanced exception")
    check(m.read_register("PC") == program.starts[-1], "CPU32 did not finish")
    memory = m.peek_bytes(0, len(program.memory))
    final, sample = unpack(">HH", memory[PUBLISHED:RESULT + 2])
    registers = tuple(m.read_register(name) for name in initial())
    return Outcome(served, sample, final, tuple(path), registers, memory)


def run_unicorn(program: Program, cut: int) -> Outcome:
    """Execute the same writer. Explicitly model admission and a short exception frame."""
    import unicorn as u
    from unicorn import m68k_const as cpu

    m = u.Uc(u.UC_ARCH_M68K, u.UC_MODE_BIG_ENDIAN)
    m.ctl_set_cpu_model(cpu.UC_CPU_M68K_M68020)
    m.mem_map(0, len(program.memory))
    m.mem_write(0, program.memory)
    ids = {k: getattr(cpu, "UC_M68K_REG_" + k) for k in initial()}
    for name, value in initial().items():
        m.reg_write(ids[name], value)
    path = []
    m.hook_add(u.UC_HOOK_CODE, lambda _, pc, size, data: path.append(pc))

    def run(start, end):
        if start != end:
            m.emu_start(start, end, count=20)
        check(m.reg_read(ids["PC"]) == end, f"Unicorn did not reach {end:#x}")

    run(ENTRY, program.starts[cut])
    served = cut
    while (m.reg_read(ids["SR"]) >> 8 & 7) >= LEVEL:
        run(program.starts[served], program.starts[served + 1])
        served += 1
    resume = program.starts[served]
    saved = m.reg_read(ids["SR"])
    frame = pack(">HIH", saved, resume, VECTOR * 4)
    m.mem_write(STACK - 8, frame)
    m.reg_write(ids["A7"], STACK - 8)
    m.reg_write(ids["SR"], (saved & 0xF8FF) | (LEVEL << 8))
    handler = int.from_bytes(m.mem_read(4 * VECTOR, 4), "big")
    run(handler, READER + 2)
    check(m.mem_read(READER + 2, 2) == b"\x4e\x73", "Expected RTE")
    check(m.reg_read(ids["A7"]) == STACK - 8, "Unbalanced reader stack")
    stack = m.mem_read(STACK - 8, 8)
    check(stack == frame, "Reader changed interrupted state")
    sr, pc, _ = unpack(">HIH", stack)
    path.append(READER + 2)  # boundary only, handled by the host
    m.reg_write(ids["A7"], STACK)
    m.reg_write(ids["SR"], sr)
    m.reg_write(ids["PC"], pc)
    run(resume, program.starts[-1])
    memory = bytes(m.mem_read(0, len(program.memory)))
    final, sample = unpack(">HH", memory[PUBLISHED:RESULT + 2])
    registers = tuple(m.reg_read(ids[name]) for name in initial())
    return Outcome(served, sample, final, tuple(path), registers, memory)


def compare(value: int, masked: bool, cut: int) -> dict:
    program = assemble(value, masked)
    if not 0 <= cut < len(program.starts):
        raise ValueError("Request position must be 0..6")
    a, b = run_cpu32(program, cut), run_unicorn(program, cut)
    for name in ("served", "sampled", "final", "path", "registers", "memory"):
        check(getattr(a, name) == getattr(b, name), f"Core mismatch in {name} at cut {cut}")
    # Third check derives expected outcomes from the example's specification.
    admission = 5 if masked and cut in (3, 4) else cut
    expected = OLD if admission < 4 else value - 7
    check((a.served, a.sampled, a.final) == (admission, expected, value - 7),
          "Both engines disagree with the independent timing rule")
    return dict(request=cut, served=a.served, sampled=a.sampled, final=a.final)


def demo(value: int = 100) -> dict:
    return {
        "synthetic": True,
        "input": value,
        "cases": {label: [compare(value, flag, cut) for cut in range(7)]
                  for label, flag in (("open", False), ("masked", True))},
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--value", type=int, default=100, help="Synthetic unsigned input, 8 through 32767")
    p.add_argument("--json", action="store_true")
    args = p.parse_args()
    try:
        result = demo(args.value)
    except ImportError:
        p.error("Install the optional core dependencies with python -m pip install -r requirements.txt")
    except (RuntimeError, ValueError) as error:
        p.error(str(error))
    if args.json:
        print(json.dumps(result))
    else:
        print("Synthetic writer and reader | paired CPU32 and 68020")
        print("mode    requested  served  sampled  final")
        for label, rows in result["cases"].items():
            for row in rows:
                print(f"{label:7} {row['request']:9} {row['served']:7} {row['sampled']:8} {row['final']:6}")
        print("All 14 positions agree on path, selected registers, memory and the independent rule.")


if __name__ == "__main__":
    main()
