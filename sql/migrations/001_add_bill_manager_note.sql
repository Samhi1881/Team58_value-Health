-- Add a queryable, normalized manager note while retaining raw_bill as source of truth.
-- PostgreSQL 16 supports stored generated columns; existing rows are backfilled automatically.
ALTER TABLE bills
    ADD COLUMN IF NOT EXISTS manager_note TEXT
    GENERATED ALWAYS AS (NULLIF(BTRIM(raw_bill->>'manager_note'), '')) STORED;
