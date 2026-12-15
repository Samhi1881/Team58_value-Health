"""Unit tests for app/rule_engine.py and app/engine.py against rules.yaml and Member 2 fixtures."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.engine import decide
from app.extraction.regex_extractor import extract_regex
from app.policy.loader import load_policy
from app.rag.reason import PARTIAL_PREFIX, PREFIX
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

    def test_engine_decide_scores_100_percent_on_independent_test_fixtures(self):
        claims = load_claims(
            ROOT / "tests" / "fixtures" / "independent_test_claims.jsonl"
        )
        labels = load_labels(
            ROOT / "tests" / "fixtures" / "independent_test_labels.csv"
        )
        self.assertEqual(len(claims), 48)
        for claim in claims:
            cid = claim["claim_id"]
            bills = [extract_regex(b.get("text") or "") for b in claim.get("bills") or []]
            decision, rule_no, detail = decide(claim, bills)
            self.assertEqual(
                (decision, rule_no),
                labels[cid],
                f"{cid}: got {(decision, rule_no, detail)}, expected {labels[cid]}",
            )

    def test_r13_r14_r15_individual_rules(self):
        # R13: weekend bill needs manager note (2026-12-05 is Saturday)
        weekend_no_note = make_claim(
            travel_start=date(2026, 12, 4),
            travel_end=date(2026, 12, 7),
            bills=(make_bill(bill_date=date(2026, 12, 5), amount=Decimal("300.00")),),
        )
        res_r13 = evaluate_claim(weekend_no_note)
        self.assertEqual((res_r13.decision, res_r13.primary_rule_no), ("needs_more_info", "R13"))

        weekend_with_note = make_claim(
            travel_start=date(2026, 12, 4),
            travel_end=date(2026, 12, 7),
            bills=(
                make_bill(
                    bill_date=date(2026, 12, 5),
                    amount=Decimal("300.00"),
                    raw_bill={"manager_note": "Weekend client deployment"},
                ),
            ),
        )
        self.assertEqual((evaluate_claim(weekend_with_note).decision, evaluate_claim(weekend_with_note).primary_rule_no), ("approve", "R0"))

        # R14: meal > 400 must be itemised; <= 400 need not be itemised
        meal_over_400 = make_claim(
            bills=(make_bill(amount=Decimal("450.00"), itemised=False),)
        )
        res_r14 = evaluate_claim(meal_over_400)
        self.assertEqual((res_r14.decision, res_r14.primary_rule_no), ("needs_more_info", "R14"))

        meal_at_400 = make_claim(
            bills=(make_bill(amount=Decimal("400.00"), itemised=False),)
        )
        self.assertEqual(evaluate_claim(meal_at_400).primary_rule_no, "R0")

        # R15: hotel > 5 nights needs prior approval (use G4 so R12 limit 20000 is not hit)
        long_hotel_no_ref = make_claim(
            grade="G4",
            travel_start=date(2026, 12, 1),
            travel_end=date(2026, 12, 10),
            submitted_at=date(2026, 12, 12),
            bills=(
                make_bill(
                    category="hotel",
                    vendor="Cedar Stay",
                    bill_date=date(2026, 12, 2),
                    amount=Decimal("12000.00"),  # 2000/night for 6 nights (< 4000 R5)
                    nights=6,
                ),
            ),
        )
        res_r15 = evaluate_claim(long_hotel_no_ref)
        self.assertEqual((res_r15.decision, res_r15.primary_rule_no), ("needs_more_info", "R15"))

        long_hotel_with_ref = make_claim(
            grade="G4",
            travel_start=date(2026, 12, 1),
            travel_end=date(2026, 12, 10),
            submitted_at=date(2026, 12, 12),
            bills=(
                make_bill(
                    category="hotel",
                    vendor="Cedar Stay",
                    bill_date=date(2026, 12, 2),
                    amount=Decimal("12000.00"),
                    nights=6,
                    approval_ref="APR-LONG-1",
                ),
            ),
        )
        self.assertEqual(evaluate_claim(long_hotel_with_ref).primary_rule_no, "R0")

    def test_rule_combinations_and_full_precedence_chain(self):
        # 1. R1 + R2 + R8 -> R1 wins first, all captured (3 x 200 = 600 <= 800 so R3 stays off)
        c1 = make_claim(
            trip_purpose="",
            bills=(
                make_bill(bill_id="B1", vendor="", bill_number="D1", amount=Decimal("200.00")),
                make_bill(bill_id="B2", vendor="Cafe", bill_number="D2", amount=Decimal("200.00")),
                make_bill(bill_id="B3", vendor="Cafe", bill_number="D2", amount=Decimal("200.00")),
            ),
        )
        r1 = evaluate_claim(c1)
        self.assertEqual((r1.decision, r1.primary_rule_no), ("needs_more_info", "R1"))
        self.assertEqual({v.rule_no for v in r1.violations}, {"R1", "R2", "R8"})

        # 2. R2 + R8 -> R2 wins
        c2 = make_claim(
            bills=(
                make_bill(bill_id="B1", gst_number="39ABCDE1234F1Z5", bill_number="D1", amount=Decimal("200.00")),
                make_bill(bill_id="B2", gst_number="29ABCDE1234F1Z5", bill_number="D2", amount=Decimal("200.00")),
                make_bill(bill_id="B3", gst_number="29ABCDE1234F1Z5", bill_number="D2", amount=Decimal("200.00")),
            )
        )
        r2 = evaluate_claim(c2)
        self.assertEqual((r2.decision, r2.primary_rule_no), ("needs_more_info", "R2"))
        self.assertEqual({v.rule_no for v in r2.violations}, {"R2", "R8"})

        # 3. R8 + R9 + R7 + R10 -> R8 wins
        c3 = make_claim(
            travel_start=date(2026, 10, 1),
            travel_end=date(2026, 10, 2),
            submitted_at=date(2026, 11, 15),
            bills=(
                make_bill(bill_id="B1", bill_date=date(2026, 10, 5), amount=Decimal("300.00"), arithmetic_ok=False),
                make_bill(bill_id="B2", bill_date=date(2026, 10, 5), amount=Decimal("300.00"), arithmetic_ok=False),
            ),
        )
        r3 = evaluate_claim(c3)
        self.assertEqual((r3.decision, r3.primary_rule_no), ("reject", "R8"))
        self.assertEqual({v.rule_no for v in r3.violations}, {"R8", "R9", "R7", "R10"})

        # 4. R9 (needs_more_info) precedes R7 and R4 (reject) in rules.yaml
        c4 = make_claim(
            travel_start=date(2026, 12, 1),
            travel_end=date(2026, 12, 2),
            bills=(
                make_bill(
                    category="cab",
                    vendor="Metro Cabs",
                    bill_date=date(2026, 12, 4),
                    amount=Decimal("400.00"),
                    raw_bill={"trip_time": "14:00"},
                    arithmetic_ok=False,
                ),
            ),
        )
        r4 = evaluate_claim(c4)
        self.assertEqual((r4.decision, r4.primary_rule_no), ("needs_more_info", "R9"))
        self.assertEqual({v.rule_no for v in r4.violations}, {"R9", "R7", "R4"})

        # 5. R5 + R12 + R13 + R15 -> R5 wins (2026-12-05 is Saturday)
        c5 = make_claim(
            grade="G1",
            travel_start=date(2026, 12, 5),
            travel_end=date(2026, 12, 12),
            submitted_at=date(2026, 12, 15),
            bills=(
                make_bill(
                    category="hotel",
                    vendor="Cedar Stay",
                    bill_date=date(2026, 12, 5),
                    amount=Decimal("25200.00"),  # 4200/night > 4000 (R5), > 5000 (R12), Sat (R13), 6 nights (R15)
                    nights=6,
                ),
            ),
        )
        r5 = evaluate_claim(c5)
        self.assertEqual((r5.decision, r5.primary_rule_no), ("needs_more_info", "R5"))
        self.assertEqual({v.rule_no for v in r5.violations}, {"R5", "R12", "R13", "R15"})

        # 6. R6 + R11 + R14 + R3 -> R6 wins over R11/R14/R3
        c6 = make_claim(
            grade="G1",
            bills=(
                make_bill(
                    bill_id="TRN1",
                    category="train",
                    vendor="Rapid Rail",
                    bill_number="T1",
                    amount=Decimal("2000.00"),
                    train_class="2A",
                    distance_km=420,
                ),
                make_bill(
                    bill_id="ML1",
                    category="meal",
                    vendor="Olive Kitchen",
                    bill_number="M1",
                    amount=Decimal("900.00"),
                    itemised=False,
                    has_prohibited_item=True,
                ),
            ),
        )
        r6 = evaluate_claim(c6)
        self.assertEqual((r6.decision, r6.primary_rule_no), ("approve", "R6"))
        self.assertTrue(r6.partial_approval)
        self.assertEqual({v.rule_no for v in r6.violations}, {"R6", "R11", "R14", "R3"})

    def test_reimbursement_calculations_single_and_combined_partial_approvals(self):
        # 1. Full approval (R0)
        full = evaluate_claim(make_claim(bills=(make_bill(amount=Decimal("350.00")),)))
        self.assertEqual(full.claimed_amount, Decimal("350.00"))
        self.assertEqual(full.reimbursable_amount, Decimal("350.00"))
        self.assertEqual(full.non_reimbursable_amount, Decimal("0.00"))

        # 2. Rejected or needs_more_info claims reimburse 0.00
        rej = evaluate_claim(
            make_claim(bills=(make_bill(bill_date=date(2026, 12, 10), amount=Decimal("350.00")),))
        )
        self.assertEqual(rej.decision, "reject")
        self.assertEqual(rej.reimbursable_amount, Decimal("0.00"))
        self.assertEqual(rej.non_reimbursable_amount, Decimal("350.00"))

        # 3. R3 single-claim multi-bill meal cap (500 + 450 = 950 -> 800 payable)
        r3_single = evaluate_claim(
            make_claim(
                bills=(
                    make_bill(bill_id="M1", bill_number="M1", amount=Decimal("500.00")),
                    make_bill(bill_id="M2", bill_number="M2", amount=Decimal("450.00")),
                )
            )
        )
        self.assertEqual(r3_single.claimed_amount, Decimal("950.00"))
        self.assertEqual(r3_single.reimbursable_amount, Decimal("800.00"))
        self.assertEqual(r3_single.non_reimbursable_amount, Decimal("150.00"))
        self.assertEqual(r3_single.bill_reimbursements[0].payable_amount, Decimal("500.00"))
        self.assertEqual(r3_single.bill_reimbursements[1].payable_amount, Decimal("300.00"))

        # 4. R3 cross-claim cap when prior meals already hit 900 (> 800)
        r3_zero = evaluate_claim(
            make_claim(bills=(make_bill(amount=Decimal("250.00")),)),
            RuleContext(existing_meal_totals_by_date={date(2026, 12, 2): Decimal("900.00")}),
        )
        self.assertEqual(r3_zero.decision, "approve")
        self.assertTrue(r3_zero.partial_approval)
        self.assertEqual(r3_zero.reimbursable_amount, Decimal("0.00"))
        self.assertEqual(r3_zero.non_reimbursable_amount, Decimal("250.00"))

        # 5. R6 distance cap (G1 in 1A, ticket 10000, 400 km -> max cap 1500.00)
        # Use G2 (limit 8000) vs G3 (limit 12000 -> G3 allowed 2A=3.8, 1A=6.3 -> 10000*3.8/6.3=6031.75, cap 1500)
        r6_cap = evaluate_claim(
            make_claim(
                grade="G3",
                bills=(
                    make_bill(
                        category="train",
                        vendor="Rapid Rail",
                        amount=Decimal("10000.00"),
                        train_class="1A",
                        distance_km=400,
                    ),
                ),
            )
        )
        self.assertEqual((r6_cap.decision, r6_cap.primary_rule_no), ("approve", "R6"))
        self.assertEqual(r6_cap.reimbursable_amount, Decimal("1500.00"))
        self.assertEqual(r6_cap.non_reimbursable_amount, Decimal("8500.00"))

        # 6. Combined R6 + R11 + R3 partial approvals in one claim
        # Train G1 in 2A, 420 km, 2000 -> 1368.42
        # Meal 1 itemised: 500.00 with 100.00 wine -> 400.00 allowed
        # Meal 2 same day: 450.00 -> daily cap 800 -> remaining 400.00 payable
        # Total claimed: 2950.00; Total reimbursable: 1368.42 + 400.00 + 400.00 = 2168.42
        combined = evaluate_claim(
            make_claim(
                grade="G1",
                bills=(
                    make_bill(
                        bill_id="TRN",
                        category="train",
                        vendor="Rapid Rail",
                        bill_number="TRN-1",
                        amount=Decimal("2000.00"),
                        train_class="2A",
                        distance_km=420,
                    ),
                    make_bill(
                        bill_id="ML1",
                        category="meal",
                        vendor="Olive Kitchen",
                        bill_number="ML-1",
                        amount=Decimal("500.00"),
                        raw_bill={
                            "line_items": [
                                {"description": "Thali", "amount": 400},
                                {"description": "Wine", "amount": 100},
                            ]
                        },
                        itemised=True,
                    ),
                    make_bill(
                        bill_id="ML2",
                        category="meal",
                        vendor="Blue Mango Cafe",
                        bill_number="ML-2",
                        amount=Decimal("450.00"),
                        itemised=True,
                    ),
                ),
            )
        )
        self.assertEqual((combined.decision, combined.primary_rule_no), ("approve", "R6"))
        self.assertTrue(combined.partial_approval)
        self.assertEqual(combined.claimed_amount, Decimal("2950.00"))
        self.assertEqual(combined.reimbursable_amount, Decimal("2168.42"))
        self.assertEqual(combined.non_reimbursable_amount, Decimal("781.58"))

    def test_explanations_cite_single_rule_and_match_decision_prefix(self):
        policy = load_policy()
        cases = [
            make_claim(bills=(make_bill(amount=Decimal("300.00")),)),  # R0
            make_claim(trip_purpose=""),  # R1
            make_claim(bills=()),  # R2
            make_claim(bills=(make_bill(bill_id="A", bill_number="A", amount=Decimal("450.00")), make_bill(bill_id="B", bill_number="B", amount=Decimal("450.00")))),  # R3
            make_claim(bills=(make_bill(category="cab", vendor="Metro Cabs", raw_bill={"trip_time": "14:00"}),)),  # R4
            make_claim(grade="G4", bills=(make_bill(category="hotel", vendor="Cedar Stay", amount=Decimal("4500.00")),)),  # R5
            make_claim(grade="G1", bills=(make_bill(category="train", vendor="Rapid Rail", amount=Decimal("2000.00"), train_class="2A", distance_km=420),)),  # R6
            make_claim(bills=(make_bill(bill_date=date(2026, 12, 10)),)),  # R7
            make_claim(bills=(make_bill(bill_id="A"), make_bill(bill_id="B"))),  # R8
            make_claim(bills=(make_bill(arithmetic_ok=False),)),  # R9
            make_claim(submitted_at=date(2027, 2, 1)),  # R10
            make_claim(bills=(make_bill(amount=Decimal("500.00"), itemised=True, has_prohibited_item=True, prohibited_amount=Decimal("100.00")),)),  # R11
            make_claim(grade="G1", bills=(make_bill(category="train", vendor="Rapid Rail", amount=Decimal("5500.00"), train_class="3A"),)),  # R12
            make_claim(travel_start=date(2026, 12, 5), travel_end=date(2026, 12, 6), bills=(make_bill(bill_date=date(2026, 12, 5), amount=Decimal("300.00")),)),  # R13
            make_claim(bills=(make_bill(amount=Decimal("500.00"), itemised=False),)),  # R14
            make_claim(grade="G4", travel_start=date(2026, 12, 1), travel_end=date(2026, 12, 10), submitted_at=date(2026, 12, 12), bills=(make_bill(category="hotel", vendor="Cedar Stay", bill_date=date(2026, 12, 2), amount=Decimal("12000.00"), nights=6),)),  # R15
        ]
        seen_rules = set()
        for c in cases:
            res = evaluate_claim(c)
            seen_rules.add(res.primary_rule_no)
            self.assertNotIn("\n", res.reason)
            cited = set(re.findall(r"\bR\d+\b", res.reason))
            self.assertEqual(cited, {res.primary_rule_no}, f"{res.primary_rule_no}: {res.reason}")
            rule_obj = policy.rule(res.primary_rule_no)
            expected_prefix = PARTIAL_PREFIX if res.decision == "approve" and rule_obj.partial else PREFIX[res.decision]
            self.assertTrue(res.reason.startswith(expected_prefix), res.reason)
        self.assertEqual(seen_rules, {f"R{i}" for i in range(16)})


if __name__ == "__main__":
    unittest.main()
