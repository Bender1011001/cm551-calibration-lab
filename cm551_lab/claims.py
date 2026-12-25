"""Pin facts about a firmware image, then re-check them against any image.

A *claims manifest* is JSON listing what you believe about an exact image: its
hash, bytes at an address, a word value, a checksum, an axis, even which
instruction sits at an address. ``check_manifest`` verifies every claim and
reports each result, so a changed image fails loudly and specifically.

The manifest holds hashes and values only, never firmware bytes, so it can be
published. Verifying needs the image, which you must supply yourself.

Claim types (all multi-byte values big-endian)::

    {"type": "sha256", "offset": 0x3F04E, "length": 144, "sha256": "..."}
    {"type": "bytes",  "offset": 0x1E, "hex": "4e71"}
    {"type": "u16" | "u32", "offset": 0x4000, "value": 2480}
    {"type": "ascii",  "offset": 0x100, "text": "J90268"}
    {"type": "sum16",  "start": 0x4000, "end": 0x5F96, "expect": 2454}
    {"type": "axis",   "offset": 0x3F2A8, "count": 18}
    {"type": "insn",   "address": 0x800DA0, "mnemonic": "jsr", "operand_contains": "8012e2"}
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Mapping

from .checksums import sum16
from .tables import read_axis

FORMAT = 'cm551.claims.v1'


class MissingDependency(RuntimeError):
    pass


@dataclass(frozen=True)
class ClaimResult:
    index: int
    id: str
    type: str
    ok: bool
    message: str


@dataclass(frozen=True)
class ClaimReport:
    results: tuple[ClaimResult, ...]

    @property
    def ok(self) -> bool:
        return all(r.ok for r in self.results)

    @property
    def failures(self) -> tuple[ClaimResult, ...]:
        return tuple(r for r in self.results if not r.ok)

    def summary(self) -> str:
        bad = len(self.failures)
        head = f'{"PASS" if self.ok else "FAIL"} {len(self.results) - bad}/{len(self.results)} claims'
        return head + ''.join(f'\n  [{r.index}] {r.id}: {r.message}' for r in self.failures)


_REQUIRED = {
    'sha256': ('offset', 'length', 'sha256'),
    'bytes': ('offset', 'hex'),
    'u16': ('offset', 'value'),
    'u32': ('offset', 'value'),
    'ascii': ('offset', 'text'),
    'sum16': ('start', 'end', 'expect'),
    'axis': ('offset', 'count'),
    'insn': ('address', 'mnemonic'),
}


def _validate(index: int, claim: Mapping[str, Any]) -> None:
    """Structure problems are the manifest author's error, so they raise rather than fail."""
    if claim.get('type') not in _REQUIRED:
        raise ValueError(f'claim {index}: unknown type {claim.get("type")!r}')
    missing = [k for k in _REQUIRED[claim['type']] if k not in claim]
    if missing:
        raise ValueError(f'claim {index} ({claim["type"]}): missing {", ".join(missing)}')


def _slice(image: bytes, offset: int, length: int) -> bytes:
    if offset < 0 or length < 0 or offset + length > len(image):
        raise IndexError(f'0x{offset:X}+{length} lies outside the {len(image)}-byte image')
    return image[offset : offset + length]


def _capstone():
    try:
        import capstone
    except ImportError as error:
        raise MissingDependency('insn claims need the optional "capstone" package') from error
    return capstone


def disassemble(image: bytes, start: int, end: int, *, base: int = 0) -> list[dict]:
    """Disassemble 68k/CPU32-family code in ``image[start:end]`` (addresses shown as ``base + offset``).

    Bytes that do not decode are reported as ``dc.w`` so the listing never silently stops.
    """
    capstone = _capstone()
    cs = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_BIG_ENDIAN | capstone.CS_MODE_M68K_020)
    _slice(image, start, end - start)  # range check
    listing, cursor = [], 0
    while start + cursor < end:
        # Read past `end` so an instruction that straddles it decodes from its real bytes;
        # a truncated buffer makes the decoder invent operands.
        window = image[start + cursor : start + cursor + 12]
        decoded = next(cs.disasm(window, base + start + cursor, count=1), None)
        if decoded is None:
            chunk = window[:2]
            listing.append(
                {
                    'address': base + start + cursor,
                    'mnemonic': 'dc.w',
                    'operands': chunk.hex(),
                    'bytes': chunk.hex(),
                }
            )
            cursor += 2
            continue
        listing.append(
            {
                'address': decoded.address,
                'mnemonic': decoded.mnemonic,
                'operands': decoded.op_str,
                'bytes': bytes(decoded.bytes).hex(),
            }
        )
        cursor += decoded.size
    return listing


def _check(image: bytes, claim: Mapping[str, Any], base: int) -> str | None:
    """Return None when the claim holds, else a message saying how it fails."""
    kind = claim['type']
    if kind == 'sha256':
        got = hashlib.sha256(_slice(image, claim['offset'], claim['length'])).hexdigest()
        return (
            None
            if got == claim['sha256'].lower()
            else f'span hash is {got[:16]}..., expected {claim["sha256"][:16]}...'
        )
    if kind == 'bytes':
        want = bytes.fromhex(claim['hex'])
        got = _slice(image, claim['offset'], len(want))
        return None if got == want else f'bytes are {got.hex()}, expected {want.hex()}'
    if kind in ('u16', 'u32'):
        size = 2 if kind == 'u16' else 4
        got = int.from_bytes(_slice(image, claim['offset'], size), 'big')
        return None if got == claim['value'] else f'value is {got}, expected {claim["value"]}'
    if kind == 'ascii':
        want = claim['text'].encode('ascii')
        got = _slice(image, claim['offset'], len(want))
        return None if got == want else f'text is {got!r}, expected {want!r}'
    if kind == 'sum16':
        got = sum16(image, claim['start'], claim['end'])
        return None if got == claim['expect'] else f'sum is 0x{got:04X}, expected 0x{claim["expect"]:04X}'
    if kind == 'axis':
        try:
            axis = read_axis(image, claim['offset'], min_count=1)
        except ValueError as error:
            return str(error)
        return (
            None
            if axis.count == claim['count']
            else f'axis has {axis.count} knots, expected {claim["count"]}'
        )
    if kind == 'insn':
        offset = claim['address'] - base
        listing = disassemble(image, offset, offset + 10, base=base)
        first = listing[0]
        if first['mnemonic'] != claim['mnemonic']:
            return f'instruction is {first["mnemonic"]} {first["operands"]}, expected {claim["mnemonic"]}'
        needle = claim.get('operand_contains')
        if needle and needle.lower() not in first['operands'].lower():
            return f'operands are "{first["operands"]}", expected to contain "{needle}"'
        return None
    raise AssertionError(kind)


def check_manifest(image: bytes, manifest: Mapping[str, Any]) -> ClaimReport:
    """Verify every claim. Malformed manifests raise ``ValueError``; wrong images just fail."""
    if manifest.get('format') != FORMAT:
        raise ValueError(f'Unsupported manifest format; expected {FORMAT!r}')
    base = manifest.get('base_address', 0)
    results: list[ClaimResult] = []
    header = manifest.get('image', {})
    if header:
        problems = []
        if 'size' in header and len(image) != header['size']:
            problems.append(f'size {len(image)} != {header["size"]}')
        if 'sha256' in header and hashlib.sha256(image).hexdigest() != header['sha256'].lower():
            problems.append('image hash differs')
        results.append(
            ClaimResult(-1, 'image', 'image', not problems, '; '.join(problems) or 'identity matches')
        )
    for index, claim in enumerate(manifest.get('claims', [])):
        _validate(index, claim)
    for index, claim in enumerate(manifest.get('claims', [])):
        label = str(claim.get('id', f'#{index}'))
        try:
            problem = _check(image, claim, base)
        except (IndexError, ValueError) as error:
            problem = str(error)
        results.append(ClaimResult(index, label, claim['type'], problem is None, problem or 'holds'))
    return ClaimReport(tuple(results))


# --- Authoring: pin what you can observe in an image you hold -------------------------


def make_manifest(image: bytes, claims: list[dict], *, base_address: int = 0) -> dict:
    return {
        'format': FORMAT,
        'base_address': base_address,
        'image': {'size': len(image), 'sha256': hashlib.sha256(image).hexdigest()},
        'claims': claims,
    }


def pin_sha256(image: bytes, offset: int, length: int, id: str | None = None) -> dict:
    claim = {
        'type': 'sha256',
        'offset': offset,
        'length': length,
        'sha256': hashlib.sha256(_slice(image, offset, length)).hexdigest(),
    }
    return {'id': id, **claim} if id else claim


def pin_word(image: bytes, offset: int, size: int = 2, id: str | None = None) -> dict:
    if size not in (2, 4):
        raise ValueError('size is 2 or 4')
    claim = {
        'type': f'u{size * 8}',
        'offset': offset,
        'value': int.from_bytes(_slice(image, offset, size), 'big'),
    }
    return {'id': id, **claim} if id else claim


def pin_sum16(image: bytes, start: int, end: int, id: str | None = None) -> dict:
    claim = {'type': 'sum16', 'start': start, 'end': end, 'expect': sum16(image, start, end)}
    return {'id': id, **claim} if id else claim


def pin_axis(image: bytes, offset: int, id: str | None = None) -> dict:
    claim = {'type': 'axis', 'offset': offset, 'count': read_axis(image, offset, min_count=1).count}
    return {'id': id, **claim} if id else claim
