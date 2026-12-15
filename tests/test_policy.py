"""Tests for the policy-as-config loader (Member 2)."""
import sys
import unittest
from pathlib import Path

import yaml
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.policy.loader import POLICY_PATH, Policy, load_policy, to_markdown


def raw_policy():
    return yaml.safe_load(POLICY_PATH.read_text(encoding="utf-8"))


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = load_policy()

    def test_kickoff_params(self):
        p = self.policy.params
        self.assertEqual(p["meal_daily_cap"], 800)
        self.assertEqual(p["cab_allowed_from"], "21:00")
        self.assertEqual(p["hotel_approval_threshold"], 4000)
        self.assertEqual(p["submit_within_days"], 30)
        self.assertEqual(self.policy.labels, ["approve", "reject", "needs_more_info"])

    def test_r0_to_r15_active_after_kickoff(self):
        for n in range(16):
            self.assertTrue(self.policy.is_active(f"R{n}"), f"R{n}")
        for rule_id in ("R13", "R14", "R15"):
            self.assertIn(rule_id, self.policy.ordered_active_ids())

    def test_precedence_order_starts_with_completeness(self):
        self.assertEqual(self.policy.ordered_active_ids()[:3], ["R1", "R2", "R8"])

    def test_meal_cap_is_partial_approval_and_checked_last(self):
        r3 = self.policy.rule("R3")
        self.assertEqual((r3.decision, r3.partial), ("approve", True))
        self.assertEqual(self.policy.ordered_active_ids()[-1], "R3")

    def test_alcohol_pays_food_only_or_asks_for_itemised_bill(self):
        r11 = self.policy.rule("R11")
        self.assertEqual((r11.decision, r11.partial, r11.alt_decision), ("approve", True, "needs_more_info"))
        order = self.policy.ordered_active_ids()
        self.assertLess(order.index("R11"), order.index("R14"))
        self.assertLess(order.index("R14"), order.index("R3"))

    def test_train_allowed_class_pays_full_ticket(self):
        self.assertEqual(self.policy.train_payable("G1", "3A", 2000), (2000, False))

    def test_train_higher_class_pays_allowed_share(self):
        # G1 best class 3A (2.6) travelling 2A (3.8): 2000 * 2.6 / 3.8 = 1368.42
        self.assertEqual(self.policy.train_payable("G1", "2A", 2000, distance_km=400), (1368.42, True))

    def test_train_partial_is_capped_by_distance(self):
        self.assertEqual(self.policy.train_payable("G1", "1A", 9000, distance_km=400), (1500, True))
        self.assertEqual(self.policy.train_payable("G1", "1A", 9000, distance_km=800), (3000, True))
        self.assertEqual(self.policy.train_payable("G1", "1A", 20000, distance_km=1500), (5000, True))
        self.assertEqual(self.policy.train_payable("G1", "1A", 9000), (3000, True))

    def test_night_cab_needs_more_info_not_reject(self):
        r4 = self.policy.rule("R4")
        self.assertEqual((r4.decision, r4.alt_decision), ("reject", "needs_more_info"))
        self.assertEqual(self.policy.params["cab_night_until"], "06:00")

    def test_rejects_partial_rule_that_does_not_approve(self):
        data = raw_policy()
        for rule in data["rules"]:
            if rule["id"] == "R3":
                rule["decision"] = "reject"
        with self.assertRaises(ValidationError):
            Policy(**data)

    def test_flipping_a_draft_rule_enables_it(self):
        data = raw_policy()
        for rule in data["rules"]:
            if rule["id"] == "R13":
                rule["active"] = True
        self.assertIn("R13", Policy(**data).ordered_active_ids())

    def test_rejects_unknown_decision(self):
        data = raw_policy()
        data["rules"][1]["decision"] = "maybe"
        with self.assertRaises(ValidationError):
            Policy(**data)

    def test_rejects_precedence_missing_a_rule(self):
        data = raw_policy()
        data["precedence"].remove("R5")
        with self.assertRaises(ValidationError):
            Policy(**data)

    def test_unknown_rule_raises(self):
        with self.assertRaises(KeyError):
            self.policy.rule("R99")

    def test_policy_doc_matches_yaml(self):
        doc = (ROOT / "docs" / "policy_v1.md").read_text(encoding="utf-8")
        self.assertEqual(doc, to_markdown(self.policy),
                         "Regenerate: python -m app.policy.loader --markdown > docs/policy_v1.md")


if __name__ == "__main__":
    unittest.main()
