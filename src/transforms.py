"""Deterministic format inference and transforms.

Design decision: the LLM decides WHAT a column means (semantic mapping).
Plain code decides HOW to convert it (date formats, units, thousands
separators), because that must be exact, testable and repeatable.
"""
import re
from collections import Counter

import pandas as pd

from .pii import tokenize

DATE_SHAPE = re.compile(r"^(\d{1,4})([/\-.])(\d{1,2})\2(\d{1,4})$")
NUMERIC_RE = re.compile(r"^-?\d{1,3}(,\d{3})*(\.\d+)?$|^-?\d+(\.\d+)?$")


def infer_date_format(values) -> tuple[str, str | None]:
    """Return (name, strptime_format). name is one of:
    iso, dmy, mdy, compact, ambiguous, unknown.
    'ambiguous' means 04/05/2026 could be 4 May or 5 April: a human must decide.
    """
    vals = [str(v).strip() for v in values if pd.notna(v) and str(v).strip() != ""]
    if not vals:
        return "unknown", None

    if sum(bool(re.fullmatch(r"\d{8}", v)) for v in vals) / len(vals) >= 0.9:
        return "compact", "%Y%m%d"

    matches = [DATE_SHAPE.match(v) for v in vals]
    good = [m for m in matches if m]
    if len(good) / len(vals) < 0.9:
        return "unknown", None

    sep = Counter(m.group(2) for m in good).most_common(1)[0][0]
    if all(len(m.group(1)) == 4 for m in good):
        return "iso", f"%Y{sep}%m{sep}%d"
    if all(len(m.group(4)) == 4 for m in good):
        first = [int(m.group(1)) for m in good]
        second = [int(m.group(3)) for m in good]
        if any(a > 12 for a in first):
            return "dmy", f"%d{sep}%m{sep}%Y"
        if any(b > 12 for b in second):
            return "mdy", f"%m{sep}%d{sep}%Y"
        return "ambiguous", f"%d{sep}%m{sep}%Y"   # day-first default, flagged for review
    return "unknown", None


def to_number(series: pd.Series) -> pd.Series:
    """'1,234.50' -> 1234.5. Limitation: European '1.234,50' is NOT handled."""
    s = series.astype("string").str.replace(r"[^0-9.\-]", "", regex=True)
    s = s.replace("", pd.NA)
    return pd.to_numeric(s, errors="coerce")


def infer_amount_transform(column_name: str, series: pd.Series) -> str:
    tokens = set(tokenize(column_name))
    if tokens & {"cents", "minor"}:
        return "cents_to_units"
    return "numeric"


def normalize_allowed(series: pd.Series, allowed: list) -> pd.Series:
    lookup = {str(a).lower(): a for a in allowed}
    s = series.astype("string").str.strip()
    return s.map(lambda v: lookup.get(v.lower(), v), na_action="ignore")


def transform_column(source: pd.Series, source_name: str, field: dict):
    """Convert one source column to a contract field.

    Returns (converted_series, transform_name, parse_failed_mask) where
    parse_failed_mask is True for values that existed in the source but could
    not be converted (so we can tell 'missing' from 'unparseable').
    """
    ftype = field["type"]
    present = source.notna() & (source.astype("string").str.strip() != "")

    if ftype == "date":
        name, fmt = infer_date_format(source)
        if fmt is None:
            out = pd.Series(pd.NaT, index=source.index, dtype="datetime64[ns]")
            name = "unknown"
        else:
            out = pd.to_datetime(source.astype("string").str.strip(), format=fmt, errors="coerce")
        return out, f"date:{name}", present & out.isna()

    if ftype == "decimal":
        name = infer_amount_transform(source_name, source)
        out = to_number(source)
        if name == "cents_to_units":
            out = out / 100
        out = out.round(2)
        return out, f"amount:{name}", present & out.isna()

    out = source.astype("string").str.strip()
    out = out.replace("", pd.NA)
    if field.get("allowed"):
        out = normalize_allowed(out, field["allowed"])
        return out, "string:case_normalised", pd.Series(False, index=source.index)
    return out, "string:strip", pd.Series(False, index=source.index)
