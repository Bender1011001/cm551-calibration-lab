"""Identify supported layouts without loading an execution engine or a vehicle interface."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import struct

ROM_SIZE = 0x40000
NV_SIZE = 4096
START = 0x8000
MAGIC = 0x98765433
BOOT_SHA = "14a6c9f7bca0e8b35a0ecd3e36bfa0cc25600aa9a350469109c635ff29563ca9"


class ModelError(ValueError):
    """A failed import, a missing input, or a boundary the model cannot explain."""


def check(ok: bool, message: str) -> None:
    if not ok:
        raise ModelError(message)


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def read_local(path: Path, size: int, label: str) -> bytes:
    check(path.is_file(), f"Choose a local {label} file.")
    actual = path.stat().st_size
    check(actual == size, f"{label} is {actual:,} bytes. Select a raw {size:,}-byte file.")
    with path.open("rb") as stream:
        data = stream.read(size + 1)
    check(len(data) == size, f"{label} changed while loading. Select a stable local copy.")
    return data


@dataclass(frozen=True)
class Profile:
    key: str
    label: str
    app_sha: str
    entry: int
    cal_start: int
    nv_poll: int
    nv_read: int
    nv_done: int
    cursor: int
    adc_done: int
    late: int
    transitions: tuple[int, int, int]
    wait: int
    vbr: int
    phase: int
    table: int
    object_read: int
    speed: int
    load: int
    converted: int
    payload: int
    mode: int
    handlers: tuple[int, int, int]
    assemble: int
    parse: int


# These bindings are measured on two applications. They are addresses, not ROM data.
PROFILES = (
    Profile(
        key="factory", label="J90268.04 application",
        app_sha="da8cf6f4df0eed659d9e6f3d43e4b0b52eae9b92cd6c5c76b34c8a171fc15949",
        entry=0x26D60, cal_start=0x3CE56,
        nv_poll=0x1FFDC, nv_read=0x1F5E4, nv_done=0x21F62, cursor=0x801A3C,
        adc_done=0x21FBA, late=1005, transitions=(0x1458C, 0x145A8, 0x145C6),
        wait=0x2216C, vbr=0x809AFC, phase=0x800654, table=0x1921E, object_read=0x1B29E,
        speed=0x80DC40, load=0x80E22A, converted=0x80A810,
        payload=0x80A835, mode=0x80E068, handlers=(0x17782, 0x19186, 0x1B274),
        assemble=0x3751A, parse=0x37864,
    ),
    Profile(
        key="sw4", label="SW4 application family",
        app_sha="de2cc3dc245e69661d38a166938a8969c7ae4c93860af94badde72de33ea7be4",
        entry=0x26906, cal_start=0x3C9F4,
        nv_poll=0x20148, nv_read=0x1F750, nv_done=0x21B02, cursor=0x801A64,
        adc_done=0x21B5A, late=932, transitions=(0x142D8, 0x142F4, 0x14312),
        wait=0x21D12, vbr=0x809A9E, phase=0x80065E, table=0x18F82, object_read=0x1B038,
        speed=0x80DBE2, load=0x80E1CC, converted=0x80A7AC,
        payload=0x80A7D1, mode=0x80E00A, handlers=(0x174CE, 0x18EEA, 0x1B00E),
        assemble=0x36D70, parse=0x370E8,
    ),
)


@dataclass(frozen=True)
class Inspection:
    profile: Profile | None
    fields: dict
    reason: str

    def report(self) -> dict:
        return dict(supported=self.profile is not None, reason=self.reason, **self.fields)


def inspect_rom(rom: bytes) -> Inspection:
    """Produce a profile proposal from the file. Never use unknown addresses to run it."""
    check(len(rom) == ROM_SIZE, "Expected a complete 262,144-byte raw ROM.")
    stack, reset = struct.unpack_from(">II", rom, 0)
    magic, word, first, last = struct.unpack_from(">IHII", rom, START)
    entry = struct.unpack_from(">I", rom, 0x804A)[0]
    split = struct.unpack_from(">I", rom, 0x805A)[0]
    fields = dict(rom_bytes=len(rom), initial_stack=hex(stack), reset_vector=hex(reset),
                  entry=hex(entry), calibration_start=hex(split), application_range_valid=False,
                  header_checksum_matches=None, profile=None)
    if magic != MAGIC or not (
        START <= first <= entry <= last < ROM_SIZE - 1 and split == last + 2
        and all(n % 2 == 0 for n in (first, entry, last, split))
    ):
        return Inspection(None, fields, "Unrecognized header. Supply an unwrapped, big-endian CM551 ROM.")
    app_sha = digest(rom[START:split])
    checksum = sum(x[0] for x in struct.iter_unpack(">H", rom[first:split])) & 65535
    fields.update(application_range_valid=True, header_checksum_matches=checksum == word,
                  application_sha256=app_sha, application_bytes=split - START)
    if digest(rom[:0x4000]) != BOOT_SHA:
        return Inspection(None, fields, "Unrecognized startup region. This image needs a reviewed profile.")
    if checksum != word:
        return Inspection(None, fields, "Application checksum disagrees with its header. Check the source image.")
    matches = [p for p in PROFILES if (p.entry, p.cal_start, p.app_sha) == (entry, split, app_sha)]
    if len(matches) != 1:
        return Inspection(None, fields, "Unknown application. Keep this inspection report for profile development.")
    profile = matches[0]
    fields.update(profile=profile.key, label=profile.label)
    return Inspection(profile, fields, "Code matches a tested layout. Calibration and configuration may differ.")
