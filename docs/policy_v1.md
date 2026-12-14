# Expense policy v1

Generated from `app/policy/rules.yaml` by `python -m app.policy.loader --markdown`.
Do not edit by hand; a test fails if this file and the yaml differ.

Decisions: approve, reject, needs_more_info. Every decision cites exactly one rule.

## Rules

**R0. No violation**. The claim is approved when no other active rule is violated. On violation: `approve`.

**R1. Claim form complete**. The claim form must give employee ID, grade, trip purpose, travel start date, travel end date and submission date. On violation: `needs_more_info`.

**R2. Bill details and GST**. Every bill must show the vendor, bill date and amount. If GST is charged, the bill must show a valid 15-character GSTIN with a state code from 01 to 38. On violation: `needs_more_info`.

**R3. Daily meal cap**. Meals are capped at INR 800 per employee per calendar day, summed over all meal bills for that day. Meals up to the cap are reimbursed; the amount above the cap is not reimbursed. On violation: `approve` (partial: paid up to the limit).

**R4. Cab timing**. Cab fares are reimbursable for rides starting between 21:00 and 23:59, or for trips to or from an airport. A ride starting between 00:00 and 05:59 needs a short business reason before it is reimbursed. Other daytime rides are not reimbursable. On violation: `reject`; `needs_more_info` when the ride starts between 00:00 and 05:59.

**R5. Hotel approval**. A hotel stay costing more than INR 4000 per night needs a prior approval reference on the claim. On violation: `needs_more_info`.

**R6. Train class by grade**. Train travel should be in a class allowed for the employee's grade: G1 SL or 3A; G2 also CC; G3 also 2A; G4 also EC or 1A. A ticket in a higher class is paid at the share the allowed class would have cost (ticket x allowed-class factor / travelled-class factor), up to INR 1500 for journeys up to 500 km, INR 3000 up to 1000 km, INR 5000 beyond, and INR 3000 when the distance is not shown. On violation: `approve` (partial: paid up to the limit); `needs_more_info` when the travel class cannot be read from the ticket.

**R7. Bill date within travel dates**. The bill date must fall between the travel start date and travel end date of the claim, both dates included. On violation: `reject`.

**R8. Duplicate bill**. A bill with the same vendor, bill number, date and amount as a bill already claimed is a duplicate and is not reimbursable. On violation: `reject`.

**R9. Bill arithmetic**. The item amounts plus GST must equal the bill total. A bill whose totals do not agree needs a corrected copy. On violation: `needs_more_info`.

**R10. Submission deadline**. The claim must be submitted within 30 days of the travel end date. On violation: `reject`.

**R11. Alcohol and personal items**. Alcohol and personal items such as cigarettes, toiletries or shopping are not reimbursable. On an itemised bill only the allowed items are paid, and meals still count toward the daily meal cap. A bill that is not itemised must be resubmitted as an itemised bill. On violation: `approve` (partial: paid up to the limit); `needs_more_info` when the bill is not itemised, so the allowed part cannot be separated.

**R12. Single-bill limit by grade**. A single bill above the employee's grade limit needs manager approval: G1 INR 5000, G2 INR 8000, G3 INR 12000, G4 INR 20000. On violation: `needs_more_info`.

**R13. Weekend claim note** (draft, not active). A bill dated on a Saturday or Sunday needs a manager note explaining the business purpose. On violation: `needs_more_info`.

**R14. Itemised meal bill** (draft, not active). A meal bill above INR 400 must be itemised. On violation: `needs_more_info`.

**R15. Long hotel stay** (draft, not active). A hotel stay of more than 5 nights needs prior approval. On violation: `needs_more_info`.

## Precedence

When a claim violates several rules, the first active rule in this order decides:

R1 > R2 > R8 > R9 > R7 > R10 > R4 > R5 > R12 > R14 > R13 > R15 > R6 > R11 > R3

1. Completeness first: no other check can be trusted without the data.
2. Fraud and bill integrity (duplicate, arithmetic).
3. Hard rejects.
4. Fixable cases that only need an approval, a document or a reason.
5. Partial approval (paid up to the limit) last, so any problem above wins over it.

R0 applies only when no other rule matched.

## Parameters

- `meal_daily_cap`: 800
- `cab_allowed_from`: 21:00
- `cab_night_until`: 06:00
- `hotel_approval_threshold`: 4000
- `submit_within_days`: 30
- `single_bill_limit_by_grade`: {'G1': 5000, 'G2': 8000, 'G3': 12000, 'G4': 20000}
- `train_class_by_grade`: {'G1': ['SL', '3A'], 'G2': ['SL', '3A', 'CC'], 'G3': ['SL', '3A', 'CC', '2A'], 'G4': ['SL', '3A', 'CC', '2A', 'EC', '1A']}
- `train_class_factor`: {'SL': 1.0, 'CC': 2.0, '3A': 2.6, '2A': 3.8, 'EC': 4.0, '1A': 6.3}
- `train_partial_cap_by_km`: [[500, 1500], [1000, 3000], [None, 5000]]
- `train_partial_cap_no_distance`: 3000
- `meal_itemised_threshold`: 400
- `hotel_max_nights_without_approval`: 5
