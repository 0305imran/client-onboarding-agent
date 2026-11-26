"""Evaluate a mapper against the golden mappings.

Run:
  python -m src.evaluate                       # heuristic mapper, no API key needed
  python -m src.evaluate --llm                 # LLM mapper (needs ANTHROPIC_API_KEY)
  python -m src.evaluate --write docs/EVAL_RESULTS.md

Metrics (see docs/METRICS.md):
  mapping accuracy   share of columns where proposal == golden target
  edit rate          1 - accuracy (what a reviewer must change)
  PII leaks          sensitive columns that ended up mapped into the output (must be 0)
  valid-row share    rows passing the contract after the PROPOSED mapping,
                     compared with the golden mapping

Caveat: the sample data and the heuristic were both written by the same person,
so scores on client_a..c are optimistic. client_d is the hold-out set.
"""
import argparse
import json
from datetime import date
from pathlib import Path

import pandas as pd

from . import pipeline
from .contract import EXCLUDE, field_names, load_contract
from .mapper import propose_mapping_heuristic, propose_mapping_llm
from .profile import profile_dataframe

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def evaluate_client(fname: str, golden: dict, contract: dict, use_llm: bool) -> dict:
    df = pd.read_csv(DATA_DIR / fname)
    profiles = profile_dataframe(df)
    proposals = (propose_mapping_llm(profiles, contract) if use_llm
                 else propose_mapping_heuristic(profiles, contract))
    wrong = [(p["source"], p["target"], golden[p["source"]])
             for p in proposals if p["target"] != golden[p["source"]]]
    fields = set(field_names(contract))
    leaks = [p["source"] for p in proposals
             if golden[p["source"]] == EXCLUDE and p["target"] in fields]

    _, _, rep_prop = pipeline.run(df, proposals, contract)
    gold_map = [{"source": k, "target": v} for k, v in golden.items()]
    _, _, rep_gold = pipeline.run(df, gold_map, contract)
    n = len(proposals)
    return {
        "client": fname, "columns": n, "correct": n - len(wrong),
        "accuracy": (n - len(wrong)) / n, "wrong": wrong, "pii_leaks": len(leaks),
        "blocked": not rep_prop["can_load"], "missing": rep_prop["missing_required_fields"],
        "valid_proposed": rep_prop["valid_rows"], "valid_golden": rep_gold["valid_rows"],
        "total_rows": rep_gold["total_rows"],
    }


def render(results: list[dict], label: str) -> str:
    lines = [f"# Evaluation results ({label})", "",
             f"Run on {date.today().isoformat()}. Synthetic data only. "
             "Scores on clients A-C are optimistic (same author wrote data and mapper); "
             "client D is the hold-out set.", "",
             "| Client | Columns | Correct | Accuracy | Edit rate | PII leaks | Load blocked? | "
             "Valid rows (proposed / golden) |",
             "|---|---|---|---|---|---|---|---|"]
    for r in results:
        lines.append(
            f"| {r['client']} | {r['columns']} | {r['correct']} | {r['accuracy']:.0%} | "
            f"{1 - r['accuracy']:.0%} | {r['pii_leaks']} | "
            f"{'yes (missing ' + ', '.join(r['missing']) + ')' if r['blocked'] else 'no'} | "
            f"{'n/a (blocked)' if r['blocked'] else r['valid_proposed']} / "
            f"{r['valid_golden']} of {r['total_rows']} |")
    tot_c = sum(r["columns"] for r in results)
    tot_ok = sum(r["correct"] for r in results)
    lines += ["", f"**Overall:** {tot_ok}/{tot_c} columns correct ({tot_ok / tot_c:.0%}).", ""]
    misses = [(r["client"], *w) for r in results for w in r["wrong"]]
    if misses:
        lines += ["## Columns a reviewer would have to fix", "",
                  "| Client | Column | Proposed | Correct |", "|---|---|---|---|"]
        lines += [f"| {c} | {s} | {p} | {g} |" for c, s, p, g in misses]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="use the LLM mapper (needs ANTHROPIC_API_KEY)")
    ap.add_argument("--write", help="write markdown results to this path")
    args = ap.parse_args()

    contract = load_contract()
    golden_all = json.loads((DATA_DIR / "golden_mappings.json").read_text(encoding="utf-8"))
    results = [evaluate_client(f, g, contract, args.llm) for f, g in golden_all.items()]
    text = render(results, "LLM mapper" if args.llm else "heuristic mapper")
    print(text)
    if args.write:
        Path(args.write).write_text(text, encoding="utf-8")
        print(f"wrote {args.write}")


if __name__ == "__main__":
    main()
