"""Agent tool layer and MCP server: envelope, sandbox, bounds, protocol."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from cm551_lab import agent, mcp_server

try:
    import unicorn  # noqa: F401

    HAVE_UNICORN = True
except ImportError:
    HAVE_UNICORN = False

REPO = Path(__file__).resolve().parents[1]


def words(*values):
    return b''.join(v.to_bytes(2, 'big') for v in values)


class AgentTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self._old = os.environ.get('CM551_ROOT')
        os.environ['CM551_ROOT'] = str(self.root)
        # X axis (3) | Y axis (2) | 2x3 grid | stored sum word
        self.image = words(6, 100, 200, 300) + words(4, 10, 20) + words(1, 2, 3, 4, 5, 6)
        (self.root / 'image.bin').write_bytes(self.image)

    def tearDown(self):
        if self._old is None:
            os.environ.pop('CM551_ROOT', None)
        else:
            os.environ['CM551_ROOT'] = self._old
        self.tmp.cleanup()


class SpecTests(unittest.TestCase):
    def test_every_spec_is_a_valid_tool_definition(self):
        for spec in agent.specs():
            self.assertTrue(spec['name'] and len(spec['description']) > 20, spec['name'])
            schema = spec['inputSchema']
            self.assertEqual(schema['type'], 'object')
            self.assertFalse(schema['additionalProperties'])
            self.assertTrue(set(schema['required']) <= set(schema['properties']), spec['name'])
            json.dumps(spec)  # serialisable

    def test_every_tool_states_its_limits(self):
        for tool in agent.TOOLS.values():
            self.assertTrue(tool.limits, tool.name)

    def test_only_one_tool_writes(self):
        self.assertEqual([t.name for t in agent.TOOLS.values() if t.writes], ['claims_pin'])
        for spec in agent.specs():
            self.assertEqual(spec['annotations']['readOnlyHint'], spec['name'] != 'claims_pin')


class EnvelopeTests(AgentTestCase):
    def test_success_envelope_carries_limits(self):
        out = agent.call('image_info', {'image_path': 'image.bin'})
        self.assertTrue(out['ok'])
        self.assertEqual(out['result']['size'], len(self.image))
        self.assertTrue(out['limits'])

    def test_errors_are_envelopes_with_hints_never_exceptions(self):
        cases = [
            ('nope', {}),
            ('image_info', {}),
            ('image_info', {'image_path': 'image.bin', 'extra': 1}),
            ('image_info', {'image_path': 'missing.bin'}),
            ('word_sum', {'image_path': 'image.bin', 'start': 1, 'end': 4}),
            ('word_sum', {'image_path': 'image.bin', 'start': 'banana', 'end': 4}),
            ('image_info', 'not an object'),
        ]
        for name, arguments in cases:
            out = agent.call(name, arguments)
            self.assertFalse(out['ok'], (name, arguments))
            self.assertTrue(out['error']['hint'], (name, arguments, out))

    def test_hints_name_the_next_step_for_the_tool_that_failed(self):
        bad_table = agent.call(
            'read_table', {'image_path': 'image.bin', 'x_axis': 2, 'y_axis': 8, 'grid': 14}
        )
        self.assertFalse(bad_table['ok'])
        self.assertIn('find_tables', bad_table['error']['hint'])
        odd = agent.call('word_sum', {'image_path': 'image.bin', 'start': 1, 'end': 4})
        self.assertIn('even', odd['error']['hint'])

    def test_unknown_tool_lists_the_available_ones(self):
        self.assertIn('image_info', agent.call('nope')['error']['hint'])

    def test_numbers_may_be_hex_strings(self):
        a = agent.call('word_sum', {'image_path': 'image.bin', 'start': 0, 'end': 4})
        b = agent.call('word_sum', {'image_path': 'image.bin', 'start': '0x0', 'end': '0x4'})
        self.assertEqual(a['result'], b['result'])
        self.assertEqual(a['result']['sum'], '0x132')  # 6 + 100 + 200

    def test_booleans_are_not_numbers(self):
        self.assertFalse(agent.call('word_sum', {'image_path': 'image.bin', 'start': True, 'end': 4})['ok'])


class SandboxTests(AgentTestCase):
    def test_paths_cannot_escape_the_root(self):
        outside = self.root.parent / 'secret.bin'
        outside.write_bytes(b'x' * 8)
        try:
            for path in ('../secret.bin', str(outside), 'sub/../../secret.bin'):
                out = agent.call('image_info', {'image_path': path})
                self.assertFalse(out['ok'], path)
                self.assertIn('outside', out['error']['message'])
        finally:
            outside.unlink()

    def test_claims_pin_writes_only_inside_the_root_and_never_overwrites(self):
        args = {'image_path': 'image.bin', 'output_path': 'claims.json', 'u16': [{'offset': 0, 'id': 'len'}]}
        self.assertTrue(agent.call('claims_pin', args)['ok'])
        again = agent.call('claims_pin', args)
        self.assertFalse(again['ok'])
        self.assertIn('never overwritten', again['error']['hint'])
        escape = agent.call('claims_pin', {**args, 'output_path': '../evil.json'})
        self.assertFalse(escape['ok'])
        self.assertFalse((self.root.parent / 'evil.json').exists())


class ToolBehaviourTests(AgentTestCase):
    def test_pin_then_check_then_detect_a_change(self):
        pin = agent.call(
            'claims_pin',
            {
                'image_path': 'image.bin',
                'output_path': 'claims.json',
                'sha256': [{'id': 'grid', 'offset': 0xE, 'length': 12}],
                'axis': [{'id': 'x', 'offset': 0}],
            },
        )
        self.assertEqual(pin['result']['claims'], 2)
        ok = agent.call('claims_check', {'manifest_path': 'claims.json', 'image_path': 'image.bin'})
        self.assertTrue(ok['result']['all_hold'])
        edited = bytearray(self.image)
        edited[0xF] ^= 1
        (self.root / 'edited.bin').write_bytes(bytes(edited))
        bad = agent.call('claims_check', {'manifest_path': 'claims.json', 'image_path': 'edited.bin'})
        self.assertTrue(bad['ok'])  # the tool worked; the claims did not hold
        self.assertFalse(bad['result']['all_hold'])
        self.assertIn('grid', [row[1] for row in bad['result']['failures']['rows']])

    def test_find_tables_is_bounded_and_flags_truncation(self):
        out = agent.call('find_tables', {'image_path': 'image.bin', 'limit': 1})
        self.assertTrue(out['ok'])
        self.assertEqual(len(out['result']['rows']), 1)
        self.assertEqual(out['result']['truncated'], out['result']['total'] > 1)
        self.assertIn('Candidates only', out['limits'][0])
        self.assertFalse(agent.call('find_tables', {'image_path': 'image.bin', 'limit': 10_000})['ok'])

    def test_read_table_with_lookup(self):
        out = agent.call(
            'read_table',
            {'image_path': 'image.bin', 'x_axis': 0, 'y_axis': 8, 'grid': '0xE', 'lookup': [150, 15]},
        )
        self.assertEqual(out['result']['lookup']['value'], 2)
        self.assertEqual(out['result']['cells_row_major'], [1, 2, 3, 4, 5, 6])

    def test_word_sum_find_target(self):
        out = agent.call('word_sum', {'image_path': 'image.bin', 'start': 0, 'find_target': 0x132})
        self.assertIn('0x4', out['result']['matching_ends']['items'])

    def test_diff_images_with_allowed_regions(self):
        edited = bytearray(self.image)
        edited[0xE:0x10] = b'\x00\x09'
        (self.root / 'b.bin').write_bytes(bytes(edited))
        args = {
            'a_path': 'image.bin',
            'b_path': 'b.bin',
            'allowed_regions': [{'name': 'grid', 'offset': 0xE, 'length': 12}],
        }
        self.assertTrue(agent.call('diff_images', args)['result']['all_within_allowed'])
        edited[0] ^= 1
        (self.root / 'b.bin').write_bytes(bytes(edited))
        out = agent.call('diff_images', args)['result']
        self.assertFalse(out['all_within_allowed'])
        self.assertEqual(out['outside_allowed']['rows'][0][0], '0x0')

    def test_canlog_summary_and_silences(self):
        (self.root / 'cap.log').write_text('(1.0) can0 100#00\n(1.1) can0 100#01\n(3.0) can0 100#02\n')
        out = agent.call('canlog_summary', {'path': 'cap.log', 'silences': [{'id': '0x100', 'seconds': 1}]})
        self.assertEqual(out['result']['frames'], 3)
        self.assertEqual(out['result']['silences']['0x100']['items'], [[1.1, 3.0]])

    def test_proof_check_reports_stated_limits(self):
        from cm551_lab.proof import ProofBuilder, write_proof

        builder = ProofBuilder('t.v1')
        builder.limit('Synthetic only')
        write_proof(self.root / 'PROOF.json', builder.finish(all_pass=True))
        out = agent.call('proof_check', {'path': 'PROOF.json'})['result']
        self.assertEqual((out['all_pass'], out['stated_limits']), (True, ['Synthetic only']))

    @unittest.skipUnless(HAVE_UNICORN, 'unicorn not installed')
    def test_emulate_runs_a_routine_and_reports_state(self):
        code = bytes.fromhex('3039 00800000 0640 0005 33c0 00800002 4e75'.replace(' ', ''))
        (self.root / 'code.bin').write_bytes(code)
        out = agent.call(
            'emulate',
            {
                'image_path': 'code.bin',
                'entry': 0,
                'stack_top': '0x800800',
                'stop_address': '0x300000',
                'ram': [{'base': '0x800000', 'size': '0x1000'}],
                'writes': [{'address': '0x800000', 'value': 7}],
                'read': [{'address': '0x800002', 'size': 2}],
                'watch_writes': [{'start': '0x800000', 'end': '0x800010'}],
            },
        )
        self.assertTrue(out['ok'], out)
        result = out['result']
        self.assertEqual(result['reads']['rows'][0][2], '000c')
        self.assertEqual(result['reason'], 'returned')
        self.assertEqual(result['watched_writes']['rows'][0][3], 12)
        self.assertIn('not modelled', ' '.join(out['limits']))

    @unittest.skipUnless(HAVE_UNICORN, 'unicorn not installed')
    def test_emulate_failure_is_actionable(self):
        (self.root / 'loop.bin').write_bytes(bytes.fromhex('60fe'))
        out = agent.call(
            'emulate',
            {
                'image_path': 'loop.bin',
                'entry': 0,
                'stack_top': '0x800800',
                'stop_address': '0x300000',
                'ram': [{'base': '0x800000', 'size': '0x1000'}],
                'max_instructions': 20,
            },
        )
        self.assertFalse(out['ok'])
        self.assertIn('return within', out['error']['message'])
        self.assertTrue(out['error']['hint'])


class McpTests(AgentTestCase):
    def rpc(self, method, params=None, id=1):
        message = {'jsonrpc': '2.0', 'id': id, 'method': method}
        if params is not None:
            message['params'] = params
        return mcp_server.handle(message)

    def test_initialize_negotiates_a_supported_version(self):
        out = self.rpc('initialize', {'protocolVersion': '2024-11-05'})['result']
        self.assertEqual(out['protocolVersion'], '2024-11-05')
        self.assertIn('tools', out['capabilities'])
        self.assertEqual(
            self.rpc('initialize', {'protocolVersion': '1999'})['result']['protocolVersion'],
            mcp_server.SUPPORTED_VERSIONS[0],
        )

    def test_notifications_get_no_reply(self):
        self.assertIsNone(mcp_server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'}))

    def test_tools_list_matches_the_registry(self):
        names = [t['name'] for t in self.rpc('tools/list')['result']['tools']]
        self.assertEqual(names, list(agent.TOOLS))

    def test_tool_call_wraps_the_envelope_and_mirrors_failure(self):
        good = self.rpc('tools/call', {'name': 'image_info', 'arguments': {'image_path': 'image.bin'}})[
            'result'
        ]
        self.assertFalse(good['isError'])
        self.assertTrue(json.loads(good['content'][0]['text'])['ok'])
        bad = self.rpc('tools/call', {'name': 'image_info', 'arguments': {'image_path': '../x'}})['result']
        self.assertTrue(bad['isError'])

    def test_protocol_errors(self):
        self.assertEqual(self.rpc('nonsense')['error']['code'], -32601)
        self.assertEqual(self.rpc('tools/call', {})['error']['code'], -32602)
        self.assertEqual(mcp_server.handle({'id': 1})['error']['code'], -32600)

    def test_real_stdio_round_trip(self):
        requests = [
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {
                'jsonrpc': '2.0',
                'id': 3,
                'method': 'tools/call',
                'params': {
                    'name': 'word_sum',
                    'arguments': {'image_path': 'image.bin', 'start': 0, 'end': 4},
                },
            },
        ]
        proc = subprocess.run(
            [sys.executable, '-m', 'cm551_lab.mcp_server', '--root', str(self.root)],
            input='\n'.join(json.dumps(r) for r in requests) + '\nnot json\n',
            capture_output=True,
            text=True,
            cwd=REPO,
            timeout=60,
        )
        replies = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([r.get('id') for r in replies], [1, 2, 3, None])  # no reply to the notification
        self.assertEqual(replies[3]['error']['code'], -32700)
        envelope = json.loads(replies[2]['result']['content'][0]['text'])
        self.assertEqual(envelope['result']['sum'], '0x132')


if __name__ == '__main__':
    unittest.main()
