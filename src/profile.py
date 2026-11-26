"""Column profiling: what we know about a column, and what we may share.

Privacy rule (see docs/RESPONSIBLE_AI_AND_PRIVACY.md):
  * PII/PCI columns       -> header only, values withheld
  * low-cardinality text  -> the small set of distinct values (a value domain,
                             e.g. currency codes) may be shared
  * everything else       -> only masked SHAPES like 'S999' or '99/99/9999'
Raw row values never leave this machine.
"""
import pandas as pd

from .pii import detect_pii, mask_value, tokenize
from .transforms import NUMERIC_RE, infer_date_format


def profile_column(name: str, series: pd.Series, share_domains: bool = True,
                   max_domain: int = 12) -> dict:
    vals = series.dropna().astype(str).str.strip()
    vals = vals[vals != ""]
    n_rows, n_vals = len(series), len(vals)
    distinct = int(vals.nunique()) if n_vals else 0

    pii = detect_pii(name, series)
    date_name, _ = infer_date_format(vals)
    numeric_share = float(vals.map(lambda v: bool(NUMERIC_RE.match(v))).mean()) if n_vals else 0.0

    domain = None
    if (share_domains and not pii and 0 < distinct <= max_domain
            and not all(NUMERIC_RE.match(v) for v in vals.unique())
            and all(len(v) <= 20 for v in vals.unique())):
        domain = sorted(vals.unique().tolist())

    shapes = sorted({mask_value(v) for v in vals.head(200)})[:4] if n_vals else []

    return {
        "name": name,
        "tokens": tokenize(name),
        "n_rows": n_rows,
        "null_share": round(1 - n_vals / n_rows, 3) if n_rows else 0.0,
        "distinct": distinct,
        "unique_ratio": round(distinct / n_vals, 3) if n_vals else 0.0,
        "date_format": date_name,
        "date_like": date_name != "unknown",
        "numeric_share": round(numeric_share, 3),
        "pii": pii,
        "domain": domain,
        "shapes": shapes,
    }


def profile_dataframe(df: pd.DataFrame, share_domains: bool = True) -> list[dict]:
    return [profile_column(c, df[c], share_domains) for c in df.columns]


def shareable_view(p: dict) -> dict:
    """The ONLY facts about a column that may be sent to an external LLM."""
    view = {"column": p["name"], "null_share": p["null_share"], "distinct_values": p["distinct"]}
    if p["pii"]:
        view["note"] = "sensitive column detected; values withheld"
    elif p["domain"] is not None:
        view["value_domain"] = p["domain"]
    else:
        view["value_shapes"] = p["shapes"]
        view["looks_like_date"] = p["date_like"]
        view["looks_numeric"] = p["numeric_share"] >= 0.9
    return view
