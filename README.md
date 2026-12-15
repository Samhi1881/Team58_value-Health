# ValueHealth Track A — Expense Claim Checker

Team implementation for the ValueHealth AI/ML hiring hackathon.

## Member 1 — Data and Database
Owns synthetic data generation, sealed split, PostgreSQL schema, data loading, duplicate detection, cross-claim SQL, indexes, and query-plan evidence.

## Member 3 — Backend & Application Development
Owns the Python rule engine (`R0`–`R15` via `app/policy/rules.yaml`), `app/engine.py` evaluation contract, FastAPI REST API, PostgreSQL transaction & savepoint duplicate handling, structured audit logs, Streamlit UI, automated API tests, and Docker deployment.

See [docs/backend-deployment.md](docs/backend-deployment.md) for API endpoints, rule logic, and deployment details.

## Quick start
1. Start PostgreSQL (`docker compose up -d db`, or local PostgreSQL 16 with `sql/schema.sql` and `sql/indexes.sql`).
2. Create a Python environment and install dependencies:
   ```bash
   python -m venv .venv
   source .venv/bin/activate  # On Windows PowerShell: .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
3. Generate synthetic data, create sealed split, and load PostgreSQL:
   ```bash
   python scripts/generate_data.py
   python scripts/split_data.py
   python scripts/load_data.py
   ```
4. Start the FastAPI backend and Streamlit UI:
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000
   streamlit run ui/streamlit_app.py --server.port 8501
   ```
   Or start the full stack with Docker Compose:
   ```bash
   docker compose up --build -d
   ```
5. Run all automated tests (split, database, rule engine, and FastAPI integration):
   ```bash
   python -m unittest discover -s tests -v
   ```

See [DATA.md](DATA.md), [docs/data-model.md](docs/data-model.md), and [docs/backend-deployment.md](docs/backend-deployment.md).

> All records are fictional and generated locally. Never add real employee, company, or bill data.

## Member 2 — LLM, RAG and Evaluation
Owns the policy configuration, bill extraction, rule retrieval and reasons, and the evaluation harness.

- **Policy as config:** `app/policy/rules.yaml` (rules, parameters, precedence); readable version in [docs/policy_v1.md](docs/policy_v1.md), regenerated with `make policy-doc`.
- **Extraction:** `app/extraction/` turns bill text into a `BillRecord`: regex first, optional LLM (`LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL` in a local `.env`, see `.env.example`). Without an LLM everything runs on regex and rules.
- **RAG and reasons:** `app/rag/` retrieves rule text (BM25 or keyword) and writes a one-line reason that must cite the engine's rule.
- **Evaluation:** `eval/` and the `Makefile`:
  ```bash
  python -m venv .venv && .venv/bin/pip install -r requirements.txt
  make test                     # unit tests (no database or LLM needed)
  make predict SPLIT=test       # predictions/test_predictions.csv, then format check
  make eval-dev                 # dev scores next to baselines
  ```
- Data format: [docs/data-contract.md](docs/data-contract.md). Results: [docs/evaluation.md](docs/evaluation.md). Limitations: [docs/known-limitations.md](docs/known-limitations.md).
