"""Token-economy features: columnar output, compact JSON, save_to + json_select, overview, batch.

Every saving here must be lossless, so most tests prove that no information is lost.
"""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from cm551_lab import agent, claims


def words(*values):
    return b''.join(v.to_bytes(2, 'big') for v in values)


class EconomyCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self._old = os.environ.get('CM551_ROOT')
        os.environ['CM551_ROOT'] = str(self.root)
        # vector SP/PC | X axis (3) | Y axis (2) | 2x3 grid | erased tail
        self.image = (
            words(0x0081, 0x0000, 0x0000, 0x001E)
            + words(6, 100, 200, 300)
            + words(4, 10, 20)
            + words(1, 2, 3, 4, 5, 6)
            + b'\xff' * 32
        )
        (self.root / 'image.bin').write_bytes(self.image)

    def tearDown(self):
        if self._old is None:
            os.environ.pop('CM551_ROOT', None)
        else:
            os.environ['CM551_ROOT'] = self._old
        self.tmp.cleanup()


class CompactnessTests(EconomyCase):
    def test_compact_json_is_the_same_data_in_fewer_characters(self):
        out = agent.call('find_tables', {'image_path': 'image.bin'})
        self.assertEqual(json.loads(agent.dumps(out)), out)
        self.assertLess(len(agent.dumps(out)), len(json.dumps(out, indent=2)) * 0.75)

    def test_columnar_lists_carry_every_value_without_repeating_keys(self):
        out = agent.call('find_tables', {'image_path': 'image.bin'})['result']
        self.assertEqual(out['columns'], ['x_axis', 'x_count', 'y_axis', 'y_count', 'grid'])
        self.assertTrue(all(len(row) == len(out['columns']) for row in out['rows']))
        self.assertIn(['0x8', 3, '0x10', 2, '0x16'], out['rows'])
        self.assertNotIn('x_axis', agent.dumps(out['rows']))

    def test_tool_definitions_stay_within_a_budget(self):
        size = len(agent.dumps(agent.specs()))
        self.assertLess(size, 9_500, f'definitions grew to {size} characters')

    def test_conventions_replace_per_parameter_boilerplate(self):
        text = agent.dumps(agent.specs())
        self.assertNotIn('hex string such as', text)
        self.assertIn('hex string', agent.CONVENTIONS)


class SaveToTests(EconomyCase):
    def test_complete_result_goes_to_disk_and_only_the_head_comes_back(self):
        out = agent.call('find_tables', {'image_path': 'image.bin', 'save_to': 'tables.json', 'limit': 1})
        self.assertTrue(out['ok'], out)
        result = out['result']
        self.assertEqual(len(result['rows']), 1)
        self.assertTrue(result['truncated'])
        saved = json.loads((self.root / 'tables.json').read_text())
        self.assertEqual(len(saved['rows']), result['total'])
        self.assertGreater(result['total'], 1)
        raw = (self.root / 'tables.json').read_bytes()
        self.assertEqual(result['saved']['sha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(result['saved']['bytes'], len(raw))

    def test_the_saved_copy_is_not_capped_by_max_limit(self):
        many = b''.join(words(4, i * 2 + 1, i * 2 + 2) for i in range(300))
        (self.root / 'many.bin').write_bytes(many)
        plain = agent.call('find_tables', {'image_path': 'many.bin', 'limit': 5})['result']
        saved = agent.call('find_tables', {'image_path': 'many.bin', 'save_to': 'all.json'})['result']
        self.assertGreater(plain['total'], 5)
        self.assertEqual(len(json.loads((self.root / 'all.json').read_text())['rows']), saved['total'])
        self.assertEqual(saved['total'], plain['total'])

    def test_save_to_refuses_overwrites_escapes_and_non_json(self):
        args = {'image_path': 'image.bin', 'save_to': 'out.json'}
        self.assertTrue(agent.call('find_tables', args)['ok'])
        again = agent.call('find_tables', args)
        self.assertFalse(again['ok'])
        self.assertIn('never overwritten', again['error']['hint'])
        for bad in ('../x.json', 'plan.py', 'image.bin'):
            out = agent.call('find_tables', {'image_path': 'image.bin', 'save_to': bad})
            self.assertFalse(out['ok'], bad)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['image.bin', 'out.json'])

    def test_claims_pin_also_writes_json_only(self):
        out = agent.call(
            'claims_pin', {'image_path': 'image.bin', 'output_path': 'notes.txt', 'u16': [{'offset': 0}]}
        )
        self.assertFalse(out['ok'])
        self.assertIn('.json', out['error']['message'])

    def test_save_to_is_only_offered_where_results_can_be_large(self):
        offered = {name for name, tool in agent.TOOLS.items() if 'save_to' in tool.properties}
        self.assertEqual(offered, {'find_tables', 'diff_images', 'canlog_summary', 'emulate'})
        self.assertFalse(agent.call('image_info', {'image_path': 'image.bin', 'save_to': 'x.json'})['ok'])


class JsonSelectTests(EconomyCase):
    def write(self, name, document):
        path = self.root / name
        path.write_text(json.dumps(document))
        return path

    def test_exact_pointers_return_the_stored_values_and_bind_the_source_hash(self):
        path = self.write(
            'p.json', {'cases': 72, 'results': [{'cycles': [{'consumed': 8}, {'consumed': None}]}]}
        )
        out = agent.call('json_select', {'path': 'p.json', 'pointers': ['/cases', '/results/0/cycles/1']})
        self.assertEqual(
            out['result']['selection'], {'/cases': 72, '/results/0/cycles/1': {'consumed': None}}
        )
        self.assertEqual(out['result']['source_sha256'], hashlib.sha256(path.read_bytes()).hexdigest())

    def test_nulls_and_zeros_survive_selection(self):
        self.write('p.json', {'a': None, 'b': 0, 'c': [], 'd': ''})
        sel = agent.call('json_select', {'path': 'p.json', 'pointers': ['/a', '/b', '/c', '/d']})['result'][
            'selection'
        ]
        self.assertEqual(sel, {'/a': None, '/b': 0, '/c': [], '/d': ''})

    def test_digest_labels_what_it_omits(self):
        self.write('p.json', {'n': 3, 'rows': list(range(100)), 'blob': 'x' * 1000, 'meta': {'a': 1, 'b': 2}})
        out = agent.call('json_select', {'path': 'p.json'})['result']
        top = out['top_level']
        self.assertEqual(top['n'], 3)
        self.assertEqual(top['rows'], {'array': 100})
        self.assertEqual(top['blob'], {'string_chars': 1000, 'omitted': True})
        self.assertEqual(top['meta'], {'object_keys': ['a', 'b'], 'count': 2})
        self.assertIn('omitted, not validated', out['note'])

    def test_oversize_selection_is_refused_not_truncated(self):
        self.write('p.json', {'big': list(range(10_000))})
        out = agent.call('json_select', {'path': 'p.json', 'pointers': ['/big']})
        self.assertFalse(out['ok'])
        self.assertIn('narrower', out['error']['hint'])
        raised = agent.call('json_select', {'path': 'p.json', 'pointers': ['/big'], 'max_chars': 100_000})
        self.assertEqual(len(raised['result']['selection']['/big']), 10_000)

    def test_bad_pointers_say_what_is_available(self):
        self.write('p.json', {'alpha': [1, 2], 'beta': 1})
        missing = agent.call('json_select', {'path': 'p.json', 'pointers': ['/gamma']})
        self.assertIn('alpha', missing['error']['hint'])
        index = agent.call('json_select', {'path': 'p.json', 'pointers': ['/alpha/5']})
        self.assertIn('no index', index['error']['message'])
        self.assertFalse(agent.call('json_select', {'path': 'p.json', 'pointers': ['alpha']})['ok'])
        self.assertFalse(agent.call('json_select', {'path': 'p.json', 'pointers': ['/beta/x']})['ok'])

    def test_escaped_pointer_tokens(self):
        self.write('p.json', {'a/b': 1, 'c~d': 2})
        sel = agent.call('json_select', {'path': 'p.json', 'pointers': ['/a~1b', '/c~0d']})['result'][
            'selection'
        ]
        self.assertEqual(sel, {'/a~1b': 1, '/c~0d': 2})

    def test_round_trip_save_then_select(self):
        saved = agent.call('find_tables', {'image_path': 'image.bin', 'save_to': 'tables.json', 'limit': 1})[
            'result'
        ]
        picked = agent.call('json_select', {'path': 'tables.json', 'pointers': ['/rows/0']})['result']
        self.assertEqual(picked['selection']['/rows/0'], saved['rows'][0])
        self.assertEqual(picked['source_sha256'], saved['saved']['sha256'])


class OverviewTests(EconomyCase):
    def test_one_call_orientation(self):
        out = agent.call('overview', {'image_path': 'image.bin'})['result']
        self.assertEqual(out['size'], len(self.image))
        self.assertEqual((out['vector_0_sp'], out['vector_1_pc']), ('0x810000', '0x1E'))
        self.assertEqual(out['last_programmed_offset'], hex(len(self.image) - 33).upper().replace('0X', '0x'))
        self.assertAlmostEqual(out['erased_fraction'], 32 / len(self.image), places=3)
        self.assertGreaterEqual(out['candidate_axis_pairs'], 1)

    def test_with_a_manifest_it_reports_claims(self):
        manifest = claims.make_manifest(self.image, [claims.pin_axis(self.image, 8, id='x')])
        (self.root / 'm.json').write_text(json.dumps(manifest))
        good = agent.call('overview', {'image_path': 'image.bin', 'manifest_path': 'm.json'})['result'][
            'claims'
        ]
        self.assertTrue(good['all_hold'])
        edited = bytearray(self.image)
        edited[10] ^= 0xFF
        (self.root / 'edited.bin').write_bytes(bytes(edited))
        bad = agent.call('overview', {'image_path': 'edited.bin', 'manifest_path': 'm.json'})['result'][
            'claims'
        ]
        self.assertFalse(bad['all_hold'])
        self.assertTrue(bad['failed'])

    def test_an_all_erased_image_has_no_last_programmed_byte(self):
        (self.root / 'blank.bin').write_bytes(b'\xff' * 64)
        self.assertIsNone(
            agent.call('overview', {'image_path': 'blank.bin'})['result']['last_programmed_offset']
        )


class BatchTests(EconomyCase):
    def calls(self):
        return [
            {'tool': 'overview', 'arguments': {'image_path': 'image.bin'}},
            {'tool': 'word_sum', 'arguments': {'image_path': 'image.bin', 'start': 0, 'end': 4}},
            {'tool': 'word_sum', 'arguments': {'image_path': 'image.bin', 'start': 0, 'end': 6}},
        ]

    def test_results_match_individual_calls(self):
        out = agent.call('batch', {'calls': self.calls()})['result']
        for item, got in zip(self.calls(), out['results']):
            single = agent.call(item['tool'], item['arguments'])
            self.assertEqual(got['result'], single['result'])
            self.assertNotIn('limits', got)

    def test_limits_are_stated_once_per_tool_not_once_per_call(self):
        out = agent.call('batch', {'calls': self.calls()})['result']
        self.assertEqual(sorted(out['limits']), ['overview', 'word_sum'])
        self.assertEqual(out['limits']['word_sum'], list(agent.TOOLS['word_sum'].limits))

    def test_a_failed_call_does_not_hide_the_others_unless_asked(self):
        calls = [
            self.calls()[0],
            {'tool': 'word_sum', 'arguments': {'image_path': 'image.bin', 'start': 1, 'end': 4}},
            self.calls()[1],
        ]
        out = agent.call('batch', {'calls': calls})['result']
        self.assertEqual([r['ok'] for r in out['results']], [True, False, True])
        self.assertTrue(out['results'][1]['error']['hint'])
        stopped = agent.call('batch', {'calls': calls, 'stop_on_error': True})['result']
        self.assertEqual(len(stopped['results']), 2)
        self.assertTrue(stopped['stopped_early'])

    def test_bounds_and_no_nesting(self):
        self.assertFalse(agent.call('batch', {'calls': []})['ok'])
        self.assertFalse(agent.call('batch', {'calls': self.calls() * 4})['ok'])
        nested = agent.call('batch', {'calls': [{'tool': 'batch', 'arguments': {'calls': self.calls()}}]})
        self.assertFalse(nested['ok'])

    def test_a_malformed_item_is_an_error_result_not_a_crash(self):
        out = agent.call('batch', {'calls': [{'arguments': {}}, 'nope']})['result']
        self.assertEqual([r['ok'] for r in out['results']], [False, False])


if __name__ == '__main__':
    unittest.main()
