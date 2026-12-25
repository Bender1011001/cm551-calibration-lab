"""Run with python -m unittest -v from the project folder."""
import importlib.util
import json
import unittest
from unittest.mock import patch
from dataclasses import replace

import cadence
import cores
import review


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.trace = review.read_data()

    def test_observation_and_replay(self):
        report = review.audit(self.trace)
        self.assertEqual(report["different_selection_ages"], 6)
        self.assertEqual(report["recorded_drop_deg"], 7.03125)
        self.assertEqual(report["replay_drop_deg"], 6.8203125)
        self.assertAlmostEqual(report["mean_absolute_error_deg"], 0.266183)
        self.assertEqual(report["paired_control_drop_counts"], [585, 0])

    def test_reject_wrong_fuel(self):
        self.trace["packets"][10]["fuel"] -= 1
        with self.assertRaisesRegex(ValueError, "fuel plateau"):
            review.audit(self.trace)

    def test_reject_drift_in_intervention(self):
        self.trace["packets"][4]["held_correction"] += 1
        with self.assertRaisesRegex(ValueError, "Correction drift"):
            review.audit(self.trace)

    def test_detect_one_count_change(self):
        self.trace["packets"][9]["simulated"] += 1
        with self.assertRaisesRegex(ValueError, "simulated arithmetic"):
            review.audit(self.trace)

    def test_interrupt_must_match_trace(self):
        self.trace["arrivals"][0]["old"] += 3
        with self.assertRaisesRegex(ValueError, "Simulated interrupt"):
            review.audit(self.trace)

    def test_page_is_exactly_rebuildable(self):
        page = review.PAGE.read_text(encoding="utf-8")
        self.assertEqual(page, review.render(self.trace))
        self.assertNotIn("@@TRACE@@", page)


class CadenceTests(unittest.TestCase):
    def test_reproduce_second_drive(self):
        report = cadence.run()
        self.assertEqual(report["fit_hz"], 50.131351)
        self.assertEqual(report["missed_packet_numbers"], [7])
        self.assertEqual(report["return"]["by_margin_ms"]["0.5"],
                         {"holds": 9095, "contradictions": 14})
        self.assertEqual(report["nominal_control"]["by_margin_ms"]["1"],
                         {"holds": 7646, "contradictions": 2145})

    def test_no_current_or_future_changes_in_prediction(self):
        prefix = [-8, -9, -12, -7]
        def first(suffix):
            return next(cadence.predictions(prefix + suffix, 19.95, history=4))
        a = first([-9, 13, 7])
        b = first([9, -13, -7])
        self.assertEqual(a[:2], b[:2])
        self.assertNotEqual(a[2], b[2])

    def test_gaps_require_fresh_history(self):
        sequence = [-10, -10, 9, 0, 9, -10, 8, -10, 10]
        scores = cadence.predictions(sequence, 19.95, history=2)
        self.assertEqual([i for i, _, _ in scores], [2, 8])

    def test_no_event_leakage(self):
        with self.assertRaisesRegex(ValueError, "leaks"):
            cadence.predict_groups([0, 10], [-4] * 511 + [1], 20.0)

    def test_wider_margin_only_removes_hold_claims(self):
        values = cadence.intervals()["return_intervals"]
        for _, flags, _ in cadence.predictions(values, 19.9475973):
            self.assertGreaterEqual(flags[0], flags[1])
            self.assertGreaterEqual(flags[1], flags[2])


class CoreContractTests(unittest.TestCase):
    def test_reject_invalid_inputs(self):
        for value in (7, 32768):
            with self.assertRaises(ValueError):
                cores.assemble(value, False)
        with self.assertRaises(ValueError):
            cores.compare(100, False, 7)

    def test_catch_divergence_even_if_output_matches(self):
        state = cores.Outcome(0, 42, 93, (1, 2), (4,), b"fixture")
        with patch.object(cores, "run_cpu32", return_value=state), \
                patch.object(cores, "run_unicorn", return_value=replace(state, memory=b"changed")):
            with self.assertRaisesRegex(RuntimeError, "mismatch in memory"):
                cores.compare(100, False, 0)


@unittest.skipUnless(importlib.util.find_spec("mc683xx") and importlib.util.find_spec("unicorn"),
                     "Install requirements.txt to run both emulators")
class PairedCoreTests(unittest.TestCase):
    def test_mask_holds_the_pending_reader(self):
        runs = cores.demo()["cases"]
        saved = json.loads((review.ROOT / "data" / "synthetic.json").read_bytes())
        self.assertEqual(runs, saved["cases"])
        self.assertEqual(runs["open"][3], dict(request=3, served=3, sampled=42, final=93))
        self.assertEqual(runs["masked"][3], dict(request=3, served=5, sampled=93, final=93))

    def test_boundaries_and_equal_old_and_new(self):
        for value in (8, 49, 32767):
            with self.subTest(value=value):
                runs = cores.demo(value)["cases"]
                for label in ("open", "masked"):
                    self.assertEqual(runs[label][0]["sampled"], 42)
                    self.assertEqual(runs[label][6]["sampled"], value - 7)


if __name__ == "__main__":
    unittest.main()
