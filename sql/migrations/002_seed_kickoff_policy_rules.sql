-- Add kickoff policy rules R13-R15 to databases created before kickoff.
INSERT INTO policy_rules (rule_no, description, active) VALUES
('R13', 'Weekend bills require a manager note explaining business purpose', TRUE),
('R14', 'Meal bills above INR 400 must be itemised', TRUE),
('R15', 'Hotel stays longer than 5 nights require prior approval', TRUE)
ON CONFLICT (rule_no) DO UPDATE
SET description = EXCLUDED.description,
    active = EXCLUDED.active;
