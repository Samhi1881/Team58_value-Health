# Member 1 results graphs

These figures summarize the synthetic dataset and PostgreSQL measurements recorded for the ValueHealth Track A project. They are supporting evidence for the data/database contribution, not a substitute for the team's sealed-set decision-accuracy evaluation.

## Graphs

### 1. Policy rule coverage
![Policy rule coverage](figures/01-rule-coverage.svg)

Development has 87 claims and independent test has 48. Each active rule R0–R15 has three independently authored test cases. Coverage counts are not accuracy scores.

### 2. Evaluation dataset distribution
![Dataset distribution](figures/02-dataset-distribution.svg)

The contract-compatible evaluation pipeline contains 87 development claims and 48 independent test claims. It is separate from the original 100-claim database seed dataset.

### 3. Indexed query timings
![Indexed query timings](figures/03-indexed-query-times.svg)

Two different indexed queries: employee/date lookup (6.023 ms) and historical duplicate lookup (2.772 ms). Do not interpret this as a direct index-vs-index benchmark.

### 4. Index scan vs sequential scan
![Index vs sequential scan](figures/04-index-vs-sequential.svg)

Recorded same-session single-run comparison for the 50,000-row employee/date lookup: 14.606 ms with the backward index scan versus 236.539 ms with sequential scan and top-N sort. This is an illustrative local observation, not a controlled benchmark or guaranteed speedup.

### 5. Database dataset overview
![Database overview](figures/05-database-overview.svg)

100 claims generated, 100 bills generated, 97 bills loaded and 50,000 history rows loaded. Three duplicate bill rows were rejected by the unique index.

## Interpretation notes

- The development and test coverage figures describe dataset composition, not model accuracy.
- The 48 test cases are synthetic and independently authored; their labels are sealed and fingerprinted separately.
- Query times are single-run local observations and may vary with cache state, machine load and PostgreSQL planning.
- The 50,000-row sequential-scan comparison is a different run from the latest 6.023 ms index lookup; compare only the documented same-session pair above.
