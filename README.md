<div align="center">

![CM551 Calibration Lab — evidence-driven embedded systems engineering](assets/banner.svg)

# CM551 Calibration Lab

**From an undocumented engine controller to a traceable calibration toolchain.**

[![Validation](https://github.com/Bender1011001/cm551-calibration-lab/actions/workflows/validate.yml/badge.svg)](https://github.com/Bender1011001/cm551-calibration-lab/actions/workflows/validate.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Focus](https://img.shields.io/badge/Focus-Embedded%20%2F%20Reverse%20Engineering-0f766e)
[![License: MIT](https://img.shields.io/badge/Code-MIT-64748b)](LICENSE)

[Engineering case study](docs/CASE_STUDY.md) · [Architecture](docs/ARCHITECTURE.md) · [Evidence & limitations](docs/VALIDATION.md) · [Roadmap](docs/ROADMAP.md)

</div>

## The project

A personal embedded-systems investigation into the Cummins CM551 controller used with the Bosch VP44 injection pump in a 1999 Dodge Ram. The long-term objective is an independently understood calibration editor and a verified programming/recovery workflow.

The work spans firmware analysis, protocol reconstruction, native Windows tooling, original-code emulation, calibration definitions, and failure-aware host software. The practical starting point was a failed aftermarket tuner. The engineering question became: **what does the factory controller actually command, and how can a calibration change be explained and verified?**

This repository is the curated public engineering portfolio for that work. It contains original portable validation examples and documented results from the larger local research workspace. Private firmware captures and proprietary tools are not required to run the public examples.

> **Status:** active research. The factory-based custom-flash lifecycle has been exercised offline. The new factory route is not yet a qualified hardware programmer. A one-cell engineering probe is not a performance tune.

## What has been established

| Area | Result | Evidence level |
|---|---|---|
| Factory image handling | Exact-image definitions, constrained draft export, known-integrity and preservation checks | Local tools and tests |
| Fuel-command path | ADC publication through request arbitration, selection, conversion and the complete eight-byte pump-command mailbox | Original-code emulation under declared contexts |
| AFC behavior | Primary and secondary lookup consumers, configuration gates, fault masks and word arithmetic | Original-code execution + independent models |
| Candidate transport | All **1,478 chunks** of a factory-based engineering probe accepted by the original receive/dispatcher/CRC path | Emulator; low-level programming helper modeled |
| Host orchestration | Metadata, erase/blank observations, chunk readbacks, full-image comparison and completion sequencing | Synthetic event integration test |
| Failure handling | Corrupted readback, unexplained NV changes and stale cross-stage callbacks rejected | Discriminating negative tests |
| Hardware history | Earlier baseline programming and identity recovery performed in the bench project | Separate historical hardware work; does not qualify the new route |

The counts above describe particular experiments. They are not a percentage of firmware decoded or a count of safely editable engine settings. [Read the validation boundaries →](docs/VALIDATION.md)

## Method

- Trace calibration consumers through arithmetic, arbitration and the outgoing command before assigning edit semantics.
- Track source hashes, byte spans, supplied state and execution limits. Neighboring firmware versions can use different addresses.
- Require complete readback. An acknowledgment does not establish durable storage.
- Compare full NV observations across stages and reject unexplained identity changes.
- Assign unique parent action numbers so delayed callbacks cannot satisfy a later operation.

The [factory control-path diagram and address tables](docs/ARCHITECTURE.md#factory-control-path) show the specific functions and map locations behind these statements. A [firmware-anchor checker](tools/verify_factory_anchors.py) verifies the published map extents and hashes against a separately supplied original image.

## Run the public examples

Requires Python 3.11 or later. No third-party dependencies, ECU, diagnostic adapter or proprietary software is needed.

```bash
python -m unittest discover -s tests -v
python -m cm551_lab --demo
```

The demo generates a deterministic **synthetic** image, partitions it into readback obligations, and exercises the action-correlation guard. It does not contain vehicle firmware or send diagnostic traffic.

```text
Synthetic image: 4096 bytes
Readback blocks: 16
Exact reconstruction: PASS
Stale callback rejection: PASS
Hardware access: none
```

## Explore the work

### Actual research tools

The [cm551_tools](cm551_tools/) package includes the portable E2M parser, conversion handling, exact-image extractor/draft builder, preservation-bundle checks and factory known-integrity assessment used in the project. These accept separately supplied inputs; firmware and definition files are not bundled. Original licensing is retained in [NOTICE.md](NOTICE.md).

```bash
python -m cm551_tools.e2mimport --help
python -m cm551_tools.rom_image --help
python -m cm551_tools.programming_bundle --help
```

The factory image APIs intentionally reject unsupported source hashes. They export analysis artifacts, not an authorized flash transaction.

| Start here | What it demonstrates |
|---|---|
| [Engineering case study](docs/CASE_STUDY.md) | Problem framing, investigation, a concrete bug and its correction |
| [Architecture](docs/ARCHITECTURE.md) | Separation between calibration authoring, validation, programming and return assessment |
| [Portable validation code](cm551_lab/validation.py) | Strict byte reconstruction and asynchronous action correlation |
| [Tests](tests/test_validation.py) | Wrong-image, missing-data, mutation and stale-callback controls |
| [Validation ledger](docs/VALIDATION.md) | What ran locally, what is reproducible here and what remains unproven |
| [Roadmap](docs/ROADMAP.md) | Remaining work needed for a useful, qualified toolchain |

## Related repositories

This project provides a single entry point to related work without rewriting their histories:

- [VP44 Tune](https://github.com/Bender1011001/vp44tune) — calibration editor and analysis tooling.
- [Quadzilla Adrenaline Reversed](https://github.com/Bender1011001/quadzilla-adrenaline-reversed) — aftermarket-controller reverse engineering.
- [Dodge 24V VP44 Tuning](https://github.com/Bender1011001/dodge-24v-vp44-tuning) — earlier tuning research.
- [CM551 INLINE acquisition](https://github.com/Bender1011001/cm551-i6pull) — related acquisition tooling.

The linked repositories have their own scope, licensing and maturity. Their older claims do not automatically describe this project's current state.

## Repository history

This repository was created on 2026-11-01 as a curated entry point. It is not the original development history. The older repositories retain their commits:

- [VP44 Tune history](https://github.com/Bender1011001/vp44tune/commits/master/) includes editor and documentation work predating this repository.
- [Quadzilla research history](https://github.com/Bender1011001/quadzilla-adrenaline-reversed/commits/master/) contains the protocol and firmware investigations.
- [Earlier CM551 notes](https://github.com/Bender1011001/dodge-24v-vp44-tuning/commits/master/) preserve the earlier comparison work and its limitations.

Public CI covers the shipped tools and synthetic tests. The detailed local emulation counts remain documented local results, not independently reproduced results of this checkout. The new anchor checker makes the static layout claims inspectable with a user-owned image; it does not reproduce all local runtime experiments.

## Author

**Andrew / [Bender1011001](https://github.com/Bender1011001)**. The [case study](docs/CASE_STUDY.md) describes the investigation and specific failures found during implementation.

AI-assisted tools contributed to analysis and implementation. Physical bench work, project decisions and technical review remain distinct from model-generated hypotheses. Claims are qualified by the evidence available, not by the tool that proposed them.

## Scope and attribution

The public package contains original code, synthetic data and authored documentation. It excludes private captures, VINs/serials, credentials, proprietary firmware, third-party installers and native adapter DLLs. No Cummins or Bosch affiliation or endorsement is claimed. Product names identify the systems studied.

Original public code is released under the [MIT license](LICENSE). See [contributing](CONTRIBUTING.md) for a reproducible way to propose improvements.
