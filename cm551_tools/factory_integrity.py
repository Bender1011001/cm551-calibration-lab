"""Factory2355 known-integrity assessment for map/axis-only offline drafts.

No repair, adapter access or programming authorization. Unknown mechanisms remain
explicit even when all established integrity checks pass.
"""
import hashlib
import struct
from .programming_bundle import prepare

def word_sum(data,start,end):
    return sum(struct.unpack('>'+str((end-start)//2+1)+'H',data[start:end+2]))&65535

def assess(original,candidate,nv,definitions):
    # Exact source/NV/definition hashes and exact editable-span reconstruction.
    preservation=prepare(original,candidate,nv,definitions)
    first,last=struct.unpack_from('>II',candidate,0x8006)
    expected=int.from_bytes(candidate[0x8004:0x8006],'big')
    magic=int.from_bytes(candidate[0x8000:0x8004],'big')
    if (first,last,expected,magic)!=(0xa79c,0x3ce54,0x9da9,0x98765433):
        raise ValueError('Unsupported original factory application header')
    actual=word_sum(candidate,first,last)
    if actual!=expected:raise ValueError('Factory application checksum mismatch')
    banks=[]
    for start,end,offset in [(0x4000,0x5f96,8),(0x6000,0x7f96,10)]:
        value=word_sum(candidate,start,end);stored=int.from_bytes(nv[offset:offset+2],'big')
        if value!=stored:raise ValueError('Factory parameter-bank sum mismatch')
        banks.append(dict(start=start,end_inclusive=end,computed=value,expected=stored,matches=True))
    if candidate[:0x3ce56]!=original[:0x3ce56]:
        raise ValueError('Factory assessment requires unchanged boot/banks/application prefix')
    return dict(format='cm551.factory.known_integrity_assessment',version=1,
        original_sha256=hashlib.sha256(original).hexdigest(),candidate_sha256=hashlib.sha256(candidate).hexdigest(),
        application=dict(start=first,end_inclusive=last,computed=actual,expected=expected,matches=True,
                         header_magic_enables_sum=False,header_magic=magic,
                         qualification='Known local resident sum branch requires98765432; captured33 skips it'),
        parameter_banks=banks,protected_prefix_unchanged=True,
        draft_manifest=preservation['draft_manifest'],known_checksum_repair_needed=False,
        repair_performed=False,calibration_patrol_source='Candidate ROM after native initialization copy',
        all_integrity_mechanisms_proven=False,execution_permitted=False,
        remaining=['Resident calibration-tail integrity coverage is not exhaustively established',
                   'Transfer CRC/segment completeness belongs to the candidate programming plan',
                   'Factory-specific programming/recovery admission and readback qualification'],
        evidence=['research/cm551_J90268_04/INTEGRITY_RESEARCH.md',
                  'research/cm551_J90268_04/verify_cal_integrity_followup.py'])
