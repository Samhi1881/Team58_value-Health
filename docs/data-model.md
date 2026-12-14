# Data model — Member 1

## Why PostgreSQL

The checker needs relational integrity between employees, claims, bills and decisions; unique duplicate detection; SQL aggregation across claims; JSONB for extracted bill payloads; and explainable query plans. PostgreSQL supports these in one local service.

## Tables

| Table | Purpose | Important relationships or protections |
|---|---|---|
| `employees` | Fictional employee identifier and grade | Primary key; grade CHECK |
| `claims` | Employee trip and submission details | Employee foreign key; grade and travel-date CHECK constraints |
| `bills` | Extracted bill fields and raw bill payload | Claim foreign key; positive amount and category CHECK constraints; JSONB payload |
| `policy_rules` | Stable policy rule identifiers | Primary key referenced by decisions |
| `decisions` | Decision, rule number and reason | Claim and policy-rule foreign keys; allowed-decision CHECK |
| `audit_log` | Decision activity and structured details | Claim foreign key; JSONB details |
| `claims_history` | 50,000 synthetic historical records for query experiments | Positive amount and category CHECK constraints |

## Important constraints and indexes

- Bills must reference an existing claim; claims must reference an existing employee.
- Amounts must be greater than zero.
- Categories are restricted to `meal`, `cab`, `hotel`, and `train`.
- Decisions are restricted to `approve`, `reject`, and `needs_more_info`; each decision references a non-null policy rule.
- Exact duplicate bills are prevented by unique index `uq_bills_duplicate_key` on `LOWER(vendor), bill_number, bill_date, amount`.
- `idx_claims_employee_dates` supports employee claim date-range lookups.
- `idx_bills_meal_employee_date` is a partial index for meal bills, supporting meal-related queries.
- `idx_history_employee_date` supports employee history lookups ordered by bill date.
- `idx_history_duplicate_lookup` supports duplicate lookup against historical records.

## Daily meal cap query

The current data-layer query groups meal bills by employee and bill date and returns groups whose total exceeds ₹800:

```sql
SELECT c.employee_id, b.bill_date,
       SUM(b.amount) AS daily_meal_total
FROM bills b
JOIN claims c ON c.claim_id = b.claim_id
WHERE b.category = 'meal'
GROUP BY c.employee_id, b.bill_date
HAVING SUM(b.amount) > 800;
```

This query returned 11 employee-date combinations above the cap in the local seed-58 dataset. This is a policy-rule result, not a fraud label.

## Query-plan evidence

For the 50,000-row history table, the employee lookup query is:

```sql
EXPLAIN ANALYZE
SELECT *
FROM claims_history
WHERE employee_id = 'EMP025'
ORDER BY bill_date DESC
LIMIT 20;
```

Observed local single-run timings (2026-12-14):

| Plan | Access path | Execution time |
|---|---|---:|
| Normal planner | Backward Index Scan using `idx_history_employee_date` | 36.438 ms |
| Sequential scan forced for comparison | Seq Scan + Sort | 396.596 ms |

The forced sequential scan examined 50,000 rows and removed 49,888 rows using the employee filter. The normal plan used the employee/date index and avoided a separate sort. These are single-run local observations, not a controlled benchmark or guaranteed speedup; cache state and machine load affect timings.

A prior experiment with regular index scans disabled still used a Bitmap Index Scan. That plan is not a sequential scan and should not be presented as one.

For reproducible setup and test commands, see [runbook.md](runbook.md). Detailed dataset provenance and duplicate examples are in [../DATA.md](../DATA.md).

## Limitations and next work

The initial generator creates fictional structured bill records, not scanned PDF images or OCR noise. The history index experiment currently demonstrates the employee/date lookup; duplicate lookup and other high-value query plans should also be captured. The project brief also calls for a migration/data-layer change announced at kickoff; coordinate the chosen new field or query pattern with the team before implementing it.
