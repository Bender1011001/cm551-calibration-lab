"""Command-line front end: ``python -m cm551_lab <command> ...``.

Commands work on files you supply; none touches a vehicle or adapter.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import agent, browser, canlog, checksums, claims, imagediff, proof, tables


def _int(text: str) -> int:
    return int(text, 0)


def _span(text: str) -> tuple[str, int, int]:
    """``name=START:LENGTH`` -> (name, start, length)."""
    name, _, rest = text.partition('=')
    start, _, length = rest.partition(':')
    if not name or not start or not length:
        raise argparse.ArgumentTypeError(f'expected name=OFFSET:LENGTH, got {text!r}')
    return name, _int(start), _int(length)


def _read(path: str) -> bytes:
    return Path(path).read_bytes()


def cmd_claims_check(args) -> int:
    report = claims.check_manifest(
        _read(args.image), json.loads(Path(args.manifest).read_text(encoding='utf-8'))
    )
    print(report.summary())
    return 0 if report.ok else 1


def cmd_claims_pin(args) -> int:
    image = _read(args.image)
    pins = []
    for name, start, length in args.sha256 or ():
        pins.append(claims.pin_sha256(image, start, length, id=name))
    for name, offset, _ in (_span(f'{s}:1') for s in args.u16 or ()):
        pins.append(claims.pin_word(image, offset, 2, id=name))
    for name, offset, _ in (_span(f'{s}:1') for s in args.u32 or ()):
        pins.append(claims.pin_word(image, offset, 4, id=name))
    for name, start, end in args.sum16 or ():
        pins.append(claims.pin_sum16(image, start, end, id=name))
    for name, offset, _ in (_span(f'{s}:1') for s in args.axis or ()):
        pins.append(claims.pin_axis(image, offset, id=name))
    Path(args.output).write_text(
        json.dumps(claims.make_manifest(image, pins), indent=2) + '\n', encoding='utf-8'
    )
    print(f'wrote {len(pins)} claims to {args.output}')
    return 0


def cmd_disasm(args) -> int:
    for row in claims.disassemble(_read(args.image), args.start, args.end, base=args.base):
        print(f'{row["address"]:08X}  {row["bytes"]:<24} {row["mnemonic"]} {row["operands"]}'.rstrip())
    return 0


def cmd_sum16(args) -> int:
    image = _read(args.image)
    if args.find is not None:
        ends = checksums.find_sum_ends(image, args.start, args.find)
        print(f'{len(ends)} end address(es) give 0x{args.find:04X}: ' + ', '.join(f'0x{e:X}' for e in ends))
    else:
        print(f'0x{checksums.sum16(image, args.start, args.end):04X}')
    return 0


def cmd_tables(args) -> int:
    image = _read(args.image)
    if args.x is None:
        found = tables.find_tables(image, min_count=args.min_count, orders=tuple(args.orders))
        print(f'{len(found)} candidate table(s); confirm each against code or a catalog before use')
        for t in found:
            print(f'  X@0x{t.x.offset:X} ({t.cols}) Y@0x{t.y.offset:X} ({t.rows}) grid@0x{t.grid_offset:X}')
        return 0
    table = tables.read_table(image, args.x, args.y, args.grid)
    if args.lookup:
        print(tables.interpolate(table, *args.lookup))
    else:
        sys.stdout.write(table.to_csv(signed=args.signed, bias=args.bias))
    return 0


def cmd_canlog(args) -> int:
    frames = canlog.load_frames(args.file, args.format)
    print(canlog.format_summary(frames))
    for spec in args.silence or ():
        can_id, _, seconds = spec.partition(':')
        gaps = canlog.silences(frames, _int(can_id), float(seconds))
        print(
            f'\n0x{_int(can_id):X} silent > {seconds}s: '
            + (', '.join(f'{a:.3f}-{b:.3f}' for a, b in gaps) or 'never')
        )
    return 0


def cmd_diff(args) -> int:
    a, b = _read(args.a), _read(args.b)
    changes = imagediff.diff_ranges(a, b, merge_gap=args.merge_gap)
    print(f'{len(changes)} changed range(s), {sum(c.length for c in changes)} byte(s)')
    for c in changes[: args.limit]:
        print(f'  0x{c.offset:X} +{c.length}: {c.before[:16].hex()} -> {c.after[:16].hex()}')
    if args.allow:
        allowed = {name: (start, length) for name, start, length in args.allow}
        bad = imagediff.outside(changes, allowed)
        print(
            f'{len(bad)} change(s) outside the allowed regions'
            if bad
            else 'all changes within allowed regions'
        )
        return 1 if bad else 0
    return 0


def cmd_browser(args) -> int:
    rows = browser.load_rows(args.rows)
    Path(args.output).write_text(
        browser.build_html(rows, title=args.title, description=args.description), encoding='utf-8'
    )
    print(f'wrote {len(rows)} rows to {args.output}')
    return 0


def cmd_proof(args) -> int:
    report = json.loads(Path(args.file).read_text(encoding='utf-8'))
    print(proof.render_markdown(report))
    stale = proof.stale_dependencies(report, args.base or Path(args.file).parent)
    if stale:
        print('STALE dependencies: ' + ', '.join(stale))
    return 0 if report.get('all_pass') and not stale else 1


def cmd_tool(args) -> int:
    """JSON in, JSON out: the same tools an agent calls (see docs/AGENTS.md)."""
    if args.list or not args.name:
        print(json.dumps(agent.specs(), indent=2) if args.pretty else agent.dumps(agent.specs()))
        return 0
    try:
        arguments = json.loads(args.arguments) if args.arguments else {}
    except json.JSONDecodeError as error:
        print(
            json.dumps(
                agent._error(
                    args.name,
                    'BadArguments',
                    f'arguments are not valid JSON: {error}',
                    'Pass one JSON object, quoted for your shell.',
                ),
                indent=2,
            )
        )
        return 1
    envelope = agent.call(args.name, arguments)
    print(json.dumps(envelope, indent=2) if args.pretty else agent.dumps(envelope))
    return 0 if envelope['ok'] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='python -m cm551_lab', description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p = sub.add_parser('claims-check', help='verify a claims manifest against an image')
    p.add_argument('manifest')
    p.add_argument('--image', required=True)
    p.set_defaults(func=cmd_claims_check)

    p = sub.add_parser('claims-pin', help='write a claims manifest from facts observed in an image')
    p.add_argument('image')
    p.add_argument('output')
    p.add_argument('--sha256', action='append', type=_span, metavar='NAME=OFFSET:LENGTH')
    p.add_argument('--u16', action='append', metavar='NAME=OFFSET')
    p.add_argument('--u32', action='append', metavar='NAME=OFFSET')
    p.add_argument('--sum16', action='append', type=_span, metavar='NAME=START:END')
    p.add_argument('--axis', action='append', metavar='NAME=OFFSET')
    p.set_defaults(func=cmd_claims_pin)

    p = sub.add_parser('disasm', help='disassemble 68k/CPU32 code (needs capstone)')
    p.add_argument('image')
    p.add_argument('start', type=_int)
    p.add_argument('end', type=_int)
    p.add_argument('--base', type=_int, default=0)
    p.set_defaults(func=cmd_disasm)

    p = sub.add_parser('sum16', help='big-endian word sum, or find ranges that produce a stored value')
    p.add_argument('image')
    p.add_argument('start', type=_int)
    p.add_argument('end', type=_int, nargs='?')
    p.add_argument('--find', type=_int, metavar='TARGET', help='list end addresses whose sum equals TARGET')
    p.set_defaults(func=cmd_sum16)

    p = sub.add_parser('tables', help='list candidate tables, or decode/export/look up one')
    p.add_argument('image')
    p.add_argument('--x', type=_int)
    p.add_argument('--y', type=_int)
    p.add_argument('--grid', type=_int)
    p.add_argument('--lookup', type=_int, nargs=2, metavar=('X', 'Y'))
    p.add_argument('--signed', action='store_true')
    p.add_argument('--bias', type=int, default=0)
    p.add_argument('--min-count', type=int, default=2)
    p.add_argument('--orders', nargs='+', choices=['xy', 'yx'], default=['xy', 'yx'])
    p.set_defaults(func=cmd_tables)

    p = sub.add_parser('canlog', help='summarize a candump -L or CSV capture')
    p.add_argument('file')
    p.add_argument('--format', choices=['auto', 'candump', 'csv'], default='auto')
    p.add_argument('--silence', action='append', metavar='ID:SECONDS')
    p.set_defaults(func=cmd_canlog)

    p = sub.add_parser('diff', help='compare two same-size images')
    p.add_argument('a')
    p.add_argument('b')
    p.add_argument('--merge-gap', type=int, default=0)
    p.add_argument('--limit', type=int, default=20)
    p.add_argument(
        '--allow',
        action='append',
        type=_span,
        metavar='NAME=OFFSET:LENGTH',
        help='exit 1 if any change falls outside these regions',
    )
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser('browser', help='build a searchable single-file HTML page from .json/.csv rows')
    p.add_argument('rows')
    p.add_argument('output')
    p.add_argument('--title', default='Catalog')
    p.add_argument('--description', default='')
    p.set_defaults(func=cmd_browser)

    p = sub.add_parser('proof', help='summarize a proof file and flag stale dependencies')
    p.add_argument('file')
    p.add_argument('--base')
    p.set_defaults(func=cmd_proof)

    p = sub.add_parser('tool', help='run an agent tool: JSON arguments in, JSON envelope out')
    p.add_argument('name', nargs='?')
    p.add_argument('arguments', nargs='?', help='a JSON object of arguments')
    p.add_argument('--list', action='store_true', help='print every tool definition')
    p.add_argument('--pretty', action='store_true', help='indent the JSON (default is compact)')
    p.set_defaults(func=cmd_tool)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, OSError, IndexError, claims.MissingDependency) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
