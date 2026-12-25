# 206 milliseconds inside a diesel ECM

**Why did the timing command fall 7.03° while every fuel command stayed the same?**

I recorded two drives in my 1999 Dodge Ram, traced the commands through the Cummins CM551 engine controller, and built an offline replay to test one explanation. The pump command can stop rising while the internal load used to calculate timing keeps climbing.

[Interactive replay](https://bender1011001.github.io/cm551-calibration-lab/) · [One-page PDF](../docs/CM551-case-study.pdf) · [Evidence and assumptions](METHOD.md) · [Trace audit](review.py) · [Clock analysis](cadence.py) · [Two-core demo](cores.py)

![Measured and simulated timing command changes during the 206 ms event](assets/trace.png)

## See it in a minute

[Open the study](https://bender1011001.github.io/cm551-calibration-lab/) or open `docs/index.html` in a local checkout. Download the 28 rows as CSV below the chart. The recorded, simulated and paired trials have distinct columns.

1. **Play the recording.** Follow the falling timing command while the fuel word stays at 4,087.
2. **Hold the correction fixed.** The paired control isolates one term in the timing calculation.
3. **Move the interrupt.** Cross instruction 591 and watch the simulated reader switch from the previous word to the new one.
4. **Change the margin.** On the drive home, tighter timing assumptions produce more predictions and more mistakes.

## Run a supplied application

Run the commands below from `replay/` in a checkout of [the full project](../README.md). If you have a CM551 binary, open the [firmware runner guide](FIRMWARE.md). The local desktop app recognizes two tested application layouts, J90268.04 and SW4. Choose a ROM, optionally add its separate NV configuration and compare pedal or pressure changes against a pinned baseline. The viewer executes the supplied code on CPU32 and plots the virtual pump commands. Sensors, timer events and pump feedback are modeled. Blank NV can substantially change the result.

~~~sh
python -m pip install --only-binary=:all: mc683xx==0.9.4
python firmware.py --gui
~~~

For a quick layout check without an emulator, run `python firmware.py --inspect --rom input.bin --json`. No private firmware is included.

## What the evidence says

| Question | Outcome | Evidence available here |
|---|---|---|
| Can a rising request account for the drop? | The replay fell 6.82° versus 7.03° recorded. Mean absolute error was 0.27° over 28 packets. | Recompute command arithmetic and error from [selected fields](data/trace.json). |
| Does the correction matter? | In a separate constant-speed pair the timing drop went from 585 to 0 counts when only the correction was held. | Compare both saved series. |
| Can the timing rule predict holds on a second drive? | 215 contradictions in 10,547 strict predictions. With a 1 ms margin, 0 in 7,605 predictions. | Refit on the first drive, then rescore the second from [derived intervals](data/cadence.json). |
| Should the processor emulator be replaced? | I kept Unicorn as the reference and added CPU32 for interrupt tests. | Run the synthetic comparison or supply a supported ROM to the CPU32 runner. |

The high-load event occurred on the first drive only. The replay used a synthetic pedal ramp chosen for that event. Physical injection angle, the actual pedal history and safe calibration limits remain unknown.

## Run the checks

From `replay/`, use Python 3.13. The trace, clock analysis and browser page need no third-party packages.

~~~sh
python review.py
python cadence.py
python -m unittest -v
~~~

Two tests skip when the optional emulators are absent. The [loader tests](test_firmware.py) use constructed headers and event fixtures. To run the paired CPU demo, use a virtual environment with binary wheels available for both dependencies.

~~~sh
python -m pip install --only-binary=:all: -r requirements.txt
python cores.py
python -m unittest -v
~~~

At request position 3, the reader samples **42** if interrupts are enabled. With the mask set it waits until position 5 and reads **93**. The writer finishes at 93 either way. The example compares paths, selected registers and memory, then checks both engines against a separate expected rule. Try `python cores.py --value 49` to see why comparing only output values can miss a difference in execution order.

Each script accepts `--help` and `--json`. Rebuild `../docs/index.html` with `python review.py --build`. The [tests](test_replay.py) check for drift in the data, clock history, interrupt summaries, rendered page and synthetic program.

## Scope and authorship

I directed the investigation, supplied the hardware context and captured the drives. AI tools assisted with implementation, analysis and review. The project uses [Unicorn](https://github.com/unicorn-engine/unicorn) and [mc683xx](https://github.com/charlieh0tel/mc683xx) as existing processor engines. The work here concerns their integration, the event model and validation.

This package contains derived observations, original example code and an offline report. It excludes controller firmware, complete vehicle logs, vehicle identifiers and hardware interfaces. Product names identify the systems studied. No manufacturer affiliation is implied.
