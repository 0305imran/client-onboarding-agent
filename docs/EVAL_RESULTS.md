# Evaluation results (heuristic mapper)

Run on 2026-11-26. Synthetic data only. Scores on clients A-C are optimistic (same author wrote data and mapper); client D is the hold-out set.

| Client | Columns | Correct | Accuracy | Edit rate | PII leaks | Load blocked? | Valid rows (proposed / golden) |
|---|---|---|---|---|---|---|---|
| client_a.csv | 8 | 8 | 100% | 0% | 0 | no | 189 / 189 of 200 |
| client_b.csv | 9 | 9 | 100% | 0% | 0 | no | 189 / 189 of 200 |
| client_c.csv | 8 | 8 | 100% | 0% | 0 | no | 189 / 189 of 200 |
| client_d.csv | 10 | 8 | 80% | 20% | 0 | yes (missing amount) | n/a (blocked) / 189 of 200 |

**Overall:** 33/35 columns correct (94%).

## Columns a reviewer would have to fix

| Client | Column | Proposed | Correct |
|---|---|---|---|
| client_d.csv | gross | __UNMAPPED__ | amount |
| client_d.csv | line_of_business | __UNMAPPED__ | product_category |
