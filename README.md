# ValueHealth Track A — Expense Claim Checker

Team 58 submission for the ValueHealth AI/ML hiring hackathon.

| | |
|---|---|
| **Track** | A — Expense Claim Checker |
| **Repository** | https://github.com/Samhi1881/Team58_value-Health |
| **Deployment** | None. Deployment is optional; the repository and the local Docker Compose stack are the submission. |
| **Data** | 100% synthetic. No real employee, company, GST or bill data is used anywhere. |

**Contents:** [Overview](#overview) · [Results at a glance](#results-at-a-glance) · [Architecture](#architecture) · [Team and contributions](#team-and-contributions) · [Quick start](#quick-start) · [Predictions and evaluation](#predictions-and-evaluation) · [Database](#database-schema-and-index-rationale) · [Tests and CI](#tests-and-ci) · [Configuration](#configuration) · [Documentation](#documentation) · [AI usage](#ai-usage) · [Known limitations](#known-limitations)

---

## Overview

An employee submits an expense claim: a form (grade, trip purpose, travel dates, submission date)
and one or more bills as text (meal, cab, hotel, train). The system returns:

- a **decision**: `approve` (including partial approval), `reject` or `needs_more_info`,
- the **rule number** behind it, from 16 numbered policy rules R0–R15 with a fixed precedence,
- a **one-line reason** that cites that rule,

and stores the claim, bills, decision and an audit event in PostgreSQL.

**Design principle: a deterministic rule engine decides, AI only assists.** The LLM (Gemini) may
help read bill fields and reword the reason, under validation. It never chooses the decision or
the rule. With the LLM switched off (`NO_LLM=1`), the system still works end to end on regex
extraction and template reasons.

## Results at a glance

All figures are measured from committed runs. The scope column says what each one does and does
not show.

| Area | Result | Data | Scope |
|---|---|---|---|
| Decision accuracy, stress set | Engine **93.8%** (regex) / **96.3%** (with Gemini); keyword baseline 47.5% | 80 hand-labelled stress claims | Labels are **drafts awaiting policy review**; 3 of the 5 regex-run mismatches look like label errors. [Analysis](docs/error-analysis.md) |
| False approvals (paid against policy) | Engine **0**; keyword baseline 39 | same 80 claims | Every remaining engine error is cautious (an extra info request or an early refusal). [Chart](docs/results/member2/README.md#5-decision-error-breakdown-5_decision_error_breakdownpng) |
| Decision accuracy, dev and sealed test | 100% | 87 dev, 48 test | **By construction**: the generator writes a split only after the engine agrees with every label. This shows consistency, not generalisation. |
| Bill extraction, every field right | Regex 92.2% / regex + Gemini **100%** | 51 test bills, hand-labelled | Synthetic, templated bills. Regex misses `Ticket No:` on 4 train tickets (not patched). |
| Policy retrieval, correct rule in top 3 | BM25 **0.97** vs keyword baseline 0.83 (top-1 0.73 vs 0.53) | 30 queries, rules R1–R15 | Queries written by the retriever's developer; may be optimistic. |
| Reason cites the correct rule | **100%** | 270 reasons (135 claims × 2 modes) | Guaranteed by the reason validator; Gemini wording accepted for 88–94%. |
| Gemini reliability | 13% of cold calls rate-limited (HTTP 429), all fell back to regex; median 2.9 s per call | 75 bills | Free-tier quota; no decision changed. |
| Prompt-injection detector | Precision 1.00, recall 0.67 | 24 cases (12 attacks) | Misses role claims and `key=value` payloads. [Limitations](docs/known-limitations.md) |
| History lookup, 50,000 rows | Index scan 17.4 ms vs sequential scan 148.6 ms | `claims_history` | Single local EXPLAIN ANALYZE runs, not a benchmark. [Query plans](docs/query_plans/README.md) |

Charts and full tables: [Member 1](docs/member1-results-graphs.md) · [Member 2](docs/results/member2/README.md) · [Member 3](docs/results/member3/README.md).

## Architecture

![End-to-end architecture](docs/architecture/expense-claim-checker-end-to-end.svg)

1. A claim (form fields and bill text) arrives through Streamlit or FastAPI.
2. **Extraction** turns each bill into a typed `BillRecord`. Regex always runs. If Gemini is
   configured, it may fill fields regex missed: text values are kept only if they appear in the
   bill, and on any LLM failure the regex result stands. Bills flagged as prompt injection are
   never sent to the LLM.
3. The **policy loader** reads the active rules, thresholds and precedence from `app/policy/rules.yaml`.
4. The **rule engine** evaluates every rule, including cross-claim checks (daily meal cap,
   duplicate bills against history), and the first triggered rule in precedence order gives the
   decision and rule number.
5. The **reason** quotes the rule. Gemini may reword it, but its sentence is kept only if it
   starts with the decision, cites exactly the engine's rule and adds no new numbers.
6. PostgreSQL stores claims, bills, the decision and an audit event in one transaction.
7. The API or UI returns the decision, rule, reason and audit context.

BM25 policy retrieval (`app/rag/retriever.py`) is a separately evaluated policy-lookup component;
it is not on the decision path. Bills are text input; there is no OCR.

Details: [architecture](docs/architecture.md) · [data model](docs/data-model.md) · [API reference](docs/api-reference.md) · [backend and deployment](docs/backend-deployment.md).

## Team and contributions

| Member | Name | GitHub | Ownership |
|---|---|---|---|
| Member 1 — Data and database | **Gorantla Samhitha** | [Samhi1881](https://github.com/Samhi1881) | Synthetic data generator and employee-grouped split; contract dev/test datasets and the sealed test fingerprint; 80-case stress set; PostgreSQL schema, constraints, indexes and migrations; one-command setup; duplicate detection and cross-claim SQL; query-plan evidence; database tests and CI workflow; integration fixes across modules; documentation and submission checklist. |
| Member 2 — LLM, RAG and evaluation | **Adithya Rajesh** | [adithyx-0](https://github.com/adithyx-0) | Policy rule file and precedence (`app/policy/`); regex and Gemini bill extraction with grounding, cache, fallback and confidence score (`app/extraction/`); BM25 and keyword retrieval and validated reasons (`app/rag/`); data contract; evaluation harness: predictions, format checker, metrics, error breakdown, baselines, sealed-test guard, extraction / retrieval / injection evaluations (`eval/`); results charts. |
| Member 3 — Backend and application | **Sabari LRM** | [SabariLRM](https://github.com/SabariLRM) | Deterministic rule engine and `decide()` contract (`app/rule_engine.py`, `app/engine.py`); FastAPI service, repository and pooled database access with transactions, duplicate handling and audit log (`app/main.py`, `app/services.py`, `app/repository.py`, `app/db.py`); Streamlit UI (`ui/`); Docker and Compose; rule-engine and API tests; stress-set confusion matrix. |

The commit history is the record of individual work. On 2026-12-15 the GitHub commits API showed
commits on `main` linked to all three accounts above.

## Quick start

Prerequisites: Git, Docker Desktop (Linux engine running) and Python 3.11+.

**1. Environment** (Windows PowerShell; use `source .venv/bin/activate` on macOS/Linux):

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-lock.txt
```

Copy `.env.example` to `.env` to change local settings. It contains development defaults and no
real key. Gemini is optional: without `LLM_PROVIDER` and `LLM_API_KEY`, everything runs rules-only.

**2. Database, one command:**

```powershell
.\scripts\setup.ps1          # Windows PowerShell
```

```bash
./scripts/setup.sh           # macOS / Linux   (./scripts/setup.sh --app also starts the API and UI)
```

This starts PostgreSQL, waits for its health check, applies schema, migrations and indexes,
generates the seed-58 data, creates the employee-grouped split and loads it. It is safe to rerun
and does not delete the Docker volume. Both scripts were run end to end on 2026-12-15 (the
`.sh` version on macOS against a fresh PostgreSQL container). Manual steps: [docs/runbook.md](docs/runbook.md).

**3. API and UI:**

```bash
GIT_COMMIT=$(git rev-parse --short HEAD) docker compose up --build -d   # PowerShell: $env:GIT_COMMIT=(git rev-parse --short HEAD); docker compose up --build -d
```

`GET /version` returns the release version, the commit SHA being served, the policy version,
the decision model (deterministic rule engine) and the LLM model in use (`none (rules-only)` when
no key is configured).

| Service | URL |
|---|---|
| API docs | http://localhost:8000/docs |
| Health / version | http://localhost:8000/health · http://localhost:8000/version |
| Streamlit UI | http://localhost:8501 |

## Predictions and evaluation

**Official predictions.** Track A format is `claim_id,decision,rule_no,reason`.
[`predictions/test_predictions.csv`](predictions/test_predictions.csv) has 48 rows from the rule
engine (rules-only) and passes the format checker. That is a format check, not a hidden-test score.

```powershell
python -m eval.predict --claims data/test_claims.jsonl --out predictions/test_predictions.csv --no-llm
python -m eval.check_predictions --claims data/test_claims.jsonl --pred predictions/test_predictions.csv
```

**Datasets.** Each set is scored separately; none is used to tune another.

| Set | Claims | Labels | Role |
|---|---:|---|---|
| Development | 87 | Reviewed fixtures, expanded by `scripts/generate_contract_data.py` | Development and consistency check |
| Sealed test | 48 (3 per rule R0–R15) | Independently written; frozen by SHA-256 `8243a934…c5e150e6` | Consistency check; never tuned on |
| Stress | 80 | Hand-written from the policy; **draft, under review** | The only set that can show real decision errors |

**Safeguards.** Scoring the test split requires `--final`, aborts if the label hash differs, and
logs every run. Extraction was not patched after its test-set errors were seen. The ST-043
extraction fix was made after the stress set had been run, so that set is not fully unseen.

**Score the sealed test set (judges start here).** This scores the committed
`predictions/test_predictions.csv` against the regenerated sealed labels, next to the majority and
keyword baselines. It aborts if the labels differ from the committed SHA-256 fingerprint.

```bash
python scripts/generate_contract_data.py          # recreates data/test_labels.csv (seeded, deterministic)
python -m eval.run_eval --split test --final      # system 1.000 vs keyword 0.312 vs majority 0.500 decision accuracy
python -m eval.run_eval --split dev               # development split, same baselines
```

**Reproduce the Member 2 results** (`pip install -r requirements-results.txt` for the charts):

```bash
python scripts/generate_contract_data.py   # writes data/dev_* and data/test_*
make results                               # all predictions, metrics.json and 5 charts
make results NO_LLM=1                      # same without any API call
```

Full method and numbers: [docs/evaluation.md](docs/evaluation.md) · [error analysis](docs/error-analysis.md).

## Database schema and index rationale

PostgreSQL provides relational integrity, transactional writes, duplicate prevention, cross-claim
aggregation, JSONB bill payloads and query-plan inspection.

Partitioning is not used at 50,000 rows; the design for 50 million rows (monthly range partitions
on `bill_date`, and which queries it speeds up or slows down) is in
[docs/data-model.md](docs/data-model.md#partitioning-rationale-design-not-implemented).

- `sql/schema.sql`: `employees`, `claims`, `bills`, `policy_rules`, `decisions`, `audit_log`, `claims_history`.
- `sql/indexes.sql`: employee/date, meal, duplicate-key and history indexes; `sql/migrations/` holds additive migrations.
- Duplicate bills are blocked by the unique index `uq_bills_duplicate_key` on `(lower(vendor), bill_number, bill_date, amount)`.
- `scripts/generate_data.py`, `scripts/split_data.py`, `scripts/load_data.py` create and load the seed-58 data.
- Index choice and EXPLAIN ANALYZE evidence: [docs/data-model.md](docs/data-model.md), [docs/query_plans/README.md](docs/query_plans/README.md). Timings are single local runs, not guaranteed speedups.

## Tests and CI

```powershell
python -m unittest discover -s tests -v   # full suite; needs the database from step 2
make test                                 # policy, extraction, RAG, evaluation and split tests; no database
```

GitHub Actions ([`.github/workflows/data-layer-tests.yml`](.github/workflows/data-layer-tests.yml))
builds a PostgreSQL 16 service, loads the data, runs a lint pass (ruff: syntax errors and
undefined names) and runs the full suite on every push and pull request to `main`. Every run on
`main` on 2026-12-15 from commit `a88152f` onwards passed **122 of 122 tests**.

## Configuration

- `requirements-lock.txt` pins the verified package versions (versions, not hashes); `requirements.txt` gives supported ranges; `requirements-results.txt` adds matplotlib for charts only.
- `.env.example` documents settings and must never hold real credentials. Keep keys in your local `.env` (git-ignored).
- `GET /health` and `GET /version` (commit SHA and model versions); Docker Compose services have health checks.

## Documentation

| Topic | Document |
|---|---|
| System design | [Architecture](docs/architecture.md) · [Data model and query plans](docs/data-model.md) · [API reference](docs/api-reference.md) · [Data contract](docs/data-contract.md) |
| Policy | [Generated policy (R0–R15)](docs/policy_v1.md) |
| Evaluation | [Evaluation](docs/evaluation.md) · [Error analysis](docs/error-analysis.md) · Results: [Member 1](docs/member1-results-graphs.md), [Member 2](docs/results/member2/README.md), [Member 3](docs/results/member3/README.md) |
| Operations | [Runbook](docs/runbook.md) · [Backend and deployment](docs/backend-deployment.md) · [Submission checklist](docs/submission-checklist.md) |
| Data and AI | [Data card](DATA.md) · [AI usage](AI_USAGE.md) · [AI log](AI_LOG.md) · [Known limitations](docs/known-limitations.md) |

## AI usage

ChatGPT (team), Claude Code (Member 2's coding agent) and Gemini (optional runtime extraction)
were used. Their roles, the guardrails, and verified cases where AI output was wrong, with how each
was caught and fixed, are in [AI_USAGE.md](AI_USAGE.md) and [AI_LOG.md](AI_LOG.md).

## Known limitations

- **Synthetic data only.** No score here is evidence of real-world performance.
- **Placeholder policy values.** Grade limits, train-class factors and caps are team-agreed placeholders, not a real employer's policy.
- **Dev and test accuracy is 100% by construction.** The stress set is the meaningful decision test, and its labels are still under review.
- **One primary rule per claim.** Other triggered rules are not reported.
- **Text input only.** There is no OCR for PDF or image bills.
- **Known extraction gaps.** For example, `Ticket No:` bill numbers are missed by regex and day-first dates are assumed.
- **Injection detector recall is 0.67.** With Gemini enabled, an undetected injection could still alter a field the LLM fills that is not checked against the bill text. Rules-only mode avoids this.
- **BM25 retrieval is not on the decision path,** and its evaluation queries were written by its developer.

Full list: [docs/known-limitations.md](docs/known-limitations.md).
