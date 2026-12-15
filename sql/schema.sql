CREATE TABLE IF NOT EXISTS employees (
    employee_id TEXT PRIMARY KEY,
    grade TEXT NOT NULL CHECK (grade IN ('G1', 'G2', 'G3', 'G4'))
);

CREATE TABLE IF NOT EXISTS claims (
    claim_id TEXT PRIMARY KEY,
    employee_id TEXT NOT NULL REFERENCES employees(employee_id),
    grade TEXT NOT NULL CHECK (grade IN ('G1', 'G2', 'G3', 'G4')),
    trip_purpose TEXT NOT NULL,
    travel_start DATE NOT NULL,
    travel_end DATE NOT NULL,
    submitted_at DATE NOT NULL,
    CHECK (travel_end >= travel_start)
);

CREATE TABLE IF NOT EXISTS bills (
    bill_id TEXT PRIMARY KEY,
    claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
    vendor TEXT NOT NULL,
    bill_number TEXT NOT NULL,
    bill_date DATE NOT NULL,
    amount NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    category TEXT NOT NULL CHECK (category IN ('meal', 'cab', 'hotel', 'train')),
    gst_number TEXT,
    raw_bill JSONB NOT NULL DEFAULT '{}'::jsonb,
    manager_note TEXT GENERATED ALWAYS AS (NULLIF(BTRIM(raw_bill->>'manager_note'), '')) STORED
);

CREATE TABLE IF NOT EXISTS policy_rules (
    rule_no TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS decisions (
    decision_id BIGSERIAL PRIMARY KEY,
    claim_id TEXT NOT NULL REFERENCES claims(claim_id),
    decision TEXT NOT NULL CHECK (decision IN ('approve', 'reject', 'needs_more_info')),
    rule_no TEXT NOT NULL REFERENCES policy_rules(rule_no),
    reason TEXT NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_log (
    audit_id BIGSERIAL PRIMARY KEY,
    claim_id TEXT NOT NULL REFERENCES claims(claim_id),
    action TEXT NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS claims_history (
    history_id BIGSERIAL PRIMARY KEY,
    employee_id TEXT NOT NULL,
    bill_date DATE NOT NULL,
    vendor TEXT NOT NULL,
    bill_number TEXT NOT NULL,
    amount NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    category TEXT NOT NULL CHECK (category IN ('meal', 'cab', 'hotel', 'train'))
);

-- Stable rule IDs; Member 2 can revise descriptions with the team.
INSERT INTO policy_rules (rule_no, description) VALUES
('R0', 'No policy violation identified'),
('R1', 'Claim form must contain required employee and trip details'),
('R2', 'Bill must contain required vendor, date and amount details'),
('R3', 'Meals are capped at INR 800 per employee per day'),
('R4', 'Cabs are reimbursable only after 9 PM or for airport trips'),
('R5', 'Hotels above INR 4000 per night require prior approval'),
('R6', 'Train class must comply with employee grade'),
('R7', 'Bill date must fall within the claim travel dates'),
('R8', 'Duplicate bills are not reimbursable'),
('R9', 'Bill arithmetic must be consistent'),
('R10', 'Claims must be submitted within 30 days'),
('R11', 'Alcohol and personal items are not reimbursable'),
('R12', 'Grade-based single-bill limits require manager approval'),
('R13', 'Weekend bills require a manager note explaining business purpose'),
('R14', 'Meal bills above INR 400 must be itemised'),
('R15', 'Hotel stays longer than 5 nights require prior approval')
ON CONFLICT (rule_no) DO NOTHING;
