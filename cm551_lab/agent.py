"""Agent-facing tool layer: every analysis function as a JSON-in, JSON-out tool.

Designed for a language model calling tools rather than a person at a prompt:

* **One result envelope.** ``{"ok": true, "tool": ..., "result": ..., "limits": [...]}``
  or ``{"ok": false, "tool": ..., "error": {"type", "message", "hint"}}``. Never an
  exception, never free text outside the envelope.
* **Caveats travel with the answer.** ``limits`` states what the result does not
  establish, so it is in front of the model at the moment it would over-claim.
* **Errors say how to recover.** Each carries a ``hint``.
* **Bounded output.** Long lists are cut at ``limit`` and report ``total`` and ``truncated``.
* **Forgiving input, strict meaning.** Numbers may be ints or strings such as ``"0x3F04E"``.
  Unknown arguments are rejected by name rather than ignored.
* **Sandboxed and offline.** Files resolve inside one root directory; nothing here talks to
  hardware. Only ``claims_pin`` and ``save_to`` write, each creating one new ``.json`` file.

Token economy (all lossless: nothing is rounded, summarised or dropped):

* Uniform lists are columnar, ``{"columns": [...], "rows": [[...]]}``, so keys are not repeated.
* :func:`dumps` is compact JSON; indentation is for people.
* ``save_to`` writes the *complete* result to disk and returns only the first rows plus the
  file's hash; ``json_select`` reads exact pieces back by JSON pointer.
* ``overview`` and ``batch`` answer several questions in one round trip.

``TOOLS`` holds the specs (JSON Schema) and ``call`` runs one. ``mcp_server`` exposes the same
registry over the Model Context Protocol.
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import canlog, checksums, claims, imagediff, proof, tables

DEFAULT_LIMIT = 50
SAVED_INLINE = 10
MAX_LIMIT = 500
MAX_BATCH = 10
JSON_SELECT_CHARS = 20_000

# Stated once here (and in the MCP ``instructions``) instead of in every parameter.
CONVENTIONS = (
    'Numbers: integer or hex string ("0x3F04E"). Paths: relative to the server root. '
    f'limit: default {DEFAULT_LIMIT}, max {MAX_LIMIT}. Lists are {{"columns","rows"}}. '
    'save_to=<new .json path> stores the full result on disk and returns only the first rows; '
    'read exact parts back with json_select. Read each result\'s "limits" before concluding.'
)

_UNBOUNDED: contextvars.ContextVar[bool] = contextvars.ContextVar('unbounded', default=False)


class ToolError(Exception):
    """A failure the caller can act on; ``hint`` says how."""

    def __init__(self, message: str, hint: str = ''):
        super().__init__(message)
        self.hint = hint


def dumps(value: Any) -> str:
    """Compact JSON. Same data as indented JSON, roughly a third fewer characters."""
    return json.dumps(value, separators=(',', ':'))


# --- argument helpers ----------------------------------------------------------------


def _num(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ToolError(f'{name} must be an integer, not a boolean')
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip(), 0)
        except ValueError:
            pass
    raise ToolError(f'{name} must be an integer or a hex string', 'Write 0x3F04E or 258126, not a label.')


def _opt(args: dict, name: str, default: Any) -> Any:
    return args[name] if args.get(name) is not None else default


def _limit(args: dict) -> int:
    if _UNBOUNDED.get():
        return 1 << 40
    value = _num(_opt(args, 'limit', DEFAULT_LIMIT), 'limit')
    if not 1 <= value <= MAX_LIMIT:
        raise ToolError(f'limit must be 1..{MAX_LIMIT}')
    return value


def _root() -> Path:
    return Path(os.environ.get('CM551_ROOT', '.')).resolve()


def _path(value: Any, name: str, *, exists: bool = True, new_json: bool = False) -> Path:
    """Resolve ``value`` inside the root. ``new_json`` is for files we create: must be .json, not present."""
    if not isinstance(value, str) or not value:
        raise ToolError(f'{name} must be a file path string')
    root = _root()
    candidate = Path(value)
    resolved = (candidate if candidate.is_absolute() else root / candidate).resolve()
    if resolved != root and root not in resolved.parents:
        raise ToolError(f'{name} is outside the allowed root', f'Use a path under {root}.')
    if new_json:
        if resolved.suffix.lower() != '.json':
            raise ToolError(f'{name} must end in .json', 'Output files are JSON only.')
        if resolved.exists():
            raise ToolError(
                f'{value} already exists', 'Choose a new path; existing files are never overwritten.'
            )
    elif exists and not resolved.is_file():
        raise ToolError(f'{name}: no such file {value!r}', f'Paths are relative to {root}.')
    return resolved


def _image(args: dict, name: str = 'image_path') -> bytes:
    return _path(args.get(name), name).read_bytes()


def _hex(n: int) -> str:
    return f'0x{n:X}'


def _cut(items: list, limit: int) -> dict:
    return {'total': len(items), 'truncated': len(items) > limit, 'items': items[:limit]}


def _grid(columns: list[str], rows: list[list], limit: int) -> dict:
    return {'total': len(rows), 'truncated': len(rows) > limit, 'columns': columns, 'rows': rows[:limit]}


def _trim(value: Any, n: int) -> Any:
    """Copy of ``value`` with every ``rows``/``items`` list cut to ``n`` (and ``truncated`` set)."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ('rows', 'items') and isinstance(item, list) and len(item) > n:
                out[key] = item[:n]
                out['truncated'] = True
            else:
                out[key] = _trim(item, n)
        return out
    return value


# --- tools ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    properties: dict
    required: tuple[str, ...]
    limits: tuple[str, ...]
    run: Callable[[dict], dict]
    writes: bool = False

    def spec(self) -> dict:
        return {
            'name': self.name,
            'description': self.description,
            'inputSchema': {
                'type': 'object',
                'properties': self.properties,
                'required': list(self.required),
                'additionalProperties': False,
            },
            'annotations': {'readOnlyHint': not self.writes},
        }


_INT = {'type': ['integer', 'string']}
_PATH = {'type': 'string'}
_LIMIT = {'type': 'integer'}
_SAVE = {'type': 'string', 'description': 'New .json path for the complete result.'}


def _records(**fields: dict) -> dict:
    """Schema for an array of objects; fields named with a trailing ``!`` are required."""
    required = [k.rstrip('!') for k in fields if k.endswith('!')]
    props = {k.rstrip('!'): v for k, v in fields.items()}
    return {'type': 'array', 'items': {'type': 'object', 'properties': props, 'required': required}}


_TEXT = {'type': 'string'}


def _image_info(args: dict) -> dict:
    data = _image(args)
    return {
        'size': len(data),
        'sha256': hashlib.sha256(data).hexdigest(),
        'first_16_bytes': data[:16].hex(),
        'last_16_bytes': data[-16:].hex(),
    }


def _overview(args: dict) -> dict:
    data = _image(args)
    out: dict = {
        'size': len(data),
        'sha256': hashlib.sha256(data).hexdigest(),
        'erased_fraction': round(data.count(0xFF) / len(data), 4),
        'last_programmed_offset': _hex(len(data.rstrip(b'\xff')) - 1) if data.rstrip(b'\xff') else None,
    }
    if len(data) >= 8:
        out['vector_0_sp'] = _hex(int.from_bytes(data[0:4], 'big'))
        out['vector_1_pc'] = _hex(int.from_bytes(data[4:8], 'big'))
    out['candidate_axis_pairs'] = len(tables.find_tables(data, min_count=2, orders=('xy',)))
    if args.get('manifest_path') is not None:
        manifest = json.loads(_path(args['manifest_path'], 'manifest_path').read_text(encoding='utf-8'))
        report = claims.check_manifest(data, manifest)
        out['claims'] = {
            'all_hold': report.ok,
            'checked': len(report.results),
            'failed': [f'{r.id}: {r.message}' for r in report.failures[:5]],
        }
    return out


def _claims_check(args: dict) -> dict:
    manifest = json.loads(_path(args.get('manifest_path'), 'manifest_path').read_text(encoding='utf-8'))
    report = claims.check_manifest(_image(args), manifest)
    rows = [[r.index, r.id, r.type, r.message] for r in report.failures]
    return {
        'all_hold': report.ok,
        'checked': len(report.results),
        'failed': len(rows),
        'failures': _grid(['index', 'id', 'type', 'message'], rows, _limit(args)),
    }


def _claims_pin(args: dict) -> dict:
    data = _image(args)
    pins: list[dict] = []
    for item in args.get('sha256') or []:
        pins.append(
            claims.pin_sha256(
                data, _num(item['offset'], 'offset'), _num(item['length'], 'length'), item.get('id')
            )
        )
    for key, size in (('u16', 2), ('u32', 4)):
        for item in args.get(key) or []:
            pins.append(claims.pin_word(data, _num(item['offset'], 'offset'), size, item.get('id')))
    for item in args.get('sum16') or []:
        pins.append(
            claims.pin_sum16(data, _num(item['start'], 'start'), _num(item['end'], 'end'), item.get('id'))
        )
    for item in args.get('axis') or []:
        pins.append(claims.pin_axis(data, _num(item['offset'], 'offset'), item.get('id')))
    if not pins:
        raise ToolError('No claims requested', 'Pass at least one of sha256, u16, u32, sum16, axis.')
    out = _path(args.get('output_path'), 'output_path', new_json=True)
    out.write_text(json.dumps(claims.make_manifest(data, pins), indent=2) + '\n', encoding='utf-8')
    return {'written': str(out.relative_to(_root())), 'claims': len(pins)}


def _disassemble(args: dict) -> dict:
    start, end = _num(args.get('start'), 'start'), _num(args.get('end'), 'end')
    if end - start > 4096:
        raise ToolError('Range too large', 'Disassemble at most 4096 bytes at a time.')
    rows = claims.disassemble(_image(args), start, end, base=_num(_opt(args, 'base', 0), 'base'))
    listing = [[_hex(r['address']), r['bytes'], f'{r["mnemonic"]} {r["operands"]}'.strip()] for r in rows]
    return {'columns': ['address', 'bytes', 'text'], 'rows': listing}


def _word_sum(args: dict) -> dict:
    data = _image(args)
    start = _num(args.get('start'), 'start')
    if args.get('find_target') is not None:
        ends = checksums.find_sum_ends(data, start, _num(args['find_target'], 'find_target'))
        return {'matching_ends': _cut([_hex(e) for e in ends], _limit(args))}
    end = _num(args.get('end'), 'end')
    value = checksums.sum16(data, start, end)
    return {'sum': _hex(value), 'sum_decimal': value}


def _find_tables(args: dict) -> dict:
    found = tables.find_tables(
        _image(args),
        min_count=_num(_opt(args, 'min_count', 2), 'min_count'),
        orders=tuple(_opt(args, 'orders', ('xy', 'yx'))),
    )
    rows = [[_hex(t.x.offset), t.cols, _hex(t.y.offset), t.rows, _hex(t.grid_offset)] for t in found]
    return _grid(['x_axis', 'x_count', 'y_axis', 'y_count', 'grid'], rows, _limit(args))


def _read_table(args: dict) -> dict:
    table = tables.read_table(
        _image(args),
        _num(args.get('x_axis'), 'x_axis'),
        _num(args.get('y_axis'), 'y_axis'),
        _num(args.get('grid'), 'grid'),
    )
    out: dict = {
        'x_knots': list(table.x.knots),
        'y_knots': list(table.y.knots),
        'cells_row_major': list(table.cells),
    }
    if args.get('lookup') is not None:
        point = args['lookup']
        if not (isinstance(point, list) and len(point) == 2):
            raise ToolError('lookup must be [x, y]')
        x, y = _num(point[0], 'x'), _num(point[1], 'y')
        out['lookup'] = {'x': x, 'y': y, 'value': tables.interpolate(table, x, y)}
    return out


def _diff_images(args: dict) -> dict:
    a, b = _image(args, 'a_path'), _image(args, 'b_path')
    changes = imagediff.diff_ranges(a, b, merge_gap=_num(_opt(args, 'merge_gap', 0), 'merge_gap'))
    rows = [[_hex(c.offset), c.length, c.before[:16].hex(), c.after[:16].hex()] for c in changes]
    out = {
        'changed_ranges': len(changes),
        'changed_bytes': sum(c.length for c in changes),
        **_grid(['offset', 'length', 'before', 'after'], rows, _limit(args)),
    }
    if args.get('allowed_regions') is not None:
        allowed = {
            r.get('name', f'r{i}'): (_num(r['offset'], 'offset'), _num(r['length'], 'length'))
            for i, r in enumerate(args['allowed_regions'])
        }
        bad = imagediff.outside(changes, allowed)
        out['all_within_allowed'] = not bad
        out['outside_allowed'] = _grid(
            ['offset', 'length'], [[_hex(c.offset), c.length] for c in bad], _limit(args)
        )
    return out


def _canlog_summary(args: dict) -> dict:
    frames = canlog.load_frames(_path(args.get('path'), 'path'), _opt(args, 'format', 'auto'))
    stats = canlog.id_stats(frames)
    rows = [
        [_hex(s.can_id), s.count, s.first, s.last, s.median_gap, s.max_gap, s.periodic]
        for s in stats.values()
    ]
    columns = ['id', 'count', 'first', 'last', 'median_gap', 'max_gap', 'periodic']
    out: dict = {'frames': len(frames), 'ids': _grid(columns, rows, _limit(args))}
    quiet = {}
    for spec in args.get('silences') or []:
        can_id, seconds = _num(spec['id'], 'id'), float(spec['seconds'])
        quiet[_hex(can_id)] = _cut(
            [[a, b] for a, b in canlog.silences(frames, can_id, seconds)], _limit(args)
        )
    if quiet:
        out['silences'] = quiet
    return out


def _proof_check(args: dict) -> dict:
    path = _path(args.get('path'), 'path')
    report = json.loads(path.read_text(encoding='utf-8'))
    stale = proof.stale_dependencies(report, path.parent)
    return {
        'format': report.get('format'),
        'all_pass': report.get('all_pass'),
        'hardware_accessed': report.get('hardware_accessed'),
        'cases': report.get('cases'),
        'stated_limits': report.get('limits'),
        'stale_dependencies': stale,
    }


def _pointer(document: Any, pointer: str) -> Any:
    """RFC 6901 JSON Pointer lookup with errors that list what is available."""
    if pointer == '':
        return document
    if not pointer.startswith('/'):
        raise ToolError(f'pointer {pointer!r} must start with "/"', 'Example: /results/0/cycles.')
    value, walked = document, ''
    for raw in pointer[1:].split('/'):
        token = raw.replace('~1', '/').replace('~0', '~')
        walked += '/' + raw
        if isinstance(value, list):
            if not token.isdecimal() or int(token) >= len(value):
                raise ToolError(
                    f'{walked}: array of {len(value)} has no index {token!r}', 'Indexes start at 0.'
                )
            value = value[int(token)]
        elif isinstance(value, dict):
            if token not in value:
                raise ToolError(f'{walked}: no key {token!r}', f'Keys here: {list(value)[:20]}')
            value = value[token]
        else:
            raise ToolError(f'{walked}: cannot descend into a {type(value).__name__}')
    return value


def _json_select(args: dict) -> dict:
    path = _path(args.get('path'), 'path')
    raw = path.read_bytes()
    document = json.loads(raw)
    out: dict = {'source_bytes': len(raw), 'source_sha256': hashlib.sha256(raw).hexdigest()}
    pointers = args.get('pointers') or []
    if not pointers:
        if isinstance(document, dict):
            out['top_level'] = {
                k: (
                    {'array': len(v)}
                    if isinstance(v, list)
                    else {'object_keys': list(v)[:50], 'count': len(v)}
                    if isinstance(v, dict)
                    else {'string_chars': len(v), 'omitted': True}
                    if isinstance(v, str) and len(v) > 256
                    else v
                )
                for k, v in document.items()
            }
        else:
            out['root'] = {
                'type': type(document).__name__,
                'count': len(document) if isinstance(document, (list, str)) else None,
            }
        out['note'] = (
            'Collections and long strings are omitted, not validated. Select exact pointers for evidence.'
        )
        return out
    budget = _num(_opt(args, 'max_chars', JSON_SELECT_CHARS), 'max_chars')
    selection = {p: _pointer(document, p) for p in pointers}
    sizes = {p: len(dumps(v)) for p, v in selection.items()}
    if sum(sizes.values()) > budget:
        raise ToolError(
            f'Selection is {sum(sizes.values()):,} characters, over max_chars={budget:,}: {sizes}',
            'Select a narrower pointer (index into an array), or raise max_chars deliberately.',
        )
    out['selection'] = selection
    return out


def _emulate(args: dict) -> dict:
    from .guest import FirmwareGuest, GuestFault, Region

    limit = _limit(args)
    max_instructions = min(_num(_opt(args, 'max_instructions', 100_000), 'max_instructions'), 1_000_000)
    try:
        guest = FirmwareGuest(
            _image(args),
            image_base=_num(_opt(args, 'image_base', 0), 'image_base'),
            ram=[
                Region(_num(r['base'], 'base'), _num(r['size'], 'size'), 'ram') for r in args.get('ram') or []
            ],
            io=[Region(_num(r['base'], 'base'), _num(r['size'], 'size'), 'io') for r in args.get('io') or []],
            stack_top=_num(args.get('stack_top'), 'stack_top'),
            stop_address=_num(args.get('stop_address'), 'stop_address'),
        )
        for w in args.get('writes') or []:
            size = _num(_opt(w, 'size', 2), 'size')
            if size not in (1, 2, 4):
                raise ToolError('write size must be 1, 2 or 4')
            guest.write(
                _num(w['address'], 'address'), _num(w['value'], 'value').to_bytes(size, 'big', signed=False)
            )
        log = []
        for region in args.get('watch_writes') or []:
            guest.watch_writes(_num(region['start'], 'start'), _num(region['end'], 'end'), into=log)
        result = guest.run(
            _num(args.get('entry'), 'entry'),
            until=None if args.get('until') is None else _num(args['until'], 'until'),
            max_instructions=max_instructions,
            registers={k: _num(v, k) for k, v in (args.get('registers') or {}).items()},
        )
    except GuestFault as error:
        raise ToolError(
            str(error),
            'Check entry, stop_address and that every address the routine touches is in a ram/io region.',
        ) from error
    reads = [
        [
            _hex(_num(r['address'], 'address')),
            _num(r['size'], 'size'),
            guest.read(_num(r['address'], 'address'), _num(r['size'], 'size')).hex(),
        ]
        for r in args.get('read') or []
    ]
    names = [f'd{i}' for i in range(8)] + [f'a{i}' for i in range(8)] + ['sr']
    access = ['pc', 'address', 'size', 'value']

    def accesses(entries):
        return _grid(access, [[_hex(a.pc), _hex(a.address), a.size, a.value] for a in entries], limit)

    return {
        'reason': result.reason,
        'instructions': result.instructions,
        'pc': _hex(result.pc),
        'registers': {n: _hex(guest.reg(n)) for n in names},
        'reads': {'columns': ['address', 'size', 'hex'], 'rows': reads},
        'trace': _cut([_hex(a) for a in result.trace], limit),
        'watched_writes': accesses(log),
        'peripheral_writes': accesses(guest.io_writes),
    }


def _batch(args: dict) -> dict:
    calls = args.get('calls')
    if not isinstance(calls, list) or not 1 <= len(calls) <= MAX_BATCH:
        raise ToolError(
            f'calls must be a list of 1..{MAX_BATCH} items',
            'Each item is {"tool": name, "arguments": {...}}.',
        )
    results, limits = [], {}
    for index, item in enumerate(calls):
        name = item.get('tool') if isinstance(item, dict) else None
        if name == 'batch':
            raise ToolError('batch cannot contain batch')
        envelope = call(name, item.get('arguments') if isinstance(item, dict) else None)
        limits.setdefault(name, envelope.pop('limits', None))  # stated once per tool, not per call
        envelope.pop('limits', None)
        results.append(envelope)
        if not envelope['ok'] and args.get('stop_on_error'):
            break
    return {
        'results': results,
        'limits': {k: v for k, v in limits.items() if v},
        'stopped_early': len(results) < len(calls),
    }


_REGION = {
    'type': 'object',
    'properties': {'base': _INT, 'size': _INT},
    'required': ['base', 'size'],
}


def _tool(name, description, properties, required, limits, run, writes=False) -> Tool:
    return Tool(name, description, properties, tuple(required), tuple(limits), run, writes)


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in [
        _tool(
            'image_info',
            'Size, SHA-256 and edge bytes of a binary image.',
            {'image_path': _PATH},
            ['image_path'],
            ['A hash identifies the file, not what it contains or whether it is the version you expect.'],
            _image_info,
        ),
        _tool(
            'overview',
            'One-call orientation for an image: size, hash, erased fraction, last programmed byte, '
            'vector SP/PC, candidate table count, and (with a manifest) which claims hold. Start here.',
            {'image_path': _PATH, 'manifest_path': _PATH},
            ['image_path'],
            [
                'Orientation only. Vector words assume a 68k-style table, and the candidate count is a search '
                'result, not a count of real tables.'
            ],
            _overview,
        ),
        _tool(
            'claims_check',
            'Verify a claims manifest against an image; returns the claims that fail.',
            {'manifest_path': _PATH, 'image_path': _PATH, 'limit': _LIMIT},
            ['manifest_path', 'image_path'],
            ['A holding claim proves the bytes are the same, not what they mean or do.'],
            _claims_check,
        ),
        _tool(
            'claims_pin',
            'Write a new claims manifest from facts observed in an image. Creates one new .json file; never overwrites.',
            {
                'image_path': _PATH,
                'output_path': _PATH,
                'sha256': _records(id=_TEXT, **{'offset!': _INT, 'length!': _INT}),
                'u16': _records(id=_TEXT, **{'offset!': _INT}),
                'u32': _records(id=_TEXT, **{'offset!': _INT}),
                'sum16': _records(id=_TEXT, **{'start!': _INT, 'end!': _INT}),
                'axis': _records(id=_TEXT, **{'offset!': _INT}),
            },
            ['image_path', 'output_path'],
            ['Pins what the image contains now; it does not check that the facts are correct.'],
            _claims_pin,
            writes=True,
        ),
        _tool(
            'disassemble',
            'Disassemble 68k/CPU32-family code, at most 4096 bytes. Undecodable words appear as dc.w.',
            {'image_path': _PATH, 'start': _INT, 'end': _INT, 'base': _INT},
            ['image_path', 'start', 'end'],
            [
                'Decoding is by a generic 68020 decoder; CPU32-specific instructions may be misread. '
                'Data in code space will decode as nonsense.'
            ],
            _disassemble,
        ),
        _tool(
            'word_sum',
            'Big-endian 16-bit word sum over start..end (end = last word, inclusive); with find_target, '
            'list every end whose sum equals the target.',
            {'image_path': _PATH, 'start': _INT, 'end': _INT, 'find_target': _INT, 'limit': _LIMIT},
            ['image_path', 'start'],
            ['Several ranges can share one sum, so a match does not identify the range a checksum covers.'],
            _word_sum,
        ),
        _tool(
            'find_tables',
            'List candidate calibration tables: two adjacent axes (length word, then increasing 16-bit knots) '
            'followed by a row-major grid.',
            {
                'image_path': _PATH,
                'min_count': _INT,
                'orders': {'type': 'array', 'items': {'enum': ['xy', 'yx']}},
                'limit': _LIMIT,
                'save_to': _SAVE,
            },
            ['image_path'],
            [
                'Candidates only: most are not real tables. Axes appear in both orders. '
                'Confirm against code or a catalog before relying on one.'
            ],
            _find_tables,
        ),
        _tool(
            'read_table',
            'Decode a table from explicit offsets; optionally interpolate at [x, y].',
            {
                'image_path': _PATH,
                'x_axis': _INT,
                'y_axis': _INT,
                'grid': _INT,
                'lookup': {'type': 'array', 'items': _INT, 'minItems': 2, 'maxItems': 2},
            },
            ['image_path', 'x_axis', 'y_axis', 'grid'],
            [
                'Cells are raw unsigned 16-bit values; units, scaling, signedness and bias come from a catalog. '
                'The interpolation is a model of one routine, not proof of firmware behaviour.'
            ],
            _read_table,
        ),
        _tool(
            'diff_images',
            'Compare two same-size images; optionally check every change lies inside allowed regions.',
            {
                'a_path': _PATH,
                'b_path': _PATH,
                'merge_gap': _INT,
                'limit': _LIMIT,
                'save_to': _SAVE,
                'allowed_regions': _records(name=_TEXT, **{'offset!': _INT, 'length!': _INT}),
            },
            ['a_path', 'b_path'],
            [
                'Shows which bytes differ, not whether the difference is safe, valid or accepted by a controller.'
            ],
            _diff_images,
        ),
        _tool(
            'canlog_summary',
            'Summarize a candump -L or CSV CAN capture: per-ID counts and cadence; optionally list silences.',
            {
                'path': _PATH,
                'format': {'enum': ['auto', 'candump', 'csv']},
                'limit': _LIMIT,
                'save_to': _SAVE,
                'silences': _records(**{'id!': _INT, 'seconds!': {'type': 'number'}}),
            },
            ['path'],
            [
                'Times are host receive times, not bus times. IDs alone do not establish which node sent a frame.'
            ],
            _canlog_summary,
        ),
        _tool(
            'proof_check',
            'Read a PROOF.json written by cm551_lab.proof: result, case counts, stated limits, stale dependencies.',
            {'path': _PATH},
            ['path'],
            ['Reports the file as written; it does not re-run the verification.'],
            _proof_check,
        ),
        _tool(
            'json_select',
            'Exact reads from a large JSON file by RFC 6901 pointer (e.g. /results/0/cycles). With no pointers '
            "returns a top-level digest. Output is bound to the file's SHA-256; oversize selections are refused, not cut.",
            {'path': _PATH, 'pointers': {'type': 'array', 'items': _TEXT}, 'max_chars': _INT},
            ['path'],
            [
                'A digest omits collections and long strings without validating them; the source file stays authoritative.'
            ],
            _json_select,
        ),
        _tool(
            'emulate',
            'Run a routine from an image in a private emulated 68020 address space; returns registers, chosen '
            'memory, and a trace. Needs the unicorn package. stack_top must be inside a ram region (it holds '
            'the return slot); stop_address is an unused address, reaching it means the routine returned.',
            {
                'image_path': _PATH,
                'image_base': _INT,
                'entry': _INT,
                'until': _INT,
                'stack_top': _INT,
                'stop_address': _INT,
                'ram': {'type': 'array', 'items': _REGION},
                'io': {'type': 'array', 'items': _REGION},
                'writes': _records(**{'address!': _INT, 'value!': _INT, 'size': {'enum': [1, 2, 4]}}),
                'registers': {'type': 'object'},
                'read': _records(**{'address!': _INT, 'size!': _INT}),
                'watch_writes': _records(**{'start!': _INT, 'end!': _INT}),
                'max_instructions': _INT,
                'limit': _LIMIT,
                'save_to': _SAVE,
            },
            ['image_path', 'entry', 'stack_top', 'stop_address', 'ram'],
            [
                'Emulation uses a generic 68020 core; peripherals are plain memory, so hardware behaviour is not modelled.',
                'The outcome holds only for the inputs you supplied and the memory you mapped.',
                'Nothing here touches a vehicle or adapter.',
            ],
            _emulate,
        ),
        _tool(
            'batch',
            f'Run up to {MAX_BATCH} tool calls in one round trip; limits are stated once per tool.',
            {
                'calls': _records(**{'tool!': _TEXT, 'arguments': {'type': 'object'}}),
                'stop_on_error': {'type': 'boolean'},
            },
            ['calls'],
            ['Each result keeps the limits of the tool that produced it.'],
            _batch,
        ),
    ]
}


# --- dispatch ------------------------------------------------------------------------

_HINTS = {
    'ImportError': 'An optional package is missing: pip install unicorn capstone.',
    'MissingDependency': 'Install the optional package named in the message (capstone or unicorn).',
    'JSONDecodeError': 'The file is not valid JSON.',
    'ProofMismatch': 'The stored proof differs from a fresh run.',
}

_TOOL_HINTS = {
    'overview': 'image_path must be a readable file under the root; manifest_path must be a claims manifest.',
    'claims_check': 'Both files must exist under the root; the manifest must have been written by claims_pin or follow the cm551.claims.v1 format.',
    'claims_pin': 'Offsets must lie inside the image (see overview for its size); an axis offset must point at an axis length word.',
    'disassemble': 'start and end must lie inside the image (see overview) and start must be even.',
    'word_sum': 'start and end must be even and inside the image; end is the address of the last word, inclusive.',
    'find_tables': 'min_count must be at least 2 and orders may contain only "xy" and "yx".',
    'read_table': 'x_axis and y_axis must be offsets of axis length words and grid the first cell. Run find_tables to list candidate offsets.',
    'diff_images': 'Both images must be the same size; compare sizes with overview.',
    'canlog_summary': 'Supported formats are candump -L lines "(ts) can0 123#DEADBEEF" and "timestamp,id,data" CSV.',
    'proof_check': 'The file must be a PROOF.json written by cm551_lab.proof.',
    'json_select': 'The file must be valid JSON; call with no pointers first to see its top-level keys.',
    'emulate': 'Check entry and stop_address, that stack_top lies inside a ram region, that every address the routine touches is mapped, and that region bases and sizes are multiples of 0x1000.',
    'batch': 'Each call is {"tool": name, "arguments": {...}}; batch cannot nest.',
}
_GENERIC_KINDS = {'ValueError', 'IndexError', 'KeyError', 'TypeError', 'OverflowError'}


def specs() -> list[dict]:
    """Tool definitions in the shape MCP ``tools/list`` and most function-calling APIs expect."""
    return [t.spec() for t in TOOLS.values()]


def call(name: str, arguments: dict | None = None) -> dict:
    """Run one tool and return its envelope. Does not raise."""
    tool = TOOLS.get(name)
    if tool is None:
        return _error(name, 'UnknownTool', f'No tool named {name!r}', f'Available: {", ".join(TOOLS)}')
    args = arguments or {}
    if not isinstance(args, dict):
        return _error(
            name, 'BadArguments', 'arguments must be an object', 'Pass a JSON object of named arguments.'
        )
    unknown = sorted(set(args) - set(tool.properties))
    if unknown:
        return _error(
            name,
            'BadArguments',
            f'Unexpected argument(s): {", ".join(unknown)}',
            f'Allowed: {", ".join(tool.properties)}',
        )
    missing = [k for k in tool.required if args.get(k) is None]
    if missing:
        return _error(
            name,
            'BadArguments',
            f'Missing required argument(s): {", ".join(missing)}',
            f'Required: {", ".join(tool.required)}',
        )
    try:
        result = _run(tool, args)
    except ToolError as error:
        return _error(name, 'ToolError', str(error), error.hint)
    except Exception as error:  # the tool boundary: report, with a recovery hint, never crash the agent
        kind = type(error).__name__
        # Specific causes (missing package, bad JSON) have their own hint; ordinary bad values
        # get the failing tool's own advice on how to find valid ones.
        hint = _TOOL_HINTS.get(name) if kind in _GENERIC_KINDS else _HINTS.get(kind)
        return _error(
            name, kind, str(error) or kind, hint or 'Check the argument values against the tool schema.'
        )
    return {'ok': True, 'tool': name, 'result': result, 'limits': list(tool.limits)}


def _run(tool: Tool, args: dict) -> dict:
    """Run ``tool``; with ``save_to``, store the complete result and return only its head."""
    if args.get('save_to') is None:
        return tool.run(args)
    target = _path(args['save_to'], 'save_to', new_json=True)  # fail before doing the work
    inline = _num(_opt(args, 'limit', SAVED_INLINE), 'limit')
    if not 1 <= inline <= MAX_LIMIT:
        raise ToolError(f'limit must be 1..{MAX_LIMIT}')
    run_args = {k: v for k, v in args.items() if k not in ('save_to', 'limit')}
    token = _UNBOUNDED.set(True)
    try:
        full = tool.run(run_args)
    finally:
        _UNBOUNDED.reset(token)
    data = json.dumps(full, separators=(',', ':')).encode('utf-8')
    target.write_bytes(data)
    shown = _trim(full, inline)
    shown['saved'] = {
        'path': str(target.relative_to(_root())),
        'bytes': len(data),
        'sha256': hashlib.sha256(data).hexdigest(),
        'read_back_with': 'json_select',
    }
    return shown


def _error(tool: str, kind: str, message: str, hint: str) -> dict:
    return {'ok': False, 'tool': tool, 'error': {'type': kind, 'message': message, 'hint': hint}}
