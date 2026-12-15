# Evaluation

Status: harness built and tested; **accuracy on development and test data not yet reported**
(waiting for claims with bill text and labels, and for `app/engine.py`). Sections marked
_pending_ are filled only from real runs.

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

_pending: needs `data/dev_claims.jsonl`, `data/dev_labels.csv` and the engine._

## Confusion matrix and per-rule accuracy

_pending._

## Error analysis

_pending: will list each error with the extracted facts from `predictions/dev_predictions.trace.jsonl`
and its root cause (extraction, policy interpretation, engine, or label)._

## Component results (measured)

**Rule retrieval** (`make retrieval`, n = 24 hand-written queries, 2 per rule R1 to R12;
written by the developer of the retrievers, so possibly optimistic):

| Retriever | top-1 | top-3 |
|---|---:|---:|
| keyword overlap | 0.625 | 0.833 |
| BM25 | 0.833 | 0.958 |

**Prompt-injection detector** (`make injection`, n = 24: 12 attacks, 12 normal texts; cases
written before running the detector, not tuned on): precision 1.000, recall 0.667. Misses are
listed in [known-limitations.md](known-limitations.md).

## Test-set fingerprint

_pending: SHA-256 of `data/test_labels.csv` once the labelled test split is final._
