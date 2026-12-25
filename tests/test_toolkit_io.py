"""Claims, CAN logs and the HTML browser: synthetic data only."""

import json
import unittest

from cm551_lab import browser, canlog, claims

try:
    import capstone  # noqa: F401

    HAVE_CAPSTONE = True
except ImportError:
    HAVE_CAPSTONE = False


def words(*values):
    return b''.join(v.to_bytes(2, 'big') for v in values)


def sample_image():
    # 0x00: id string, 0x08: axis (3 knots), 0x10: words, 0x20: jsr (abs.l) 0x00000040
    image = bytearray(0x60)
    image[0:6] = b'J90268'
    image[8:16] = words(6, 100, 200, 300)
    image[16:22] = words(0x0102, 0x0304, 0x0506)
    image[0x20:0x26] = bytes.fromhex('4eb900000040')
    return bytes(image)


class ClaimTests(unittest.TestCase):
    def manifest(self, image):
        return claims.make_manifest(
            image,
            [
                claims.pin_sha256(image, 16, 6, id='words'),
                claims.pin_word(image, 16, 2, id='first-word'),
                claims.pin_word(image, 16, 4, id='first-long'),
                claims.pin_sum16(image, 16, 20, id='sum'),
                claims.pin_axis(image, 8, id='axis'),
                {'id': 'label', 'type': 'ascii', 'offset': 0, 'text': 'J90268'},
                {'id': 'raw', 'type': 'bytes', 'offset': 16, 'hex': '010203'},
            ],
        )

    def test_a_manifest_pins_the_image_it_was_made_from(self):
        image = sample_image()
        report = claims.check_manifest(image, self.manifest(image))
        self.assertTrue(report.ok, report.summary())
        self.assertEqual(len(report.results), 8)  # image identity + 7 claims

    def test_a_changed_byte_fails_the_specific_claims_it_touches(self):
        image = sample_image()
        manifest = self.manifest(image)
        edited = bytearray(image)
        edited[17] ^= 0xFF
        report = claims.check_manifest(bytes(edited), manifest)
        failed = {r.id for r in report.failures}
        self.assertIn('image', failed)
        self.assertTrue({'words', 'first-word', 'sum', 'raw'} <= failed)
        self.assertNotIn('label', failed)
        self.assertIn('FAIL', report.summary())

    def test_a_claim_past_the_end_of_the_image_fails_instead_of_crashing(self):
        report = claims.check_manifest(
            sample_image(),
            {'format': claims.FORMAT, 'claims': [{'type': 'u16', 'offset': 0x1000, 'value': 1}]},
        )
        self.assertFalse(report.ok)

    def test_malformed_manifests_are_errors_not_failures(self):
        image = sample_image()
        with self.assertRaises(ValueError):
            claims.check_manifest(image, {'format': 'something-else'})
        with self.assertRaises(ValueError):
            claims.check_manifest(image, {'format': claims.FORMAT, 'claims': [{'type': 'nope'}]})
        with self.assertRaises(ValueError):
            claims.check_manifest(
                image, {'format': claims.FORMAT, 'claims': [{'type': 'u16', 'offset': 0}]}
            ).failures

    def test_manifest_round_trips_through_json_without_image_bytes(self):
        image = sample_image()
        text = json.dumps(self.manifest(image))
        self.assertNotIn(image.hex(), text)
        self.assertTrue(claims.check_manifest(image, json.loads(text)).ok)

    @unittest.skipUnless(HAVE_CAPSTONE, 'capstone not installed')
    def test_instruction_claims(self):
        image = sample_image()
        manifest = {
            'format': claims.FORMAT,
            'claims': [
                {'id': 'call', 'type': 'insn', 'address': 0x20, 'mnemonic': 'jsr', 'operand_contains': '40'},
                {'id': 'wrong', 'type': 'insn', 'address': 0x20, 'mnemonic': 'rts'},
            ],
        }
        report = claims.check_manifest(image, manifest)
        self.assertEqual([r.ok for r in report.results], [True, False])

    @unittest.skipUnless(HAVE_CAPSTONE, 'capstone not installed')
    def test_an_instruction_cut_by_the_range_end_still_decodes_from_its_real_bytes(self):
        image = bytes.fromhex('4eb900000040')
        listing = claims.disassemble(image, 0, 2)  # range ends inside the 6-byte jsr
        self.assertEqual((listing[0]['mnemonic'], len(listing)), ('jsr', 1))
        self.assertIn('40', listing[0]['operands'])
        self.assertEqual(listing[0]['bytes'], image.hex())

    @unittest.skipUnless(HAVE_CAPSTONE, 'capstone not installed')
    def test_disassembly_never_silently_stops(self):
        image = bytes.fromhex('4eb900000040') + b'\xff\xff' + bytes.fromhex('4e75')
        listing = claims.disassemble(image, 0, len(image))
        self.assertEqual([row['mnemonic'] for row in listing][0], 'jsr')
        self.assertEqual(listing[-1]['mnemonic'], 'rts')
        self.assertEqual(sum(1 for r in listing if r['mnemonic'] == 'dc.w'), 1)


LOG = """(100.000) can0 100#1122334455667788
(100.010) can0 500#00
(100.100) can0 100#1122334455667799
(100.200) can0 100#112233445566778A
(100.300) can0 100#112233445566778B
(100.400) can0 100#112233445566778C
(101.500) can0 100#112233445566778D
(100.250) can0 18FEF100#FF
"""


class CanLogTests(unittest.TestCase):
    def setUp(self):
        self.frames = canlog.parse_candump(LOG.splitlines())

    def test_parse(self):
        self.assertEqual(len(self.frames), 8)
        self.assertEqual(self.frames[0].can_id, 0x100)
        self.assertEqual(self.frames[0].data.hex(), '1122334455667788')
        self.assertTrue(self.frames[-1].extended)

    def test_bad_line_names_its_number(self):
        with self.assertRaisesRegex(ValueError, 'line 2'):
            canlog.parse_candump(['(1.0) can0 100#00', 'garbage'])

    def test_stats_and_periodicity(self):
        stats = canlog.id_stats(self.frames)
        self.assertEqual(stats[0x100].count, 6)
        self.assertAlmostEqual(stats[0x100].max_gap, 1.1)
        self.assertFalse(stats[0x100].periodic)  # one long silence breaks the cadence
        steady = canlog.id_stats([canlog.Frame(i * 0.1, 0x200, b'') for i in range(10)])
        self.assertTrue(steady[0x200].periodic)

    def test_silences_and_window(self):
        self.assertEqual(canlog.silences(self.frames, 0x100, 0.5), [(100.4, 101.5)])
        self.assertEqual(len(canlog.window(self.frames, 100.0, 100.2)), 4)

    def test_byte_activity_separates_fixed_from_changing_bytes(self):
        activity = canlog.byte_activity(self.frames, 0x100)
        self.assertTrue(all(a['constant'] for a in activity[:7]))
        self.assertFalse(activity[7]['constant'])

    def test_compare_ids(self):
        other = [canlog.Frame(0, 0x500, b''), canlog.Frame(0, 0x600, b'')]
        diff = canlog.compare_ids(self.frames, other)
        self.assertEqual(diff['both'], [0x500])
        self.assertEqual(diff['only_b'], [0x600])

    def test_jsonl_extractor_can_skip_records(self):
        def extract(record):
            if record['kind'] != 'rx':
                return None
            return canlog.Frame(record['t'], int(record['id'], 16), bytes.fromhex(record['data']))

        lines = [
            json.dumps({'kind': 'tx', 't': 1, 'id': '1', 'data': ''}),
            json.dumps({'kind': 'rx', 't': 2, 'id': '100', 'data': 'aa'}),
        ]
        self.assertEqual([f.can_id for f in canlog.parse_jsonl(lines, extract)], [0x100])

    def test_summary_text(self):
        self.assertIn('8 frames', canlog.format_summary(self.frames))
        self.assertEqual(canlog.format_summary([]), 'no frames')


class BrowserTests(unittest.TestCase):
    def test_cells_cannot_break_out_of_the_data_block(self):
        rows = [{'name': '</script><img src=x onerror=alert(1)>', 'n': 1}]
        page = browser.build_html(rows, title='<b>t</b>')
        data = page.split('<script id="data" type="application/json">')[1].split('</script>')[0]
        self.assertNotIn('<', data)
        self.assertEqual(json.loads(data)['rows'][0][0], rows[0]['name'])
        self.assertIn('&lt;b&gt;t&lt;/b&gt;', page)

    def test_columns_default_to_first_seen_order_and_none_is_blank(self):
        page = browser.build_html([{'a': 1}, {'b': None, 'a': 2}], title='t')
        data = json.loads(page.split('type="application/json">')[1].split('</script>')[0])
        self.assertEqual(data['columns'], ['a', 'b'])
        self.assertEqual(data['rows'], [[1, ''], [2, '']])

    def test_nested_values_are_serialised(self):
        page = browser.build_html([{'v': {'k': [1, 2]}}], title='t')
        self.assertIn('{\\"k\\": [1, 2]}', page)


if __name__ == '__main__':
    unittest.main()
