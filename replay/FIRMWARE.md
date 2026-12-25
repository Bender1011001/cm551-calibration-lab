# Run your own CM551 firmware

[Project](README.md) · [File checks and profiles](rom_profile.py) · [Controller model](cm551.py) · [Tests](test_firmware.py)

The mc683xx CPU32 emulator runs the supplied application. Modeled sensor, timer and pump events drive the code. All command writes stay in virtual memory.

## Try a controlled experiment

Run from `replay/` with Python 3.13, Tk and a compatible mc683xx wheel.

~~~sh
python -m pip install --only-binary=:all: mc683xx==0.9.4
python firmware.py --gui
~~~

1. Choose a 262,144-byte raw ROM. The selector recognizes the tested J90268.04 and SW4 application layouts. Select **Add NV** if you have the matching 4,096-byte configuration dump. A new ROM clears the old configuration.
2. Set pressure to 460. Choose **Hold 397**, **Run firmware**, then **Pin as baseline**.
3. Choose **Ramp to 655** and run again. The dashed trace is your baseline. Each row uses one scale for both runs. Deltas equal the current value minus the pinned value at the same tick.
4. Move across the plot or click it and use the arrow keys. Watch whether load continues to increase when fuel stays flat. Different files can give different answers.
5. **Save run** writes only the current result to a new JSON file. The short ID on screen comes from the input files and is omitted from saved results. Keep your own record of the pair you used. Treat outputs as private derived data.

**A ROM alone can run.** Without NV the model supplies zeros. In the tested factory example the final fuel word was 1,807 with its configuration and 3,123 with zeros. Both runs reached the scheduler. The model cannot prove that a supplied NV file belongs to a given ROM.

## Scripted use

~~~sh
python firmware.py --inspect --rom input.bin --json
python firmware.py --rom input.bin
python firmware.py --rom input.bin --nv config.bin --pedal 655 --pressure 460 --json
~~~

Inspection uses the standard library. An unsupported file returns status 2. If its header is readable, inspection reports the proposed entry, region boundary, checksum status and application digest. Keep that report for investigation. There is no force option. Selecting a profile from a filename or a similar model number would hide incompatibilities.

The JSON result uses schema **cm551-run/1**. The CLI writes to stdout. Avoid redirecting to an input path. A run has five main sections.

| Field | Meaning |
|---|---|
| inspection | Header fields, application fingerprint and selected code layout |
| startup | Configuration source and length, application entry, first wait, interrupt handlers, scheduler slot count and path digest |
| scenario | Synthetic input counts, clock and feedback source |
| execution | Counts and path digest across both phases, plus total instructions including startup |
| samples | 83 post-warmup observations at receive events. Missing commands remain null. |

Pressure and pedal are raw 10-bit ADC counts. The two modeled pressure inputs receive the same value. The slider range describes the encoding. It says nothing about physical sensor range or safe operation. Fuel, signed timing and speed are command words. Load and converted fuel are internal observations. Mode is an internal code. The app cannot measure physical injection angle, delivered fuel or engine response.

## How a file becomes a running controller

| Step | Learned from this run | Supplied by the project |
|---|---|---|
| Identify | Read entry and calibration boundary. Check word sum and region hashes. | File format, known startup fingerprint and two application profiles |
| Initialize | Execute the application. Read its configuration request and verify installed bytes. | Memory map, initial stack, port replies and optional NV contents |
| Dispatch | Read the installed vector base, three interrupt destinations and 40 scheduler slots. Check phase and return frames. | Known handler expectations, timer widths, interrupt priorities and schedule |
| Observe | Compare the staged command to the firmware's fresh mailbox writes. | Sensor fixtures, feedback model, output field locations and units |

Each profile has 25 fields, including three identity fields and two groups of three addresses. The CPU core is an external dependency. The explicit CM551 register behavior, address bindings, synthetic environment and checks are project work. The control laws come from your file.

The startup fingerprint covers bytes 0 through 0x3fff. The second fingerprint covers the full region from 0x8000 up to the calibration boundary. Data elsewhere can differ, including between two tested SW4 captures. These checks establish a known application layout only. The runner does not certify calibration integrity, approve an edit or emulate the bootloader. It starts at the application entry with a prepared stack. Each run has a fresh machine, read-only ROM, bounded execution and checked interrupt returns.

## What was verified

The public scenario runs 320 conditioning ticks, followed by 127 test ticks. Pedal starts at 397 in the test window and moves toward the selected endpoint after tick 361. The viewer uses modeled pump feedback. The private cross-check used the original 83 feedback pairs at the same positions. With the saved SW4 ROM and NV, that cross-check matched the earlier instruction-path and mailbox digests over 1,196 interrupt returns, including warmup. All 41 scored rows matched for tick, mode, selected load, conversion, fuel and timing.

The desktop experiment, the 28-packet [road comparison](METHOD.md) and the [synthetic two-engine test](cores.py) answer different questions. They use different inputs. Clock phase, missing-tooth routing, true sensor histories and pump physics remain open. A new application family needs reviewed register behavior and code bindings plus a reference trace. A binary alone cannot tell us how the board is wired.
