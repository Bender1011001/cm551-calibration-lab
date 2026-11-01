# Engineering case study

## An expensive failure became a systems problem

The project began with a failed aftermarket tuner on a mechanically modified VP44 truck. Replacing the box would restore a product; understanding the factory controller could create a reusable capability. The investigation therefore expanded into calibration authoring, command generation, image integrity and programming recovery.

The platform is the 24-valve 5.9 L VP44/CM551 generation. Common-rail control assumptions do not automatically apply.

## Method: trace, model, discriminate

1. Preserve and hash an unedited factory capture.
2. Use definition files as leads for names, scales and identifier relationships.
3. Resolve identifiers against the exact firmware and inspect original instructions.
4. Execute bounded original-code paths with declared initial state and peripheral inputs.
5. Compare arithmetic and outputs with independent models.
6. Compose producers through arbitration to the complete command mailbox.
7. Keep unsupported units, limits and operating conditions explicit.

One result was a composed ADC-to-AFC path. The primary limit and secondary correction were originally separate hypotheses. Native initialization, lookup execution and independent arithmetic checks connected both to final fuel selection and the outgoing eight-byte command. That establishes behavior in the tested contexts; physical injection acceptance remains another boundary.

## A bug worth explaining in an interview

The programming lifecycle delegates to child stages. Each child restarted its action numbering at one. Forwarding those numbers directly meant that a delayed local submission callback from an earlier stage could collide with a new pending operation.

The correction assigns unique parent IDs across all stages and translates only the currently pending parent ID back to its child. A stale callback permanently fails the workflow. The public `ActionLedger` demonstrates this pattern with synthetic operations; the larger local lifecycle has a regression test for the actual handoff.

This matters because an asynchronous system needs more than valid payload bytes. It needs evidence that the acknowledgment belongs to the operation currently in flight.

## Another failure mode: adopting a corrupted baseline

An early post-program stage accepted a newly read NV region as the reference for subsequent comparisons. That could hide an identity change that occurred during programming. The corrected lifecycle freezes the verified pre-erase observation and rejects an unexplained post-program difference before any later metadata action.

The negative test changes a serial byte. The parent workflow stops rather than treating the altered value as normal.

## What remains

The local host lifecycle passes a continuous synthetic event test. The original loader accepts the engineering probe's stream in emulation with an explicitly modeled programming helper. Those are substantial intermediate results, but they do not establish a qualified new hardware flash route. Remaining work includes native admission/export integration, interrupted-state recovery, independent return qualification and a source-supported first performance tune.

## Skills demonstrated

| Engineering area | Concrete work |
|---|---|
| Reverse engineering | Original-instruction inspection, resolver binding, dataflow tracing |
| Embedded validation | Emulator fixtures, peripheral models, producer-to-output composition |
| Protocol tooling | Ordered transactions, frame/length checks, CRC and readback obligations |
| Systems software | Python orchestration and C# Windows bridge work in the local project |
| Reliability | Failure latches, immutable source references, unique action correlation |
| Technical communication | Exact evidence boundaries, reproducible experiments, recorded failed hypotheses |

This is a project portfolio, not a claim of formal certification, employment history or production deployment.
