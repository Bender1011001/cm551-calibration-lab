"""Exact readback and unique action IDs; no vehicle I/O or firmware included."""
from dataclasses import dataclass
import hashlib

@dataclass(frozen=True)
class Readback:
    offset: int
    size: int
    sha256: str

def obligations(image: bytes, block_size: int = 256) -> tuple[Readback, ...]:
    if not isinstance(image, bytes) or not image:
        raise ValueError('A nonempty immutable image is required')
    if type(block_size) is not int or block_size <= 0:
        raise ValueError('A positive integer block size is required')
    return tuple(Readback(i, len(image[i:i+block_size]), hashlib.sha256(image[i:i+block_size]).hexdigest())
                 for i in range(0, len(image), block_size))

def verify_readback(expected: bytes, responses: list[tuple[int, bytes]], block_size: int = 256) -> bytes:
    required = obligations(expected, block_size)
    if len(responses) != len(required):
        raise ValueError('Missing or extra readback responses')
    observed = bytearray()
    for request, (address, payload) in zip(required, responses):
        if type(address) is not int or address != request.offset or not isinstance(payload, bytes):
            raise ValueError('Wrong address, ordering, or payload type')
        if len(payload) != request.size or hashlib.sha256(payload).hexdigest() != request.sha256:
            raise ValueError('Readback does not match the intended bytes')
        observed.extend(payload)
    if bytes(observed) != expected:
        raise ValueError('Full-image comparison failed')
    return bytes(observed)

class ActionLedger:
    """One pending operation; parent IDs survive child-stage numbering resets.

    Successful local submission is not a remote ACK or durable operation.
    A rejected callback permanently fails this ledger.
    """
    def __init__(self):
        self._number = 0
        self._pending = None
        self.failed = False

    def issue(self, stage: str, child_number: int) -> int:
        if self.failed or self._pending is not None:
            self.failed = True
            raise ValueError('Ledger failed or another action is pending')
        if not isinstance(stage, str) or not stage.strip() or type(child_number) is not int or child_number < 1:
            self.failed = True
            raise ValueError('Explicit stage and positive child action ID required')
        self._number += 1
        self._pending = (self._number, stage, child_number)
        return self._number

    def submitted(self, parent_number: int, return_code: int) -> tuple[str, int]:
        if (self.failed or self._pending is None or type(parent_number) is not int
                or parent_number != self._pending[0] or type(return_code) is not int or return_code != 0):
            self.failed = True
            raise ValueError('Stale, duplicate, mismatched, or failed submission')
        _, stage, child = self._pending
        self._pending = None
        return stage, child
