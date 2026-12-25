"""Run the offline CM551 examples or inspect local evidence with the analysis tools."""

import argparse
import json
import sys

from .comparison import CHART, REPORT, chart, load
from .validation import ActionLedger, obligations, verify_readback


def demo():
    image = bytes(range(256)) * 16
    requests = obligations(image)
    responses = [(r.offset, image[r.offset:r.offset + r.size]) for r in requests]
    verify_readback(image, responses)
    ledger = ActionLedger()
    old = ledger.issue("metadata", 1)
    ledger.submitted(old, 0)
    ledger.issue("completion", 1)
    try:
        ledger.submitted(old, 0)
    except ValueError:
        pass
    else:
        raise AssertionError("A stale callback was accepted")
    return {"bytes": len(image), "blocks": len(requests), "exact_reconstruction": True,
            "stale_callback_rejected": True, "hardware_access": False}


def main():
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        from .cli import main as cli_main

        raise SystemExit(cli_main())

    parser = argparse.ArgumentParser(
        description=__doc__,
        prog="python -m cm551_lab",
        epilog=(
            "Run python -m cm551_lab tool --list for the JSON interface, "
            "or python -m cm551_lab.cli --help for file analysis commands."
        ),
    )
    job = parser.add_mutually_exclusive_group(required=True)
    job.add_argument("--demo", action="store_true", help="run the synthetic readback and callback checks")
    job.add_argument("--pulses", action="store_true", help="audit six paired pulse placements and a synthetic observer")
    job.add_argument("--comparison", action="store_true", help="check the saved A/B counts and difference masks")
    parser.add_argument("--write-chart", action="store_true", help="regenerate the A/B SVG from the bundled report")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args()
    if args.write_chart and not args.comparison:
        parser.error("Use --write-chart with --comparison")
    if args.demo:
        result = demo()
    elif args.pulses:
        from . import pulses

        try:
            result = pulses.run()
        except (ValueError, OSError) as exc:
            parser.error(f"{exc}. See docs/PULSES.md for the expected inputs.")
    else:
        try:
            data, result = load()
            if args.write_chart:
                CHART.write_text(chart(data), encoding="utf-8", newline="\n")
                result["chart"] = "assets/" + CHART.name
        except (ValueError, OSError) as exc:
            parser.error(f"{exc}. Check research/{REPORT.name} and follow docs/COMPARISON.md.")
    if args.json:
        print(json.dumps(result, sort_keys=True))
    elif args.pulses:
        trials = result["saved_trials"]
        counts = trials["missed_ticks"]
        print(f"Saved pulse placements: {trials['placements']} with matched controls")
        print(f"Missed before: {len(counts['before'])} | after: {len(counts['after'])}")
        toy = result["synthetic"]
        print(f"Synthetic positive windows: {toy['positive']} of {toy['windows']}")
        print(f"Misses with latest sample: {toy['latest_only_misses']} | with latch: {toy['latch_misses']}")
    elif args.demo:
        print(f"Synthetic image: {result['bytes']} bytes\nReadback blocks: {result['blocks']}")
        print("Exact reconstruction: PASS\nStale callback rejection: PASS\nHardware access: none")
    else:
        print(f"Equal records: {result['equal']}, redacted: {result['excluded']}")
        print(f"Different records: {result['changed_same_length']} same length, {result['changed_length']} different lengths")
        print(f"Aligned tables: {result['aligned_maps']} of {result['map_records']}")
        for name, n in result["changed_cells"].items():
            rows = ", ".join(map(str, result["changed_rows_one_based"][name]))
            print(f"{name}: {n} different cells in row(s) {rows} (1-based)")
        if args.write_chart:
            print(result["chart"])


if __name__ == "__main__":
    main()
