"""Contract-driven data quality checks, quarantine and client data requests.

Rules come from contracts/client_transactions.yaml, not from code, so a PM can
change what "good" means without touching the checks.

Two levels of failure:
  * a REQUIRED FIELD is not mapped at all  -> the whole load is blocked
  * individual ROWS fail a rule            -> those rows are quarantined,
                                              the valid rows can still load
"""
from collections import defaultdict

import pandas as pd


def evaluate(df: pd.DataFrame, contract: dict, parse_failed: dict | None = None) -> dict:
    """Check a canonical dataframe against the contract.

    parse_failed: {field: boolean Series} marking values that existed in the
    source but could not be converted (reported as 'unparseable_value').
    Row numbers in the report are CSV line numbers (header = line 1).
    """
    parse_failed = parse_failed or {}
    n = len(df)
    row_reasons = defaultdict(list)       # positional row -> [(rule, field)]
    missing_fields = []

    for f in contract["fields"]:
        name = f["name"]
        if name not in df.columns:
            if f.get("required"):
                missing_fields.append(name)
            continue

        s = df[name].reset_index(drop=True)
        pf = parse_failed.get(name)
        pf = pf.reset_index(drop=True) if pf is not None else pd.Series(False, index=s.index)

        for i in s.index[pf]:
            row_reasons[i].append(("unparseable_value", name))

        if f.get("required"):
            for i in s.index[s.isna() & ~pf]:
                row_reasons[i].append(("required_value_missing", name))

        if f.get("unique"):
            for i in s.index[s.notna() & s.duplicated(keep="first")]:
                row_reasons[i].append(("duplicate_value", name))

        if f.get("allowed"):
            bad = s.notna() & ~s.isin(f["allowed"])
            for i in s.index[bad]:
                row_reasons[i].append(("value_not_allowed", name))

        if "min" in f or "max" in f:
            if f["type"] == "date":
                lo = pd.Timestamp(f["min"]) if "min" in f else None
                hi = pd.Timestamp(f["max"]) if "max" in f else None
            else:
                lo, hi = f.get("min"), f.get("max")
            bad = pd.Series(False, index=s.index)
            if lo is not None:
                bad |= s < lo
            if hi is not None:
                bad |= s > hi
            for i in s.index[bad.fillna(False)]:
                row_reasons[i].append(("out_of_range", name))

    by_rule = defaultdict(list)
    for i, reasons in row_reasons.items():
        for rule, field in reasons:
            by_rule[(rule, field)].append(i + 2)    # +2: header line + 1-based

    rules = [{"rule": r, "field": f, "count": len(lines), "example_lines": sorted(lines)[:5]}
             for (r, f), lines in by_rule.items()]
    rules.sort(key=lambda x: -x["count"])

    bad_rows = set(row_reasons)
    valid_mask = pd.Series([i not in bad_rows for i in range(n)], index=df.index)
    return {
        "total_rows": n,
        "valid_rows": int(valid_mask.sum()),
        "quarantined_rows": n - int(valid_mask.sum()),
        "missing_required_fields": missing_fields,
        "can_load": not missing_fields and int(valid_mask.sum()) > 0,
        "rules": rules,
        "valid_mask": valid_mask,
        "row_reasons": {i + 2: [f"{r}:{f}" for r, f in rs] for i, rs in row_reasons.items()},
    }


def draft_client_data_request(client_name: str, report: dict) -> str:
    """Plain-text note to send back to the client. Lists rules, counts and
    line numbers only. It never includes data values (privacy by design)."""
    lines = [f"Client Data Request for {client_name}", ""]
    if report["missing_required_fields"]:
        lines.append("We could not find these required fields in the file:")
        lines += [f"  - {f}" for f in report["missing_required_fields"]]
        lines.append("")
    if report["rules"]:
        lines.append("These rows failed validation and were set aside (CSV line numbers):")
        for r in report["rules"]:
            ex = ", ".join(map(str, r["example_lines"]))
            lines.append(f"  - {r['rule']} on '{r['field']}': {r['count']} row(s), e.g. lines {ex}")
        lines.append("")
    if len(lines) == 2:
        lines.append("No issues found.")
    else:
        lines.append("Please correct or confirm these items and resend the affected rows.")
    return "\n".join(lines)
