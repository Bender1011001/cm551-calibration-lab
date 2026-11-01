import copy
import hashlib
import unittest
from tools.verify_factory_anchors import verify

class AnchorTests(unittest.TestCase):
    def setUp(self):
        # Synthetic two-by-two grid and two axes, unrelated to controller data.
        image=bytearray(64)
        image[:6]=bytes.fromhex('000400010002')
        image[6:12]=bytes.fromhex('000400030004')
        image[32:40]=bytes.fromhex('0001000200030004')
        self.image=bytes(image);digest=lambda b:hashlib.sha256(b).hexdigest()
        self.manifest=dict(format='cm551.public.static_anchor_manifest',version=1,
            image_bytes=64,image_sha256=digest(self.image),
            copy=dict(rom_start=16,ram_start=0x800000,byte_length=48),maps=[dict(
                rom_address=32,ram_address=0x800010,byte_length=8,rows=2,columns=2,
                element_bytes=2,byte_order='big',sha256=digest(image[32:40]),
                axes={label:dict(rom_address=start,byte_length=6,count=2,sha256=digest(image[start:start+6]))for label,start in [('X',0),('Y',6)]})])
    def test_synthetic_layout(self):self.assertEqual(verify(self.image,self.manifest),1)
    def test_wrong_image(self):
        with self.assertRaises(ValueError):verify(bytes(64),self.manifest)
    def test_changed_geometry_or_transform(self):
        for field in ('rows','ram_address'):
            bad=copy.deepcopy(self.manifest);bad['maps'][0][field]+=1
            with self.assertRaises(ValueError):verify(self.image,bad)
    def test_nonmonotonic_axis_even_when_digest_updated(self):
        image=bytearray(self.image);image[4:6]=image[2:4]
        bad=copy.deepcopy(self.manifest);bad['image_sha256']=hashlib.sha256(image).hexdigest()
        bad['maps'][0]['axes']['X']['sha256']=hashlib.sha256(image[:6]).hexdigest()
        with self.assertRaises(ValueError):verify(bytes(image),bad)

if __name__=='__main__':unittest.main()
