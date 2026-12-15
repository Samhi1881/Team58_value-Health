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
