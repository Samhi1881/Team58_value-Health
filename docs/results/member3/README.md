# Member 3 — Sabari LRM: rule-engine and application results

All contract-split metrics and API benchmarks below are generated from real evaluation outputs and live HTTP requests against `uvicorn app.main:app` + PostgreSQL 16 (50,000 rows in `claims_history`), stored in [`metrics.json`](metrics.json).

Reproduce Sections 1–4 locally:

```bash
python scripts/generate_contract_data.py
python -m eval.predict --claims data/dev_claims.jsonl --out predictions/dev_nollm_predictions.csv --no-llm
python -m eval.predict --claims data/test_claims.jsonl --out predictions/test_predictions.csv --no-llm
python -m eval.member3_results
```

> **Note on contract split accuracy:** As documented in [`docs/evaluation.md`](../../evaluation.md) and [`docs/results/member2/README.md`](../member2/README.md), `scripts/generate_contract_data.py` verifies consistency between the extractor, rule engine, and reviewed labels before writing the contract splits. Therefore, `100%` accuracy on Dev (`n = 87`) and Sealed Test (`n = 48`) validates pipeline consistency across all active rules (`R0`–`R15`), not real-world generalization. Test labels are read only after verifying SHA-256 against [`data/test_labels.csv.sha256`](../../../data/test_labels.csv.sha256) (`8243a934…c5e150e6`).

---

## 1. Decision Distribution: [`1_decision_distribution.png`](1_decision_distribution.png)

![Decision distribution across evaluation splits and PostgreSQL seed data](1_decision_distribution.png)

| Dataset | Claims (`n`) | Approve (Full R0) | Approve (Partial R3/R6/R11) | Reject | Needs More Info |
|---|---:|---:|---:|---:|---:|
| Contract Dev (`dev_claims.jsonl`) | 87 | 12 (13.8%) | 9 (10.3%) | 12 (13.8%) | 54 (62.1%) |
| Contract Sealed Test (`test_claims.jsonl`) | 48 | 3 (6.2%) | 9 (18.8%) | 12 (25.0%) | 24 (50.0%) |
| PostgreSQL Seed Claims (`CLM0001`–`CLM0100`, read-only run) | 100 | 15 (15.0%) | 0 (0.0%) | 0 (0.0%) | 85 (85.0%) |

**Interpretation.** On the contract splits, `needs_more_info` is the largest outcome because completeness (`R1`, `R2`), missing approvals (`R5`, `R12`, `R15`), missing notes/itemisation (`R13`, `R14`), night cab reasons (`R4`), unreadable train classes (`R6`), arithmetic errors (`R9`), and non-itemised alcohol (`R11`) are explicitly covered. On Member 1's 100 synthetic database seed claims, `85` claims trigger `needs_more_info` (`R4` 31, `R14` 16, `R6` 15, `R13` 14, `R5` 6, `R2` 3) because the seed generator emits minimal structured `raw_bill` metadata (`{"source": "synthetic", "ocr_quality": "normal"}`) without cab times, train classes, or line-item breakdowns.

---

## 2. Confusion Matrix: [`2_confusion_matrix.png`](2_confusion_matrix.png)

![Confusion matrix comparing rule engine and keyword baseline](2_confusion_matrix.png)

| System & Split | `n` | Decision Accuracy | Joint Accuracy | Macro-F1 |
|---|---:|---:|---:|---:|
| Rule Engine (`app.engine.decide`) — Dev | 87 | 100.0% | 100.0% | 1.000 |
| Rule Engine (`app.engine.decide`) — Sealed Test | 48 | 100.0% | 100.0% | 1.000 |
| Keyword Baseline (`eval.baselines`) — Dev | 87 | 51.7% | 44.8% | 0.372 |
| Keyword Baseline (`eval.baselines`) — Sealed Test | 48 | 31.2% | 31.2% | 0.207 |

**Interpretation.** The deterministic rule engine produces diagonal confusion matrices on both Dev and Sealed Test. By contrast, `keyword_baseline` misclassifies all `12` test `reject` claims as `approve` (`R7`, `R8`, `R10`, daytime `R4`) and `21` of `24` test `needs_more_info` claims as `approve` (`R2` GSTIN/tax checks, `R4` `00:00–05:59`, `R5`, `R6`, `R9`, `R12`–`R15`), yielding `0.207` macro-F1 on Sealed Test.

---

## 3. Rule-Wise Accuracy (`R0`–`R15`): [`3_rule_wise_accuracy.png`](3_rule_wise_accuracy.png)

![Rule-wise joint accuracy across R0 to R15](3_rule_wise_accuracy.png)

- **Rule Engine (`app.engine.decide`)** achieves `100%` joint accuracy (matching both `decision` and exact `rule_no`) across every active rule `R0`–`R15` on both Dev (`n = 87`) and Sealed Test (`n = 48`).
- **Keyword Baseline (`eval.baselines`)** only reaches `100%` on `R0` and `R1` (plus `50%` Dev / `100%` Test on `R11`, and `33%` Dev on `R2`), scoring `0%` on all numeric, date-window, duplicate, cab-timing, hotel-tariff, train-class, arithmetic, and kickoff rules (`R3`–`R10`, `R12`–`R15`).

---

## 4. Live FastAPI + PostgreSQL 16 Performance: [`4_api_performance.png`](4_api_performance.png)

![Live FastAPI and PostgreSQL 16 API endpoint latency and throughput](4_api_performance.png)

Measured locally (`uvicorn` 1 worker on `127.0.0.1:18001` -> local PostgreSQL 16 with `50,000` `claims_history` rows, `30` sequential HTTP requests per endpoint after `3` warmup requests; `0` HTTP errors across all `240` measured requests; temporary benchmark rows cleaned up automatically):

| Endpoint | p50 (ms) | p95 (ms) | Mean (ms) | Throughput (req/s) | Errors |
|---|---:|---:|---:|---:|---:|
| `GET /health` | 1.04 | 1.24 | 1.07 | 933.6 | 0 |
| `GET /rules` | 0.74 | 0.82 | 0.74 | 1342.8 | 0 |
| `GET /history/search (50k)` | 0.80 | 0.88 | 0.80 | 1253.4 | 0 |
| `GET /analytics/summary` | 1.84 | 2.06 | 1.88 | 532.7 | 0 |
| `POST /claims/evaluate?dry_run=true` | 6.53 | 6.90 | 6.59 | 151.6 | 0 |
| `POST /claims/evaluate (tx+audit)` | 7.49 | 7.83 | 7.78 | 128.4 | 0 |
| `POST /claims/evaluate-text` | 13.36 | 13.58 | 13.35 | 74.9 | 0 |
| `PATCH /claims/{id}/bills/{bid}` | 7.39 | 7.53 | 7.41 | 135.0 | 0 |

**Interpretation & limitations.** Read endpoints and the indexed 50k-row `claims_history` search complete in around `1 ms` median (`0.74`–`1.04 ms`). Full transactional writes (`POST /claims/evaluate` inserting `employees`, `claims`, `bills` via savepoint, `claims_history` duplicate check, `decisions`, and JSONB `audit_log`) complete in `7.49 ms` median (`7.83 ms` p95). Running Member 2's regex extraction + `make_reason` + DB transaction (`POST /claims/evaluate-text`) completes in `13.36 ms` median (`13.58 ms` p95). These are local single-machine loopback measurements for 1-bill payloads without external LLM API calls, not distributed production load-test benchmarks.

---

## 5. V4 Synthetic Stress-Test Evaluation: [`5_confusion_matrix_v4.png`](5_confusion_matrix_v4.png)

- Test cases: 80
- Accuracy: 93.75%
- Macro F1: 0.9411
- Correct predictions: 75
- Incorrect predictions: 5

![V4 Confusion Matrix](5_confusion_matrix_v4.png)

Note: These results are from designed synthetic stress cases, not the official hidden test set.
