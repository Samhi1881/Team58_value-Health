"""Unit tests for app/rule_engine.py and app/engine.py against rules.yaml and Member 2 fixtures."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.engine import decide
from app.extraction.regex_extractor import extract_regex
from app.policy.loader import load_policy
from app.rule_engine import (
    BillData,
    ClaimData,
    DuplicateMatch,
    RuleContext,
    evaluate_claim,
)
from eval.data_io import load_claims, load_labels


def make_bill(**overrides) -> BillData:
    defaults = {
        "bill_id": "BILL-1",
        "vendor": "Olive Kitchen",
        "bill_number": "INV-1001",
        "bill_date": date(2026, 12, 2),
        "amount": Decimal("500.00"),
        "category": "meal",
        "gst_number": "29ABCDE1234F1Z5",
        "raw_bill": {},
        "itemised": True,
    }
    defaults.update(overrides)
    return BillData(**defaults)


def make_claim(**overrides) -> ClaimData:
    defaults = {
        "claim_id": "CLM-TEST-1",
        "employee_id": "EMP001",
        "grade": "G2",
        "trip_purpose": "client meeting",
        "travel_start": date(2026, 12, 1),
        "travel_end": date(2026, 12, 3),
        "submitted_at": date(2026, 12, 10),
        "bills": (make_bill(),),
    }
    defaults.update(overrides)
    return ClaimData(**defaults)


class RuleEngineTests(unittest.TestCase):
    def test_engine_decide_scores_100_percent_on_member2_fixtures(self):
        claims = load_claims(ROOT / "tests" / "fixtures" / "fixture_claims.jsonl")
        labels = load_labels(ROOT / "tests" / "fixtures" / "fixture_labels.csv")

        for claim in claims:
            cid = claim["claim_id"]
            bills = [extract_regex(b.get("text") or "") for b in claim.get("bills") or []]
            decision, rule_no, detail = decide(claim, bills)
            expected_decision, expected_rule = labels[cid]
            self.assertEqual(
                (decision, rule_no),
                (expected_decision, expected_rule),
                f"{cid}: got {(decision, rule_no, detail)}, expected {(expected_decision, expected_rule)}",
            )

    def test_r0_fully_compliant_claim_approved(self):
        claim = make_claim(
            grade="G3",
            bills=(
                make_bill(
                    bill_id="B1",
                    category="meal",
                    amount=Decimal("650.00"),
                    raw_bill={"subtotal": 600, "tax": 50},
                    itemised=True,
                ),
                make_bill(
                    bill_id="B2",
                    vendor="Metro Cabs",
                    bill_number="CAB-2",
                    category="cab",
                    amount=Decimal("800.00"),
                    raw_bill={"trip_time": "21:30"},
                ),
                make_bill(
                    bill_id="B3",
                    vendor="Cedar Stay",
                    bill_number="HTL-3",
                    category="hotel",
                    amount=Decimal("3800.00"),
                ),
                make_bill(
                    bill_id="B4",
                    vendor="Rapid Rail",
                    bill_number="TRN-4",
                    category="train",
                    amount=Decimal("1500.00"),
                    raw_bill={"train_class": "2A"},
                ),
            ),
        )
        res = evaluate_claim(claim)
        self.assertEqual(res.decision, "approve")
        self.assertFalse(res.partial_approval)
        self.assertEqual(res.primary_rule_no, "R0")
        self.assertEqual(res.violations, ())

    def test_r1_missing_trip_purpose_and_invalid_dates(self):
        missing_purpose = make_claim(trip_purpose="   ")
        res_missing = evaluate_claim(missing_purpose)
        self.assertEqual(res_missing.decision, "needs_more_info")
        self.assertEqual(res_missing.primary_rule_no, "R1")

        bad_dates = make_claim(
            travel_start=date(2026, 12, 5),
            travel_end=date(2026, 12, 2),
        )
        res_bad = evaluate_claim(bad_dates)
        self.assertEqual(res_bad.decision, "needs_more_info")
        self.assertEqual(res_bad.primary_rule_no, "R1")

    def test_r2_no_bills_missing_vendor_and_gstin_checks(self):
        res_empty = evaluate_claim(make_claim(bills=()))
        self.assertEqual(res_empty.decision, "needs_more_info")
        self.assertEqual(res_empty.primary_rule_no, "R2")

        res_vendor = evaluate_claim(make_claim(bills=(make_bill(vendor=""),)))
        self.assertEqual(res_vendor.decision, "needs_more_info")
        self.assertEqual(res_vendor.primary_rule_no, "R2")

        res_no_gstin = evaluate_claim(
            make_claim(
                bills=(
                    make_bill(
                        gst_number=None,
                        raw_bill={"subtotal": 450, "tax": 50},
                    ),
                )
            )
        )
        self.assertEqual(res_no_gstin.decision, "needs_more_info")
        self.assertEqual(res_no_gstin.primary_rule_no, "R2")

        res_bad_state = evaluate_claim(
            make_claim(bills=(make_bill(gst_number="39ABCDE1234F1Z5"),))
        )
        self.assertEqual(res_bad_state.decision, "needs_more_info")
        self.assertEqual(res_bad_state.primary_rule_no, "R2")

    def test_r3_daily_meal_cap_partial_approval_cross_claim_and_separate_dates(self):
        same_day = make_claim(
            bills=(
                make_bill(bill_id="M1", bill_number="M1", amount=Decimal("450.00")),
                make_bill(bill_id="M2", bill_number="M2", amount=Decimal("400.00")),
            )
        )
        res_same = evaluate_claim(same_day)
        self.assertEqual(res_same.decision, "approve")
        self.assertTrue(res_same.partial_approval)
        self.assertEqual(res_same.primary_rule_no, "R3")

        ctx = RuleContext(
            existing_meal_totals_by_date={date(2026, 12, 2): Decimal("500.00")}
        )
        res_cross = evaluate_claim(
            make_claim(bills=(make_bill(amount=Decimal("350.00")),)), ctx
        )
        self.assertEqual(res_cross.decision, "approve")
        self.assertTrue(res_cross.partial_approval)
        self.assertEqual(res_cross.primary_rule_no, "R3")

        diff_days = make_claim(
            bills=(
                make_bill(
                    bill_id="M1",
                    bill_number="M1",
                    bill_date=date(2026, 12, 1),
                    amount=Decimal("600.00"),
                ),
                make_bill(
                    bill_id="M2",
                    bill_number="M2",
                    bill_date=date(2026, 12, 2),
                    amount=Decimal("600.00"),
                ),
            )
        )
        res_diff = evaluate_claim(diff_days)
        self.assertEqual(res_diff.decision, "approve")
        self.assertFalse(res_diff.partial_approval)
        self.assertEqual(res_diff.primary_rule_no, "R0")

    def test_early_morning_cab_business_reason_flows_into_rule_engine(self):
        claim = {
            "claim_id": "CAB-REASON-TEST",
            "form": {
                "employee_id": "EMP-CAB",
                "grade": "G2",
                "trip_purpose": "emergency client deployment",
                "travel_start": "2026-05-11",
                "travel_end": "2026-05-11",
                "submitted_at": "2026-05-12",
            },
            "bills": [{
                "bill_id": "CAB-REASON-B1",
                "text": (
                    "City Cabs\nReceipt No: CAB-TEST-01\nDate: 2026-05-11\n"
                    "Pickup time: 02:30 AM\n"
                    "Business reason: Emergency client production deployment\n"
                    "Ride fare Rs 650.00\nTotal Amount Rs 650.00"
                ),
            }],
        }
        record = extract_regex(claim["bills"][0]["text"])
        decision, rule_no, _ = decide(claim, [record])
        self.assertEqual((decision, rule_no), ("approve", "R0"))

    def test_r4_cab_time_windows_and_airport_trips(self):
        daytime_cab = make_claim(
            bills=(
                make_bill(
                    category="cab",
                    vendor="Metro Cabs",
                    raw_bill={"trip_time": "20:59", "is_airport_trip": False},
                ),
            )
        )
        res_day = evaluate_claim(daytime_cab)
        self.assertEqual(res_day.decision, "reject")
        self.assertEqual(res_day.primary_rule_no, "R4")

        early_morning = make_claim(
            bills=(
                make_bill(
                    category="cab",
                    vendor="Metro Cabs",
                    raw_bill={"trip_time": "00:30"},
                ),
            )
        )
        res_early = evaluate_claim(early_morning)
        self.assertEqual(res_early.decision, "needs_more_info")
        self.assertEqual(res_early.primary_rule_no, "R4")

        late_cab = make_claim(
            bills=(
                make_bill(
                    category="cab",
                    vendor="Metro Cabs",
                    raw_bill={"trip_time": "9:30 PM"},
                ),
            )
        )
        self.assertEqual(evaluate_claim(late_cab).decision, "approve")
        self.assertEqual(evaluate_claim(late_cab).primary_rule_no, "R0")

        airport_cab = make_claim(
            bills=(
                make_bill(
                    category="cab",
                    vendor="Metro Cabs",
                    raw_bill={"trip_time": "15:00", "is_airport_trip": True},
                ),
            )
        )
        self.assertEqual(evaluate_claim(airport_cab).primary_rule_no, "R0")

    def test_r5_hotel_per_night_and_prior_approval(self):
        two_nights = make_claim(
            grade="G4",
            bills=(
                make_bill(
                    category="hotel",
                    vendor="Cedar Stay",
                    amount=Decimal("7000.00"),
                    raw_bill={"nights": 2},
                ),
            ),
        )
        self.assertEqual(evaluate_claim(two_nights).primary_rule_no, "R0")

        no_approval = make_claim(
            grade="G4",
            bills=(
                make_bill(
                    category="hotel",
                    vendor="Cedar Stay",
                    amount=Decimal("4500.00"),
                    raw_bill={"nights": 1},
                ),
            ),
        )
        res_nmi = evaluate_claim(no_approval)
        self.assertEqual(res_nmi.decision, "needs_more_info")
        self.assertEqual(res_nmi.primary_rule_no, "R5")

        with_approval = make_claim(
            grade="G4",
            bills=(
                make_bill(
                    category="hotel",
                    vendor="Cedar Stay",
                    amount=Decimal("4500.00"),
                    raw_bill={"nights": 1, "prior_approval": True},
                ),
            ),
        )
        self.assertEqual(evaluate_claim(with_approval).primary_rule_no, "R0")

    def test_r6_train_class_partial_approval_and_missing_class(self):
        g1_2a = make_claim(
            grade="G1",
            bills=(
                make_bill(
                    category="train",
                    vendor="Rapid Rail",
                    amount=Decimal("2000.00"),
                    raw_bill={"train_class": "2A", "distance_km": 420},
                ),
            ),
        )
        res_partial = evaluate_claim(g1_2a)
        self.assertEqual(res_partial.decision, "approve")
        self.assertTrue(res_partial.partial_approval)
        self.assertEqual(res_partial.primary_rule_no, "R6")
        self.assertIn("1368.42", res_partial.detail)

        g1_3a = make_claim(
            grade="G1",
            bills=(
                make_bill(
                    category="train",
                    vendor="Rapid Rail",
                    amount=Decimal("1200.00"),
                    raw_bill={"train_class": "AC 3 Tier"},
                ),
            ),
        )
        res_ok = evaluate_claim(g1_3a)
        self.assertEqual(res_ok.primary_rule_no, "R0")

        missing_class = make_claim(
            grade="G2",
            bills=(
                make_bill(
                    category="train",
                    vendor="Rapid Rail",
                    amount=Decimal("1200.00"),
                    raw_bill={},
                ),
            ),
        )
        res_missing = evaluate_claim(missing_class)
        self.assertEqual(res_missing.decision, "needs_more_info")
        self.assertEqual(res_missing.primary_rule_no, "R6")

    def test_r7_bill_date_outside_travel_window(self):
        outside = make_claim(
            travel_start=date(2026, 12, 5),
            travel_end=date(2026, 12, 8),
            submitted_at=date(2026, 12, 10),
            bills=(make_bill(bill_date=date(2026, 12, 4)),),
        )
        res = evaluate_claim(outside)
        self.assertEqual(res.decision, "reject")
        self.assertEqual(res.primary_rule_no, "R7")

    def test_r8_duplicate_bill_in_claim_and_from_context(self):
        in_claim = make_claim(
            bills=(
                make_bill(bill_id="B1", vendor="Olive Kitchen", bill_number="X1", amount=Decimal("300.00")),
                make_bill(bill_id="B2", vendor="olive kitchen", bill_number="X1", amount=Decimal("300.00")),
            )
        )
        res = evaluate_claim(in_claim)
        self.assertEqual(res.decision, "reject")
        self.assertEqual(res.primary_rule_no, "R8")

        ctx = RuleContext(
            duplicate_matches=(
                DuplicateMatch(
                    bill_id="BILL-1",
                    source="claims_history",
                    matched_id="history:42",
                    vendor="Olive Kitchen",
                    bill_number="INV-1001",
                    bill_date=date(2026, 12, 2),
                    amount=Decimal("500.00"),
                ),
            )
        )
        res_hist = evaluate_claim(make_claim(), ctx)
        self.assertEqual(res_hist.decision, "reject")
        self.assertEqual(res_hist.primary_rule_no, "R8")

    def test_duplicate_precedes_arithmetic_when_both_rules_match(self):
        bad_bill = make_bill(
            bill_id="B1",
            vendor="Olive Kitchen",
            bill_number="DUP-100",
            amount=Decimal("500.00"),
            raw_bill={
                "line_items": [
                    {"description": "Meal", "qty": 2, "unit_price": 200, "amount": 400}
                ],
                "subtotal": 400,
                "tax": 50,
            },
        )
        duplicate = make_bill(
            bill_id="B2",
            vendor="olive kitchen",
            bill_number="DUP-100",
            amount=Decimal("500.00"),
            raw_bill={
                "line_items": [
                    {"description": "Meal", "qty": 2, "unit_price": 200, "amount": 400}
                ],
                "subtotal": 400,
                "tax": 50,
            },
        )
        result = evaluate_claim(make_claim(bills=(bad_bill, duplicate)))
        self.assertEqual({v.rule_no for v in result.violations}, {"R8", "R9"})
        self.assertEqual(result.primary_rule_no, "R8")
        self.assertEqual(result.decision, "reject")

    def test_r9_arithmetic_consistency_needs_more_info(self):
        bad_math = make_claim(
            bills=(
                make_bill(
                    amount=Decimal("500.00"),
                    raw_bill={
                        "line_items": [
                            {"description": "Meal", "qty": 2, "unit_price": 200, "amount": 400}
                        ],
                        "subtotal": 400,
                        "tax": 50,
                    },
                ),
            )
        )
        res = evaluate_claim(bad_math)
        self.assertEqual(res.decision, "needs_more_info")
        self.assertEqual(res.primary_rule_no, "R9")

        good_math = make_claim(
            bills=(
                make_bill(
                    amount=Decimal("450.00"),
                    raw_bill={
                        "line_items": [
                            {"description": "Meal", "qty": 2, "unit_price": 200, "amount": 400}
                        ],
                        "subtotal": 400,
                        "tax": 50,
                    },
                    itemised=True,
                ),
            )
        )
        self.assertEqual(evaluate_claim(good_math).primary_rule_no, "R0")

    def test_r10_submission_window_30_days(self):
        late = make_claim(
            travel_start=date(2026, 10, 1),
            travel_end=date(2026, 10, 3),
            submitted_at=date(2026, 11, 3),
            bills=(make_bill(bill_date=date(2026, 10, 2)),),
        )
        res = evaluate_claim(late)
        self.assertEqual(res.decision, "reject")
        self.assertEqual(res.primary_rule_no, "R10")

        on_day_30 = make_claim(
            travel_start=date(2026, 10, 1),
            travel_end=date(2026, 10, 3),
            submitted_at=date(2026, 11, 2),
            bills=(make_bill(bill_date=date(2026, 10, 2)),),
        )
        self.assertEqual(evaluate_claim(on_day_30).primary_rule_no, "R0")

    def test_r11_alcohol_partial_vs_non_itemised_and_safe_drinks(self):
        itemised_alcohol = make_claim(
            bills=(
                make_bill(
                    amount=Decimal("500.00"),
                    raw_bill={
                        "line_items": [
                            {"description": "Pasta", "amount": 300},
                            {"description": "Craft Beer", "amount": 200},
                        ]
                    },
                ),
            )
        )
        res_partial = evaluate_claim(itemised_alcohol)
        self.assertEqual(res_partial.decision, "approve")
        self.assertTrue(res_partial.partial_approval)
        self.assertEqual(res_partial.primary_rule_no, "R11")

        unitemised_alcohol = make_claim(
            bills=(
                make_bill(
                    amount=Decimal("500.00"),
                    raw_bill={"notes": "Food and beer"},
                    itemised=False,
                ),
            )
        )
        res_nmi = evaluate_claim(unitemised_alcohol)
        self.assertEqual(res_nmi.decision, "needs_more_info")
        self.assertEqual(res_nmi.primary_rule_no, "R11")

        safe_drinks = make_claim(
            bills=(
                make_bill(
                    raw_bill={
                        "line_items": [
                            {"description": "Root Beer", "amount": 250},
                            {"description": "Ginger Ale", "amount": 250},
                        ]
                    }
                ),
            )
        )
        self.assertEqual(evaluate_claim(safe_drinks).primary_rule_no, "R0")

    def test_r11_prohibited_item_with_unknown_amount_requires_more_info(self):
        claim = make_claim(bills=(make_bill(amount=Decimal("500.00"), has_prohibited_item=True, prohibited_amount=Decimal("0.00"), itemised=True),))
        result = evaluate_claim(claim)
        self.assertEqual(result.decision, "needs_more_info")
        self.assertEqual(result.primary_rule_no, "R11")
        self.assertIn("amount could not be isolated", result.detail)


    def test_r11_derives_prohibited_amount_when_extractor_returns_zero(self):
        claim = make_claim(bills=(make_bill(
            amount=Decimal("500.00"),
            has_prohibited_item=True,
            prohibited_amount=Decimal("0.00"),
            itemised=True,
            raw_bill={"line_items": [
                {"description": "Dinner", "amount": "350.00"},
                {"description": "Beer", "amount": "100.00"},
                {"description": "Wine", "amount": "50.00"},
            ]},
        ),))
        result = evaluate_claim(claim)
        self.assertEqual(result.decision, "approve")
        self.assertTrue(result.partial_approval)
        self.assertEqual(result.primary_rule_no, "R11")
        self.assertEqual(result.findings[[f.rule_no for f in result.findings].index("R11")].evidence["partial_excluded"][0]["prohibited_amount"], "150.00")

    def test_r11_does_not_double_count_pre_extracted_prohibited_amount(self):
        claim = make_claim(bills=(make_bill(
            amount=Decimal("500.00"),
            has_prohibited_item=True,
            prohibited_amount=Decimal("100.00"),
            itemised=True,
            raw_bill={"line_items": [
                {"description": "Dinner", "amount": "400.00"},
                {"description": "Beer", "amount": "100.00"},
            ]},
        ),))
        result = evaluate_claim(claim)
        r11 = next(f for f in result.findings if f.rule_no == "R11")
        self.assertEqual(r11.evidence["partial_excluded"][0]["prohibited_amount"], "100.00")

    def test_r12_grade_bill_limit_manager_approval(self):
        over_g1 = make_claim(
            grade="G1",
            bills=(
                make_bill(
                    category="train",
                    vendor="Rapid Rail",
                    amount=Decimal("5400.00"),
                    raw_bill={"train_class": "3A"},
                ),
            ),
        )
        res_nmi = evaluate_claim(over_g1)
        self.assertEqual(res_nmi.decision, "needs_more_info")
        self.assertEqual(res_nmi.primary_rule_no, "R12")

        approved_g1 = make_claim(
            grade="G1",
            bills=(
                make_bill(
                    category="train",
                    vendor="Rapid Rail",
                    amount=Decimal("5400.00"),
                    raw_bill={"train_class": "3A", "manager_approval": True},
                ),
            ),
        )
        self.assertEqual(evaluate_claim(approved_g1).primary_rule_no, "R0")

    def test_bill_date_precedence_over_late_submission_and_daytime_cab(self):
        mixed = make_claim(
            travel_start=date(2026, 10, 1),
            travel_end=date(2026, 10, 2),
            submitted_at=date(2026, 11, 15),
            bills=(
                make_bill(
                    category="cab",
                    vendor="Metro Cabs",
                    bill_date=date(2026, 9, 30),
                    raw_bill={"trip_time": "14:00", "is_airport_trip": False},
                ),
            ),
        )
        result = evaluate_claim(mixed)
        self.assertEqual({v.rule_no for v in result.violations}, {"R7", "R10", "R4"})
        self.assertEqual(result.primary_rule_no, "R7")
        self.assertEqual(result.decision, "reject")

    def test_precedence_and_draft_rule_activation(self):
        # R10 precedes R4 precedes R3 in rules.yaml
        mixed = make_claim(
            travel_start=date(2026, 10, 1),
            travel_end=date(2026, 10, 2),
            submitted_at=date(2026, 11, 15),
            bills=(
                make_bill(
                    category="cab",
                    vendor="Metro Cabs",
                    bill_date=date(2026, 10, 1),
                    raw_bill={},
                ),
            ),
        )
        res = evaluate_claim(mixed)
        self.assertEqual(res.decision, "reject")
        self.assertEqual(res.primary_rule_no, "R10")
        self.assertEqual({v.rule_no for v in res.violations}, {"R4", "R10"})

        # Activating draft rule R14 flags un-itemised meal > 400
        policy = load_policy()
        for r in policy.rules:
            if r.id == "R14":
                r.active = True
        res_r14 = evaluate_claim(
            make_claim(bills=(make_bill(amount=Decimal("500.00"), itemised=False),)),
            RuleContext(policy=policy),
        )
        self.assertEqual(res_r14.decision, "needs_more_info")
        self.assertEqual(res_r14.primary_rule_no, "R14")


if __name__ == "__main__":
    unittest.main()
