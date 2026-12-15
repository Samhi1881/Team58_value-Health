"""Unit tests for eval/member3_results.py (runs without matplotlib)."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.engine import decide
from app.extraction.regex_extractor import extract_regex
from app.policy.loader import load_policy
from eval.data_io import load_claims, load_labels
from eval.member3_results import (
    _percentile,
    compute_decision_distribution,
    compute_engine_and_baseline_eval,
)


class Member3ResultsTests(unittest.TestCase):
    def test_decision_distribution_and_eval_on_fixtures(self):
        policy = load_policy()
        claims = load_claims(ROOT / "tests" / "fixtures" / "fixture_claims.jsonl")
        labels = load_labels(ROOT / "tests" / "fixtures" / "fixture_labels.csv")

        preds = {}
        for c in claims:
            bills = [extract_regex(b.get("text") or "") for b in c.get("bills") or []]
            dec, rule_no, detail = decide(c, bills)
            preds[c["claim_id"]] = (dec, rule_no, detail)

        dist = compute_decision_distribution(
            {"dev": labels, "test": labels},
            {"dev": preds, "test": preds},
            policy,
        )
        self.assertEqual(dist["dev"]["n"], len(labels))
        self.assertEqual(
            sum(dist["dev"]["counts"].values()),
            dist["dev"]["n"],
        )
        self.assertEqual(
            dist["dev"]["approve_full"] + dist["dev"]["approve_partial"],
            dist["dev"]["counts"]["approve"],
        )

        eval_res = compute_engine_and_baseline_eval(
            {"dev": claims, "test": claims},
            {"dev": labels, "test": labels},
            {"dev": preds, "test": preds},
            policy,
        )
        self.assertEqual(eval_res["engine"]["dev"]["joint_accuracy"], 1.0)
        self.assertLess(
            eval_res["keyword_baseline"]["dev"]["joint_accuracy"],
            eval_res["engine"]["dev"]["joint_accuracy"],
        )

    def test_percentile_helper(self):
        vals = [1.0, 2.0, 3.0, 4.0, 5.0]
        self.assertAlmostEqual(_percentile(vals, 0.5), 3.0)
        self.assertAlmostEqual(_percentile(vals, 0.95), 4.8)


if __name__ == "__main__":
    unittest.main()
