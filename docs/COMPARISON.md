# What changed between the two sample captures?

[Source revision](https://github.com/Bender1011001/vp44tune/tree/43c3ea76fcf797d8a6e8bf820da12a2da7715a27) · [Counts and masks](../research/capture_comparison.json) · [Consistency checks](../cm551_lab/comparison.py) · [Tests](../tests/test_comparison.py)

The samples come from two CM551 controllers with the same reported part number and ROM date. They were captured separately. A is the initial working file in the editor. Its owner associated it with a Smarty S03 configuration. These observations do not establish an untouched factory baseline or isolate what caused a difference.

## Three units of comparison

| Unit | Observation | Why it matters |
|---|---|---|
| Records | Of 667 identifiers per file, two have redacted payloads. The remaining pairs include 535 identical, 120 changed at the same length and ten with different lengths. | A changed record may contain a runtime counter or unused bytes. |
| Grids | Of 29 map records, 14 have matching axes and complete data. Twelve agree. Two differ. | A shared table name alone cannot establish a meaningful cell comparison. |
| Cells | The two changed grids each have four rows and 18 columns. Row four is the only row with differences. | Equal-looking headers can conceal a localized difference. |

The editor counts 664 records after it removes the two redactions and treats the equal identifier `0000` as an empty catalog reference. The 130 differences are preserved.

![Each mark indicates one differing cell. Both tables have differences confined to row four.](../assets/capture_comparison.svg)

The diagram shows `5DFL00ZA` and `5DFL01ZA`. The two timing grids and conversion grid also have saved masks, all equal. The masks preserve row and column order. Each `x` denotes a difference and a period denotes equality. The report contains no numeric table values.

One excluded table, `AFFLLMZA`, has different axes and 256 of 294 expected cells per file. Subtracting by index would compare unlike positions. No difference mask is published for it. Another 14 comparisons are unavailable. Missing data counts toward neither equality nor change.

## Reproduce the figure

Run from this repository with Python 3.11 or newer.

```sh
python -m cm551_lab --comparison --json
python -m cm551_lab --comparison --write-chart
python -m unittest discover -s tests -p test_comparison.py
```

The command reconciles length groups with file and editor counts, checks the grid totals and recounts differences from the masks. The test suite checks the expected counts and placements, rejects malformed input and compares the generated SVG with the committed one. A consistent summary alone cannot establish what was in the captures.

## Recreate the summary from the source files

In a separate checkout of [VP44 Tune at the source revision](https://github.com/Bender1011001/vp44tune/tree/43c3ea76fcf797d8a6e8bf820da12a2da7715a27), run these commands from its root.

```sh
python -m vp44tune.sample_report
python -m vp44tune.sample_report --json
```

The second command emits the JSON object saved in this lab. Compare parsed JSON to ignore terminal newline conventions. The [source walkthrough](https://github.com/Bender1011001/vp44tune/blob/43c3ea76fcf797d8a6e8bf820da12a2da7715a27/docs/WORKBENCH.md) describes the loader and when a cell comparison is valid. No server or vehicle is involved.

[Back to the lab](../README.md) · [Evidence boundaries](VALIDATION.md)
