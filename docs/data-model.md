# Data model — Member 1

## Why PostgreSQL

The checker needs relational integrity between employees, claims, bills and decisions; unique duplicate detection; SQL aggregation across claims; JSONB for extracted bill payloads; and explainable query plans. PostgreSQL supports these in one local service.

## Tables

| Table | Purpose | Important relationships or protections |
|---|---|---|
| `employees` | Fictional employee identifier and grade | Primary key; grade CHECK |
| `claims` | Employee trip and submission details | Employee foreign key; grade and travel-date CHECK constraints |
| `bills` | Extracted bill fields and raw bill payload | Claim foreign key; positive amount and category CHECK constraints; JSONB payload; generated `manager_note` column |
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
- `bills.manager_note` is a stored generated column derived from `raw_bill->>'manager_note'`. JSONB remains the source of truth, while SQL can query the normalized note without application-side JSON parsing.

## Kickoff data-layer change: manager note

Migration: `sql/migrations/001_add_bill_manager_note.sql`. It adds a stored generated `bills.manager_note` column derived from the existing JSONB payload. Existing rows are backfilled by PostgreSQL; no bill payload rewrite or API contract change is required. Fresh databases get the same column from `sql/schema.sql`.

The field supports the weekend-note policy check (R13) and a direct SQL query:

```sql
SELECT bill_id, claim_id, bill_date, manager_note
FROM bills
WHERE manager_note IS NOT NULL;
```

The application continues to preserve the original note in `raw_bill`, which is what the current rule engine reads. The generated column is a queryable projection, not a second independently writable copy. It is deliberately not indexed: the current synthetic bill table is small, and an index should only be added if measured query plans on representative data justify it.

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

Observed local single-run timings:

| Run date | Plan | Access path | Execution time |
|---|---|---|---:|
| 2026-12-14 | Normal planner | Backward Index Scan using `idx_history_employee_date` | 36.438 ms |
| 2026-12-14 | Sequential scan forced for comparison | Seq Scan + Sort | 396.596 ms |
| 2026-12-15 | Normal planner | Backward Index Scan using `idx_history_employee_date` | 14.606 ms |
| 2026-12-15 | Index scans disabled | Seq Scan + top-N Sort | 236.539 ms |

For the 2026-12-15 comparison, the sequential scan examined all 50,000 rows,
removed 49,888 rows using the employee filter, and sorted the 112 matching rows
to return the newest 20. The normal index-backed plan returned 20 rows in index
order without a separate sort. The observed execution times in that pair differ
by approximately 16.2x. These are individual local observations, not a
controlled benchmark or guaranteed speedup; cache state, machine load and
planning overhead affect timings. The 2026-12-14 results are retained as
historical observations.

For reproducible setup and test commands, see [runbook.md](runbook.md). Detailed dataset provenance and duplicate examples are in [../DATA.md](../DATA.md).

## Partitioning rationale (design, not implemented)

At the current size (50,000 history rows) partitioning is not used: the B-tree indexes above
already turn the main lookups into index scans (see the query plans), and partitions would add
planning and maintenance cost for no gain. At about 50 million rows the design would be:

- **Table:** `claims_history`, declaratively range-partitioned by `bill_date`, one partition per
  month, with a default partition for out-of-range dates. Each partition keeps the same two
  indexes, `(employee_id, bill_date)` and `(LOWER(vendor), bill_number, bill_date, amount)`.
- **Faster:** the queries the system runs always carry a date. The cross-claim meal total
  (employee and day) and the duplicate check (vendor, bill number, date, amount) prune to one
  partition, so each touches one small index instead of one large one. Archiving old years
  becomes `DETACH PARTITION` instead of a large `DELETE` and vacuum.
- **Slower:** queries without a date filter, such as "all claims by one employee ever" or a
  duplicate search on bill number alone, must scan every partition's index. A unique constraint
  on a partitioned table must include the partition key; the duplicate key already contains
  `bill_date`, so duplicate blocking would still work if the history index were made unique.
- **Rejected alternative:** hash partitioning by `employee_id` would keep each employee's rows
  together, but it cannot prune by date and makes archiving by age impossible.

## Limitations and next work

The initial generator creates fictional structured bill records, not scanned PDF images or OCR noise. The history index experiment currently demonstrates the employee/date lookup; duplicate lookup and other high-value query plans should also be captured. The kickoff data-layer change is implemented as the generated `bills.manager_note` projection; its correctness is covered by the database integration test.


### Claims by employee and travel date

The query on the 100-row `claims` table filters by `employee_id` and
`travel_start`, orders by `travel_start DESC`, and limits the result to 20.
The table has `idx_claims_employee_dates` on
`(employee_id, travel_start, travel_end)`.

| Run | Planner access path | Rows returned | Rows removed by filter | Execution time |
|---|---|---:|---:|---:|
| Before `ANALYZE claims` | Seq Scan + Sort | 8 | 92 | 3.824 ms |
| After `ANALYZE claims` | Seq Scan + Sort | 8 | 92 | 0.305 ms |

The planner chose a sequential scan both times because the table is small;
these plans do not demonstrate use of the claims index. The timing difference
is a single-run observation and should not be attributed to the index or
statistics refresh.


### Historical duplicate lookup

A duplicate-key lookup on the 50,000-row claims_history table uses the composite expression index idx_history_duplicate_lookup on (lower(vendor), bill_number, bill_date, amount). PostgreSQL selected an Index Scan using this index. The observed execution time was 3.192 ms (planning time 12.586 ms); zero rows matched the tested key (Cedar Stay / BILL-00019 / 2026-06-09 / 650). This confirms index selection, not the existence of a matching historical record. It is a single local observation, not a controlled benchmark.


### Latest 50,000-row history index recheck (2026-12-15)

After checking the PostgreSQL catalog, all eight relevant indexes on
`claims`, `bills`, and `claims_history` reported both
`indisvalid = true` and `indisready = true`. The history lookups were then
rerun:

| Query | Planner access path | Rows returned | Planning time | Execution time |
|---|---|---:|---:|---:|
| Employee/date lookup for EMP025, newest 20 rows | Backward Index Scan using `idx_history_employee_date` | 20 | 5.650 ms | 6.023 ms |
| Historical duplicate lookup for Cedar Stay / BILL-00019 / 2026-06-09 / 650 | Index Scan using `idx_history_duplicate_lookup` | 0 | 6.708 ms | 2.772 ms |

The historical duplicate lookup returned zero rows because the tested key was
not present in `claims_history`; PostgreSQL still selected the intended
expression index. These are single-run local observations, not a controlled
benchmark or guaranteed timings. Earlier observations above are retained as
historical results.
