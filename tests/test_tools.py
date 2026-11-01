import unittest
from cm551_tools.e2mimport import parse_e2m_text
from cm551_tools.rom_image import RomImage
from cm551_tools.factory_integrity import assess

class ToolTests(unittest.TestCase):
    def test_synthetic_definition_parser_preserves_conversion_and_origin(self):
        text = 'SYNTHETIC\n1\nTEST,RPM,1040,0,0,N,37,2,2,U,0.125,0,5,0,0;Synthetic test only\n'
        p = parse_e2m_text(text, source_file='synthetic fixture')
        self.assertEqual(p['n_source'], 1)
        row = p['source_rows'][0]
        self.assertEqual(row['name'], 'TEST')
        self.assertEqual(row['scale_raw'], '0.125')
        self.assertEqual(row['source_line'], 3)
        self.assertEqual(row['comment'], 'Synthetic test only')
    def test_unqualified_image_rejected(self):
        with self.assertRaises(ValueError): RomImage(b'not firmware', {})
    def test_integrity_does_not_accept_arbitrary_inputs(self):
        with self.assertRaises(ValueError): assess(bytes(16), bytes(16), bytes(16), {})

if __name__ == '__main__': unittest.main()
