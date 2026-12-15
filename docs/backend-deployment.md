# Backend, API & Deployment Guide — Member 3

This guide covers Member 3's Python rule engine, `app/engine.py` evaluation interface, FastAPI backend, PostgreSQL transaction/audit handling, Streamlit UI, API testing, and deployment.

## Architecture Overview

| Component | Module | Purpose |
|---|---|---|
| Engine contract | `app/engine.py` | Exposes `decide(claim, bills)` for Member 2's `eval/predict.py` pipeline |
| Rule engine | `app/rule_engine.py` | Policy-driven evaluator reading `app/policy/rules.yaml` (`R0`–`R15`) |
| Database pool | `app/db.py` | `psycopg_pool` connection pool and health checks |
| SQL repository | `app/repository.py` | Parameterized queries, savepoint duplicate handling, `audit_log` & `decisions` persistence |
| Services | `app/services.py` | Atomic transactions, cross-claim meal aggregation, history duplicate lookup, batch evaluation, raw-text extraction bridge |
| FastAPI app | `app/main.py` | REST endpoints, OpenAPI schema, lifespan pool hooks, error handlers |
| Streamlit UI | `ui/streamlit_app.py` | Interactive claim submission (structured + raw text), presets, batch evaluation, claim resolution, rules & audit explorer |

## Policy Integration (`app/policy/rules.yaml`)

The rule engine reads thresholds, train-class entitlements, partial payment formulas (`train_payable`), and precedence directly from `app/policy/rules.yaml` via `app/policy/loader.py`:

- **Precedence**: `R1 > R2 > R8 > R9 > R7 > R10 > R4 > R5 > R12 > R14 > R13 > R15 > R6 > R11 > R3` (first triggered active rule determines the primary outcome; all findings are recorded in `audit_log`).
- **Partial approvals** (`decision = "approve"`, `partial_approval = True`):
  - `R3`: Daily meals exceeding INR 800/day (summed across stored + submitted employee meals on that date).
  - `R6`: Higher train class paid at allowed-class factor share capped by distance (`policy.train_payable`).
  - `R11`: Itemised bills containing alcohol/personal items exclude the prohibited portion.
- **Need more info (`needs_more_info`)**: `R1` (missing claim fields), `R2` (missing bill details / missing or invalid GSTIN when GST is charged), `R9` (arithmetic mismatch), `R4` (`00:00–05:59` or missing cab time), `R5` (hotel > INR 4,000/night without approval ref), `R12` (grade single-bill limits `G1: 5000`, `G2: 8000`, `G3: 12000`, `G4: 20000`), `R6` (unreadable train class), `R11` (non-itemised alcohol/personal bill).
- **Hard rejects (`reject`)**: `R8` (duplicate bills in claim, `bills` via `uq_bills_duplicate_key` savepoint, or `claims_history`), `R7` (bill date outside travel dates), `R10` (submitted > 30 days after travel end), `R4` (daytime `06:00–20:59` non-airport cab).

## Local Execution

1. Ensure PostgreSQL is running and initialized (`sql/schema.sql`, `sql/indexes.sql`, and optionally `scripts/load_data.py`).
2. Start the FastAPI server:
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
   ```
   OpenAPI docs are available at `http://localhost:8000/docs`.
3. In a second terminal, launch Streamlit:
   ```bash
   streamlit run ui/streamlit_app.py --server.port 8501
   ```
   UI is available at `http://localhost:8501`.

## Key API Endpoints

- `GET /health` — PostgreSQL readiness and rule catalog count
- `GET /rules` / `PATCH /rules/{rule_no}` — List or toggle policy rules
- `POST /claims/evaluate` (`?dry_run=true|false`) — Submit & evaluate a structured claim atomically (with savepoint duplicate handling and `audit_log` writes)
- `POST /claims/evaluate-text` (`?dry_run=true|false`) — Extract raw receipt text (`extract_regex` / `extract_bill`), evaluate rules, generate RAG/template reason (`make_reason`), and persist atomically
- `POST /claims/{claim_id}/evaluate` — Re-evaluate an existing claim
- `POST /claims/evaluate-batch` — Evaluate stored claims in batch
- `GET /claims` / `GET /claims/{claim_id}` — Query claims, bills, decision history, and audit trail
- `POST /claims/{claim_id}/bills` / `PATCH /claims/{claim_id}/bills/{bill_id}` — Attach bills or supply missing approval/trip metadata and auto-re-evaluate
- `GET /audit-logs` — Query audit log entries
- `GET /analytics/summary` — Decision counts, rule frequencies, and cross-claim meal cap violations
- `GET /history/search` — Query the 50,000-row `claims_history` table

## Full-Stack Docker Deployment

Start PostgreSQL, FastAPI, and Streamlit together:

```bash
docker compose up --build -d
```

- FastAPI: `http://localhost:8000/docs`
- Streamlit UI: `http://localhost:8501`
- PostgreSQL: `localhost:5432`

To start only the database (Member 1 workflow):

```bash
docker compose up -d db
```

## Results & Benchmarks

See [docs/results/member3/README.md](results/member3/README.md) for Member 3's decision distribution, confusion matrix, rule-wise accuracy (`R0`–`R15`), and live FastAPI + PostgreSQL 16 endpoint latency/throughput charts, generated via:

```bash
python -m eval.member3_results
```

## Automated Testing

Run all unit, rule engine, policy, extraction, RAG, evaluation, database, and FastAPI integration tests:

```bash
python -m unittest discover -s tests -v
```
