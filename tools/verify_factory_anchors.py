"""Validate public anchor facts against a separately supplied exact image."""
import argparse
import hashlib
import json
from pathlib import Path

def verify(image, manifest):
    def require(condition, message):
        if not condition: raise ValueError(message)
    digest=lambda b:hashlib.sha256(b).hexdigest()
    require(manifest.get('format')=='cm551.public.static_anchor_manifest' and manifest.get('version')==1,'Unsupported manifest')
    require(len(image)==manifest['image_bytes'] and digest(image)==manifest['image_sha256'],'Wrong source image')
    copied=manifest['copy'];delta=copied['ram_start']-copied['rom_start']
    checked=0
    for m in manifest['maps']:
        start,size=m['rom_address'],m['byte_length']
        require(m['element_bytes']==2 and m['byte_order']=='big','Unsupported storage')
        require(size==m['rows']*m['columns']*2,'Grid geometry mismatch')
        require(copied['rom_start']<=start and start+size<=copied['rom_start']+copied['byte_length'],'Grid outside copy span')
        require(m['ram_address']==start+delta,'Copy transform mismatch')
        require(digest(image[start:start+size])==m['sha256'],'Grid digest mismatch')
        for label,count in [('X',m['columns']),('Y',m['rows'])]:
            a=m['axes'][label];offset,length=a['rom_address'],a['byte_length']
            require(length==2+count*2 and a['count']==count,'Axis geometry mismatch')
            require(0<=offset and offset+length<=len(image),'Axis outside image')
            data=image[offset:offset+length]
            require(digest(data)==a['sha256'] and int.from_bytes(data[:2],'big')==count*2,'Axis extent/digest mismatch')
            knots=[int.from_bytes(data[i:i+2],'big')for i in range(2,length,2)]
            require(all(x<y for x,y in zip(knots,knots[1:])),'Non-monotonic axis')
        checked+=1
    return checked

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image',required=True,type=Path)
    parser.add_argument('--manifest',type=Path,default=Path(__file__).resolve().parents[1]/'research/factory_anchors.json')
    args=parser.parse_args()
    count=verify(args.image.read_bytes(),json.loads(args.manifest.read_text()))
    print(f'PASS {count} exact-image map/axis layouts; static facts only; no device access')
if __name__=='__main__':main()
