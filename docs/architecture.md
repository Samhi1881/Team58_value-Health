# System architecture

![Expense Claim Checker end-to-end architecture](architecture/expense-claim-checker-end-to-end.svg)

## Request path
1. A claim arrives as structured fields and bill text through Streamlit or FastAPI.
2. The extraction layer converts bill text into typed candidate fields. Regex is the deterministic baseline; an optional LLM can assist with text fields.
3. Validation retains missing, conflicting, or uncertain values rather than silently inventing them.
4. The policy loader reads active rules, thresholds, and precedence from app/policy/rules.yaml.
5. The deterministic rule engine evaluates the claim and extracted bills. The first triggered active rule determines the primary decision and rule identifier.
6. The service layer performs database work transactionally, handles duplicate-key conflicts, and writes decision and audit records.
7. The API/UI returns the decision, explanation, and audit context.

## Main modules

| Layer | Files | Responsibility |
|---|---|---|
| Extraction | app/extraction/ | Regex/optional LLM parsing, typed bill schema, confidence and validation |
| Policy and retrieval | app/policy/, app/rag/ | Rule configuration, precedence, retrieval and reason text |
| Decision | app/rule_engine.py, app/engine.py | Deterministic rule evaluation contract |
| Persistence | app/db.py, app/repository.py, app/services.py | PostgreSQL pool, SQL access, transactions, audit |
| API | app/main.py, app/schemas.py | FastAPI endpoints and validation |
| UI | ui/streamlit_app.py | Claim submission and review |
| Evaluation | eval/, tests/ | Predictions, format validation, metrics and tests |

## Design choices
- The rule engine, not the LLM, owns the final decision and rule ID.
- PostgreSQL foreign keys, CHECK constraints, and unique indexes enforce integrity.
- Extraction uncertainty is retained so reviewers can request more information.
- Decision and audit records are persisted transactionally.
- Development uses synthetic data only; no real employee or company claim data belongs in this repository.

See data-model.md, api-reference.md, evaluation.md, and runbook.md.
