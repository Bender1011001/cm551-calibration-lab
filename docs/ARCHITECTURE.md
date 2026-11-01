# Architecture

The complete local project separates authoring from the authority to modify a controller. This public repository illustrates portable validation patterns from that architecture.

```mermaid
flowchart LR
    A[Preserved source image] --> B[Exact-image definitions]
    B --> C[Calibration draft]
    C --> D[Diff and known-integrity checks]
    D --> E[Canonical transfer review]
    E --> F[Programming lifecycle]
    F --> G[Complete independent readback]
    G --> H[Metadata and completion]
    H --> I[Application and identity assessment]
    I --> J[Owner-controlled retention test]
    R[Recovery reference] --> F
```

## Boundaries that matter

- A definition name is a lead; an exact firmware consumer establishes applicability.
- A representable integer range is different from a firmware clamp or an engine operating limit.
- Local send success is different from a remote acknowledgment.
- Queue empty is different from committed backing storage and refreshed observation.
- A transfer CRC is different from full-image equality.
- A completion acknowledgment is different from application return or power-cycle persistence.

## Public package

`cm551_lab.validation` contains two original examples:

1. `obligations` / `verify_readback`: deterministic block obligations, ordered address validation, per-block hashes and complete byte equality.
2. `ActionLedger`: globally unique parent action IDs across child stages, one pending submission and a permanent failure state.

Neither example opens serial ports, imports adapter libraries, contains a device writer or implements vehicle command transmission.

## Local research components

The broader workspace contains exact-image parsers, original M68020 emulation, source-bound calibration definitions, Python session controllers, C# adapter-bridge research and capture-journal assessment. Most of that environment depends on private input captures or licensed third-party tools. Public documentation distinguishes those local results from tests that can run in a clean checkout here.
