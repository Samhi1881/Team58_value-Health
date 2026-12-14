# Query Plan Evidence

Captured locally on 2026-12-14 against PostgreSQL 16 with 50,000 rows in `claims_history`.

## Query tested

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT *
FROM claims_history
WHERE employee_id = 'EMP025'
ORDER BY bill_date DESC
LIMIT 20;
```

## Indexed execution

The normal planner selected `idx_history_employee_date`.

```text
Limit  (cost=0.29..74.87 rows=20 width=53) (actual time=3.439..15.706 rows=20 loops=1)
  Buffers: shared hit=22
  ->  Index Scan Backward using idx_history_employee_date on claims_history  (cost=0.29..361.99 rows=97 width=53) (actual time=3.331..15.293 rows=20 loops=1)
        Index Cond: (employee_id = 'EMP025'::text)
        Buffers: shared hit=22
Planning:
  Buffers: shared hit=159
Planning Time: 31.607 ms
Execution Time: 17.367 ms
(9 rows)
```

## Sequential-scan execution

For comparison, index, index-only, and bitmap scans were disabled for this session before running the same query.

```sql
SET enable_indexscan TO off;
SET enable_indexonlyscan TO off;
SET enable_bitmapscan TO off;

EXPLAIN (ANALYZE, BUFFERS)
SELECT *
FROM claims_history
WHERE employee_id = 'EMP025'
ORDER BY bill_date DESC
LIMIT 20;
```

Captured plan:

```text
Limit  (cost=1163.58..1163.63 rows=20 width=53) (actual time=148.177..148.258 rows=20 loops=1)
  Buffers: shared hit=539
  ->  Sort  (cost=1163.58..1163.82 rows=97 width=53) (actual time=148.083..148.122 rows=20 loops=1)
        Sort Key: bill_date DESC
        Sort Method: top-N heapsort  Memory: 29kB
        Buffers: shared hit=539
        ->  Seq Scan on claims_history  (cost=0.00..1161.00 rows=97 width=53) (actual time=1.095..146.839 rows=112 loops=1)
              Filter: (employee_id = 'EMP025'::text)
              Rows Removed by Filter: 49888
              Buffers: shared hit=536
Planning:
  Buffers: shared hit=159
Planning Time: 10.480 ms
Execution Time: 148.648 ms
(14 rows)
```

## Comparison

| Metric | Indexed | Sequential |
|---|---:|---:|
| Scan method | Backward Index Scan | Sequential Scan + top-N sort |
| Rows returned | 20 | 20 |
| Rows removed by filter | Not reported | 49,888 |
| Shared buffer hits | 22 | 539 |
| Planning time | 31.607 ms | 10.480 ms |
| Execution time | 17.367 ms | 148.648 ms |

In these individual local runs, the indexed plan completed in approximately 8.6 times less execution time and used substantially fewer shared buffer hits.

## Interpretation and limitations

- The indexed plan uses `idx_history_employee_date` to find the employee's rows in date order and scan backward for the latest records.
- The sequential plan scans the history table, filters the employee's rows, and sorts the matches before returning the first 20.
- These are observed timings from individual runs, not a controlled benchmark. Cache state, system load, and planning overhead can affect timings. Do not interpret the ratio as a guaranteed production speedup.
- The sequential plan was forced only for comparison. PostgreSQL's normal planner chose the index for the indexed run.
