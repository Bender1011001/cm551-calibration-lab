# CM551 Calibration Lab

[![Public validation](https://github.com/Bender1011001/cm551-calibration-lab/actions/workflows/validate.yml/badge.svg)](https://github.com/Bender1011001/cm551-calibration-lab/actions/workflows/validate.yml)
[Case study](docs/CASE_STUDY.md) · [Architecture](docs/ARCHITECTURE.md) · [Validation record](docs/VALIDATION.md) · [Roadmap](docs/ROADMAP.md)

A failed aftermarket tuner on a 1999 Dodge Ram led to a closer look at the Cummins CM551 engine controller and its Bosch VP44 pump. This project documents how to tell which calibration data changed and whether a system actually preserved the intended bytes.

Two examples run entirely offline. The first uses counts from two captured parameter sets. The second recreates a bug where a delayed acknowledgment could be credited to the wrong operation.

## What changed between two controllers?

The comparison covers **665 record pairs** after two redactions per file. Of these, 535 match byte for byte, 120 differ at the same length and 10 differ in length. A record can contain a counter, an axis or bytes outside a table. The decoded tables tell a more specific story.

![Comparison of the transient and steady request tables. Only row four differs, with 11 and 13 changed cells respectively.](assets/capture_comparison.svg)

Fourteen of 29 tables have complete data and matching axes. Twelve agree and the two above differ only in the fourth row. One other table has different axes and missing data. The remaining 14 lack a usable comparison. The [sample analysis](docs/COMPARISON.md) includes the data source and the exact steps to reproduce the chart.

## Run the examples

From the repository root with Python 3.11 or newer. No dependencies, vehicle, adapter or proprietary files are required.

```sh
python -m cm551_lab --comparison
python -m cm551_lab --demo
python -m unittest discover -s tests -v
```

Both commands accept `--json`. The comparison checks the [saved counts and masks](research/capture_comparison.json) against one another. The synthetic demo reconstructs 4,096 bytes in 16 blocks and rejects a callback from an earlier stage.

## Why a successful response can still be wrong

Two stages of an early implementation both called their first action “1”. A late response to the first stage could complete an unrelated action in the next stage. The fix assigns a unique parent ID to each action and checks it against the pending operation. The [case study](docs/CASE_STUDY.md) explains the failure. The [portable implementation](cm551_lab/validation.py) and [negative tests](tests/test_validation.py) demonstrate it with synthetic inputs.

## Evidence and limits

| Evidence | What it supports |
|---|---|
| [Public examples](cm551_lab/) | Counts, difference masks, exact readback, rejection of changed or missing bytes and stale callbacks. |
| [Static layout checks](research/factory_anchors.json) | Fifteen map and axis locations can be checked with a separately supplied matching image. |
| [Recorded local experiments](docs/VALIDATION.md) | In emulation, the original receive path accepted all 1,478 chunks of one engineering test image. The low-level programming helper was modeled. |
| [Hardware history](docs/VALIDATION.md#historical-hardware-work) | Earlier bench work used a separate route. The newer path remains unqualified on hardware. |

The public suite does not reproduce the local firmware experiments. The sample comparison cannot determine factory provenance, engine-safe settings or the effect of a change on a vehicle.

## Project history and attribution

Andrew / [Bender1011001](https://github.com/Bender1011001) created this repository in November 2026 to collect engineering results from a longer investigation. [VP44 Tune](https://github.com/Bender1011001/vp44tune) contains the editor and sample decoder. [CM551 I6Pull](https://github.com/Bender1011001/cm551-i6pull) covers acquisition, and [Quadzilla Adrenaline](https://github.com/Bender1011001/quadzilla-adrenaline-reversed) covers the aftermarket controller.

AI tools assisted analysis and implementation. The owner carried out physical bench work, made project decisions and reviewed the technical claims. This independent project has no Cummins or Bosch affiliation.

[License](LICENSE) · [Provenance and third-party code](NOTICE.md) · [Contributing](CONTRIBUTING.md)
