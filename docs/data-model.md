# Data model — Member 1

## Why PostgreSQL
The checker needs relational integrity between employees, claims, bills and decisions; unique duplicate detection; SQL aggregation across claims; JSONB for extracted bill payloads; and explainable query plans. PostgreSQL supports these in one local service.

## Tables
- `employees`: fictional employee identifier and grade.
- `claims`: trip details and employee relationship.
- `bills`: extracted bill fields, category checks and raw JSONB.
- `policy_rules`: stable rule identifiers referenced by decisions.
- `decisions`: final outcome, rule number and reason.
- `audit_log`: append-only decision activity.
- `claims_history`: 50,000 synthetic historical records for query experiments.

## Important constraints
Amounts must be positive; categories and decisions use allowed values; claims reference employees; bills reference claims; decisions reference claims and policy rules. The duplicate unique index uses lowercased vendor, bill number, date and amount. Exact duplicates should be handled as a database conflict by the application.

## Daily meal cap query
```sql
SELECT c.employee_id, b.bill_date,
       SUM(b.amount) AS daily_meal_total
FROM bills b
JOIN claims c ON c.claim_id = b.claim_id
WHERE b.category = 'meal'
GROUP BY c.employee_id, b.bill_date
HAVING SUM(b.amount) > 800;
```

## Query-plan evidence
Run `EXPLAIN (ANALYZE, BUFFERS)` for the employee/date and duplicate lookup queries before and after indexes. Save the actual output under `docs/query-plans/`. Do not claim an index improves performance until the measured plan supports it.

## Limitations
The initial generator creates fictional structured bill records, not scanned PDF images or OCR noise. Add realistic OCR-text samples with the extraction owner. The initial meal-cap query groups all bills in the database; production decision logic should filter the relevant employee and bill date.
