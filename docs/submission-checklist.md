# Submission checklist — ValueHealth Track A

The repository is the submission artifact. Only the last commit on `main` made before the announced 18:00 local freeze is evaluated. Anything committed after the freeze is ignored.

## Requirement-by-requirement evidence

| # | Official requirement | Repository evidence / current status |
|---|---|---|
| 1 | Repository created from the official starter template by 10:15; link submitted in team form; public or shared with reviewers | Repository is public. Repository creation time, starter-template provenance and team-form submission must be confirmed from the team form/event records; GitHub visibility alone does not prove these conditions. |
| 2 | Commits from every member using their own GitHub account throughout the day | Verified on 2026-12-15 through the GitHub commits API: commits on `main` are linked to all three accounts, `Samhi1881` (Member 1, Gorantla Samhitha), `adithyx-0` (Member 2, Adithya Rajesh) and `SabariLRM` (Member 3, Sabari LRM). Each member keeps committing from their own account until the freeze. |
| 3 | Track A test predictions committed in template format | `predictions/test_predictions.csv` is committed. It contains 48 rows with `claim_id,decision,rule_no,reason`; generation and format checker previously returned OK. This is format validation, not a hidden-test score. |
| 4 | Schema/collection setup, seed/load, indexes and migrations runnable from README with one command | `sql/schema.sql`, `sql/indexes.sql`, `sql/migrations/`, `scripts/generate_data.py`, `scripts/split_data.py`, `scripts/load_data.py`; one-command setup: `scripts/setup.ps1` (Windows) and `scripts/setup.sh` (macOS/Linux, run end to end on 2026-12-15). Fresh-clone execution of this script remains a final verification task. |
| 5 | docs folder contains architecture, data model, API reference, evaluation, error analysis, runbook and known limitations, linked from README | Present and linked: `docs/architecture.md`, `docs/data-model.md`, `docs/api-reference.md`, `docs/evaluation.md`, `docs/error-analysis.md`, `docs/runbook.md`, `docs/known-limitations.md`. |
| 6 | Pinned dependencies, .env.example without secrets, automated tests, health and version endpoints | `requirements-lock.txt` pins resolved package versions; `requirements.txt` gives supported ranges (`requirements-results.txt` adds matplotlib for charts only); `.env.example` is committed; tests are in `tests/`; API exposes `GET /health` and `GET /version` (commit SHA, policy version, decision model and LLM model). GitHub Actions (PostgreSQL-backed) ran **122 tests, all passing**, on commit `a88152f` (2026-12-15). Lock file pins versions but does not include hashes. |
| 7 | Deployed URL optional; if deployed, put it at top of README | No deployed URL is currently claimed. This is permitted because deployment is optional. |
| 8 | README includes approach, deployed URL if any, run instructions, dev results, limitations, schema/index rationale and query plans, member responsibilities | Updated in root `README.md`; includes no-deployment statement, one-command setup, 119-test report, development evaluation caveats, database rationale, query-plan links and team workstreams. |
| 9 | AI_USAGE.md lists AI tools/agents and three cases where the agent was wrong and how caught | `AI_USAGE.md` lists ChatGPT (team), Claude Code (Member 2's coding agent) and Gemini (runtime extraction), and three verified mistakes; `AI_LOG.md` holds 10 dated cases with detection, fix and regression test. |

## Final actions that cannot be completed by editing repository files alone

1. Team must confirm the official starter-template origin, the 10:15 creation deadline, and that the repository URL was submitted in the team form.
2. Confirm again just before the freeze that all three member accounts appear in the final history (done on 2026-12-15; never commit on behalf of a teammate).
3. Run `scripts/setup.ps1` on a clean clone with Docker Desktop and Python dependencies installed. Verify schema, migrations, indexes and data loading complete successfully.
4. Run `python -m unittest discover -s tests -v` and `python -m pip check` in the documented environment.
5. Inspect `.env.example` and repository history for accidental secrets. Rotate any credential that was ever exposed; deleting it from the latest file does not erase historical exposure.
6. Confirm the final commit timestamp is before 18:00 local hackathon time. Stop pushing after the freeze.

## Safe submission rule

Do not commit real employee/company data, API keys, passwords, or generated local secrets. Do not claim hidden-test accuracy from a predictions-file format check or from synthetic stress tests.
