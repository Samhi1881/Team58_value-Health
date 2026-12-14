-- Query 1: find an employee's claims within a date range.
CREATE INDEX IF NOT EXISTS idx_claims_employee_dates
    ON claims (employee_id, travel_start, travel_end);

-- Query 2: prevent exact duplicate bills. A duplicate conflict must be
-- caught by the application and converted to the team's chosen outcome.
CREATE UNIQUE INDEX IF NOT EXISTS uq_bills_duplicate_key
    ON bills (LOWER(vendor), bill_number, bill_date, amount);

-- Query 3: support daily meal totals by employee and bill date.
CREATE INDEX IF NOT EXISTS idx_bills_meal_employee_date
    ON bills (bill_date, claim_id)
    WHERE category = 'meal';

-- Support rule retrieval by stable rule number (already indexed as PK).
-- History indexes are created after loading the 50,000 synthetic rows.
CREATE INDEX IF NOT EXISTS idx_history_duplicate_lookup
    ON claims_history (LOWER(vendor), bill_number, bill_date, amount);

CREATE INDEX IF NOT EXISTS idx_history_employee_date
    ON claims_history (employee_id, bill_date);
