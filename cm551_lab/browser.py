"""Turn any list of records into one self-contained, searchable HTML page.

Calibration catalogs run to thousands of rows. This writes a single file with
a filter box and sortable columns, no server and no external assets, so a
result can be inspected by double-clicking it.
"""

from __future__ import annotations

import csv
import html
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{color-scheme:light dark;--bg:#fff;--fg:#1a1a1a;--mut:#666;--line:#ddd;--hd:#f3f3f3}
@media (prefers-color-scheme:dark){:root{--bg:#161616;--fg:#e6e6e6;--mut:#999;--line:#333;--hd:#222}}
body{margin:0;padding:16px;background:var(--bg);color:var(--fg);font:14px/1.4 system-ui,sans-serif}
h1{font-size:18px;margin:0 0 4px}p{color:var(--mut);margin:0 0 12px}
input{width:100%;max-width:420px;padding:8px;font:inherit;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:6px}
.wrap{overflow:auto;margin-top:12px;border:1px solid var(--line);border-radius:6px;max-height:75vh}
table{border-collapse:collapse;width:100%}th,td{padding:6px 10px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}
th{position:sticky;top:0;background:var(--hd);cursor:pointer;user-select:none}
#n{color:var(--mut);margin-left:8px}
</style></head><body>
<h1>__TITLE__</h1><p>__DESCRIPTION__</p>
<input id="q" type="search" placeholder="Filter rows" autofocus><span id="n"></span>
<div class="wrap"><table><thead><tr id="head"></tr></thead><tbody id="body"></tbody></table></div>
<script id="data" type="application/json">__DATA__</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent),C=D.columns;let rows=D.rows,sort=null,dir=1;
const head=document.getElementById('head'),body=document.getElementById('body'),q=document.getElementById('q'),n=document.getElementById('n');
C.forEach((c,i)=>{const th=document.createElement('th');th.textContent=c;th.onclick=()=>{dir=sort===i?-dir:1;sort=i;draw()};head.appendChild(th)});
function draw(){const t=q.value.toLowerCase();let v=rows.filter(r=>!t||r.some(x=>String(x).toLowerCase().includes(t)));
 if(sort!==null)v=v.slice().sort((a,b)=>{const x=a[sort],y=b[sort];return(typeof x==='number'&&typeof y==='number'?x-y:String(x).localeCompare(String(y)))*dir});
 body.replaceChildren(...v.slice(0,2000).map(r=>{const tr=document.createElement('tr');r.forEach(x=>{const td=document.createElement('td');td.textContent=x;tr.appendChild(td)});return tr}));
 n.textContent=v.length+' of '+rows.length+(v.length>2000?' (showing 2000)':'')}
q.oninput=draw;draw();
</script></body></html>
"""


def _cell(value: Any) -> Any:
    if value is None:
        return ''
    if isinstance(value, (int, float, str)):
        return value
    return json.dumps(value, sort_keys=True)


def build_html(
    rows: Sequence[Mapping[str, Any]],
    *,
    title: str,
    description: str = '',
    columns: Sequence[str] | None = None,
) -> str:
    """Render ``rows`` (dicts) as a standalone page. Cell text is never interpreted as HTML."""
    if columns is None:
        columns = list(dict.fromkeys(key for row in rows for key in row))
    table = [[_cell(row.get(c)) for c in columns] for row in rows]
    # '<' escaped so no cell can close the data <script> block early.
    data = json.dumps({'columns': list(columns), 'rows': table}).replace('<', '\\u003c')
    return (
        _PAGE.replace('__TITLE__', html.escape(title))
        .replace('__DESCRIPTION__', html.escape(description))
        .replace('__DATA__', data)
    )


def load_rows(path: str | Path) -> list[dict]:
    """Read ``.json`` (a list of objects) or ``.csv`` into row dicts."""
    path = Path(path)
    if path.suffix.lower() == '.csv':
        with path.open(newline='', encoding='utf-8') as handle:
            return list(csv.DictReader(handle))
    rows = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError('JSON input must be a list of objects')
    return rows
