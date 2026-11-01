"""Hash-bound ROM extraction, edit plans and offline draft builds; no device access."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import struct


def digest(data):
    return hashlib.sha256(data).hexdigest()


class RomImage:
    def __init__(self, image: bytes, definitions: dict):
        self.image, self.definitions, self.records = image, definitions, {}
        if definitions.get('format') != 'cm551.analysis.map_definitions' or definitions.get('version') != 1:
            raise ValueError('Unsupported definition format/version')
        if len(image) != definitions['image_bytes'] or digest(image) != definitions['image_sha256']:
            raise ValueError('Image size or SHA-256 does not match definitions')
        if not definitions['maps']:
            raise ValueError('No maps defined')
        map_ids = set()
        for m in definitions['maps']:
            if m['itn'] in map_ids:
                raise ValueError('Duplicate map ITN')
            map_ids.add(m['itn'])
            if m['element_bytes'] != 2 or m['byte_order'] != 'big':
                raise ValueError('Unsupported map encoding')
            if min(m['rows'], m['columns']) <= 0 or m['rows'] * m['columns'] * 2 != m['byte_length']:
                raise ValueError('Map dimensions do not match byte length')
            self._add(m['itn'], m['name'], m['rom_address'], m['byte_length'], 'grid')
            if digest(self._bytes(m['itn'])) != m['grid_sha256']:
                raise ValueError('Grid digest mismatch')
            for axis, count in [('X', m['columns']), ('Y', m['rows'])]:
                a = m['axes'][axis]
                if a['prefix_bytes'] != 2 or a['count'] != count or a['byte_length_with_prefix'] != 2 + count * 2:
                    raise ValueError('Axis dimensions do not match map')
                self._add(a['itn'], a['name'], a['rom_address'], a['byte_length_with_prefix'], 'axis')
                data = self._bytes(a['itn'])
                self._check_axis(data)
                if list(struct.unpack('>' + 'H' * count, data[2:])) != a['raw']:
                    raise ValueError('Axis values disagree with source image')

    def _add(self, itn, name, start, length, kind):
        if len(itn) != 4 or any(c not in '0123456789ABCDEF' for c in itn):
            raise ValueError('Noncanonical ITN')
        if not isinstance(start, int) or not isinstance(length, int) or start < 0 or length <= 0 or start + length > len(self.image):
            raise ValueError('Definition extent outside image')
        record = dict(name=name, start=start, length=length, kind=kind)
        if itn in self.records:
            if self.records[itn] != record:
                raise ValueError('Conflicting shared ITN definition')
            return
        for other in self.records.values():
            if max(start, other['start']) < min(start + length, other['start'] + other['length']):
                raise ValueError('Overlapping definition extents')
        self.records[itn] = record

    def _bytes(self, itn):
        r = self.records[itn]
        return self.image[r['start']:r['start'] + r['length']]

    @staticmethod
    def _check_axis(data):
        if len(data) < 4 or len(data) % 2 or int.from_bytes(data[:2], 'big') != len(data) - 2:
            raise ValueError('Invalid axis count prefix')
        points = struct.unpack('>' + 'H' * ((len(data) - 2) // 2), data[2:])
        if any(a >= b for a, b in zip(points, points[1:])):
            raise ValueError('Axis points must be strictly increasing')

    def extract(self):
        return {itn: dict(name=r['name'], len=r['length'], hex=self._bytes(itn).hex(' ').upper())
                for itn, r in sorted(self.records.items())}

    def plan_session(self, session):
        if not isinstance(session, dict) or session.get('format') != 'vp44tune.session' or session.get('version') != 3:
            raise ValueError('Expected vp44tune session version 3')
        stock = session.get('stock')
        if self.plan(stock)['changed_records']:
            raise ValueError('Session stock differs from the hash-bound source ROM')
        return self.plan(session.get('working'))

    def build_draft(self, edited, *, session=False):
        """Apply only revalidated record spans to a copy; do not repair integrity.

        The result is an analysis artifact. No flash transaction, checksum repair,
        engine acceptance, hardware readback or restoration is established here.
        """
        plan = self.plan_session(edited) if session else self.plan(edited)
        result = bytearray(self.image)
        allowed = set()
        for change in plan['changes']:
            start, length = change['start'], change['length']
            assert bytes(result[start:start+length]).hex().upper() == change['before_hex']
            result[start:start+length] = bytes.fromhex(change['after_hex'])
            allowed.update(range(start, start+length))
        assert len(result) == len(self.image)
        changed = [i for i, (a,b) in enumerate(zip(self.image,result)) if a != b]
        assert all(i in allowed for i in changed)
        manifest = dict(format='cm551.offline.draft_manifest', version=1,
            status='OFFLINE DRAFT — NOT VALIDATED FOR PROGRAMMING',
            source_image_sha256=digest(self.image), draft_image_sha256=digest(result),
            image_bytes=len(result), changed_bytes=len(changed), changed_byte_addresses=changed,
            integrity_repaired=False, programming_validated=False, engine_validated=False,
            hardware_access=False, edit_plan=plan)
        return bytes(result), manifest

    def plan(self, edited):
        if not isinstance(edited, dict) or set(edited) != set(self.records):
            raise ValueError('Edited input must contain exactly the extracted ITN set')
        changes = []
        for itn, r in sorted(self.records.items()):
            rec = edited[itn]
            if not isinstance(rec, dict):
                raise ValueError(f'Invalid record object: {itn}')
            try:
                after = bytes.fromhex(rec['hex'])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f'Invalid hex record {itn}') from exc
            if len(after) != r['length'] or rec.get('len') != r['length']:
                raise ValueError(f'Edited record length mismatch: {itn}')
            if r['kind'] == 'axis':
                self._check_axis(after)
            before = self._bytes(itn)
            if before != after:
                offset = 2 if r['kind'] == 'axis' else 0
                cells = [dict(index=(pos-offset)//2, rom_address=r['start']+pos,
                              before_raw=int.from_bytes(before[pos:pos+2], 'big'),
                              after_raw=int.from_bytes(after[pos:pos+2], 'big'))
                         for pos in range(offset, len(before), 2)
                         if before[pos:pos+2] != after[pos:pos+2]]
                changes.append(dict(itn=itn, **r, before_hex=before.hex().upper(),
                                    after_hex=after.hex().upper(), changed_cells=cells))
        return dict(format='cm551.offline.edit_plan', version=1, image_sha256=digest(self.image),
                    definition_sha256=digest(json.dumps(self.definitions, sort_keys=True, separators=(',', ':')).encode()),
                    status='Analysis only; integrity repair, programming and engine behavior unvalidated',
                    changed_records=len(changes), changed_cells=sum(len(c['changed_cells']) for c in changes), changes=changes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['extract', 'plan', 'build'])
    parser.add_argument('--image', required=True, type=Path)
    parser.add_argument('--definitions', required=True, type=Path)
    parser.add_argument('--edited', type=Path)
    parser.add_argument('--session', action='store_true', help='Interpret edited JSON as a version-3 editor session')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output already exists; choose a new path')
    manifest_path = args.output.with_name(args.output.name + '.manifest.json')
    if args.operation == 'build' and manifest_path.exists():
        parser.error('Manifest output already exists; choose a new path')
    if args.operation != 'extract' and not args.edited:
        parser.error('plan/build requires --edited')
    try:
        rom = RomImage(args.image.read_bytes(), json.loads(args.definitions.read_text(encoding='utf-8-sig')))
        if args.operation == 'extract':
            result = rom.extract()
        else:
            edited = json.loads(args.edited.read_text(encoding='utf-8-sig'))
            if args.operation == 'build':
                result, manifest = rom.build_draft(edited, session=args.session)
            else:
                result = rom.plan_session(edited) if args.session else rom.plan(edited)
        if args.operation == 'build':
            # Reserve the manifest first; exclusive opens protect existing files.
            with manifest_path.open('x', encoding='utf-8') as out:
                with args.output.open('xb') as binary:
                    binary.write(result)
                out.write(json.dumps(manifest, indent=2) + '\n')
            print('OFFLINE DRAFT: integrity repair and programming remain unvalidated')
        else:
            with args.output.open('x', encoding='utf-8') as out:
                out.write(json.dumps(result, indent=2) + '\n')
    except (ValueError, KeyError, OSError) as exc:
        parser.exit(2, f'Error: {exc}\n')
    print(f'{args.operation}: {len(rom.records)} verified records -> {args.output}')


if __name__ == '__main__':
    main()
