# Analysis toolkit

These Python tools compare captures, replay small routines and check saved claims against new data. Use [the interactive replay](https://bender1011001.github.io/cm551-calibration-lab/) for the driving study. [Run the public examples](../README.md) or [call the tools with JSON](AGENTS.md).

Everything here is offline. No module talks to an adapter, ECU or pump.

```bash
python -m unittest discover -s tests -v
python -m cm551_lab --demo                  # synthetic readback example
```

Optional packages: `unicorn` (emulation, `guest.py`) and `capstone` (disassembly, `insn` claims). Everything else is standard library. Tests that need an optional package skip when it is missing.

## What each tool replaces

| Module | The repeated move | CLI |
|---|---|---|
| [`guest.py`](../cm551_lab/guest.py) | Build an emulated address space (image read-only, RAM, peripheral windows), set inputs, run a routine to its `rts`, read outputs. Logs guest writes, pins which code may execute, snapshots state between cases. | – |
| [`sweep.py`](../cm551_lab/sweep.py) | Run the real code over every combination of input domains and demand it equal an independent model. A crash counts as a failure. | – |
| [`claims.py`](../cm551_lab/claims.py) | Pin facts about an exact image (hash, bytes, word, checksum, axis, instruction) in a publishable manifest; re-verify against any image and say exactly which claim broke. | `claims-pin`, `claims-check`, `disasm` |
| [`proof.py`](../cm551_lab/proof.py) | Write the result record: pass/fail, case counts, input hashes, dependency hashes. Refuses a proof that states no limits. `--check` mode and stale-dependency detection. | `proof` |
| [`tables.py`](../cm551_lab/tables.py) | Locate axes and tables, decode cells (signed, biased), export CSV, model interpolation. | `tables` |
| [`checksums.py`](../cm551_lab/checksums.py) | Big-endian word sums; find which range produces a stored value. | `sum16` |
| [`imagediff.py`](../cm551_lab/imagediff.py) | Byte diff of two images; group by region; assert an edit touched only allowed regions. | `diff` |
| [`canlog.py`](../cm551_lab/canlog.py) | Load `candump -L`/CSV/JSONL captures; per-ID cadence, silences, window, which payload bytes change. | `canlog` |
| [`browser.py`](../cm551_lab/browser.py) | Turn thousands of catalog rows into one searchable, sortable HTML file. | `browser` |

### Built for agents as well as people

The same functions are exposed as 14 JSON-in, JSON-out tools ([`agent.py`](../cm551_lab/agent.py)) and as an MCP server ([`mcp_server.py`](../cm551_lab/mcp_server.py)). Every result is one envelope that carries its own limits and, on failure, a recovery hint. File access is sandboxed to one root. Output is compact and columnar, large results can be saved to disk with `save_to` and read back by pointer with `json_select`, and `overview`/`batch` cut round trips (about 64% fewer characters on a five-call baseline; see [AGENTS.md](AGENTS.md)).

```bash
python -m cm551_lab tool --list
python -m cm551_lab tool word_sum '{"image_path": "rom.bin", "start": "0xA79C", "end": "0x3CE54"}'
python -m cm551_lab.mcp_server --root /path/to/images
```

### How much of the workspace does this cover?

By text search of the 1,385 Python files in `research/` (approximate; a file can match several patterns, and a match does not mean the file is fully replaceable):

| Pattern | Files |
|---|---:|
| Build an emulator guest with `unicorn` | ~270 |
| Pin instructions with `capstone` | ~59 |
| Exhaustive `itertools.product` sweeps | ~106 |
| Decode big-endian 16-bit tables with `struct` | ~66 |
| Parse capture logs | ~87 |
| Write a `PROOF.json`-style report | ~1,000 |

A one-off script usually still contains its own *question* (which address, which model). What goes away is the scaffolding around it: the hand-built `Guest` class, the hash bookkeeping, the report writer.

## Examples

Pin facts about an image you hold, then check them later (or on someone else's copy):

```bash
python -m cm551_lab claims-pin image.bin claims.json --sha256 fuel=0x3F04E:144 --axis fuel_x=0x3F00C --sum16 params=0x4000:0x5F96
python -m cm551_lab claims-check claims.json --image image.bin
```

Run original code against a model:

```python
from cm551_lab.guest import FirmwareGuest, Region
from cm551_lab.sweep import sweep, probe_points
from cm551_lab.tables import interpolate

guest = FirmwareGuest(image, ram=[Region(0x800000, 0x10000), Region(0x900000, 0x2000)],
                      io=[Region(0xFFD000, 0x1000)], stack_top=0x901000, stop_address=0x300000)
guest.run(INIT_ROUTINE)
state = guest.snapshot()

def run(case):
    guest.restore(state)
    guest.w16(X_INPUT, case['x']); guest.w16(Y_INPUT, case['y'])
    guest.run(LOOKUP_ROUTINE)
    return guest.r16(RESULT)

result = sweep({'x': probe_points(xs), 'y': probe_points(ys)}, run, lambda c: interpolate(table, c['x'], c['y']))
result.assert_ok()
```

Write the result down so it can be re-checked:

```python
from cm551_lab.proof import ProofBuilder, write_proof

proof = ProofBuilder('lookup.v1', sources={'image': image})
proof.cases('lookups', result.cases)
proof.limit('Supplied inputs only; no physical units, scheduler or hardware behaviour')
write_proof('PROOF.json', proof.finish(all_pass=result.ok))
```

## Checked against the private workspace

These checks were recorded on 1 November 2026. The underlying controller files are private. Run the synthetic tests above to exercise the same interfaces.

| Check | Result |
|---|---|
| `altitude_fuel` lookup sweep, rebuilt with `FirmwareGuest` + `sweep` + `tables.interpolate` | 288 of 288 points identical to the original `PROOF.json` |
| `descriptor_cache_contract`, rebuilt with `FirmwareGuest.watch_writes` | 51 of 51 cases identical: results, cache offsets and writing instructions |
| Parameter-bank word sums | both `0x0996`, as recorded |
| Application word sum `0xA79C..0x3CE54` | `0x9DA9`, equal to the stored word |
| `find_sum_ends` for that stored value | two ends give `0x9DA9`: the true `0x3CE54` and also `0x2C992`. A matching sum does not identify the range by itself |
| Published anchor manifest re-expressed as generic claims | 46 of 46 hold (image identity, 15 grids, 30 axes) |
| `find_tables` on the factory image | finds all 15 known maps, among 73 adjacent-axis candidates. The other 58 are not shown to be maps |
| `imagediff` on the offline round-trip draft | 0 changed bytes |

Two mistakes made while porting are worth recording, since both are easy to repeat: restoring a snapshot taken *after* writing test data, and watching a wider address range than the original check did. Both produced disagreements that were errors in the port, not in the tool.

## Limits

- **Emulation is an approximation.** `guest.py` uses Unicorn's 68020 core for code that appears to be CPU32-family. Behaviour that differs, and every peripheral, is outside what a pass shows. Mark modelled peripherals as modelled.
- **`tables.interpolate` is a model**, written from one routine's observed behaviour (clamp, interval `(k[i], k[i+1]]`, truncation toward the first value). It checks code under test; it is not evidence of what other firmware does.
- **`find_tables` proposes, it does not confirm.** The layout (adjacent axes, then a row-major grid) is an observed convention, and the axes appear in both orders. Confirm each candidate against code or a catalog.
- **A word sum is weak evidence of a range.** See `find_sum_ends` above.
- **`canlog` times are host receive times**, not bus times. Nothing here turns them into physical timing claims.
- **A claims manifest proves facts about bytes, not meaning.** A matching hash says the bytes are the same, not what they do.

## Not covered

Protocol-specific work stays as scripts for now: the transport/readback state machines, the programming lifecycle, the Ghidra scripts (Java), and the C# acquisition tool. They depend on the target's protocol rather than on repeated scaffolding, and are better generalised one at a time.
