# Using the toolkit from an AI agent

The analysis toolkit is exposed as 14 tools with JSON-in, JSON-out calls. They are offline and read-only, except that `claims_pin` and the `save_to` option each write one new file (never overwriting). No tool touches a vehicle, adapter or pump.

## Try it on a published sample

From the repository root, this reads two fields from the final packet. Index 27 is the 28th row. Expect `2037` for the recorded timing word and `4087` for fuel. No controller files are needed.

```sh
python -m cm551_lab tool json_select '{"path":"replay/data/trace.json","pointers":["/packets/27/recorded","/packets/27/fuel"]}'
```

[Inspect that point in the chart](https://bender1011001.github.io/cm551-calibration-lab/#trace) · [Interpret the fields](../replay/METHOD.md#data-dictionary)

## Connect

As an MCP server (standard library only; `unicorn` and `capstone` are optional and enable `emulate`, `disassemble` and `insn` claims):

```bash
python -m cm551_lab.mcp_server --root /path/to/your/images
```

```json
{
  "mcpServers": {
    "cm551": {
      "command": "python",
      "args": ["-m", "cm551_lab.mcp_server", "--root", "/path/to/your/images"],
      "cwd": "/path/to/cm551-calibration-lab"
    }
  }
}
```

With Claude Code: `claude mcp add cm551 -- python -m cm551_lab.mcp_server --root /path/to/your/images`.

Without MCP, the same tools run from a shell, or from any framework that takes JSON-Schema tool definitions:

```bash
python -m cm551_lab tool --list                                   # all definitions (about 8.5k characters)
python -m cm551_lab tool overview '{"image_path": "rom.bin"}'     # one call, JSON envelope out
```

```python
from cm551_lab import agent
agent.specs()                       # tool definitions
agent.call("overview", {"image_path": "rom.bin"})
```

`--root` (or `CM551_ROOT`) is a sandbox: every file argument must resolve inside it, including after `..` and symlinks. Pick the narrowest directory that holds the files you want analysed.

## The envelope

Every call returns one object and never raises.

```json
{"ok": true,  "tool": "word_sum", "result": {"sum": "0x9DA9", "sum_decimal": 40361}, "limits": ["..."]}
{"ok": false, "tool": "word_sum", "error": {"type": "ValueError", "message": "...", "hint": "..."}}
```

* **Read `limits` before you state a conclusion.** It lists what the result does *not* establish. Carry those limits into whatever you tell the user.
* A failed claim and a failed call have different meanings. `claims_check` returns `ok: true` with `all_hold: false` and the failing claims. `ok: false` means the call itself failed, and `hint` says how to fix it.
* **Long lists are bounded and columnar.** They return `total`, `truncated` and `{"columns":[...],"rows":[[...]]}`. Raise `limit` (max 500), narrow the query, or use `save_to`, rather than assuming you saw everything.
* **Numbers** may be integers or strings such as `"0x3F04E"`. Addresses in results are hex strings.
* **Unknown arguments are rejected by name**, so a typo cannot silently change meaning.

## Working order

1. `overview` (add `manifest_path` if one exists): size, SHA-256, vectors and claim status in one call. Confirm the hash before trusting any address; a failing claim means every address from that source is suspect for this image.
2. Locate: `find_tables` (candidates), `word_sum` with `find_target` (ranges consistent with a stored checksum), `disassemble` (code at an address).
3. Decode: `read_table` with explicit offsets; add `lookup` to interpolate.
4. Test behaviour: `emulate` to run a routine with chosen inputs and read the result, compare with `read_table`'s `lookup` as an independent model.
5. Record: `claims_pin` to write what you established into a manifest that others can re-check, and `proof_check` to read an existing proof's stated limits.
6. Compare: `diff_images` with `allowed_regions` to confirm an edit touched only what it should.

## Tools

| Tool | Use it to | Watch for |
|---|---|---|
| `overview` | First call: identity, vectors, claim status, candidate-table count | A hash identifies a file, not its contents' meaning |
| `image_info` | Identity only (smaller than `overview`) | Same |
| `claims_check` | Re-verify pinned facts against an image | `all_hold` false lists exactly which claims broke |
| `claims_pin` | Write a new manifest (the only writer; never overwrites) | Pins what is there now, not what is correct |
| `disassemble` | Read code, at most 4096 bytes | Generic 68020 decoder; data decodes as nonsense |
| `word_sum` | Big-endian word sum; find ranges matching a stored value | `end` is the last word, inclusive; several ranges can match |
| `find_tables` | List candidate tables | Candidates only; most are not tables |
| `read_table` | Decode a table; optional interpolation | Raw unsigned cells; units and scaling come from a catalog |
| `diff_images` | Compare same-size images | Shows difference, not validity |
| `canlog_summary` | Summarize a CAN capture | Host receive times, not bus times |
| `proof_check` | Read a proof's result and stated limits | Does not re-run it |
| `emulate` | Run a routine in an emulated address space | Peripherals are plain memory; one 68020 core |
| `json_select` | Read exact parts of a big JSON by RFC 6901 pointer; no pointers gives a digest | Selections over `max_chars` are refused, never cut |
| `batch` | Up to 10 calls in one round trip (no nesting) | Limits are stated once per tool, not per call |

## Saving tokens (all lossless)

Nothing is dropped to save space; big results move to disk and come back by exact pointer.

* **Compact output.** JSON without padding, lists as `{"columns","rows"}`, conventions stated once in the server instructions.
* **`save_to`** (on `find_tables`, `diff_images`, `canlog_summary`, `emulate`): the complete result is written to a new `.json` inside the root; you get the first rows plus path, byte count and SHA-256. Read pieces back with `json_select`.
* **`json_select`** with no pointers digests a huge file; with pointers it returns exactly those values, tagged with the file's hash.
* **`batch`** for independent questions about the same image.

Measured on this repository's real calls (characters, not billed tokens; `characters / 4` is only a rough estimate and is not quota accounting):

| Case | Before | After |
|---|---:|---|
| Five representative calls | 13,159 | 4,761 (64% smaller) |
| `find_tables`, all 146 rows | 5,578 inline | 785 with `save_to` (5,395 bytes on disk, nothing dropped) |
| Digest of a 62,653,732-byte proof | n/a | 1,408 |
| Tool definitions | 10,706 (11 tools) | 8,506 (14 tools) |

Do not use a summariser that drops nulls or truncates strings on evidence; here a null can mean "unresolved".

## Pitfalls found by using these on real images

* **A checksum match does not identify its range.** On one image the stored sum `0x9DA9` was produced by two different range ends. State which range you verified and why.
* **`find_tables` is a search, not a decoder.** On a 256 KiB image it returned 146 readings of 73 adjacent-axis pairs; 15 were known tables. Confirm a candidate against code that reads it, or a catalog, before calling it a map.
* **Axis order varies inside one image.** The same pair of axes can be (X, Y) or (Y, X). If `lookup` gives implausible values, try the other order.
* **Snapshot after setup, not before.** When sweeping `emulate`-style tests, restoring a state captured *after* you wrote test data hides the stock behaviour.
* **Watch only what you mean to.** A `watch_writes` range wider than the target also records unrelated writes.
* **Do not turn "passes in emulation" into "works on the vehicle".** Emulation shows what the code computes for the inputs and memory you mapped.

## Safety

The tools are for analysing files you hold. They do not read from or write to a controller, and nothing here should be used to claim a calibration is safe, legal or accepted by hardware. Emissions-related and safety-related behaviour needs the controller's real operating limits, which an offline image does not give you.
