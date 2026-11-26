# PRD: AI-assisted client data onboarding

| | |
|---|---|
| Status | Prototype PRD (learning project, synthetic data) |
| Author | Imran Ahmad |
| Last updated | 2026-11-26 |
| Working prototype | this repository |

## 1. Problem

Onboarding a new client's data is mostly manual. An engineer opens the client's file, works out what each column means, writes or edits ETL to reshape it, finds data problems by trial and error, then emails the client to fix them. Every client file is different, so the work does not get cheaper as volume grows.

Observed in the prototype's four synthetic clients: the same field (`amount`) arrives as a float, as text with thousands separators, as integer cents and under four different names; dates arrive in four formats, two of which cannot be told apart without looking at several rows; sensitive data hides in a free-text column and in a card-number column.

## 2. Users

| User | Job to be done | What they fear |
|---|---|---|
| Data engineer (primary reviewer) | Get a client's file into the canonical shape quickly and correctly | Silent mapping mistakes; being blamed for bad data downstream |
| Client success / account team | Answer "what is wrong with our file?" the same day | Vague, slow data requests that annoy the client |
| Privacy / security reviewer | Confirm sensitive data never reaches places it should not | An LLM or a log quietly receiving personal data |
| Downstream data consumers | Trust that loaded data meets the contract | Surprises in production tables |

## 3. Goals and non-goals

**Goals (MVP)**
1. Cut the time an engineer spends mapping and validating one client file.
2. Keep a human in control: nothing loads without explicit approval of every column.
3. Make sensitive data exclusion a guarantee enforced in code, not a promise.
4. Turn validation failures into a client data request in minutes.

**Non-goals (MVP)**
- Fully autonomous onboarding with no human review.
- Free-form transformations written by the model (it chooses meaning; code does conversion).
- Real production connectivity, scheduling, or historical backfill.
- Making the system PCI-compliant. The prototype only detects and excludes card-like data.

## 4. How it works

```
client file -> profile (privacy-safe summary) -> agent proposes mapping
          -> policy guardrail (PII/PCI forced to exclude)
          -> human reviews EVERY column (approve / edit)
          -> deterministic transforms -> contract checks
          -> valid rows load, bad rows quarantine -> client data request drafted
                                   every decision -> audit log
```

The data contract (`contracts/client_transactions.yaml`) defines the target fields, types, required/unique/allowed/range rules. Changing what "good" means is a contract edit, not a code change.

## 5. Functional requirements

| ID | Requirement | Acceptance criteria |
|---|---|---|
| F1 | Profile every column of an uploaded file | Name, null share, distinct count, date/number likeness, sensitive-data flags |
| F2 | Propose a target for every column with a confidence and a one-line rationale | Every column gets exactly one proposal; each contract field used at most once |
| F3 | Force sensitive columns to `exclude` | 0 sensitive columns mapped into output across all test files (automated test) |
| F4 | Require explicit reviewer approval per column | "Apply" is disabled until every column is approved |
| F5 | Let the reviewer change any non-sensitive target | Edit recorded as `edited` with proposed and final target |
| F6 | Infer and apply format transforms deterministically | Date formats (ISO, day-first, month-first, compact), amount separators, cents to units; unit tests |
| F7 | Flag ambiguity instead of guessing silently | Day/month ambiguity lowers confidence and says why |
| F8 | Validate against the contract; quarantine failing rows | Failed rows listed by rule and CSV line number; valid rows still load |
| F9 | Block the load if a required field is not mapped | Load blocked with the missing field names |
| F10 | Draft a client data request | Contains rule names, counts and line numbers; no data values |
| F11 | Append every human decision to an audit log | Reviewer, column, proposed, final, timestamp; no data values |
| F12 | Fall back safely if the model is unavailable or replies badly | Heuristic proposer used; invented columns and invalid targets ignored |

## 6. Non-functional requirements

| Area | Requirement |
|---|---|
| Privacy | Raw row values never sent to the model. Only column names plus: nothing for sensitive columns, the value set for small non-sensitive text domains, masked shapes otherwise (see `RESPONSIBLE_AI_AND_PRIVACY.md`). |
| Safety | Guardrails are code (testable), not prompt instructions. |
| Explainability | Every proposal carries a rationale a reviewer can read in one line. |
| Reliability | A model failure must degrade to the heuristic, never block onboarding. |
| Auditability | Decisions are reconstructable from the log alone. |
| Performance | Profile and propose a 200-column file in seconds on a laptop (to be verified at scale; not measured in this prototype). |
| Maintainability | Rules live in the contract; mapper vocabulary is data, not logic. |

## 7. Success metrics

Defined in `METRICS.md`. Targets below are **hypotheses to test, not results**.

| Metric | Hypothesis target (MVP) | Measured in prototype |
|---|---|---|
| Mapping accuracy (columns right with no edit) | 90% or more on new files | 94% overall, 80% on hold-out client D (heuristic; synthetic data) |
| Sensitive columns mapped into output | 0 | 0 (automated test) |
| Reviewer time per file vs manual baseline | at least 50% lower | not measured yet; see `METRICS.md` for the stopwatch method |
| Rows quarantined with a stated reason | 100% of failures | 11 of 11 injected defects per file |

## 8. Phased roadmap

| Phase | Scope | Exit criteria |
|---|---|---|
| 0. Prototype (this repo) | One contract, four synthetic clients, heuristic and LLM proposer, review UI | Tests green; hold-out accuracy measured |
| 1. Early-adopter MVP | One real contract with 2-3 friendly clients; reviewers in the loop on every file | Time-per-file and edit-rate measured against a recorded baseline |
| 2. Scale across industries | More contracts; contract-versioning; reuse of approved mappings per client | Approved mappings are reused; edit rate falls on repeat clients |
| 3. Broader client base | Self-service for simpler files; autonomy only where measured edit rate is low | Evidence-based autonomy thresholds approved by privacy and data owners |

## 9. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Silent mapping error | Wrong data loaded | Mandatory per-column approval; quarantine; audit log; golden-set evaluation |
| Reviewer rubber-stamps | Human check becomes theatre | Track approval time and edit rate; flag low-confidence rows; sample audits |
| Sensitive data reaches the model | Privacy incident | Only privacy-safe summaries sent; sensitive columns withheld; test asserts prompt has no raw values |
| Prompt injection via column headers or text | Model manipulated | Output validated against allowed targets; policy applied after the model; human approval |
| Over-trust in model confidence | Poor routing | Confidence treated as a hint; measured accuracy per confidence band before using it to skip review |
| Ambiguous formats (day/month, decimal comma) | Silent corruption | Detect and flag; require reviewer confirmation; known limitation listed |
| Contract drift | Downstream breakage | Contract versioned; changes reviewed like code |

## 10. Dependencies and open questions

- Who owns each contract and approves changes? (owner field exists; process does not)
- Where do approved mappings live so a repeat client reuses them?
- What is the retention period for the audit log and quarantine files?
- Which model and hosting arrangement is acceptable to the privacy team? (Not assessed here.)
- What is the real manual baseline per file? (Must be measured before claiming any improvement.)

## 11. Launch readiness checklist (what production would require)

- [ ] Privacy and security review of the data flow and model vendor
- [ ] Responsible-AI review: intended use, failure modes, human oversight
- [ ] Access control and secrets management for the model key
- [ ] Retention and deletion policy for logs and quarantine data
- [ ] Monitoring: edit rate, quarantine rate, model errors, latency
- [ ] Runbook for model outage (heuristic fallback exists)
- [ ] Evaluation on real, held-out client files before widening scope
