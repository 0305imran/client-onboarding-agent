# Responsible AI and privacy notes

Scope: this prototype, which uses synthetic data only. This is a design record, not a compliance certification. It makes no claim of PCI DSS, GDPR or any other compliance.

## 1. Intended use and non-use

- **Intended:** help a data engineer map an unfamiliar client file to a fixed data contract faster, with the engineer approving every column.
- **Not intended:** autonomous loading; making decisions about people; handling real payment card data.

## 2. What the model sees and does not see

| Column kind | Sent to the model |
|---|---|
| Sensitive (name, email, phone, card-like, email-in-text) | Header only, with a note that values are withheld |
| Small non-sensitive text set (at most 12 distinct, not numeric, each at most 20 characters), e.g. currency codes | The set of distinct values |
| Everything else | Masked shapes only, e.g. `S999`, `99/99/9999`; null share; distinct count |

Raw row values are never sent. `tests/test_core.py::test_llm_prompt_contains_no_raw_values` checks that an email address, a test card number and sample ids do not appear in the prompt.

Residual exposure to be aware of: column **headers** are sent as written, and a small value set could in principle reveal something. Both are accepted trade-offs in this prototype and would need a privacy review before real use.

## 3. Controls

| Control | Where | Type |
|---|---|---|
| Sensitive-data detection by name tokens and value patterns (email, US-style phone, Luhn-valid card numbers) | `src/pii.py` | Code |
| Policy override: sensitive columns forced to `__EXCLUDE__` after any proposer | `src/mapper.py::enforce_policy` | Code |
| Reviewer cannot map a sensitive column into the output | `src/pipeline.py::validate_mapping`, UI lock | Code |
| Model output validated: invented columns and invalid targets ignored; one use per field | `src/mapper.py::parse_llm_response` | Code |
| Model failure falls back to heuristic | `src/mapper.py::propose_mapping_llm` | Code |
| Mandatory per-column approval | `app.py` | UI |
| Audit log of decisions, without data values | `src/audit.py` | Code |
| Client data request lists rules, counts and line numbers only | `src/quality.py` | Code |

Design principle: **the model is advisory; code is authoritative.** Anything that must always hold (privacy, validity) is enforced outside the model and covered by tests.

## 4. Failure modes

| Failure | Likelihood (judgement) | Consequence | Mitigation |
|---|---|---|---|
| Model maps a column wrongly | Likely sometimes | Reviewer must edit | Per-column approval; accuracy measured on golden set |
| Model reports high confidence and is wrong | Plausible | Reviewer trusts it | Confidence is a hint; approval is still required; measure accuracy by confidence band before using it to reduce review |
| Sensitive column not detected | Possible (rules are narrow) | Sensitive data could be sent or mapped | Limits listed in `src/pii.py`; production would need broader detection and sampling |
| False positive on sensitive detection (e.g. `store_name`) | Possible | Column excluded unnecessarily | Reviewer escalates; contract owner can adjust rules |
| Prompt injection through headers or text cells | Possible | Model output manipulated | Only headers and masked summaries reach the model; output validated; policy applied after; human approval |
| Ambiguous date or decimal format | Likely | Silent corruption | Day/month ambiguity flagged; European decimal comma not supported and listed as a limitation |
| Reviewer approves without reading | Plausible | Human check ineffective | Track approval speed and edit rate; flag low confidence; sample audits (not built) |

## 5. Human oversight

A human approves or edits every column and sees the proposal, the confidence and the reason. The system cannot load data otherwise. Autonomy (skipping review) is a roadmap decision that should be earned with measured accuracy on real files, not assumed.

## 6. What production would still need

Vendor and data-processing review of the model provider; data-residency and retention decisions; access control and secrets management; a qualified assessment of any payment-card scope; monitoring and incident response; evaluation on real held-out files; accessibility and usability testing with real reviewers.

## 7. Known limitations of this prototype

- Synthetic data written by the same author as the heuristic, so scores on clients A-C are optimistic.
- The LLM path is covered by tests with a stub; it has not been evaluated against a live model in this repository unless `docs/EVAL_RESULTS_LLM.md` exists.
- Detection patterns are examples, not a complete PII/PCI taxonomy.
- Single contract, single file type (CSV), small files.
