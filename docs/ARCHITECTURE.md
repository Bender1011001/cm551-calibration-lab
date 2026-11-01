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

## Factory control path

These addresses apply to the original J90268.04 image with SHA-256 `2355cbb2dd6755c002ed26be03ee0d29abc705e9bb2f0c48cb2537af805488fe`. They are not a relocation table for the later SW4 image or a claim about the presently installed calibration.

```mermaid
flowchart TD
    F["Fuel grids: ROM 0x3F04E / 0x3EF8E"] --> FC["Lookup/blend consumers: 0x1A23A / 0x1AFDA"]
    FC --> G["Request and governor state"]
    AFC["AFC grid: ROM 0x3DA74"] --> AV["AFC voter: 0xB630"]
    ALT["Altitude grid: ROM 0x3DD10"] --> AR["Ordered minimum arbitration: 0x30ED4"]
    AV --> AR
    O["Protection and other voters"] --> AR
    AR --> S["Final selector: 0x199E2 → RAM 0x80E22A"]
    G --> S
    S --> C["Fuel conversion: 0x37C32 / grid 0x3E126"]
    T["Timing grids / lookup: 0x15548"] --> TC["Timing conversion: 0x37C6E"]
    C --> P["Correction, gates and packing: 0x3751A"]
    TC --> P
    P --> M["Mailbox writer: 0x1B236"]
    M --> CAN["0xFFD800 object 2 → CAN 0x100, DLC 8"]
```

The diagram is a functional overview. ROM `0x3F04E` is not read directly by `0x30ED4`: map consumers and request/governor state intervene. Raising a grid does not guarantee a larger transmitted command because competing limits, modes, corrections and enable gates remain downstream.

### Map anchors

| Catalog name | Role | ROM grid | Runtime RAM grid | Rows × columns |
|---|---|---:|---:|---:|
| `5DFL00ZA` | Fuel-request family 00 | `0x3F04E` | `0x808A36` | 4 × 18 |
| `5DFL01ZA` | Fuel-request family 01 | `0x3EF8E` | `0x808976` | 4 × 18 |
| `4DTA00ZA` | Timing family 00 | `0x3F2E6` | `0x808CCE` | 11 × 18 |
| `4DTA01ZA` | Timing family 01 | `0x3F11C` | `0x808B04` | 11 × 18 |
| `AFFLLMZA` | Primary AFC limit | `0x3DA74` | `0x80745C` | 14 × 21 |
| `ATFLLMZA` | Altitude limit | `0x3DD10` | `0x8076F8` | 4 × 18 |
| `FLFLTBZA` | Nonlinear fuel-command conversion | `0x3E126` | `0x807B0E` | 15 × 15 |
| `FLTATBZA` | Timing conversion | `0x3E31C` | `0x807D04` | 12 × 12 |

The initializer at `0xFA52` copies `0x2FB0` bytes from ROM `0x3CE56` to RAM `0x80683E`. Within that copied span only, `RAM = ROM + 0x7C99E8`. Catalog names do not establish physical-unit or safe-edit limits.

### Code and output anchors

| Function | Address | Observed role |
|---|---:|---|
| Interpolation helper | `0x39C26` | Table interpolation used by the fuel/AFC consumers |
| Minimum arbiter | `0x30ED4` | Eight ordered votes; working limit `0x80EC8A`, reason `0x80EC8C` |
| Final fuel selector | `0x199E2` | Mode-dependent selection/clamps; final fuel `0x80E22A`, reason `0x80E22C` |
| Fuel conversion | `0x37C32` | Uses the nonlinear conversion grid; result `0x80A810` |
| Timing conversion | `0x37C6E` | Conversion/update path; result `0x80A7F6`; not assumed to be a symmetric slew limiter |
| Command assembly | `0x3751A` | Per-cylinder corrections, gates, clamps and four little-endian payload words |
| Mailbox writer | `0x1B236` | Writes arbitration/configuration/payload at controller `0xFFD800`, object 2 |

The CAN `0x100`, DLC 8 interpretation is supported locally by CC770/82527-compatible register formatting and stationary passive captures. It does not establish the exact fitted controller revision or moving-engine pump acceptance. The upstream fuel scale must not be applied directly to the packed CAN fuel word.

### Inspect the static claims

The [anchor manifest](../research/factory_anchors.json) publishes all 15 matched grid locations, dimensions and digests without firmware bytes or calibration values. With a separately held copy of the exact image:

```bash
python tools/verify_factory_anchors.py --image /path/to/owned-image.bin
```

The checker validates image identity, grid and axis extents/digests, monotonic axes and the copy transform. This validates static layout; it does not execute the 72 runtime cases or prove every consumer's behavior.

Provenance: these facts were cross-checked against the local `flash_map_definitions.json`, `PUMP_CONTROL_REVIEW.md`, `PUMP_SCALING.md`, `factory_fuel_command_bridge/REPORT.md` and `factory_adc_to_pump_20261101/REPORT.md`. The manifest retains source-document hashes. These private-source references identify the research trail; they are not broken links to files distributed in this repository.

## Interpretation boundaries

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
