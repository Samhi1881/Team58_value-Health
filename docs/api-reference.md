# API reference

Local base URL: http://localhost:8000. Interactive OpenAPI documentation: /docs; schema: /openapi.json. Implementation: app/main.py. Request/response models: app/schemas.py.

## Health and version

| Method | Path | Purpose |
|---|---|---|
| GET | /health | PostgreSQL readiness and loaded rule count; 503 if the database is unavailable. |
| GET | /version | Application name and semantic version. |

## Rules

| Method | Path | Purpose |
|---|---|---|
| GET | /rules | List policy rules and active state. |
| PATCH | /rules/{rule_no} | Update rule activation and/or description. |

## Claims and evaluation

| Method | Path | Purpose |
|---|---|---|
| POST | /claims/evaluate | Submit a structured claim with bills and evaluate it. Query dry_run=true previews without committing. |
| POST | /claims/evaluate-text | Extract bill fields from raw text, evaluate, and optionally persist. Supports dry_run=true. |
| POST | /claims/evaluate-batch | Evaluate stored claims in a batch. |
| POST | /claims/{claim_id}/evaluate | Evaluate or re-evaluate a stored claim. |
| GET | /claims | List claims; filters include employee_id, decision, grade, only_unevaluated, limit, offset. |
| GET | /claims/{claim_id} | Retrieve claim, bills, decision history, and audit history. |
| POST | /claims/{claim_id}/bills | Attach a bill and automatically re-evaluate. |
| PATCH | /claims/{claim_id}/bills/{bill_id} | Update bill metadata and automatically re-evaluate. |

## Audit, analytics, and history

| Method | Path | Purpose |
|---|---|---|
| GET | /audit-logs | Query audit events; optional claim_id, action, limit, offset filters. |
| GET | /analytics/summary | Decision counts, rule frequencies, and daily meal-cap analytics. |
| GET | /history/search | Search historical bills by employee, vendor, bill number, date, and amount. |

## Error handling
- 400: invalid rule operation or request.
- 404: claim, bill, or rule not found.
- 409: duplicate claim identifier.
- 422: request validation error.
- 503: health check cannot reach PostgreSQL.

Duplicate bill conflicts are handled within the service transaction using a savepoint; the unique index remains the database-level guard.

For exact field schemas, use /docs or inspect app/schemas.py.
