"""Mapping agent: propose source column -> contract field, with confidence.

Two proposers share one output shape:
  * propose_mapping_heuristic  - no API key needed; token weights + value signals
  * propose_mapping_llm        - asks an LLM, using only shareable column facts

Both then pass through enforce_policy(): sensitive columns are forced to
__EXCLUDE__ in code, so the model cannot map PII into the output.

A proposal is a dict:
  {source, target, confidence (0..1), rationale, proposer}
Note: confidence from the heuristic is a rough score; a number an LLM reports
about itself is NOT calibrated. Treat both as routing hints, never as truth.
"""
import json
import os

from .contract import EXCLUDE, UNMAPPED, field_names, valid_targets
from .profile import shareable_view

MIN_ASSIGN_SCORE = 0.3
NEEDS_ATTENTION_BELOW = 0.6

# Token weights per contract field (generic tokens like 'id' are weak on purpose).
FIELD_TOKENS = {
    "transaction_id": {"txn": 1, "transaction": 1, "trans": .8, "receipt": .8, "order": .5,
                       "id": .3, "number": .3, "num": .3, "no": .3},
    "transaction_date": {"date": 1, "posted": .6, "posting": .6, "time": .5, "day": .4},
    "amount": {"amt": 1, "amount": 1, "total": .8, "value": .7, "price": .5, "sum": .5, "cents": .3},
    "currency": {"currency": 1, "ccy": 1, "cur": 1, "curr": 1, "code": .2},
    "store_id": {"store": 1, "outlet": 1, "shop": .8, "loc": .8, "location": .8,
                 "branch": .7, "site": .6, "code": .2, "id": .3},
    "product_category": {"category": 1, "dept": .9, "department": .9, "group": .6,
                         "item": .4, "product": .6, "class": .5, "type": .3},
    "customer_ref": {"customer": .9, "cust": .9, "shopper": .9, "member": .8, "loyalty": .8,
                     "ref": .3, "id": .3, "no": .3, "number": .3},
}


def _score(profile: dict, field: dict) -> tuple[float, list[str]]:
    weights = FIELD_TOKENS.get(field["name"], {})
    hits = [t for t in profile["tokens"] if t in weights]
    score = min(1.0, sum(weights[t] for t in hits))
    why = [f"name tokens {hits}"] if hits else []
    ftype, fname = field["type"], field["name"]

    if fname == "transaction_id" and profile["unique_ratio"] >= 0.95 and profile["distinct"] > 20:
        score += 0.4
        why.append("values are almost all unique")
    if ftype == "date":
        if profile["date_like"]:
            score += 0.4
            why.append(f"values look like dates ({profile['date_format']})")
        else:
            score -= 0.5
    elif ftype == "decimal":
        if profile["date_like"]:
            score -= 0.5
        elif profile["numeric_share"] >= 0.9:
            score += 0.2
            why.append("values are numeric")
        else:
            score -= 0.5
    else:
        if profile["date_like"]:
            score -= 0.5
        if fname == "currency" and profile["domain"] and all(
                len(v) == 3 and v.isalpha() for v in profile["domain"]):
            score += 0.4
            why.append("values look like 3-letter codes")
        if fname == "product_category" and profile["domain"]:
            score += 0.2
            why.append("small set of text values")
    return max(0.0, min(1.0, score)), why


def propose_mapping_heuristic(profiles: list[dict], contract: dict) -> list[dict]:
    fields = contract["fields"]
    proposals = {}
    candidates = []
    for p in profiles:
        if p["pii"]:
            continue
        for f in fields:
            s, why = _score(p, f)
            candidates.append((s, p["name"], f["name"], why, p))

    taken_cols, taken_fields = set(), set()
    for s, col, fname, why, p in sorted(candidates, key=lambda c: (-c[0], c[1], c[2])):
        if s < MIN_ASSIGN_SCORE or col in taken_cols or fname in taken_fields:
            continue
        conf, notes = s, list(why)
        if p["date_format"] == "ambiguous" and fname == "transaction_date":
            conf = min(conf, 0.5)
            notes.append("day/month order is ambiguous - defaulting to day-first, please confirm")
        proposals[col] = {"source": col, "target": fname, "confidence": round(conf, 2),
                          "rationale": "; ".join(notes) or "best available match",
                          "proposer": "heuristic"}
        taken_cols.add(col)
        taken_fields.add(fname)

    for p in profiles:
        if p["name"] not in proposals:
            proposals[p["name"]] = {"source": p["name"], "target": UNMAPPED, "confidence": 0.0,
                                    "rationale": "no contract field matched with enough confidence",
                                    "proposer": "heuristic"}
    return enforce_policy([proposals[p["name"]] for p in profiles], profiles)


def enforce_policy(proposals: list[dict], profiles: list[dict]) -> list[dict]:
    """Hard guardrail: sensitive columns are excluded regardless of proposer."""
    by_name = {p["name"]: p for p in profiles}
    out = []
    for pr in proposals:
        pii = by_name[pr["source"]]["pii"]
        if pii:
            pr = {**pr, "target": EXCLUDE, "confidence": 0.95,
                  "rationale": "policy: " + "; ".join(pii)}
        out.append(pr)
    return out


# ---------------------------------------------------------------- LLM proposer
SYSTEM_PROMPT = (
    "You map columns of a client data file to a canonical data contract. "
    "You only see column names and privacy-safe summaries, never raw rows. "
    "Reply with JSON only."
)


def build_llm_prompt(profiles: list[dict], contract: dict) -> str:
    fields = [{"name": f["name"], "type": f["type"], "description": f.get("description", "").strip()}
              for f in contract["fields"]]
    return json.dumps({
        "task": ("For every source column choose exactly one target: a contract field name, "
                 f"'{UNMAPPED}' if no field fits, or '{EXCLUDE}' if the column holds personal "
                 "or payment data. Each contract field may be used at most once."),
        "contract_fields": fields,
        "source_columns": [shareable_view(p) for p in profiles],
        "response_format": [{"source": "<column>", "target": "<field|__UNMAPPED__|__EXCLUDE__>",
                             "confidence": "0..1", "rationale": "one short sentence"}],
    }, indent=2)


def parse_llm_response(text: str, profiles: list[dict], contract: dict) -> list[dict]:
    allowed = set(valid_targets(contract))
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end == -1:
        raise ValueError("no JSON array in model reply")
    raw = json.loads(text[start:end + 1])
    seen_fields, by_source = set(), {}
    for item in raw:
        src, tgt = item.get("source"), item.get("target")
        if src not in {p["name"] for p in profiles} or tgt not in allowed:
            continue                         # ignore invented columns / invalid targets
        if tgt in field_names(contract):
            if tgt in seen_fields:
                tgt = UNMAPPED               # a field can only be used once
            seen_fields.add(tgt)
        try:
            conf = max(0.0, min(1.0, float(item.get("confidence", 0))))
        except (TypeError, ValueError):
            conf = 0.0
        by_source[src] = {"source": src, "target": tgt, "confidence": round(conf, 2),
                          "rationale": str(item.get("rationale", ""))[:200], "proposer": "llm"}
    out = []
    for p in profiles:
        out.append(by_source.get(p["name"], {
            "source": p["name"], "target": UNMAPPED, "confidence": 0.0,
            "rationale": "model gave no valid answer for this column", "proposer": "llm"}))
    return enforce_policy(out, profiles)


def propose_mapping_llm(profiles: list[dict], contract: dict, client=None,
                        model: str | None = None) -> list[dict]:
    """Ask an LLM. `client` can be injected (used by tests). If anything goes
    wrong (no key, API error, unparseable reply) fall back to the heuristic."""
    try:
        if client is None:
            import anthropic
            client = anthropic.Anthropic()   # reads ANTHROPIC_API_KEY from the environment
        model = model or os.environ.get("ONBOARD_MODEL", "claude-sonnet-5-5")
        resp = client.messages.create(
            model=model, max_tokens=2000, system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_llm_prompt(profiles, contract)}],
        )
        return parse_llm_response(resp.content[0].text, profiles, contract)
    except Exception as exc:                 # deliberate: never block onboarding on the model
        fallback = propose_mapping_heuristic(profiles, contract)
        for pr in fallback:
            pr["rationale"] += f" [LLM unavailable, used heuristic: {type(exc).__name__}]"
        return fallback
