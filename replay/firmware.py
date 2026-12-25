"""Run a CM551 application offline with a local ROM and a modeled environment."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from cm551 import Controller, RECEIVE_TICKS
from rom_profile import ROM_SIZE, NV_SIZE, ModelError, check, inspect_rom, read_local


def execute(rom: bytes, nv: bytes | None = None, pedal=655, pressure=460, *, feedback=None):
    """Start a fresh machine. Feedback can be supplied by a local regression fixture."""
    check(all(type(v) is int and 0 <= v <= 1023 for v in (pedal, pressure)),
          "Use pedal and pressure counts between 0 and 1023.")
    guest = Controller(rom, nv)
    try:
        boot = guest.startup()
        warm = guest.condition()
        start = len(guest.rows)
        stats = guest.scenario(pedal, pressure, feedback=feedback)
        series = guest.rows[start:]
        check([r["tick"] for r in series] == list(RECEIVE_TICKS), "Unexpected sample sequence.")
        stats["total_instructions"] = guest.m.instructions
        return {
            "schema": "cm551-run/1",
            "inspection": guest.info,
            "startup": boot,
            "scenario": dict(pedal_end=pedal, pressure=pressure, pedal_start=397,
                             ramp_after_tick=361, warmup_ticks=warm["ticks"],
                             feedback="modeled" if feedback is None else "local pairs",
                             clock="modeled", units="raw counts"),
            "execution": stats,
            "samples": series,
            "limits": ["Application entry, modeled peripherals and interrupt schedule.",
                       "Calibration and NV pairing are unverified. Counts describe simulated commands only."],
        }
    finally:
        guest.close()


def summary(result):
    b, c, q = (result[k] for k in ("startup", "execution", "scenario"))
    print(result["inspection"]["label"], "| offline CPU32")
    print(f"Application {b['entry']} to wait {b['wait']} in {b['instructions']:,} instructions")
    print(f"Configuration {b['config_mode']} | {b['installed_config_bytes']:,} bytes installed")
    print(f"Scheduler {b['scheduler_slots']} slots | {c['ticks']} ticks | {c['returns']:,} interrupt returns")
    print(f"Virtual mailbox {c['submitted']}/{c['messages']} submissions including warmup")
    print(f"Pedal {q['pedal_start']} to {q['pedal_end']} | pressure {q['pressure']} | feedback {q['feedback']}")
    rows = result["samples"]
    print(f"{len(rows)} samples after warmup | {sum(r['submitted'] for r in rows)} fresh commands")
    print("Raw word          first     last      min      max")
    for key in ("fuel", "timing", "selected_load"):
        values = [r[key] for r in rows if r[key] is not None]
        if values:
            print(f"{key:<15}{values[0]:>8}{values[-1]:>9}{min(values):>9}{max(values):>9}")
        else:
            print(f"{key:<15}no command")
    print(" ".join(result["limits"]))


def count(value):
    try:
        n = int(value)
    except ValueError:
        n = -1
    if not 0 <= n <= 1023:
        raise argparse.ArgumentTypeError("use an integer from 0 through 1023")
    return n


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, help="raw 262,144-byte binary")
    parser.add_argument("--nv", type=Path, help="optional 4,096-byte configuration, default synthetic zeros")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--gui", action="store_true", help="open the local desktop viewer, also the default with no arguments")
    mode.add_argument("--inspect", action="store_true", help="identify the code layout without running it")
    parser.add_argument("--pedal", type=count, default=655, help="final pedal ADC count, default 655")
    parser.add_argument("--pressure", type=count, default=460, help="pressure ADC count after warmup, default 460")
    parser.add_argument("--json", action="store_true", help="print the complete report with raw samples")
    args = parser.parse_args(argv)
    try:
        if args.gui or not (sys.argv[1:] if argv is None else argv):
            check(not args.json, "Use --rom and --json without --gui for a machine-readable run.")
            try:
                from desktop import launch
            except ImportError as e:
                raise ModelError("Install Python with Tk support or run with --rom FILE.") from e
            return launch(args.rom, args.nv, args.pedal, args.pressure)
        check(args.rom is not None, "Supply --rom FILE or open the picker with --gui.")
        rom = read_local(args.rom, ROM_SIZE, "ROM")
        if args.inspect:
            check(args.nv is None, "Inspection reads only the ROM. Remove --nv to inspect.")
            info = inspect_rom(rom)
            report = info.report()
            if args.json:
                print(json.dumps(report))
            else:
                print(report.get("label", "Unsupported application"))
                print(info.reason)
                print(f"Entry {report['entry']} | calibration boundary {report['calibration_start']}")
                if "application_sha256" in report:
                    print(f"Application SHA-256 {report['application_sha256']}")
            return 0 if info.profile else 2
        data = read_local(args.nv, NV_SIZE, "configuration") if args.nv else None
        result = execute(rom, data, args.pedal, args.pressure)
        if args.json:
            print(json.dumps(result, separators=(",", ":")))
        else:
            summary(result)
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}))
        else:
            print(f"Cannot continue. {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
