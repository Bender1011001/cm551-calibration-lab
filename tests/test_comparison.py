"""Regression checks for the public aggregates and the README figure."""

import unittest
from xml.etree import ElementTree

from cm551_lab.comparison import CHART, chart, check, load


class SampleComparisonTests(unittest.TestCase):
    def setUp(self):
        self.data, self.summary = load()

    def test_published_pair(self):
        self.assertEqual(self.summary, {
            "equal": 535, "changed_same_length": 120, "changed_length": 10, "excluded": 2,
            "map_records": 29, "aligned_maps": 14,
            "changed_cells": {"5DFL00ZA": 11, "5DFL01ZA": 13},
            "changed_rows_one_based": {"5DFL00ZA": [4], "5DFL01ZA": [4]},
        })
        self.assertEqual(self.data["comparison_status"], {"aligned": 14, "unaligned": 1, "unavailable": 14})

    def test_chart_matches_bundled_masks(self):
        svg = CHART.read_text(encoding="utf-8")
        self.assertEqual(svg, chart(self.data), "Run python -m cm551_lab --comparison --write-chart")
        root = ElementTree.fromstring(svg)
        self.assertEqual(len(root.findall(".//{*}rect")), 2 * 4 * 18 + 3)
        self.assertEqual(len(root.findall(".//{*}path")), 11 + 13 + 1)

    def test_length_group_drift(self):
        self.data["files"]["groups"][0]["count"] += 1
        with self.assertRaisesRegex(ValueError, "Length groups"):
            check(self.data)

    def test_duplicate_group(self):
        groups = self.data["files"]["groups"]
        groups.append(groups[0])
        with self.assertRaisesRegex(ValueError, "Repeated length group"):
            check(self.data)

    def test_impossible_equality(self):
        group = next(g for g in self.data["files"]["groups"] if g["status"] == "equal")
        group["bytes_b"] += 1
        with self.assertRaisesRegex(ValueError, "same length"):
            check(self.data)

    def test_loader_reconciliation(self):
        self.data["editor"]["fields_per_capture"] += 1
        self.data["editor"]["equal"] += 1
        with self.assertRaisesRegex(ValueError, "loader"):
            check(self.data)

    def test_reject_unexpected_payload_and_boolean_count(self):
        group = self.data["files"]["groups"][0]
        group["extra"] = "unexpected"
        with self.assertRaisesRegex(ValueError, "Unexpected fields"):
            check(self.data)
        del group["extra"]
        group["count"] = True
        with self.assertRaisesRegex(ValueError, "Invalid count"):
            check(self.data)

    def test_missing_maps_not_equal(self):
        self.data["comparison_status"]["unavailable"] -= 1
        with self.assertRaisesRegex(ValueError, "map_records"):
            check(self.data)

    def test_malformed_masks_and_changed_count(self):
        mask = self.data["cell_masks"]["5DFL00ZA"]
        for bad in ("." * 17, "." * 17 + "?", "x" + "." * 17):
            with self.subTest(bad=bad):
                mask[0] = bad
                with self.assertRaisesRegex(ValueError, "5DFL00ZA"):
                    check(self.data)

    def test_row_positions_come_from_masks(self):
        mask = self.data["cell_masks"]["5DFL00ZA"]
        mask.reverse()
        summary = check(self.data)
        self.assertEqual(summary["changed_rows_one_based"]["5DFL00ZA"], [1])
        self.assertNotEqual(chart(self.data), CHART.read_text(encoding="utf-8"))
