"""Explicit catalog conversion status; unsupported expressions stay unknown.

Numeric literals support the existing catalog linear model, not verified units.
Only thirteen source-bound scalar slash rows support a read-only reciprocal projection.
"""
from __future__ import annotations

import math
import struct


def numeric_literal(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _unknown(reason: str) -> dict:
    return {"scale": None, "add": None, "conversion_status": "unknown_conversion",
            "conversion_reason": reason}


def from_raw_tokens(scale_token, add_token) -> dict:
    scale, add = numeric_literal(scale_token), numeric_literal(add_token)
    if scale is None or add is None:
        return _unknown("Unsupported or nonfinite raw conversion token; operator semantics are unproved")
    return {"scale": scale, "add": add, "conversion_status": "numeric_catalog",
            "conversion_reason": "Finite catalog linear coefficients; physical units remain unverified"}


# Exact source rows: Chr9900.e2m SHA256
# 079b444c3ff146717b4f75f3e71aa450c410fbb353765c08eb67150df89143a2.
# Grammar and field applicability are independently frozen under
# research/cm551_J90268_04/decoding_certainty/definition_{operator_semantics,reciprocal_applicability}.
RECIPROCAL_ROWS = frozenset({
    ("EPBSFLIC", "112F", 6), ("EPBSRPIC", "112F", 8),
    ("EPCQFLIC", "112B", 6), ("EPCQRPIC", "112B", 8),
    ("EPCVFLIC", "10B7", 6), ("EPCVRPIC", "10B7", 8),
    ("EPFLIXRT", "10B4", 0),
    ("EPFTFLIC", "1131", 6), ("EPFTRPIC", "1131", 8),
    ("EPIMFLIC", "112C", 6), ("EPIMRPIC", "112C", 8),
    ("EPO2FLIC", "112D", 6), ("EPO2RPIC", "112D", 8),
})


def reciprocal_readonly(rec: dict) -> bool:
    return (type(rec.get("offset")) is int
            and (rec.get("name"), rec.get("itn"), rec.get("offset")) in RECIPROCAL_ROWS
            and rec.get("axis") == "N" and rec.get("e2m_class") == "N"
            and type(rec.get("size")) is int and rec["size"] == 2
            and rec.get("signed") is False and rec.get("signed_raw") == "U"
            and rec.get("subfile") == "37"
            and rec.get("scale_raw") == "/0.00390625" and rec.get("add_raw") == "0")


def _reciprocal_metadata() -> dict:
    return {"scale": None, "add": None,
            "conversion_kind": "reciprocal_product_readonly",
            "conversion_status": "reciprocal_catalog_readonly",
            "conversion_reason": "Source-bound catalog reciprocal; read-only; physical units unverified",
            "conversion_formula": "1 / (raw * binary32(0.00390625))",
            "conversion_factor": struct.unpack(">f", struct.pack(">f", 0.00390625))[0]}


def project_reciprocal(raw, rec: dict):
    """Forward display only. No inverse or edit authority is supplied."""
    if not reciprocal_readonly(rec) or type(raw) is not int or not 1 <= raw <= 65535:
        return None
    return 1.0 / (raw * _reciprocal_metadata()["conversion_factor"])


def projection_reason(raw, rec: dict) -> str:
    if reciprocal_readonly(rec):
        return "reciprocal-readonly" if project_reciprocal(raw, rec) is not None else "invalid-reciprocal-domain"
    return ""


def from_metadata(row: dict) -> dict:
    if reciprocal_readonly(row):
        return _reciprocal_metadata()
    # A parsed-looking legacy numeric default must not hide an unsupported token.
    for key in ("scale_raw", "add_raw"):
        if row.get(key) not in (None, "") and numeric_literal(row[key]) is None:
            return _unknown("Unsupported or nonfinite raw conversion token; operator semantics are unproved")
    if row.get("conversion_status") == "unknown_conversion":
        return _unknown(row.get("conversion_reason") or "Unknown catalog conversion")
    scale, add = numeric_literal(row.get("scale")), numeric_literal(row.get("add"))
    if scale is None or add is None:
        return _unknown("Missing or nonfinite numeric base conversion metadata")
    for key, coefficient in (("scale_raw", scale), ("add_raw", add)):
        if row.get(key) not in (None, "") and numeric_literal(row[key]) != coefficient:
            return _unknown("Numeric base coefficients disagree with raw conversion literals")
    return {"scale": scale, "add": add, "conversion_status": "numeric_catalog",
            "conversion_reason": "Finite catalog linear coefficients; physical units remain unverified"}


def readable_conversion(rec: dict) -> bool:
    # Public record consumers must enforce the same contract as load_meta.
    return from_metadata(rec)["conversion_status"] != "unknown_conversion"


def known_conversion(rec: dict) -> bool:
    """Compatibility name for readable conversion, never write permission."""
    return readable_conversion(rec)


def invertible_conversion(rec: dict) -> bool:
    return (known_conversion(rec) and not reciprocal_readonly(rec)
            and numeric_literal(rec.get("scale")) is not None
            and numeric_literal(rec.get("scale")) != 0)


def require_conversion(rec: dict) -> None:
    if not known_conversion(rec):
        raise ValueError("Unknown conversion: physical projection and editing are unavailable; raw annotations are retained")


def writable_conversion(rec: dict) -> bool:
    return invertible_conversion(rec)


def require_writable_conversion(rec: dict) -> None:
    require_conversion(rec)
    if reciprocal_readonly(rec):
        raise ValueError("reciprocal-readonly: inverse and raw/physical editing are unavailable")
    if not writable_conversion(rec):
        raise ValueError("noninvertible-conversion: editing is unavailable")
