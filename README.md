# ValueHealth Track A — Expense Claim Checker

Team 58 implementation for the ValueHealth AI/ML hiring hackathon.

**Track:** A — Expense Claim Checker  
**Repository:** https://github.com/Samhi1881/Team58_value-Health  
**Deployment:** No deployed URL is currently declared. The repository and local Docker Compose stack are the submission; no external deployment is claimed.

## What it does

The system extracts structured fields from expense-bill text, checks claims against a configurable policy rule set (R0–R15), records decisions and audit events in PostgreSQL, and exposes the workflow through FastAPI and Streamlit.

The final decision is made by the deterministic rule engine. An optional LLM can assist with extraction, but it does not decide whether a claim is approved, rejected, or needs more information.

## Team contributions

| Member | Team member | GitHub | Main contribution |
|---|---|---|---|
| Member 1 | **Gorantla Samhitha** | [Samhi1881](https://github.com/Samhi1881) | Synthetic data generation and split, PostgreSQL schema, constraints, seed/load workflow, duplicate detection, cross-claim SQL, indexes, query-plan evidence, data validation and database tests. |
| Member 2 | **Adithya Rajesh** | [adithyx-0](https://github.com/adithyx-0) | Bill-field extraction, Gemini-assisted extraction, RAG/BM25 policy retrieval, citation validation, LLM evaluation and extraction/retrieval result analysis. See [Member 2 results](docs/results/member2/README.md). |
| Member 3 | **Sabari LRM** | [SabariLRM](https://github.com/SabariLRM) | Deterministic policy/rule engine, decision evaluation, FastAPI application/API performance, application results and rule-engine test coverage. See [Member 3 results](docs/results/member3/README.md). |

Each member is required to make commits from their own GitHub account. The table records workstream ownership; verify all three author accounts in the repository commit history before submission. A role description is not proof of an individual commit.

## Architecture

![End-to-end architecture](docs/architecture/expense-claim-checker-end-to-end.svg)

1. Claim and bill text enter through Streamlit or FastAPI.
2. Regex extraction creates typed candidate fields; optional LLM extraction is validated.
3. The policy loader reads active rules, thresholds and precedence.
4. The deterministic engine selects the primary decision and rule.
5. PostgreSQL stores claims, bills, decisions and audit events with integrity constraints.
6. API/UI returns the decision and explanation.

See [architecture](docs/architecture.md), [data model](docs/data-model.md), [API reference](docs/api-reference.md), and [backend/deployment notes](docs/backend-deployment.md).

## Quick start — Windows PowerShell

Prerequisites: Git, Docker Desktop with the Linux engine running, and Python 3.11+.

Create and activate a virtual environment, then install the exact tested dependency versions:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-lock.txt
```

Copy `.env.example` to `.env` if you need to customize local settings. The committed example contains local development defaults and no real API key. Keep actual credentials in your local environment only.

### One-command database setup

From the repository root, run:

```powershell
.\scripts\setup.ps1
```

The script starts PostgreSQL, waits for its health check, applies the schema, additive migrations and indexes, generates the deterministic seed-58 data, creates the employee-grouped split, and loads the data. It is designed to be safe to rerun against the local development database; it does not delete the Docker volume. The load script refreshes the synthetic history table.

To start the API and UI containers:

```powershell
docker compose up --build -d
```

- API docs: http://localhost:8000/docs
- Health: http://localhost:8000/health
- Version: http://localhost:8000/version
- Streamlit: http://localhost:8501

For Linux/macOS or manual database setup, see [docs/runbook.md](docs/runbook.md). On an existing database volume, migrations are applied by the setup script as well as during a fresh setup.

## Predictions and evaluation

The required Track A prediction CSV format is:

```csv
claim_id,decision,rule_no,reason
```

Generate and validate the official test-set predictions:

```powershell
python -m eval.predict --claims data/test_claims.jsonl --out predictions/test_predictions.csv --no-llm
python -m eval.check_predictions --claims data/test_claims.jsonl --pred predictions/test_predictions.csv
python -m eval.audit_run --claims data/test_claims.jsonl --pred predictions/test_predictions.csv
```

The trace audit checks that the prediction CSV and trace cover the same claims, contain no duplicate IDs, agree on each decision/rule, and have valid confidence values. It also reports whether any claim used the keyword or last-resort fallback. A fallback warning requires investigation even when the file-format check passes.

The repository contains [predictions/test_predictions.csv](predictions/test_predictions.csv), a validated 48-row artifact committed to `main`. All 48 predictions were generated by the deterministic rule engine and the format checker returned `OK`. This confirms file shape and row coverage; it is **not** a measured hidden-test score or proof of 100% prediction accuracy. Do not substitute synthetic stress predictions for the official test-set file.

### Development results

The full evaluation design, data splits and caveats are documented in [docs/evaluation.md](docs/evaluation.md). A separate 80-case synthetic stress test produced:

| Metric | V4 result |
|---|---:|
| Cases | 80 |
| Decision accuracy | 93.75% |
| Macro F1 | 0.9411 |
| Mismatches | 5 |

The stress test uses draft policy-derived synthetic labels, not blind independently reviewed ground truth. It is not a real-world accuracy estimate. See [V4 error analysis](docs/error-analysis.md) and [machine-readable metrics](eval/stress_evaluation_v4.json).

## Database schema and index rationale

PostgreSQL is used for relational integrity, transactional writes, duplicate prevention, cross-claim aggregation, JSONB bill payloads and query-plan inspection.

- `sql/schema.sql` defines employees, claims, bills, policy_rules, decisions, audit_log and claims_history.
- `sql/indexes.sql` creates employee/date, meal, duplicate-key and history indexes.
- `sql/migrations/` contains additive migrations for existing databases.
- `scripts/generate_data.py` creates the seed-58 fictional dataset; `scripts/split_data.py` creates an employee-grouped split; `scripts/load_data.py` loads it.
- `scripts/setup.ps1` runs the database setup steps from one command.
- The exact duplicate index is `uq_bills_duplicate_key` on lower(vendor), bill_number, bill_date and amount.
- Query-plan rationale and observed EXPLAIN ANALYZE timings are in [docs/data-model.md](docs/data-model.md) and [docs/query_plans/README.md](docs/query_plans/README.md). The 50,000-row employee/date comparison is a single local observation, not a guaranteed speedup.

For manual setup and troubleshooting, see [docs/runbook.md](docs/runbook.md).

## Tests and verification

Run the full automated suite after database setup:

```powershell
python -m unittest discover -s tests -v
```

The latest reported local verification on 2026-12-15 passed **119 tests**. The run covered API integration, database, evaluation, extraction, policy, RAG, rule engine and split-data tests. Dependency validation in the isolated Python environment also passed with `pip check`. Test results describe that local run; reviewers should rerun the suite from a clean clone.

GitHub Actions includes a PostgreSQL-backed data-layer workflow at [`.github/workflows/data-layer-tests.yml`](.github/workflows/data-layer-tests.yml).

## Configuration and production basics

- `requirements.txt` declares supported dependency ranges for development.
- `requirements-lock.txt` records the resolved package versions used in the verified isolated environment; install it for repeatable local setup.
- `.env.example` documents local configuration. It must never contain real credentials.
- Health endpoint: `GET /health`.
- Version endpoint: `GET /version`.
- Docker Compose provides PostgreSQL, API and Streamlit services with health checks.

The lock file pins package versions but does not include package hashes; it is a version lock, not a fully hash-verified supply-chain lock.

## Documentation index

- [Architecture](docs/architecture.md)
- [Data model, schema and query plans](docs/data-model.md)
- [API reference](docs/api-reference.md)
- [Data contract](docs/data-contract.md)
- [Evaluation](docs/evaluation.md)
- [Error analysis](docs/error-analysis.md)
- [Runbook](docs/runbook.md)
- [Known limitations](docs/known-limitations.md)
- [Submission checklist](docs/submission-checklist.md)
- [AI usage disclosure](AI_USAGE.md) and [AI development log](AI_LOG.md)
- [Data provenance](DATA.md)

## Known limitations

- All generated data and stress cases are synthetic.
- Draft policy thresholds and grade limits are placeholders and must not be represented as a real employer's policy.
- One primary rule is returned according to precedence; other triggered findings may not become the primary outcome.
- Extraction has known format limitations documented in [docs/known-limitations.md](docs/known-limitations.md).
- The V4 stress labels need policy-owner review; see [docs/error-analysis.md](docs/error-analysis.md).
- The official test predictions have been format-validated, but the hidden-test score is unknown.
- No deployed URL is claimed.

> All records are fictional. Never commit real employee, company, or bill data.
