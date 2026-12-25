"""Model Context Protocol server (stdio) exposing the analysis tools to any MCP-capable agent.

Run ``python -m cm551_lab.mcp_server --root DIR``. File arguments resolve inside DIR
(default: the current directory). Standard library only.

Protocol surface: ``initialize``, ``ping``, ``tools/list``, ``tools/call``, and the
``notifications/initialized`` notification. Tool results are the JSON envelope from
:mod:`cm551_lab.agent`, as text content; ``isError`` mirrors the envelope's ``ok``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import IO

from . import agent

SUPPORTED_VERSIONS = ('2025-06-18', '2025-03-26', '2024-11-05')
SERVER_INFO = {'name': 'cm551-calibration-lab', 'version': '0.1.0'}
INSTRUCTIONS = (
    'Offline analysis of firmware images and CAN captures; no tool touches hardware. '
    + agent.CONVENTIONS
    + ' find_tables returns candidates, not confirmed tables. Start with overview.'
)


def _result(request_id, result: dict) -> dict:
    return {'jsonrpc': '2.0', 'id': request_id, 'result': result}


def _error(request_id, code: int, message: str) -> dict:
    return {'jsonrpc': '2.0', 'id': request_id, 'error': {'code': code, 'message': message}}


def handle(message: dict) -> dict | None:
    """Answer one JSON-RPC message; ``None`` for notifications."""
    if not isinstance(message, dict) or message.get('jsonrpc') != '2.0' or 'method' not in message:
        return _error(message.get('id') if isinstance(message, dict) else None, -32600, 'Invalid request')
    method, request_id = message['method'], message.get('id')
    params = message.get('params') or {}
    if request_id is None:  # notification: no response, even for unknown methods
        return None
    if method == 'initialize':
        asked = params.get('protocolVersion')
        version = asked if asked in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0]
        return _result(
            request_id,
            {
                'protocolVersion': version,
                'capabilities': {'tools': {'listChanged': False}},
                'serverInfo': SERVER_INFO,
                'instructions': INSTRUCTIONS,
            },
        )
    if method == 'ping':
        return _result(request_id, {})
    if method == 'tools/list':
        return _result(request_id, {'tools': agent.specs()})
    if method == 'tools/call':
        name = params.get('name')
        if not isinstance(name, str):
            return _error(request_id, -32602, 'tools/call needs a tool name')
        envelope = agent.call(name, params.get('arguments'))
        return _result(
            request_id,
            {
                'content': [{'type': 'text', 'text': agent.dumps(envelope)}],
                'isError': not envelope['ok'],
            },
        )
    return _error(request_id, -32601, f'Method not found: {method}')


def serve(stdin: IO[str], stdout: IO[str]) -> None:
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            reply = handle(json.loads(line))
        except json.JSONDecodeError:
            reply = _error(None, -32700, 'Parse error')
        if reply is not None:
            stdout.write(json.dumps(reply) + '\n')
            stdout.flush()


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--root',
        default=os.environ.get('CM551_ROOT', '.'),
        help='directory that file arguments must stay inside',
    )
    args = parser.parse_args(argv)
    os.environ['CM551_ROOT'] = os.path.abspath(args.root)
    serve(sys.stdin, sys.stdout)


if __name__ == '__main__':
    main()
