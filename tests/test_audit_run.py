import csv
import json
import tempfile
import unittest
from pathlib import Path

from eval.audit_run import audit


class AuditRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.claims = self.root / "claims.jsonl"
        self.pred = self.root / "predictions.csv"
        self.trace = self.root / "trace.jsonl"
        self.claims.write_text(json.dumps({"claim_id": "C-1"}) + "\n", encoding="utf-8")
        with self.pred.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["claim_id", "decision", "rule_no", "reason"])
            writer.writerow(["C-1", "approve", "R0", "Approved"])
        self.trace.write_text(json.dumps({"claim_id": "C-1", "source": "engine",
                                          "confidence": 1.0, "decision": "approve",
                                          "rule_no": "R0"}) + "\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_run_passes(self):
        result = audit(self.claims, self.pred, self.trace)
        self.assertEqual(result["problems"], [])
        self.assertEqual(result["sources"], {"engine": 1})

    def test_trace_mismatch_is_reported(self):
        entry = {"claim_id": "C-1", "source": "engine", "confidence": 1.0,
                 "decision": "reject", "rule_no": "R8"}
        self.trace.write_text(json.dumps(entry) + "\n", encoding="utf-8")
        result = audit(self.claims, self.pred, self.trace)
        self.assertTrue(any("does not match prediction CSV" in p for p in result["problems"]))

    def test_fallback_is_visible_as_warning(self):
        entry = {"claim_id": "C-1", "source": "keyword", "confidence": 0.7,
                 "decision": "approve", "rule_no": "R0"}
        self.trace.write_text(json.dumps(entry) + "\n", encoding="utf-8")
        result = audit(self.claims, self.pred, self.trace)
        self.assertTrue(any("keyword fallback" in w for w in result["warnings"]))

    def test_non_object_trace_json_is_reported(self):
        self.trace.write_text("[]" + chr(10), encoding="utf-8")
        result = audit(self.claims, self.pred, self.trace)
        self.assertTrue(any("JSON value must be an object" in p for p in result["problems"]))

    def test_out_of_range_confidence_fails(self):
        entry = {"claim_id": "C-1", "source": "engine", "confidence": 1.5,
                 "decision": "approve", "rule_no": "R0"}
        self.trace.write_text(json.dumps(entry) + "\n", encoding="utf-8")
        result = audit(self.claims, self.pred, self.trace)
        self.assertTrue(any("confidence must be" in p for p in result["problems"]))


if __name__ == "__main__":
    unittest.main()
