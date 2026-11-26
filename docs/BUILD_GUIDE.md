# Build guide: how this prototype is put together, layer by layer

Read this with the code open. Each layer has the idea, the file, what to try, and the check that proves it works. Build (or re-type) them in this order: every layer only depends on the ones above it, and every layer has a test you can run before moving on.

```
python -m pytest -q          # run after each layer
```

---

## Layer 1: The data contract (`contracts/client_transactions.yaml`)

**Idea.** A data contract is a written, machine-readable agreement about what a dataset must look like: fields, types, which are required, unique, allowed values, ranges. It stops being a document nobody reads once code enforces it.

**Why it matters for AI.** The contract is what the agent maps *to*, what the checks enforce, and what the PRD promises downstream. One file, three jobs.

**Try it.**
1. Add an optional field `channel` with `allowed: [online, in_store]`. Re-run the tests. Which tests notice? Which do not, and why?
2. Tighten `amount` with `max: 50000`. Regenerate the data and look at the quality report.

**Check.** `test_golden_mapping_finds_exactly_the_injected_defects` passes only if contract rules and data agree.

---

## Layer 2: Messy but realistic inputs (`src/generate_data.py`)

**Idea.** You cannot evaluate a mapper without examples where you already know the right answer. The generator creates four client files that disagree on column names, date formats, amount formats and units, hides sensitive data in unexpected places, and injects a *known* number of defects. It also writes `golden_mappings.json`: the answer key.

**Why it matters.** Every claim you make later ("94% accurate", "caught every defect") is only as good as this answer key. Notice client D is the **hold-out**: it uses headers the mapper was not written around.

**Try it.** Add `client_e.csv` with European decimals (`1.234,50`). Does anything fail? (It should: this is a documented limitation. Decide whether to detect-and-flag or to support it.)

**Rule.** Synthetic data only. Never paste real or employer data here.

---

## Layer 3: Detecting sensitive data in code (`src/pii.py`)

**Idea.** Sensitive-data rules are a *guardrail*, so they live in plain, testable code rather than in a prompt. Two signals: column-name tokens (`ShopperID` becomes `shopper`, `id`) and value patterns (emails, phone-like, card numbers that pass the Luhn checksum).

**Try it.**
1. Write a column called `store_name`. It gets flagged. Is that a false positive? What would you want a product to do about it?
2. Write a value that is a 16-digit number failing Luhn. Confirm it is *not* flagged.

**Check.** `test_card_number_detection_uses_luhn`.

---

## Layer 4: Profiling and what may be shared (`src/profile.py`)

**Idea.** Before any model sees anything, build a per-column summary and decide what is safe to share. The function `shareable_view` is the single exit door: if it is not returned there, the model never sees it.

**Why it matters.** "We do not send raw data to the model" is only believable if one small function defines what is sent and a test asserts it.

**Try it.** Raise `max_domain` to 60. What starts being shared that was masked before? Is that acceptable?

**Check.** `test_llm_prompt_contains_no_raw_values`.

---

## Layer 5: Deterministic transforms (`src/transforms.py`)

**Idea.** Split the work: the model decides what a column *means*; code decides how to *convert* it. Dates, units and separators must be exact and repeatable, so they are rules, not generation.

**Look at.** `infer_date_format`. It returns `ambiguous` when `04/05/2026` could be 4 May or 5 April. The right behaviour is to say so, lower confidence and ask a human, not to guess quietly.

**Try it.** Feed it `["04/05/2026", "06/07/2026"]` and then add one value `"25/05/2026"`. Watch the answer change.

**Check.** `test_date_format_inference`, `test_cents_are_converted_to_units`.

---

## Layer 6: Quality checks, quarantine and client data requests (`src/quality.py`, `src/pipeline.py`)

**Idea.** Two levels of failure. A missing *required field* blocks the whole load. A bad *row* is set aside with a reason, while valid rows continue. The report then drafts a note to the client that contains rule names, counts and line numbers, never data values.

**Try it.** Change the quarantine rule so a single `value_not_allowed` only warns. What does that do to downstream trust?

**Check.** `test_missing_required_field_blocks_load`, `test_client_data_request_has_no_data_values`.

---

## Layer 7: The agent (`src/mapper.py`)

**Idea.** An "agent" here is deliberately small: a loop of *observe* (profile), *propose* (heuristic or LLM), *check* (policy guardrail, output validation), *hand off* (human review). Three details matter more than the model call:

1. `enforce_policy` runs **after** the proposer, so the model cannot override privacy rules.
2. `parse_llm_response` ignores invented columns and invalid targets and rejects a field used twice. Never trust model output because it is JSON.
3. `propose_mapping_llm` falls back to the heuristic on any failure, so onboarding never stops because a model is down.

**Live model.** The LLM path uses the `anthropic` Python SDK (`client.messages.create`). Check the current SDK documentation for parameter names and model names before relying on it. The default model name can be overridden with the `ONBOARD_MODEL` environment variable.

```
export ANTHROPIC_API_KEY=...        # never commit this
python -m src.evaluate --llm --write docs/EVAL_RESULTS_LLM.md
```

**Try it.** Run the heuristic and LLM evaluations side by side. Where do they disagree? Is the model's stated confidence higher when it is right?

**Check.** `test_policy_forces_exclude_even_if_llm_maps_pii`, `test_llm_reply_with_invented_columns_and_duplicates_is_sanitised`, `test_llm_failure_falls_back_to_heuristic`.

---

## Layer 8: Human in the loop (`app.py`, `src/audit.py`)

**Idea.** Human-in-the-loop is a design problem, not a checkbox. The decisions that shape this UI:

- Every column needs an explicit tick; **Apply** stays disabled until then.
- Sensitive columns are locked to *excluded*: the reviewer cannot be talked into mapping them.
- Low confidence is flagged, but high confidence is still reviewable.
- Every decision (approved as proposed / edited) is appended to a log, with no data values in it.

```
streamlit run app.py
```

**Try it.** Open `client_d.csv` with the heuristic. Fix the two columns it could not map, approve all, apply, then read `out/audit_log.jsonl`.

**Open design question for you.** If reviewers approve 100% of proposals in under two seconds each, is the human actually in control? What would you measure to find out?

---

## Layer 9: Evaluation (`src/evaluate.py`, `docs/EVAL_RESULTS.md`)

**Idea.** Compare proposals with the golden mappings: accuracy, edit rate, sensitive leaks, and what the quality report looks like under the *proposed* mapping versus the *golden* one. Report the hold-out separately and say plainly where the numbers are optimistic.

**Try it.** Add three more hold-out clients with unfamiliar headers. Does accuracy on the hold-out stay near 80%? Resist editing the heuristic to fit the new files; that would defeat the point of a hold-out. Add them as a *new* hold-out instead.

---

## Layer 10: The product documents (`docs/PRD.md`, `RESPONSIBLE_AI_AND_PRIVACY.md`, `METRICS.md`)

**Idea.** The code answers *can we*. These documents answer *should we, for whom, how will we know, and what could go wrong*. Read the PRD's requirement table next to the tests: each requirement ID should map to something you can run. Where it does not, that is a gap in either the PRD or the tests.

**Try it.** Write down three requirements you would cut for an MVP and one you would add. Justify each with a user or a risk, not a feeling.

---

## What to say about its limits

Four small synthetic files, a heuristic written by the same author, no live-model evaluation unless you ran it, no real users, no time-saving measurement. The prototype shows the design and the guardrails work; it does not prove production accuracy or time saved.

## Further reading (verify current names and links yourself)

- Anthropic's engineering article "Building effective agents"
- Google's People + AI Guidebook; Microsoft's Guidelines for Human-AI Interaction
- NIST AI Risk Management Framework
- OWASP Top 10 for LLM Applications (prompt injection is relevant to Layer 7)
- dbt documentation on model contracts; Great Expectations or Soda open-source documentation for data-quality checks
