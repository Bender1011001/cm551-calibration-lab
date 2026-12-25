"""Standard proof reports for offline verification runs.

Every verification script ends the same way: record that it passed, over how
many cases, against which inputs, and what it does *not* establish. This module
makes that one routine, and refuses a proof that states no limits.

A proof is plain JSON. ``check_proof`` regenerates-and-compares (the ``--check``
mode), and ``stale_dependencies`` reports files that changed since the proof was
written.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


class ProofBuilder:
    """Accumulate a proof report.

    >>> proof = ProofBuilder('example.v1', sources={'image': b'abc'})
    >>> proof.cases('lookups', 12)
    >>> proof.limit('Synthetic inputs only')
    >>> report = proof.finish(all_pass=True)
    """

    def __init__(
        self,
        format: str,
        *,
        sources: Mapping[str, bytes | str] | None = None,
        hardware_accessed: bool = False,
    ):
        if not format or not isinstance(format, str):
            raise ValueError('A format identifier is required')
        self._report: dict[str, Any] = {'format': format, 'hardware_accessed': bool(hardware_accessed)}
        self._sources: dict[str, str] = {}
        self._dependencies: dict[str, str] = {}
        self._cases: dict[str, int] = {}
        self._limits: list[str] = []
        for name, value in (sources or {}).items():
            self.source(name, value)

    def source(self, name: str, data_or_hash: bytes | str) -> None:
        """Bind an input by hash. Bytes are hashed; a 64-hex string is taken as given."""
        if isinstance(data_or_hash, bytes):
            self._sources[name] = sha256_bytes(data_or_hash)
        elif isinstance(data_or_hash, str) and len(data_or_hash) == 64:
            int(data_or_hash, 16)
            self._sources[name] = data_or_hash.lower()
        else:
            raise ValueError('A source is bytes or a SHA-256 hex digest')

    def depends_on(self, path: str | Path, *, base: str | Path | None = None) -> None:
        """Record a script or data file this result depends on, keyed relative to ``base``."""
        path = Path(path)
        key = str(path.relative_to(base)) if base else path.name
        self._dependencies[key.replace('\\', '/')] = sha256_file(path)

    def cases(self, name: str, count: int) -> None:
        if type(count) is not int or count < 0:
            raise ValueError('A case count is a non-negative integer')
        self._cases[name] = self._cases.get(name, 0) + count

    def limit(self, text: str) -> None:
        if not text.strip():
            raise ValueError('A limit must say something')
        self._limits.append(text.strip())

    def set(self, key: str, value: Any) -> None:
        if key in ('format', 'all_pass', 'sources', 'dependencies', 'cases', 'limits'):
            raise ValueError(f'{key!r} is managed by the builder')
        self._report[key] = value

    def finish(self, *, all_pass: bool) -> dict[str, Any]:
        if not self._limits:
            raise ValueError('A proof must state what it does not establish (call limit())')
        report = dict(self._report)
        report['all_pass'] = bool(all_pass)
        report['sources'] = dict(sorted(self._sources.items()))
        report['dependencies'] = dict(sorted(self._dependencies.items()))
        report['cases'] = dict(sorted(self._cases.items()))
        report['limits'] = list(self._limits)
        return report


def dumps(report: Mapping[str, Any]) -> str:
    """Canonical text form: 2-space indent, sorted keys, trailing newline."""
    return json.dumps(report, indent=2, sort_keys=True) + '\n'


def write_proof(path: str | Path, report: Mapping[str, Any]) -> None:
    Path(path).write_text(dumps(report), encoding='utf-8')


class ProofMismatch(AssertionError):
    pass


def check_proof(path: str | Path, report: Mapping[str, Any]) -> None:
    """Raise ``ProofMismatch`` unless the stored proof equals a fresh ``report``."""
    stored = json.loads(Path(path).read_text(encoding='utf-8'))
    fresh = json.loads(dumps(report))
    if stored == fresh:
        return
    keys = sorted(k for k in set(stored) | set(fresh) if stored.get(k) != fresh.get(k))
    raise ProofMismatch(f'Stored proof differs in: {", ".join(keys)}')


def stale_dependencies(report: Mapping[str, Any], base: str | Path) -> list[str]:
    """Dependencies whose file is missing or whose hash no longer matches."""
    stale = []
    for relative, expected in report.get('dependencies', {}).items():
        target = Path(base) / relative
        if not target.is_file() or sha256_file(target) != expected:
            stale.append(relative)
    return stale


def render_markdown(report: Mapping[str, Any]) -> str:
    """A short human-readable summary of a proof."""
    lines = [
        f'# {report.get("format", "proof")}',
        '',
        f'**Result:** {"PASS" if report.get("all_pass") else "FAIL"}  ',
        f'**Hardware accessed:** {"yes" if report.get("hardware_accessed") else "no"}',
        '',
    ]
    if report.get('cases'):
        lines += ['## Cases', ''] + [f'- {name}: {count}' for name, count in report['cases'].items()] + ['']
    if report.get('sources'):
        lines += (
            ['## Bound inputs', '']
            + [f'- {name}: `{digest}`' for name, digest in report['sources'].items()]
            + ['']
        )
    lines += ['## Does not establish', ''] + [f'- {text}' for text in report.get('limits', [])]
    return '\n'.join(lines) + '\n'
