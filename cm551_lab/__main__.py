"""Run deterministic synthetic examples without accessing external devices."""
import argparse
from .validation import ActionLedger, obligations, verify_readback

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true', required=True)
    parser.parse_args()
    image = bytes(range(256)) * 16
    requests = obligations(image)
    responses = [(r.offset, image[r.offset:r.offset+r.size]) for r in requests]
    verify_readback(image, responses)
    ledger = ActionLedger()
    old = ledger.issue('metadata', 1)
    ledger.submitted(old, 0)
    ledger.issue('completion', 1)
    try:
        ledger.submitted(old, 0)
    except ValueError:
        pass
    else:
        raise AssertionError('A stale callback was accepted')
    print(f'Synthetic image: {len(image)} bytes\nReadback blocks: {len(requests)}')
    print('Exact reconstruction: PASS\nStale callback rejection: PASS\nHardware access: none')

if __name__ == '__main__':
    main()
