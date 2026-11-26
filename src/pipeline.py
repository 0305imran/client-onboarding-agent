"""Apply an approved mapping to a client file and validate the result."""
import pandas as pd

from .contract import EXCLUDE, UNMAPPED, field_names, get_field
from .quality import evaluate
from .transforms import transform_column


def validate_mapping(mapping: list[dict], contract: dict, pii_sources: set[str]) -> list[str]:
    """Return problems that must block loading ([] if the mapping is acceptable)."""
    problems, used = [], {}
    fields = set(field_names(contract))
    for m in mapping:
        src, tgt = m["source"], m["target"]
        if src in pii_sources and tgt != EXCLUDE:
            problems.append(f"'{src}' is sensitive and must be excluded (policy), not mapped to '{tgt}'")
        if tgt in fields:
            if tgt in used:
                problems.append(f"'{tgt}' is mapped from both '{used[tgt]}' and '{src}'")
            used[tgt] = src
        elif tgt not in (UNMAPPED, EXCLUDE):
            problems.append(f"'{src}' has an unknown target '{tgt}'")
    return problems


def apply_mapping(df: pd.DataFrame, mapping: list[dict], contract: dict):
    """Return (canonical_df, notes, parse_failed). Excluded/unmapped columns are dropped."""
    out, notes, parse_failed = {}, {}, {}
    for m in mapping:
        tgt = m["target"]
        if tgt in (UNMAPPED, EXCLUDE) or tgt not in field_names(contract):
            continue
        series, transform, failed = transform_column(df[m["source"]], m["source"], get_field(contract, tgt))
        out[tgt] = series
        notes[tgt] = {"source": m["source"], "transform": transform,
                      "unparseable": int(failed.sum())}
        parse_failed[tgt] = failed
    canonical = pd.DataFrame(out, index=df.index)
    return canonical, notes, parse_failed


def run(df: pd.DataFrame, mapping: list[dict], contract: dict):
    canonical, notes, parse_failed = apply_mapping(df, mapping, contract)
    report = evaluate(canonical, contract, parse_failed)
    return canonical, notes, report
