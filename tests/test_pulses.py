"""Checks for the saved observations, the synthetic model and the public entry point."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

from cm551_lab import pulses


class ObservationTests(unittest.TestCase):
    def test_independent_placements(self):
        results = pulses.summarize(pulses.read_trials())
        self.assertEqual(results["missed_ticks"], {"before": [0, 4, 6, 8, 10], "after": []})

    def test_control_cannot_be_silently_disabled(self):
        data = pulses.read_trials()
        data["cases"][0]["after"]["extra_at_callback"] = False
        with self.assertRaisesRegex(ValueError, "control"):
            pulses.summarize(data)

    def test_cannot_count_unseen_pulses_as_detected(self):
        data = pulses.read_trials()
        data["cases"][1]["after"]["observed"] = False
        with self.assertRaisesRegex(ValueError, "observation"):
            pulses.summarize(data)

    def test_missing_and_duplicate_cases(self):
        data = pulses.read_trials()
        data["cases"].pop()
        with self.assertRaisesRegex(ValueError, "Missing"):
            pulses.summarize(data)
        data["cases"].append(data["cases"][0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            pulses.summarize(data)

    def test_count_is_computed(self):
        data = pulses.read_trials()
        data["cases"][1]["after"]["extra_at_callback"] = True
        self.assertEqual(pulses.summarize(data)["missed_ticks"]["after"], [0])

    def test_distinguish_missing_samples_and_forgotten_samples(self):
        observed = [False, True, False, False]
        self.assertEqual(list(pulses.callbacks(observed)), [True])
        self.assertEqual(list(pulses.callbacks(observed, latch=False)), [False])
        self.assertEqual(list(pulses.callbacks([False, None, False, False])), [False])

    def test_clear_after_each_callback(self):
        self.assertEqual(list(pulses.callbacks([False, True, False, False], width=2)),
                         [True, False])

    def test_short_or_ambiguous_inputs(self):
        for seq, width in (([True], 2), ([1], 1), ([], 0), ([False], True)):
            with self.subTest(seq=seq, width=width):
                with self.assertRaises(ValueError):
                    list(pulses.callbacks(seq, width=width))

    def test_exhaustive(self):
        self.assertEqual(pulses.synthetic(), {
            "windows": 512, "positive": 480, "latest_only_misses": 224, "latch_misses": 0
        })


class PublicEntryTests(unittest.TestCase):
    def invoke(self, *args):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "cm551_lab", *args],
            cwd=Path(__file__).resolve().parents[1], text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_public_jobs(self):
        self.assertEqual(self.invoke("--pulses", "--json"), pulses.run())
        self.assertEqual(self.invoke("--comparison", "--json")["aligned_maps"], 14)
        self.assertTrue(self.invoke("--demo", "--json")["exact_reconstruction"])

    def test_tool_dispatch(self):
        names = {spec["name"] for spec in self.invoke("tool", "--list")}
        self.assertTrue({"batch", "canlog_summary", "json_select"} <= names)
