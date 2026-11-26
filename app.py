"""Human-in-the-loop review UI.   Run:  streamlit run app.py

Flow: pick a client file -> agent proposes a mapping -> the reviewer approves or
changes EVERY column -> apply -> quality report, quarantine, client data request.
Sensitive columns are locked to 'excluded' by policy. Every decision is written
to out/audit_log.jsonl (no data values are logged).
"""
import os
from pathlib import Path

import pandas as pd
import streamlit as st

from src import audit, mapper, pipeline, quality
from src.contract import EXCLUDE, UNMAPPED, field_names, load_contract
from src.profile import profile_dataframe

ROOT = Path(__file__).resolve().parent
DATA_DIR, OUT_DIR = ROOT / "data", ROOT / "out"
AUDIT_LOG = OUT_DIR / "audit_log.jsonl"

st.set_page_config(page_title="Client data onboarding (prototype)", layout="wide")
st.title("Client data onboarding: agent proposes, human decides")
st.caption("Prototype on synthetic data only. The agent never loads anything without your approval.")

contract = load_contract()
targets = field_names(contract) + [UNMAPPED, EXCLUDE]

files = sorted(DATA_DIR.glob("client_*.csv"))
if not files:
    st.error("No data found. Run:  python -m src.generate_data")
    st.stop()

with st.sidebar:
    reviewer = st.text_input("Reviewer", value="reviewer@example.com")
    fname = st.selectbox("Client file", [f.name for f in files])
    llm_ready = bool(os.environ.get("ANTHROPIC_API_KEY"))
    choice = st.radio("Mapping agent", ["Heuristic (no API key)", "LLM"], index=0,
                      help="LLM needs ANTHROPIC_API_KEY. Only column names and privacy-safe "
                           "summaries are sent, never raw rows.")
    if choice == "LLM" and not llm_ready:
        st.warning("ANTHROPIC_API_KEY is not set: the LLM option falls back to the heuristic.")
    st.divider()
    st.markdown("**Confidence below "
                f"{mapper.NEEDS_ATTENTION_BELOW:.0%}** is flagged for attention. "
                "Every column still needs your explicit approval.")

df = pd.read_csv(DATA_DIR / fname)
profiles = profile_dataframe(df)
by_name = {p["name"]: p for p in profiles}
state_key = f"{fname}|{choice}"

if st.button("Generate proposal") or state_key in st.session_state:
    if state_key not in st.session_state:
        st.session_state[state_key] = (
            mapper.propose_mapping_llm(profiles, contract) if choice == "LLM"
            else mapper.propose_mapping_heuristic(profiles, contract))
    proposals = st.session_state[state_key]

    st.subheader(f"Review mapping for {fname}")
    st.write(f"{len(df)} rows, {len(df.columns)} columns. Tick **Approve** on each row when you are happy.")

    header = st.columns([2, 3, 2, 1, 3, 2, 1])
    for col, label in zip(header, ["Source column", "What the agent saw", "Proposed", "Conf.",
                                   "Why", "Your target", "Approve"]):
        col.markdown(f"**{label}**")

    decisions = []
    for i, p in enumerate(proposals):
        prof = by_name[p["source"]]
        locked = bool(prof["pii"])
        c = st.columns([2, 3, 2, 1, 3, 2, 1])
        c[0].write(p["source"])
        seen = ("withheld (sensitive)" if locked
                else (", ".join(prof["domain"]) if prof["domain"] else " | ".join(prof["shapes"])))
        c[1].caption(seen)
        c[2].write(p["target"])
        flag = " ⚠️" if p["confidence"] < mapper.NEEDS_ATTENTION_BELOW and not locked else ""
        c[3].write(f"{p['confidence']:.0%}{flag}")
        c[4].caption(p["rationale"])
        key = f"{state_key}|{i}"
        target = c[5].selectbox("target", targets, index=targets.index(p["target"]),
                                key=f"tgt|{key}", label_visibility="collapsed", disabled=locked)
        approved = c[6].checkbox("approve", key=f"ok|{key}", label_visibility="collapsed")
        decisions.append({"source": p["source"], "target": target, "approved": approved,
                          "proposed": p["target"]})

    pending = [d["source"] for d in decisions if not d["approved"]]
    if pending:
        st.info(f"{len(pending)} column(s) still need a decision: {', '.join(pending)}")

    if st.button("Apply approved mapping", disabled=bool(pending)):
        mapping = [{"source": d["source"], "target": d["target"]} for d in decisions]
        pii_sources = {p["name"] for p in profiles if p["pii"]}
        problems = pipeline.validate_mapping(mapping, contract, pii_sources)
        if problems:
            for msg in problems:
                st.error(msg)
        else:
            for d in decisions:
                audit.log_event(AUDIT_LOG, reviewer=reviewer, client_file=fname, column=d["source"],
                                action="approved_as_proposed" if d["target"] == d["proposed"] else "edited",
                                proposed=d["proposed"], final=d["target"],
                                mapper=choice)
            canonical, notes, report = pipeline.run(df, mapping, contract)
            edits = sum(d["target"] != d["proposed"] for d in decisions)
            st.session_state["result"] = (fname, canonical, notes, report, edits, len(decisions))
            OUT_DIR.mkdir(exist_ok=True)
            valid = canonical[report["valid_mask"]]
            quarantined = canonical[~report["valid_mask"]].copy()
            quarantined["_reasons"] = [", ".join(report["row_reasons"].get(i + 2, []))
                                       for i in quarantined.index]
            if report["can_load"]:
                valid.to_csv(OUT_DIR / f"{Path(fname).stem}_canonical.csv", index=False)
            quarantined.to_csv(OUT_DIR / f"{Path(fname).stem}_quarantine.csv", index=False)

if "result" in st.session_state:
    rf, canonical, notes, report, edits, total = st.session_state["result"]
    st.divider()
    st.subheader(f"Result for {rf}")
    m = st.columns(4)
    m[0].metric("Columns reviewed", total)
    m[1].metric("Edited by reviewer", f"{edits} ({edits / total:.0%})")
    m[2].metric("Valid rows", f"{report['valid_rows']} / {report['total_rows']}")
    m[3].metric("Quarantined rows", report["quarantined_rows"])

    if report["missing_required_fields"]:
        st.error("Load blocked. Required fields not mapped: "
                 + ", ".join(report["missing_required_fields"]))
    else:
        st.success("Required fields present. Valid rows written to out/ (simulated load).")

    st.markdown("**Transforms applied**")
    st.dataframe(pd.DataFrame([{"field": k, **v} for k, v in notes.items()]), hide_index=True)
    if report["rules"]:
        st.markdown("**Failed rules**")
        st.dataframe(pd.DataFrame(report["rules"]), hide_index=True)
    st.markdown("**Draft Client Data Request** (rule names and line numbers only, no data values)")
    st.code(quality.draft_client_data_request(rf, report), language="text")
    st.markdown("**Audit log (latest decisions)**")
    st.dataframe(pd.DataFrame(audit.read_log(AUDIT_LOG)).tail(15), hide_index=True)
