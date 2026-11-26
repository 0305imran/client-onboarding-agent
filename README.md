# Client data onboarding agent (prototype)

A small, working prototype of **AI-assisted client data onboarding with a human in control**. An agent proposes how each column of a messy client file maps to a data contract; a reviewer approves or edits every column; deterministic code converts formats and validates rows; bad rows are quarantined and a client data request is drafted.

**Synthetic data only.** Nothing here comes from a real client or employer.

## Why this exists

Onboarding each new client's data is mostly manual: work out what columns mean, reshape them, find problems, ask the client to fix them. This project explores which parts an agent can do, which parts must stay deterministic, and where a human must stay in the loop.

## What it demonstrates

| Capability | Where |
|---|---|
| Data contract as the single source of truth | `contracts/client_transactions.yaml` |
| Agent that proposes mappings (heuristic and LLM) with confidence and rationale | `src/mapper.py` |
| Privacy guardrails in code: PII and card-number detection, forced exclusion, privacy-safe prompts | `src/pii.py`, `src/profile.py` |
| Deterministic transforms (dates, separators, cents to units) | `src/transforms.py` |
| Contract-driven quality checks, quarantine, client data request | `src/quality.py`, `src/pipeline.py` |
| Human review UI and audit log | `app.py`, `src/audit.py` |
| Evaluation against a golden set, with a hold-out client | `src/evaluate.py`, `docs/EVAL_RESULTS.md` |
| Product, privacy and metrics documents | `docs/` |

## Quick start

Tested with Python 3.13, pandas 3.0.5, Streamlit 1.67.0, anthropic 2.14.0 (other versions may work).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m src.generate_data        # creates data/*.csv and golden mappings
python -m pytest -q                # 21 tests
python -m src.evaluate             # accuracy on the golden set
streamlit run app.py               # the review UI
```

The heuristic agent needs no API key. To try the LLM agent: `export ANTHROPIC_API_KEY=...` (never commit it), then choose **LLM** in the sidebar or run `python -m src.evaluate --llm`. Check the current Anthropic SDK documentation for model names; override the default with `ONBOARD_MODEL`.

## Current results (heuristic agent, synthetic data)

33 of 35 columns mapped correctly overall. 100% on clients A-C, which are optimistic because the same author wrote the data and the mapper. **80% on the hold-out client D** (the two misses are reported in `docs/EVAL_RESULTS.md`). Zero sensitive columns mapped into output. The golden mapping surfaces exactly the 11 injected defects in every file. The LLM agent is tested with a stub; its live accuracy is not claimed here.

## Design principles

1. **The model is advisory; code is authoritative.** Privacy and validity are enforced outside the model and covered by tests.
2. **The model decides meaning; code decides conversion.** Dates and units must be exact.
3. **Humans approve every column.** Autonomy should be earned with measured accuracy.
4. **Say when you are unsure.** Ambiguous dates lower confidence and ask a person.

## Limits

Four small synthetic files; one contract; CSV only; heuristic vocabulary is hand-written; detection patterns are examples, not a full PII/PCI taxonomy; no time-saving measurement yet (method in `docs/METRICS.md`); not PCI or privacy compliant, and no claim of either.

## Repository map

```
app.py                 review UI (Streamlit)
contracts/             data contract (YAML)
data/                  synthetic client files + golden mappings
src/                   generator, pii, profile, transforms, quality, pipeline, mapper, audit, evaluate
tests/                 21 tests
docs/                  PRD, responsible-AI and privacy notes, metrics, build guide, eval results
```

Start with `docs/BUILD_GUIDE.md` to build or re-type it layer by layer.
