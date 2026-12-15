# Blind review pack — V4 stress mismatches

## Purpose

This pack isolates the five V4 stress cases whose draft labels and engine outcomes differ. It is designed for **independent human review**, not for automatically changing code or labels.

**Important:** the reviewer should not consult `tests/stress/stress_labels.csv`, `eval/stress_predictions_v4.csv`, or the previous mismatch table until their initial decision is recorded. Those artifacts can bias the review.

## Review protocol

1. Have two reviewers independently assess each case against the policy version that the team intends to submit.
2. Record one primary decision and rule, plus any secondary findings. The primary rule must follow the documented precedence.
3. If the policy itself is ambiguous, mark the case as requiring policy-owner resolution; do not force agreement.
4. Compare reviewers only after both have submitted their initial labels.
5. Resolve disagreements with a named policy owner and record the reason. Keep original reviewer labels unchanged.
6. Re-run the stress evaluation only after the adjudicated labels are committed. Report both pre-review and post-review metrics and the exact label version.

Do not claim this set is independently reviewed until actual reviewers complete it.

## Cases for review

### ST-004

Claim form:
- Employee: STEMP004; grade G2; purpose: client visit.
- Travel: 2026-05-10 through 2026-05-12; submitted 2026-05-15.

Bill text:
```text
Saffron Table
Bill No: B004
Date: 2026-05-11
Meal item Rs 800.00
Total Amount Rs 800.00
```

### ST-005

Claim form:
- Employee: STEMP005; grade G2; purpose: client visit.
- Travel: 2026-05-10 through 2026-05-12; submitted 2026-05-15.

Bill text:
```text
Saffron Table
Bill No: B005
Date: 2026-05-11
Meal item Rs 800.01
Total Amount Rs 800.01
Item 1: meal
Item 2: snack
```

### ST-017

Claim form:
- Employee: STEMP017; grade G2; purpose: client visit.
- Travel: 2026-05-10 through 2026-05-12; submitted 2026-05-15.

Bill text:
```text
Office Services
Bill No: B017
Date: 2026-05-10
Service Rs 650.00
Total Amount Rs 650.00
```

### ST-074

Claim form:
- Employee: STEMP074; grade G2; purpose: client visit.
- Travel: 2026-05-10 through 2026-05-12; submitted 2026-05-15.

Bill text:
```text
Office Services
Bill No: U074
Date: 2026-05-16
Service Rs 650.00
Total Amount Rs 650.00
```

### ST-075

Claim form:
- Employee: STEMP075; grade G2; purpose: client visit.
- Travel: 2026-05-10 through 2026-05-12; submitted 2026-05-15.

Bill text:
```text
Saffron Table
Bill No: U075
Date: 2026-05-11
Meal item Rs 800.01
Total Amount Rs 800.01
Item 1: meal
Item 2: snack
```

## Reviewer decision definitions

Use only the allowed labels:
- Decision: `approve`, `reject`, or `needs_more_info`.
- Primary rule: `R0` through `R15`, as applicable.
- Secondary findings: list other triggered rules even when they do not win precedence.
- Required evidence: state what document or clarification is needed, or `none`.

## Recording results

Fill one row per case in [review_template.csv](review_template.csv). Keep a separate copy for each reviewer; do not overwrite another reviewer's file.

The reviewer must include:
- Reviewer identity and timestamp.
- Policy version reviewed.
- Decision and primary rule.
- Secondary findings and required evidence.
- Short rationale tied to the policy text.
- Policy-owner resolution if the rule or precedence is ambiguous.

## Validate and compare completed reviews

Run from the repository root after saving each reviewer's completed CSV as a separate file:

```bash
python -m eval.review_validation path/to/reviewer_a.csv
python -m eval.review_validation path/to/reviewer_a.csv path/to/reviewer_b.csv
```

The validator checks all five case IDs, required fields, ISO-8601 timestamps, allowed decisions/rules, and distinct reviewer IDs. The comparison reports only cases where the primary decision or rule differs. It does **not** choose a winner or overwrite either reviewer's original labels. A policy owner must adjudicate disagreements and document the resolution.

Run the automated tests with:

```bash
python -m pytest -q tests/test_review_validation.py
```

## Interpretation

This is a five-case targeted adjudication pack, not a representative test sample. Its results should be reported separately from the 80-case stress score and from the hidden hackathon test set. Do not use these five cases to claim generalization.
