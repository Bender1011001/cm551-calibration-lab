"""Lossless Dodge Calterm E2M to definition pack.

Does not ship or require a .e2m at runtime. The product catalog is extracted JSON.
This module preserves class tags, enum alternatives, offsets, conversions, axes,
and source line numbers that the old normalizer dropped.

E2M class letters (field 6):
  N scalar, X/Y/Z map axes, S switch/enum (often packed), T 1-D table,
  B blob, C command, A address/region, G group header.

S-class scale is catalog raw (often a hex-looking mask). It is NOT proven as a
multiplicative physical scale. Do not edit S/T objects until encoding is verified
on the controller.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

from .conversion import from_raw_tokens, from_metadata, numeric_literal

DEFS_FORMAT = "vp44tune.defs"
DEFS_VERSION = 1

# Field 13 is the linked Z ITN only on X/Y axis rows.
_AXIS_Z_LINK = {"X", "Y"}


def parse_hexint(s) -> int:
    s = str(s or "").strip()
    if not s:
        return 0
    if re.fullmatch(r"[0-9A-Fa-f]+", s):
        return int(s, 16)
    return int(s, 10)


def norm_itn(s) -> str:
    s = str(s or "").strip().upper()
    if s.startswith("0X"):
        s = s[2:]
    if not s:
        return ""
    if all(c in "0123456789ABCDEF" for c in s) and len(s) <= 4:
        return s.zfill(4)
    return s


def _floatish(s, default=None) -> float | None:
    """Return a finite literal only; unsupported expressions never become identity."""
    return numeric_literal(s)


def _parse_enum_token(token: str) -> dict | None:
    token = (token or "").strip()
    if not token or "=" not in token:
        return None
    left, right = token.split("=", 1)
    left, right = left.strip(), right.strip()
    if not left or not right:
        return None
    return {"token": left, "label": right}


def parse_e2m_text(text: str, *, source_file: str = "", source_sha256: str = "") -> dict:
    lines = text.splitlines()
    product = lines[0].strip() if lines else ""
    declared = lines[1].strip() if len(lines) > 1 else ""
    source_rows = []
    for i, line in enumerate(lines[2:], start=3):
        if not line.strip() or "," not in line:
            continue
        comment = ""
        body = line
        if ";" in line:
            body, comment = line.split(";", 1)
            comment = comment.strip()
        parts = [p.strip() for p in body.split(",")]
        if len(parts) < 8:
            continue
        name = parts[0]
        if not name:
            continue
        enum = _parse_enum_token(parts[15]) if len(parts) > 15 else None
        rec = {
            "name": name,
            "units": parts[1] if len(parts) > 1 else "",
            "itn": norm_itn(parts[2] if len(parts) > 2 else ""),
            "offset": parse_hexint(parts[3] if len(parts) > 3 else 0),
            "field4": parts[4] if len(parts) > 4 else "",
            "axis": (parts[5] if len(parts) > 5 else "").strip(),
            "subfile": parts[6] if len(parts) > 6 else "",
            "size": int(parts[7] or 0) if str(parts[7] if len(parts) > 7 else "0").isdigit() else 0,
            "elem": parts[8] if len(parts) > 8 else "",
            "signed_raw": parts[9] if len(parts) > 9 else "U",
            "scale_raw": parts[10] if len(parts) > 10 else "",
            "add_raw": parts[11] if len(parts) > 11 else "",
            "usage": parts[12] if len(parts) > 12 else "",
            "related": parts[13] if len(parts) > 13 else "",
            "access": parts[14] if len(parts) > 14 else "",
            "enum": enum,
            "comment": comment,
            "source_line": i,
            "n_fields": len(parts),
        }
        source_rows.append(rec)
    return {
        "format": DEFS_FORMAT,
        "version": DEFS_VERSION,
        "product": product,
        "declared": declared,
        "source_file": source_file,
        "source_sha256": source_sha256,
        "n_source": len(source_rows),
        "source_rows": source_rows,
    }


def parse_e2m_file(path: Path) -> dict:
    path = Path(path)
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    text = data.decode("latin-1", errors="replace")
    return parse_e2m_text(text, source_file=path.name, source_sha256=digest)


def _object_key(rec: dict) -> tuple:
    return (rec.get("name") or "", rec.get("itn") or "", int(rec.get("offset") or 0), rec.get("axis") or "")


def merge_objects(parsed: dict) -> dict:
    """Collapse duplicate S-class enum rows into one object; keep provenance."""
    buckets: dict[tuple, list] = defaultdict(list)
    for rec in parsed.get("source_rows") or []:
        buckets[_object_key(rec)].append(rec)
    objects = []
    n_group = 0
    n_switch = 0
    n_contradiction = 0
    for key, rows in buckets.items():
        head = rows[0]
        axis = head["axis"]
        if axis == "G":
            n_group += 1
        enums = []
        seen_enum = set()
        contradictions = []
        for r in rows:
            if r["size"] != head["size"]:
                contradictions.append(f"size {head['size']} vs {r['size']} line {r['source_line']}")
            if r["scale_raw"] != head["scale_raw"]:
                contradictions.append(f"scale {head['scale_raw']} vs {r['scale_raw']} line {r['source_line']}")
            if r["offset"] != head["offset"]:
                contradictions.append(f"offset {head['offset']} vs {r['offset']} line {r['source_line']}")
            en = r.get("enum")
            if en:
                tok = (en.get("token"), en.get("label"))
                if tok not in seen_enum:
                    seen_enum.add(tok)
                    enums.append(en)
        if contradictions:
            n_contradiction += 1
        signed = str(head.get("signed_raw") or "U").upper().startswith("S")
        z_itn = ""
        if axis in _AXIS_Z_LINK:
            z_itn = norm_itn(head.get("related"))
            if z_itn in ("", "0", "0000"):
                z_itn = ""
        obj = {
            "name": head["name"],
            "units": head["units"],
            "itn": head["itn"],
            "offset": head["offset"],
            "axis": axis,
            "e2m_class": axis,
            "subfile": head["subfile"],
            "size": head["size"],
            "signed": signed,
            "signed_raw": head["signed_raw"],
            **from_raw_tokens(head["scale_raw"], head["add_raw"]),
            "scale_raw": head["scale_raw"],
            "add_raw": head["add_raw"],
            "z_itn": z_itn,
            "related": head.get("related") or "",
            "field4": head.get("field4") or "",
            "elem": head.get("elem") or "",
            "usage": head.get("usage") or "",
            "access": head.get("access") or "",
            "comment": head.get("comment") or "",
            "enums": enums,
            "source_lines": [r["source_line"] for r in rows],
            "n_source_rows": len(rows),
            "contradictions": contradictions,
            "encoding": "unproven" if axis in ("S", "T") or contradictions else "catalog",
        }
        if axis == "S":
            n_switch += 1
        obj.update(from_metadata(obj))
        objects.append(obj)
    objects.sort(key=lambda r: (r["name"], r["itn"], r["offset"], r["axis"]))
    out = {
        "format": DEFS_FORMAT,
        "version": DEFS_VERSION,
        "product": parsed.get("product") or "",
        "declared": parsed.get("declared") or "",
        "source_file": parsed.get("source_file") or "",
        "source_sha256": parsed.get("source_sha256") or "",
        "n_source": parsed.get("n_source") or 0,
        "n_objects": len(objects),
        "n_group": n_group,
        "n_switch": n_switch,
        "n_contradiction": n_contradiction,
        "note": (
            "Extracted KennPar definitions. Not a Calterm .e2m, not firmware, not a flash image. "
            "S/T encoding is unproven; do not treat scale as a physical multiplier for switches."
        ),
        "objects": objects,
    }
    return out


def overlay_fields(obj: dict) -> dict:
    """Fields merged onto a normalized meta row."""
    return {
        "e2m_class": obj.get("e2m_class") or obj.get("axis") or "",
        "enums": list(obj.get("enums") or []),
        "related": obj.get("related") or "",
        "field4": obj.get("field4") or "",
        "elem": obj.get("elem") or "",
        "usage": obj.get("usage") or "",
        "access": obj.get("access") or "",
        "signed_raw": obj.get("signed_raw") or "",
        "scale_raw": obj.get("scale_raw") or "",
        "add_raw": obj.get("add_raw") or "",
        "source_lines": list(obj.get("source_lines") or []),
        "n_source_rows": int(obj.get("n_source_rows") or 0),
        "contradictions": list(obj.get("contradictions") or []),
        "encoding": obj.get("encoding") or "catalog",
        "conversion_status": obj.get("conversion_status") or "",
        "conversion_reason": obj.get("conversion_reason") or "",
    }


def apply_overlay(rows: list[dict], pack: dict, *, require_conversion_provenance=False) -> list[dict]:
    by = {}
    for obj in pack.get("objects") or []:
        by[_object_key(obj)] = obj
    out = []
    for rec in rows:
        key = (rec.get("name") or "", rec.get("itn") or "", int(rec.get("offset") or 0), rec.get("axis") or "")
        obj = by.get(key)
        if require_conversion_provenance and (
            obj is None or any(obj.get(k) in (None, "") for k in ("scale_raw", "add_raw"))
        ):
            raise ValueError(f"Definitions sidecar lacks raw conversion provenance for {rec.get('name')}")
        merged = dict(rec)
        if obj:
            merged.update(overlay_fields(obj))
            if rec.get("axis") in _AXIS_Z_LINK:
                merged["z_itn"] = obj.get("z_itn") or rec.get("z_itn") or ""
            else:
                # Z/N/S/T field 13 is not a map z_itn. Drop the old mis-parse.
                merged["z_itn"] = ""
        out.append(merged)
    return out


def load_defs_pack(path: Path) -> dict:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("format") != DEFS_FORMAT:
        raise ValueError("Not a vp44tune.defs pack")
    return raw


def defs_sidecar(meta_path: Path) -> Path:
    return Path(meta_path).with_name("chr0000_defs.json")


def write_pack(pack: dict, path: Path) -> None:
    path = Path(path)
    objects = []
    for obj in pack.get("objects") or []:
        row = {
            "name": obj.get("name") or "",
            "itn": obj.get("itn") or "",
            "offset": int(obj.get("offset") or 0),
            "axis": obj.get("axis") or "",
            "z_itn": obj.get("z_itn") or "",
        }
        row.update(overlay_fields(obj))
        objects.append(row)
    slim = {
        "format": DEFS_FORMAT,
        "version": DEFS_VERSION,
        "product": pack.get("product") or "",
        "declared": pack.get("declared") or "",
        "source_file": pack.get("source_file") or "",
        "source_sha256": pack.get("source_sha256") or "",
        "n_source": pack.get("n_source") or 0,
        "n_objects": pack.get("n_objects") or len(objects),
        "n_group": pack.get("n_group") or 0,
        "n_switch": pack.get("n_switch") or 0,
        "n_contradiction": pack.get("n_contradiction") or 0,
        "note": pack.get("note") or "",
        "objects": objects,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(slim, indent=2), encoding="utf-8")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Lossless Chr0000/Chr9900 E2M to vp44tune.defs JSON. Does not ship the .e2m.")
    p.add_argument("--e2m", type=Path, required=True, help="Local Calterm .e2m (not redistributed)")
    p.add_argument("--out", type=Path, required=True, help="Definition pack JSON")
    args = p.parse_args(argv)
    parsed = parse_e2m_file(args.e2m)
    pack = merge_objects(parsed)
    write_pack(pack, args.out)
    print(
        f"{args.e2m.name} product={pack['product']} source={pack['n_source']} "
        f"objects={pack['n_objects']} switch={pack['n_switch']} group={pack['n_group']} "
        f"contradiction={pack['n_contradiction']} -> {args.out}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
