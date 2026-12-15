# System architecture

![Expense Claim Checker end-to-end architecture](architecture/expense-claim-checker-end-to-end.svg)

## Request path
1. A claim arrives as structured fields and bill text through Streamlit or FastAPI.
2. The extraction layer converts bill text into typed fields (`BillRecord`). Regex always runs. If an LLM is configured, it may fill fields the regex missed. A text value is kept only if it appears in the bill, and the regex keeps ownership of arithmetic, GST validity and injection flags. If the LLM call fails or the bill looks like a prompt injection, the regex result is used unchanged.
3. Validation retains missing, conflicting, or uncertain values rather than silently inventing them.
4. The policy loader reads active rules, thresholds, and precedence from app/policy/rules.yaml.
5. The deterministic rule engine evaluates the claim and extracted bills. The first triggered active rule determines the primary decision and rule identifier.
6. The service layer performs database work transactionally, handles duplicate-key conflicts, and writes decision and audit records.
7. The API/UI returns the decision, a one-line reason that cites the rule, and audit context. The reason is a template that quotes the rule. An LLM may reword it, and its sentence is kept only if it starts with the decision, cites exactly the engine's rule, and uses no new numbers.

**Input format.** Bills are submitted as text. The application does not perform OCR on PDF or image files.

**Policy retrieval (RAG).** `app/rag/retriever.py` provides BM25 and keyword retrieval over the policy rules, evaluated in `eval/retrieval_eval.py`. It is a policy-lookup component and is **not** called in the decision path: the engine selects the rule deterministically, and the reason quotes that rule's text from `rules.yaml`.

## Main modules

| Layer | Files | Responsibility |
|---|---|---|
| Extraction | app/extraction/ | Regex/optional LLM parsing, typed bill schema, confidence and validation |
| Policy and retrieval | app/policy/, app/rag/ | Rule configuration, precedence, BM25 policy lookup, validated reason text |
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
