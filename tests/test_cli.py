"""End-to-end CLI checks on synthetic files."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from cm551_lab import cli


def words(*values):
    return b''.join(v.to_bytes(2, 'big') for v in values)


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        # 0x00 X axis (3), 0x08 Y axis (2), 0x0E grid 2x3, then a stored sum word
        self.image = words(6, 100, 200, 300) + words(4, 10, 20) + words(1, 2, 3, 4, 5, 6)
        self.image += words(sum(range(1, 7)) + 6 + 100 + 200 + 300 + 4 + 10 + 20 & 0xFFFF)
        self.path = self.dir / 'image.bin'
        self.path.write_bytes(self.image)

    def tearDown(self):
        self.tmp.cleanup()

    def test_pin_then_check_round_trip_and_detect_change(self):
        manifest = self.dir / 'claims.json'
        code, out, _ = run(
            'claims-pin',
            self.path,
            manifest,
            '--sha256',
            'grid=0xE:12',
            '--axis',
            'x=0',
            '--u16',
            'first=0xE',
            '--sum16',
            'all=0:0x18',
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(run('claims-check', manifest, '--image', self.path)[0], 0)
        edited = bytearray(self.image)
        edited[0xF] ^= 1
        bad = self.dir / 'edited.bin'
        bad.write_bytes(bytes(edited))
        code, out, _ = run('claims-check', manifest, '--image', bad)
        self.assertEqual(code, 1)
        self.assertIn('grid', out)

    def test_sum16_and_find(self):
        # 13 data words 0x00..0x18 sum to 661; the stored checksum word follows at 0x1A
        code, out, _ = run('sum16', self.path, 0, 0x18)
        self.assertEqual((code, out.strip()), (0, '0x0295'))
        code, out, _ = run('sum16', self.path, 0, '--find', 0x295)
        self.assertEqual(code, 0)
        self.assertIn('0x18', out)

    def test_tables_list_lookup_and_csv(self):
        self.assertIn('candidate', run('tables', self.path)[1])
        code, out, _ = run('tables', self.path, '--x', 0, '--y', 8, '--grid', 0xE, '--lookup', 150, 15)
        self.assertEqual((code, out.strip()), (0, '2'))
        code, out, _ = run('tables', self.path, '--x', 0, '--y', 8, '--grid', 0xE)
        self.assertTrue(out.startswith('y\\x,100,200,300'))

    def test_diff_with_allowed_regions_sets_the_exit_code(self):
        edited = bytearray(self.image)
        edited[0xE:0x10] = b'\x00\x09'
        other = self.dir / 'other.bin'
        other.write_bytes(bytes(edited))
        self.assertEqual(run('diff', self.path, other, '--allow', 'grid=0xE:12')[0], 0)
        edited[0] ^= 1
        other.write_bytes(bytes(edited))
        self.assertEqual(run('diff', self.path, other, '--allow', 'grid=0xE:12')[0], 1)

    def test_canlog_summary_and_silence(self):
        log = self.dir / 'cap.log'
        log.write_text('(1.0) can0 100#00\n(1.1) can0 100#01\n(3.0) can0 100#02\n')
        code, out, _ = run('canlog', log, '--silence', '0x100:1')
        self.assertEqual(code, 0)
        self.assertIn('3 frames', out)
        self.assertIn('1.100-3.000', out)

    def test_browser_builds_a_page(self):
        rows = self.dir / 'rows.json'
        rows.write_text(json.dumps([{'name': 'a', 'v': 1}]))
        page = self.dir / 'page.html'
        self.assertEqual(run('browser', rows, page, '--title', 'T')[0], 0)
        self.assertIn('<title>T</title>', page.read_text(encoding='utf-8'))

    def test_bad_input_is_a_clean_error_not_a_traceback(self):
        code, _, err = run('sum16', self.path, 1, 4)
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith('error:'))
        self.assertEqual(run('claims-check', self.dir / 'missing.json', '--image', self.path)[0], 2)


if __name__ == '__main__':
    unittest.main()
