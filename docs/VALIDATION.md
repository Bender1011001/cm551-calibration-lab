# Validation and evidence boundaries

## Two drives and an offline replay

[Explore the timing drop](https://bender1011001.github.io/cm551-calibration-lab/) · [Recompute the comparisons](../replay/README.md) · [Assumptions and tests](../replay/METHOD.md)

The public [trace](../replay/data/trace.json) contains 28 selected commands, saved model fields and two summaries of simulated interrupt arrivals. The chart and `review.py` check command arithmetic from those fields. The public inputs cannot regenerate the firmware lookups. The [intervals](../replay/data/cadence.json) let `cadence.py` fit a frequency on the first drive and predict holds on the return drive without access to the full captures.

The [two-core test](../replay/cores.py) runs an original synthetic program. The separate comparison of 2,091 states in the SW4 application used private files. Both emulators shared a peripheral model. Agreement leaves that model untested against the hardware.

## Reproducible in this repository

```bash
python -m unittest discover -s tests -v
python -m cm551_lab --demo
python -m cm551_lab --comparison --json
python replay/review.py --json
python replay/cadence.py --json
python -m unittest discover -s replay -v
```

The readback and callback tests use synthetic bytes and cover exact reconstruction, incomplete/duplicate data, incorrect ordering, changed/truncated payloads, invalid geometry, stale stage callbacks and permanent failure after submission errors.

The [sample comparison](COMPARISON.md) is a separate check on saved aggregates derived from two public, redacted VP44 Tune files. Its tests validate the counts and reproduce the two table masks in the figure. The [source command](COMPARISON.md#recreate-the-summary-from-the-source-files) can independently regenerate the summary from the bundled samples.

The static [anchor manifest](../research/factory_anchors.json) and [checker](../tools/verify_factory_anchors.py) also make the 15 map/axis layout claims inspectable. The checker requires a separately supplied image with the recorded SHA-256. It verifies grid/axis digests, dimensions, axis ordering and the ROM/RAM transform. Its parser and rejection behavior have synthetic public tests. It does not reproduce the original-code runtime experiments below.

CI runs this public suite. **A green badge does not reproduce the private firmware experiments.**

## Local research snapshot

The following results were recorded in the local research workspace on 2026-11-01. They are summarized here; original captures, detailed traces and proprietary source material are not redistributed.

| Investigation | Recorded result | Boundary |
|---|---|---|
| Ordinary/override ADC-to-command composition | 72 cases | Supplied contexts and register inputs; not a full scheduler |
| Secondary AFC gates | 128 enable/fault/mask combinations | Conditional behavior; no physical fuel-unit claim |
| Native ADC-to-secondary AFC | 8 startup cases | Cold initialization, not all fault histories |
| Native configuration loader | 128 receive batches; 3,056 bytes compared | Modeled readiness/data; not an electrical transfer |
| Factory engineering-probe transport | 1,478 chunks | Original receiver/dispatcher/CRC; NOR helper modeled as exact-copy success |
| Continuous host lifecycle | Identified resident to completion ACK, with full readback and metadata gates | Synthetic responses and explicit prerequisites; no new physical flash |
| Return/identity assessment | Positive synthetic recognition and negative historical-capture controls | Does not prove a reset or durable retention |

The preserved factory source is identified locally by SHA-256 `2355cbb2dd6755c002ed26be03ee0d29abc705e9bb2f0c48cb2537af805488fe`. A hash identifies the research input; it is not a download or evidence that arbitrary units share its contents.

## Historical hardware work

The bench project previously completed baseline programming/readback and owner-assisted identity recovery. Those operations belong to their exact images and recorded conditions. They are not presented as hardware qualification of the new factory custom-candidate route.

## Explicitly unfinished

- A fully qualified factory-candidate native programmer and interrupted-state recovery integration.
- Complete firmware coverage, every setting's physical units, and safe operating limits.
- A validated performance tune matching or exceeding an aftermarket controller.
- Physical VP44 acceptance of commands established only in emulation.
- General applicability to other calibration versions or controller families.

## Reproducibility tiers

**Public executable:** source, synthetic tests and aggregate data checks included here.

**Documented local result:** summarized from retained local evidence; private inputs required.

**Hypothesis / planned capability:** identified as unfinished; no successful result implied.

Future public additions should retain this distinction. An omitted raw trace must not be replaced by a stronger claim.
