"""Offline preservation bundles and strict readback checks. No adapter access."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from .rom_image import RomImage

SOURCE_SHA = '2355cbb2dd6755c002ed26be03ee0d29abc705e9bb2f0c48cb2537af805488fe'
NV_SHA = '0b97b7788e5d79a3eb8bab9ff7805db5c5e7099df1af4ddc8a541a410df43c7d'
DEFINITIONS_SHA = '6c4ff366117ba75034d8d7a8e235419d9163b295a88b345683214987e5793355'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def prepare(original, candidate, nv, definitions):
    if sha(original) != SOURCE_SHA or len(original) != 0x40000:
        raise ValueError('Unsupported original ROM: expected captured J90268.04')
    if len(nv) != 0x1000 or sha(nv) != NV_SHA:
        raise ValueError('Expected the paired original separate-region backup')
    if len(candidate) != len(original):
        raise ValueError('Candidate ROM length mismatch')
    definition_digest=sha(json.dumps(definitions,sort_keys=True,separators=(',',':')).encode())
    if definition_digest!=DEFINITIONS_SHA:
        raise ValueError('Unsupported definition revision: preservation bundle requires the verified J90268.04 pack')
    image = RomImage(original, definitions)
    edited = image.extract()
    for itn, r in image.records.items():
        edited[itn]['hex'] = candidate[r['start']:r['start']+r['length']].hex(' ')
    rebuilt, draft_manifest = image.build_draft(edited)
    if rebuilt != candidate:
        raise ValueError('Candidate changes bytes outside verified map/axis spans')
    return dict(format='cm551.programming_preservation_bundle', version=1,
        ecm_code='J90268.04', execution_permitted=False,
        scope='Offline preservation/readback preparation; no validated flash procedure',
        files={name:dict(bytes=len(data),sha256=sha(data)) for name,data in [
            ('original_rom.bin',original),('candidate_rom.bin',candidate),
            ('original_region_01000000.bin',nv)]},
        definitions_sha256=definition_digest,
        draft_manifest=draft_manifest,
        stock_erase_target_addresses=[0x4000,0x6000,0x8000,0x20000],
        logical_preservation=dict(boot=[0,0x4000],nonboot_rom=[0x4000,0x40000],separate_region=[0x1000000,0x1001000]),
        qualification='Half-open logical preservation extents; physical erase geometry is not proven',
        requirements=['Verify live controller identity and backups before an eventual write',
            'Establish loader entry and interruption recovery',
            'Use a strict boot transport and resolve flash error handling',
            'Restore every byte affected by actual erase operations',
            'Require exact full-ROM readback, not ACK or CRC alone',
            'Report every separate-region difference; no automatic exclusions',
            'Validate persistence after power cycle; this tool does not do so'])


def create_bundle(folder, original, candidate, nv, definitions):
    manifest = prepare(original,candidate,nv,definitions)
    folder = Path(folder)
    folder.mkdir(parents=False,exist_ok=False)
    for name,data in [('original_rom.bin',original),('candidate_rom.bin',candidate),('original_region_01000000.bin',nv)]:
        with (folder/name).open('xb') as f: f.write(data)
    with (folder/'definitions.json').open('x',encoding='utf-8') as f:
        json.dump(definitions,f,indent=2)
    with (folder/'bundle.json').open('x',encoding='utf-8') as f:
        json.dump(manifest,f,indent=2)
    return manifest


def load_bundle(folder):
    folder = Path(folder)
    manifest = json.loads((folder/'bundle.json').read_text(encoding='utf-8'))
    expected_names={'original_rom.bin','candidate_rom.bin','original_region_01000000.bin'}
    if manifest.get('format')!='cm551.programming_preservation_bundle' or manifest.get('version')!=1 or set(manifest.get('files',{}))!=expected_names:
        raise ValueError('Unsupported bundle format/file set')
    data={name:(folder/name).read_bytes() for name in expected_names}
    for name,raw in data.items():
        rec=manifest['files'][name]
        if len(raw)!=rec['bytes'] or sha(raw)!=rec['sha256']:
            raise ValueError('Bundle file corrupted: '+name)
    defs=json.loads((folder/'definitions.json').read_text(encoding='utf-8'))
    verified=prepare(data['original_rom.bin'],data['candidate_rom.bin'],data['original_region_01000000.bin'],defs)
    if manifest!=verified:
        raise ValueError('Bundle manifest does not match reconstructed evidence')
    return manifest,data


def compare(expected,actual,base):
    offsets=[i for i in range(min(len(expected),len(actual))) if expected[i]!=actual[i]]
    runs=[]
    for i in offsets:
        if runs and runs[-1]['end_exclusive']==base+i:
            runs[-1]['end_exclusive']+=1
        else:runs.append(dict(start=base+i,end_exclusive=base+i+1))
    return dict(exact=expected==actual,expected_bytes=len(expected),observed_bytes=len(actual),
        expected_sha256=sha(expected),observed_sha256=sha(actual),
        differing_overlap_bytes=len(offsets),missing_bytes=max(0,len(expected)-len(actual)),
        extra_bytes=max(0,len(actual)-len(expected)),difference_runs=runs)


def verify_readback(folder,rom_readback,nv_readback,*,restore_original=False):
    manifest,data=load_bundle(folder)
    target='original_rom.bin' if restore_original else 'candidate_rom.bin'
    expected=data[target]
    rom=compare(expected,rom_readback,0)
    nv=compare(data['original_region_01000000.bin'],nv_readback,0x1000000)
    partitions={}
    for name,a,b in [('resident_boot',0,0x4000),('parameter_banks',0x4000,0x8000),
                     ('application_and_headers',0x8000,0x3ce56),('calibration_copy_source',0x3ce56,0x3fe06),
                     ('remaining_tail',0x3fe06,0x40000)]:
        partitions[name]=compare(expected[a:b],rom_readback[a:b],a)
    return dict(format='cm551.offline.readback_report',version=1,target=target,
        exact=rom['exact'] and nv['exact'],rom=rom,separate_region=nv,partitions=partitions,
        hardware_access=False,programming_validated=False,
        limitation='Saved bytes only: no proof of acquisition freshness, controller identity, physical persistence or recovery. Separate-region lifecycle changes are reported, never silently accepted.')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='operation',required=True)
    c=sub.add_parser('create')
    for flag in ['original','candidate','nv','definitions','output']:
        c.add_argument('--'+flag,type=Path,required=True)
    r=sub.add_parser('verify-readback')
    for flag in ['bundle','rom-readback','nv-readback','output']:
        r.add_argument('--'+flag,type=Path,required=True)
    r.add_argument('--restore-original',action='store_true')
    a=p.parse_args()
    try:
        if a.operation=='create':
            result=create_bundle(a.output,a.original.read_bytes(),a.candidate.read_bytes(),a.nv.read_bytes(),json.loads(a.definitions.read_text(encoding='utf-8-sig')))
            print('Created offline preservation bundle; hardware execution is not enabled')
        else:
            if a.output.exists(): raise ValueError('Refusing existing report output')
            result=verify_readback(a.bundle,a.rom_readback.read_bytes(),a.nv_readback.read_bytes(),restore_original=a.restore_original)
            with a.output.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2)
            print('Saved-byte comparison: '+('EXACT' if result['exact'] else 'MISMATCH'))
            if not result['exact']:raise SystemExit(2)
    except (OSError,ValueError,KeyError,TypeError) as exc:p.exit(2,str(exc)+'\n')


if __name__=='__main__':main()
