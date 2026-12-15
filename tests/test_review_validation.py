import csv
import tempfile
import unittest
from pathlib import Path

from eval.review_validation import compare_reviews, validate_review, EXPECTED_HEADER, EXPECTED_CASES


class ReviewValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.a = self.root / "reviewer_a.csv"
        self.b = self.root / "reviewer_b.csv"
        self.write(self.a, "reviewer-a")
        self.write(self.b, "reviewer-b")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, reviewer, decision="approve", rule="R0"):
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=EXPECTED_HEADER)
            writer.writeheader()
            for case_id in sorted(EXPECTED_CASES):
                writer.writerow({
                    "case_id": case_id, "reviewer_id": reviewer,
                    "reviewed_at": "2026-12-15T10:00:00+05:30",
                    "policy_version": "v1", "decision": decision,
                    "primary_rule": rule, "secondary_findings": "none",
                    "required_evidence": "none", "rationale": "Compliant with reviewed policy.",
                    "policy_owner_resolution": "",
                })

    def test_complete_review_passes(self):
        problems, rows = validate_review(self.a)
        self.assertEqual(problems, [])
        self.assertEqual(len(rows), 5)

    def test_missing_case_fails(self):
        rows = self.a.read_text(encoding="utf-8").splitlines()
        self.a.write_text("\n".join(rows[:-1]) + "\n", encoding="utf-8")
        problems, _ = validate_review(self.a)
        self.assertTrue(any("missing cases" in p for p in problems))

    def test_invalid_decision_fails(self):
        self.write(self.a, "reviewer-a", decision="maybe")
        problems, _ = validate_review(self.a)
        self.assertTrue(any("invalid decision" in p for p in problems))

    def test_timestamp_without_timezone_fails(self):
        rows = list(csv.DictReader(self.a.open(encoding="utf-8")))
        rows[0]["reviewed_at"] = "2026-12-15T10:00:00"
        with self.a.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=EXPECTED_HEADER)
            writer.writeheader()
            writer.writerows(rows)
        problems, _ = validate_review(self.a)
        self.assertTrue(any("reviewed_at must be ISO-8601" in p for p in problems))

    def test_two_distinct_reviewers_compare(self):
        problems, disagreements = compare_reviews(self.a, self.b)
        self.assertEqual(problems, [])
        self.assertEqual(disagreements, [])

    def test_disagreement_is_reported_not_adjudicated(self):
        self.write(self.b, "reviewer-b", decision="reject", rule="R8")
        problems, disagreements = compare_reviews(self.a, self.b)
        self.assertEqual(problems, [])
        self.assertEqual(disagreements, sorted(EXPECTED_CASES))

    def test_same_reviewer_cannot_be_compared(self):
        self.write(self.b, "reviewer-a")
        problems, _ = compare_reviews(self.a, self.b)
        self.assertTrue(any("different reviewer IDs" in p for p in problems))


if __name__ == "__main__":
    unittest.main()
