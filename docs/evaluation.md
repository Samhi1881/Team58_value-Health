# Evaluation

Status: measured on 2026-12-15 (dev 87 claims, sealed test 48 claims, engine from Member 3).
Charts, tables and interpretation for the presentation: [results/member2/README.md](results/member2/README.md).

## Set-up

| Item | Where |
|---|---|
| Data format (claims, labels, predictions, engine interface) | [data-contract.md](data-contract.md) |
| Policy and precedence | [policy_v1.md](policy_v1.md), generated from `app/policy/rules.yaml` |
| Make predictions | `make predict SPLIT=dev` (add `NO_LLM=1` for rules-only) |
| Check the predictions file | `make check SPLIT=dev` |
| Score dev next to baselines | `make eval-dev` |
| Accuracy vs coverage (abstain) | `make coverage` |
| Retrieval comparison | `make retrieval` |
| Prompt-injection detector | `make injection` |

**Split.** Made by `scripts/split_data.py` (Member 1): claims grouped by employee so no employee
is in both splits, seed 58; 67 development and 33 sealed test claims across 18 and 7 employees
(see [DATA.md](../DATA.md)).

**Test-split guard.** `python -m eval.run_eval --split test` refuses to run without `--final`,
aborts if the SHA-256 of `data/test_labels.csv` differs from `data/test_labels.csv.sha256`, and
appends every final run to `eval/test_runs.log`. Scoring reads files only and makes no LLM calls.

**Metrics** (`eval/metrics.py`): decision accuracy, rule accuracy, joint accuracy (both right),
macro-F1 over the three decisions, confusion matrix, per-rule joint accuracy, and the list of
errors. A claim without a prediction counts as wrong.

**Baselines** (`eval/baselines.py`): majority class (most common decision and rule in the
development labels) and a keyword baseline that reads words only (empty form field, no amount,
"duplicate", alcohol words) without extraction.

## Results on development data

Decision, rule and joint accuracy are 1.000 on dev and on test, with and without the LLM.
This is **by construction**: `scripts/generate_contract_data.py` writes a split only after the
production extractor and engine agree with every reviewed label. It shows the pipeline is
consistent, not that it generalises. Component metrics (extraction against hand-labelled fields,
retrieval, citation, LLM reliability) are in [results/member2](results/member2/README.md).

## Confusion matrix and per-rule accuracy

Owned by Member 3 (rule engine). All diagonal on both splits, for the reason above.

## Error analysis

No decision errors (see above). Extraction errors (`make extraction`): regex missed the bill
number on 4 of 51 test bills labelled `Ticket No:` (pattern gap, not patched); Gemini read all 4.

## Component results (measured)

**Rule retrieval** (`make retrieval`, n = 30 hand-written queries, 2 per rule R1 to R15;
written by the developer of the retrievers, so possibly optimistic. The R13 to R15 queries were
added on 2026-12-15, before the retrievers were run on them):

| Retriever | top-1 | top-3 | MRR |
|---|---:|---:|---:|
| keyword overlap | 0.533 | 0.833 | 0.704 |
| BM25 | 0.733 | 0.967 | 0.833 |

On the 24 R1 to R12 queries alone the earlier run gave keyword 0.625 / 0.833 and BM25
0.833 / 0.958. The policy rules have since changed (R13 to R15 active), so the two runs are not
directly comparable.

**Prompt-injection detector** (`make injection`, n = 24: 12 attacks, 12 normal texts; cases
written before running the detector, not tuned on): precision 1.000, recall 0.667. Misses are
listed in [known-limitations.md](known-limitations.md).

## Test-set fingerprint

SHA-256 of `data/test_labels.csv`: `8243a934be79470b76f48e72224de1edffc966c3f9805db87dbc0e20c5e150e6`
(matches `data/test_labels.csv.sha256`; checked by `eval/member2_results.py` before reading the labels).


## Additional Member 1 / team stress evaluation (2026-12-15)

A separate V4 synthetic stress suite contains 80 designed cases (ST-001–ST-080). With regex extraction and the rule engine, the run produced 93.75% decision accuracy (75/80) and macro-F1 0.9411. Five cases remain mismatched: ST-004, ST-005, ST-017, ST-074 and ST-075. These cases require policy/label review; they are not automatically implementation bugs.

This stress result is separate from the contract-compatible dev/test split above. Its labels are draft policy-derived expectations, not blind or independently reviewed gold labels. It must not be described as official test-set accuracy or as evidence of real-world generalization. Details: [error analysis](error-analysis.md); metrics: [../eval/stress_evaluation_v4.json](../eval/stress_evaluation_v4.json).
