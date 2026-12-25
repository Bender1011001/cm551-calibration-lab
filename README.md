# CM551 Calibration Lab

**Why did my truck’s timing command fall 7.03° in 206 milliseconds while the fuel command stayed flat?**

I recorded two drives in my 1999 Dodge Ram, then replayed the Cummins CM551 engine controller’s calculations offline. The Bosch VP44 pump received the same fuel word, 4,087, in all 28 messages. Inside the replay, the load used for timing kept rising after the fuel command reached its limit.

**[Replay the 28 messages](https://bender1011001.github.io/cm551-calibration-lab/)** · [One-page case study](docs/CM551-case-study.pdf) · [Method and data](replay/METHOD.md) · [Source](replay/) · [Test runs](https://github.com/Bender1011001/cm551-calibration-lab/actions/workflows/validate.yml)

[![Recorded timing fell 7.03 degrees. The simulated timing fell 6.82 degrees during the same 206 ms interval.](replay/assets/trace.png)](https://bender1011001.github.io/cm551-calibration-lab/#trace)

## Test the explanation

In the [interactive study](https://bender1011001.github.io/cm551-calibration-lab/#trace), choose **Hold correction fixed**. This switches to two simulations with the same constant speed and pedal input. Holding just the timing correction fixed removes the 585-count drop. That isolates one mechanism that could explain the recording. The actual pedal history and physical injection angle remain unknown.

| Check | Result | What you can repeat |
|---|---|---|
| Recorded event vs. replay | 7.03° vs. 6.82° drop. Mean absolute error was 0.27° over 28 packets. | [Recalculate the command words](replay/review.py) from the saved fields. |
| Second drive | With no margin, timing changed in 215 of 10,547 predicted holds. A 1 ms margin left 7,605 holds with zero contradictions, covering only 26.1% of eligible intervals. | [Fit the clock on the first drive](replay/cadence.py) and score the second. The second drive never reached the same fuel ceiling. |
| Interrupt arrival | Across 2,188 simulated arrival positions in two calls, instruction 591 separated the old and new timing words. | [Move the interrupt](https://bender1011001.github.io/cm551-calibration-lab/#interrupt) in the saved results or [run an independent synthetic program](replay/cores.py) on Unicorn and mc683xx. |

## Run it locally

From the repository root, use Python 3.13. These checks need only the standard library. Open `docs/index.html` to use the interactive report offline.

```sh
python replay/review.py --json
python replay/cadence.py --json
python -m cm551_lab --pulses
python -m cm551_lab --comparison
python -m cm551_lab --demo
python -m unittest discover -s tests
python -m unittest discover -s replay
```

The [desktop viewer](replay/FIRMWARE.md) runs a locally supplied, supported application on a CPU32 emulator. The [paired CPU example](replay/README.md#run-the-checks) works without controller files. Optional engine tests skip until their dependencies are installed.

## Tools from the investigation

- **[Offline toolkit](docs/TOOLKIT.md)** for CAN logs, table decoding, trace comparisons, test sweeps and evidence checks. The [14 JSON tools](docs/AGENTS.md) also run as a local MCP server.
- **[Catch a one-tick pulse](docs/PULSES.md)** that disappeared before the next callback. The original observer missed five of six placements. The revised observer caught all six. The example distinguishes an event the software forgot from one it never saw.
- **[Compare parameter sets](docs/COMPARISON.md)** to see how 665 record pairs reduce to 14 comparable tables. Two differ, both only in row four.
- **[Reject a stale response](docs/CASE_STUDY.md)** with a synthetic 4,096-byte readback and a delayed acknowledgment from an earlier stage. [Tests](tests/test_validation.py) cover missing, altered and out-of-order blocks.
- **[Evidence and limits](docs/VALIDATION.md)** distinguish public examples, local firmware experiments and earlier bench work. [Architecture](docs/ARCHITECTURE.md) · [Roadmap](docs/ROADMAP.md)

## Related Dodge projects

[VP44 Tune](https://github.com/Bender1011001/vp44tune) is the graphical editor. [CM551 I6Pull](https://github.com/Bender1011001/cm551-i6pull) covers parameter acquisition. [Quadzilla Adrenaline](https://github.com/Bender1011001/quadzilla-adrenaline-reversed) documents the aftermarket controller.

I directed this investigation, captured the drives and performed the bench work. AI tools helped with implementation, analysis and review. The project includes selected observations and derived time intervals. It excludes firmware, full vehicle logs, identifiers and tunes. The examples run offline and give no hardware qualification or operating limits. This independent project has no Cummins or Bosch affiliation.

[License](LICENSE) · [Provenance](NOTICE.md) · [Contributing](CONTRIBUTING.md)
