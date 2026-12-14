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
