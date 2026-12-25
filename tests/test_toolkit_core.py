"""Checksums, image diffs, sweeps, proofs and tables: pure-Python, synthetic data."""

import tempfile
import unittest
from pathlib import Path

from cm551_lab import checksums, imagediff, proof, sweep, tables


def words(*values):
    return b''.join(v.to_bytes(2, 'big') for v in values)


class ChecksumTests(unittest.TestCase):
    def test_range_is_inclusive_of_the_last_word(self):
        data = words(1, 2, 3, 4)
        self.assertEqual(checksums.sum16(data, 0, 4), 6)
        self.assertEqual(checksums.sum16(data, 2, 6), 9)

    def test_wraps_modulo_16_bits(self):
        self.assertEqual(checksums.sum16(words(0xFFFF, 2), 0, 2), 1)

    def test_rejects_odd_or_out_of_range(self):
        data = words(1, 2, 3)
        for start, end in ((1, 2), (0, 3), (0, 6), (4, 2)):
            with self.assertRaises(ValueError):
                checksums.sum16(data, start, end)

    def test_find_ends_contains_the_true_end(self):
        data = words(5, 7, 9, 11, 13)
        target = checksums.sum16(data, 0, 6)
        self.assertIn(6, checksums.find_sum_ends(data, 0, target))

    def test_find_starts_contains_the_true_start(self):
        data = words(5, 7, 9, 11, 13)
        target = checksums.sum16(data, 2, 8)
        self.assertIn(2, checksums.find_sum_starts(data, 8, target))

    def test_verify_stored_sum(self):
        data = words(1, 2, 3) + words(6)
        self.assertEqual(checksums.verify_stored_sum(data, 0, 4, 6), (True, 6, 6))
        self.assertFalse(checksums.verify_stored_sum(data, 0, 2, 6)[0])


class ImageDiffTests(unittest.TestCase):
    def test_finds_contiguous_ranges_and_merges_close_ones(self):
        a = bytes(20)
        b = bytearray(a)
        b[2:4] = b'\x01\x01'
        b[6] = 9
        self.assertEqual([(c.offset, c.length) for c in imagediff.diff_ranges(a, bytes(b))], [(2, 2), (6, 1)])
        self.assertEqual(
            [(c.offset, c.length) for c in imagediff.diff_ranges(a, bytes(b), merge_gap=3)], [(2, 5)]
        )

    def test_length_mismatch_is_an_error(self):
        with self.assertRaises(ValueError):
            imagediff.diff_ranges(b'ab', b'abc')

    def test_classify_files_changes_by_region(self):
        a, b = bytes(32), bytearray(32)
        b[4] = 1
        b[30] = 1
        grouped = imagediff.classify(imagediff.diff_ranges(a, bytes(b)), {'map': (0, 8)})
        self.assertEqual(list(grouped), ['map', '<unmapped>'])

    def test_locality_check_rejects_edits_outside_allowed_regions(self):
        a, b = bytes(32), bytearray(32)
        b[4:6] = b'\x01\x01'
        allowed = {'map': (0, 8)}
        self.assertEqual(len(imagediff.assert_only_within(a, bytes(b), allowed)), 1)
        b[7:10] = b'\x02\x02\x02'  # straddles the end of the allowed region
        with self.assertRaises(ValueError):
            imagediff.assert_only_within(a, bytes(b), allowed)

    def test_two_adjacent_allowed_regions_cover_a_spanning_change(self):
        a, b = bytes(16), bytearray(16)
        b[6:10] = b'\x01' * 4
        changes = imagediff.diff_ranges(a, bytes(b))
        self.assertEqual(imagediff.outside(changes, {'x': (0, 8), 'y': (8, 8)}), [])


class SweepTests(unittest.TestCase):
    def test_counts_cases_and_passes_when_model_agrees(self):
        result = sweep.sweep(
            {'a': range(4), 'b': (0, 1)}, lambda c: c['a'] ^ c['b'], lambda c: c['a'] ^ c['b']
        )
        self.assertEqual((result.cases, result.ok), (8, True))
        result.assert_ok()

    def test_a_disagreement_is_reported_with_the_case(self):
        result = sweep.sweep({'a': range(5)}, lambda c: c['a'] if c['a'] != 3 else -1, lambda c: c['a'])
        self.assertEqual(result.failure_count, 1)
        self.assertEqual(result.failures[0]['case'], {'a': 3})
        with self.assertRaises(AssertionError):
            result.assert_ok()

    def test_a_crash_is_a_failure_not_a_skip(self):
        def run(case):
            raise RuntimeError('boom')

        result = sweep.sweep({'a': (1,)}, run, lambda c: 0)
        self.assertEqual(result.failure_count, 1)
        self.assertIn('boom', result.failures[0]['error'])

    def test_where_skips_and_record_keeps_rows(self):
        result = sweep.sweep(
            {'a': range(6)},
            lambda c: c['a'] * 2,
            lambda c: c['a'] * 2,
            where=lambda c: c['a'] % 2 == 0,
            record=True,
        )
        self.assertEqual(result.cases, 3)
        self.assertEqual(result.rows[1], {'a': 2, 'result': 4})

    def test_stop_on_first(self):
        result = sweep.sweep({'a': range(10)}, lambda c: 1, lambda c: 0, stop_on_first=True)
        self.assertEqual((result.cases, result.failure_count), (1, 1))

    def test_subset_masks(self):
        self.assertEqual(sorted(sweep.subset_masks((1, 2, 16))), [0, 1, 2, 3, 16, 17, 18, 19])

    def test_probe_points_cover_ends_knots_and_midpoints(self):
        self.assertEqual(sweep.probe_points([10, 20, 40], low=0, high=100), [0, 10, 15, 20, 30, 40, 100])


class ProofTests(unittest.TestCase):
    def build(self, with_limit=True):
        builder = proof.ProofBuilder('demo.v1', sources={'image': b'abc'})
        builder.cases('lookups', 3)
        builder.cases('lookups', 2)
        if with_limit:
            builder.limit('Synthetic inputs only')
        return builder

    def test_a_proof_without_limits_is_refused(self):
        with self.assertRaises(ValueError):
            self.build(with_limit=False).finish(all_pass=True)

    def test_report_shape(self):
        report = self.build().finish(all_pass=True)
        self.assertEqual(report['cases'], {'lookups': 5})
        self.assertFalse(report['hardware_accessed'])
        self.assertEqual(len(report['sources']['image']), 64)

    def test_managed_keys_cannot_be_overwritten(self):
        with self.assertRaises(ValueError):
            self.build().set('all_pass', True)

    def test_check_detects_a_changed_result(self):
        report = self.build().finish(all_pass=True)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'PROOF.json'
            proof.write_proof(path, report)
            proof.check_proof(path, report)
            changed = dict(report, cases={'lookups': 6})
            with self.assertRaises(proof.ProofMismatch) as caught:
                proof.check_proof(path, changed)
            self.assertIn('cases', str(caught.exception))

    def test_stale_dependency_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'verify.py'
            script.write_text('print(1)\n')
            builder = self.build()
            builder.depends_on(script, base=tmp)
            report = builder.finish(all_pass=True)
            self.assertEqual(proof.stale_dependencies(report, tmp), [])
            script.write_text('print(2)\n')
            self.assertEqual(proof.stale_dependencies(report, tmp), ['verify.py'])

    def test_markdown_lists_limits(self):
        text = proof.render_markdown(self.build().finish(all_pass=True))
        self.assertIn('PASS', text)
        self.assertIn('Synthetic inputs only', text)


def synthetic_table_image():
    # padding, X axis (3 knots), Y axis (2 knots), 2 x 3 grid, padding
    return (
        words(0xAAAA, 0xBBBB)
        + words(6, 100, 200, 300)
        + words(4, 10, 20)
        + words(1000, 2000, 3000, 4000, 5000, 6000)
        + words(0xCCCC)
    )


class TableTests(unittest.TestCase):
    def test_axis_decoding_and_validation(self):
        image = synthetic_table_image()
        self.assertEqual(tables.read_axis(image, 4).knots, (100, 200, 300))
        with self.assertRaises(ValueError):
            tables.read_axis(image, 0)  # length word 0xAAAA is implausible
        with self.assertRaises(ValueError):
            tables.read_axis(words(4, 20, 10), 0)  # not increasing

    def test_find_tables_locates_the_synthetic_table(self):
        found = tables.find_tables(synthetic_table_image(), min_count=2)
        match = [t for t in found if t.x.offset == 4]
        self.assertEqual(len(match), 1)
        table = match[0]
        self.assertEqual((table.rows, table.cols, table.grid_offset), (2, 3, 4 + 8 + 6))
        self.assertEqual(table.cell(1, 2), 6000)

    def test_axes_stored_y_then_x_are_read_in_that_order(self):
        # Y axis (2 knots), X axis (3 knots), then a 2-row x 3-column grid
        image = words(4, 10, 20) + words(6, 100, 200, 300) + words(1, 2, 3, 4, 5, 6)
        both = tables.find_tables(image, min_count=2)
        yx = [t for t in both if (t.y.offset, t.x.offset) == (0, 6)]
        self.assertEqual(len(yx), 1)
        self.assertEqual((yx[0].rows, yx[0].cols, yx[0].cell(1, 2)), (2, 3, 6))
        self.assertEqual(
            [
                t
                for t in tables.find_tables(image, min_count=2, orders=('xy',))
                if t.x.offset == 0 and t.y.offset == 6
            ][0].cols,
            2,
        )
        with self.assertRaises(ValueError):
            tables.find_tables(image, orders=('zz',))

    def test_interpolation_matches_hand_calculation(self):
        table = tables.read_table(synthetic_table_image(), 4, 12, 18)
        self.assertEqual(tables.interpolate(table, 100, 10), 1000)
        self.assertEqual(tables.interpolate(table, 150, 10), 1500)
        self.assertEqual(tables.interpolate(table, 100, 15), 2500)
        self.assertEqual(tables.interpolate(table, 150, 15), 3000)

    def test_clamps_outside_the_axes(self):
        table = tables.read_table(synthetic_table_image(), 4, 12, 18)
        self.assertEqual(tables.interpolate(table, 0, 0), 1000)
        self.assertEqual(tables.interpolate(table, 65535, 65535), 6000)

    def test_lerp_truncates_toward_the_start_value(self):
        self.assertEqual(tables.lerp(5, 10, 1, 3), 6)
        self.assertEqual(tables.lerp(10, 5, 1, 3), 9)
        with self.assertRaises(ValueError):
            tables.lerp(0, 1, 1, 0)

    def test_one_dimensional_lookup(self):
        self.assertEqual(tables.interpolate_1d([0, 10, 20], [0, 100, 300], 15), 200)
        self.assertEqual(tables.interpolate_1d([0, 10, 20], [0, 100, 300], 99), 300)

    def test_csv_export_supports_signed_and_bias(self):
        image = words(4, 1, 2) + words(4, 1, 2) + words(0xFFFF, 0, 5, 6)
        csv_text = tables.read_table(image, 0, 6, 12).to_csv(signed=True, bias=10)
        self.assertEqual(csv_text.splitlines()[1], '1,9,10')

    def test_grid_must_fit(self):
        with self.assertRaises(ValueError):
            tables.read_table(synthetic_table_image(), 4, 12, 26)


if __name__ == '__main__':
    unittest.main()
