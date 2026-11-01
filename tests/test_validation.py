import unittest
from cm551_lab.validation import ActionLedger, obligations, verify_readback

class ReadbackTests(unittest.TestCase):
    def setUp(self):
        self.image = bytes(range(251)) * 7
        self.responses = [(r.offset, self.image[r.offset:r.offset+r.size]) for r in obligations(self.image)]
    def test_exact_reconstruction_with_partial_final_block(self):
        self.assertEqual(verify_readback(self.image, self.responses), self.image)
    def test_missing_and_duplicate_responses(self):
        for rows in (self.responses[:-1], self.responses + self.responses[-1:]):
            with self.assertRaises(ValueError): verify_readback(self.image, rows)
    def test_wrong_order(self):
        with self.assertRaises(ValueError): verify_readback(self.image, list(reversed(self.responses)))
    def test_mutation_and_truncation(self):
        for payload in (b'X' + self.responses[0][1][1:], self.responses[0][1][:-1]):
            rows = [(0, payload)] + self.responses[1:]
            with self.assertRaises(ValueError): verify_readback(self.image, rows)
    def test_invalid_block_geometry(self):
        for size in (0, -1, True, 1.5):
            with self.assertRaises(ValueError): obligations(self.image, size)

class CorrelationTests(unittest.TestCase):
    def test_child_numbers_can_repeat_but_parent_numbers_cannot(self):
        ledger = ActionLedger()
        a = ledger.issue('metadata', 1)
        self.assertEqual(ledger.submitted(a, 0), ('metadata', 1))
        b = ledger.issue('completion', 1)
        self.assertGreater(b, a)
        with self.assertRaises(ValueError): ledger.submitted(a, 0)
        with self.assertRaises(ValueError): ledger.submitted(b, 0)
    def test_failed_submission_latches(self):
        ledger = ActionLedger(); a = ledger.issue('readback', 1)
        with self.assertRaises(ValueError): ledger.submitted(a, 142)
        with self.assertRaises(ValueError): ledger.issue('readback', 2)
    def test_duplicate_submission(self):
        ledger = ActionLedger(); a = ledger.issue('readback', 1); ledger.submitted(a, 0)
        with self.assertRaises(ValueError): ledger.submitted(a, 0)
    def test_two_pending_operations_rejected(self):
        ledger = ActionLedger(); ledger.issue('readback', 1)
        with self.assertRaises(ValueError): ledger.issue('completion', 1)

if __name__ == '__main__': unittest.main()
