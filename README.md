# ValueHealth Track A — Expense Claim Checker

Team implementation for the ValueHealth AI/ML hiring hackathon.

## Member 1 — Data and Database
Owns synthetic data generation, sealed split, PostgreSQL schema, data loading, duplicate detection, cross-claim SQL, indexes, and query-plan evidence.

## Quick start
1. Install Docker Desktop and start it.
2. Run `docker compose up -d db`.
3. Create a Python environment and install dependencies:
   ```powershell
   py -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
4. Generate synthetic data and a sealed test split:
   ```powershell
   python scripts/generate_data.py
   python scripts/split_data.py
   ```
5. Load the generated history and development claims:
   ```powershell
   python scripts/load_data.py
   ```

See [DATA.md](DATA.md) and [docs/data-model.md](docs/data-model.md).

> All records are fictional and generated locally. Never add real employee, company, or bill data.
