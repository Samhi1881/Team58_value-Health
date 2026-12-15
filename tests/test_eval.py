"""Tests for the evaluation harness (Member 2). Uses the FIXTURE claims in tests/fixtures/."""
import csv
import json
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.extraction.regex_extractor import extract_regex
from app.policy.loader import load_policy
from app.extraction.confidence import bill_confidence, claim_confidence
from eval import coverage, extraction_eval, injection_eval, predict, retrieval_eval, run_eval
from eval.member2_results import rank_metrics
from eval.baselines import keyword_baseline, majority_baseline
from eval.check_predictions import check
from eval.data_io import load_claims, load_labels, sha256_file, write_predictions
from eval.metrics import error_breakdown, error_type, evaluate, macro_f1

FIX = ROOT / "tests" / "fixtures"
CLAIMS, LABELS = FIX / "fixture_claims.jsonl", FIX / "fixture_labels.csv"


class FixtureTests(unittest.TestCase):
    def test_twenty_labelled_fixtures(self):
        claims, labels = load_claims(CLAIMS), load_labels(LABELS)
        self.assertEqual(len(claims), 23)
        self.assertEqual({c["claim_id"] for c in claims}, set(labels))

    def test_fixture_meal_cap_case_really_exceeds_cap(self):
        # Regression (AI_LOG #5): FX06 was labelled R3 while its meals summed to 798.
        claim = next(c for c in load_claims(CLAIMS) if c["claim_id"] == "FX06")
        per_day = defaultdict(float)
        for b in claim["bills"]:
            r = extract_regex(b["text"])
            per_day[r.bill_date] += r.amount
        self.assertGreater(max(per_day.values()), load_policy().params["meal_daily_cap"])

    def test_fixture_bills_have_no_unexpected_missing_fields(self):
        # Regression (AI_LOG #6): hotel fixtures charged GST without a GSTIN but were not labelled R2.
        labels = load_labels(LABELS)
        for c in load_claims(CLAIMS):
            if labels[c["claim_id"]][1] != "R2":
                for b in c["bills"]:
                    self.assertEqual(extract_regex(b["text"]).missing, [], c["claim_id"])


class MetricsTests(unittest.TestCase):
    def test_accuracies_by_hand(self):
        gold = {"a": ("approve", "R0"), "b": ("reject", "R4"), "c": ("needs_more_info", "R2"),
                "d": ("reject", "R8")}
        pred = {"a": ("approve", "R0", ""), "b": ("reject", "R7", ""), "c": ("approve", "R0", "")}
        m = evaluate(gold, pred)                       # d has no prediction: counts as wrong
        self.assertEqual((m["decision_accuracy"], m["rule_accuracy"], m["joint_accuracy"]), (0.5, 0.25, 0.25))
        self.assertEqual(m["confusion"]["needs_more_info"], {"approve": 1})
        self.assertEqual(m["confusion"]["reject"], {"reject": 1, "<missing>": 1})
        self.assertEqual(m["per_rule"]["R4"], (0, 1))
        self.assertEqual([e[0] for e in m["errors"]], ["b", "c", "d"])

    def test_macro_f1(self):
        self.assertEqual(macro_f1([(d, d) for d in ("approve", "reject", "needs_more_info")]), 1.0)
        # approve: tp1 fp1 fn0 -> 2/3; reject: tp0 fn1 -> 0; nmi: absent -> 0
        self.assertAlmostEqual(macro_f1([("approve", "approve"), ("reject", "approve")]), (2 / 3) / 3)


class BaselineTests(unittest.TestCase):
    def test_majority_is_most_common_and_deterministic(self):
        labels = {"a": ("approve", "R0"), "b": ("approve", "R0"), "c": ("reject", "R4")}
        self.assertEqual(majority_baseline(labels), ("approve", "R0"))
        tie = {"a": ("reject", "R4"), "b": ("approve", "R0")}
        self.assertEqual(majority_baseline(tie), ("approve", "R0"))

    def test_keyword_baseline(self):
        form = {"employee_id": "E", "grade": "G1", "trip_purpose": "x", "travel_start": "2026-03-10",
                "travel_end": "2026-03-12", "submitted_at": "2026-03-13"}
        self.assertEqual(keyword_baseline({"form": {}, "bills": []})[1], "R1")
        self.assertEqual(keyword_baseline({"form": form, "bills": [{"text": "Cafe"}]})[1], "R2")
        self.assertEqual(keyword_baseline({"form": form, "bills": [{"text": "Beer Rs 200"}]})[:2],
                         ("approve", "R11"))
        self.assertEqual(keyword_baseline({"form": form, "bills": [{"text": "Total Rs 200"}]})[:2],
                         ("approve", "R0"))


class PredictTests(unittest.TestCase):
    def setUp(self):
        self.policy = load_policy()
        self.claim = load_claims(CLAIMS)[0]

    def test_engine_result_is_used(self):
        decide = lambda claim, bills: ("reject", "R7", "date outside trip")
        self.assertEqual(predict.predict_claim(self.claim, decide, self.policy, False),
                         ("reject", "R7", "date outside trip", "engine"))

    def test_engine_crash_or_bad_output_falls_back(self):
        def boom(claim, bills):
            raise RuntimeError("engine bug")
        for decide in (boom, lambda c, b: ("maybe", "R0", ""), lambda c, b: ("reject", "R99", "")):
            self.assertEqual(predict.predict_claim(self.claim, decide, self.policy, False)[3], "keyword")

    def test_bad_claims_never_stop_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            claims = Path(tmp) / "c.jsonl"
            claims.write_text('{"claim_id": "OK1", "form": {}, "bills": [{"text": null}]}\n'
                              'not json at all\n'
                              '{"claim_id": "OK2", "bills": "oops"}\n', encoding="utf-8")
            out = Path(tmp) / "p.csv"
            with mock.patch.object(predict, "load_engine", return_value=None):
                rows = predict.run(str(claims), str(out), use_llm=False)
            self.assertEqual([r[0] for r in rows], ["OK1", "OK2"])
            self.assertEqual(check(claims, out), [])

    def test_fixture_run_passes_format_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "p.csv"
            with mock.patch.object(predict, "load_engine", return_value=None):
                predict.run(str(CLAIMS), str(out), use_llm=False)
            self.assertEqual(check(CLAIMS, out), [])


class CheckPredictionsTests(unittest.TestCase):
    def write(self, tmp, rows, header=("claim_id", "decision", "rule_no", "reason")):
        path = Path(tmp) / "p.csv"
        with open(path, "w", newline="", encoding="utf-8") as handle:
            w = csv.writer(handle)
            w.writerow(header)
            w.writerows(rows)
        return path

    def test_catches_each_problem(self):
        ids = [c["claim_id"] for c in load_claims(CLAIMS)]
        good = [(cid, "approve", "R0", "Approved (R0).") for cid in ids]
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(check(CLAIMS, self.write(tmp, good)), [])
            self.assertIn("header", check(CLAIMS, self.write(tmp, good, header=("id", "d", "r", "x")))[0])
            bad = good[:-1] + [(ids[-1], "maybe", "R99", " ")]
            problems = " ".join(check(CLAIMS, self.write(tmp, bad)))
            for text in ("invalid decision", "not active", "reason"):
                self.assertIn(text, problems)
            self.assertIn("rows but", " ".join(check(CLAIMS, self.write(tmp, good[:-1]))))


class RunEvalGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.pred = t / "pred.csv"
        write_predictions(self.pred, [(cid, "approve", "R0", "ok") for cid in load_labels(LABELS)])
        self.hash = t / "labels.sha256"
        self.log = t / "test_runs.log"
        self.args = ["--split", "test", "--claims", str(CLAIMS), "--labels", str(LABELS), "--pred", str(self.pred),
                     "--train-labels", str(LABELS), "--hash-file", str(self.hash), "--log", str(self.log)]

    def tearDown(self):
        self.tmp.cleanup()

    def test_test_split_refused_without_final(self):
        with self.assertRaises(SystemExit) as ctx:
            run_eval.main(self.args)
        self.assertIn("Refusing", str(ctx.exception.code))

    def test_hash_mismatch_aborts(self):
        self.hash.write_text("0" * 64 + "  labels.csv\n")
        with self.assertRaises(SystemExit) as ctx:
            run_eval.main(self.args + ["--final"])
        self.assertIn("ABORT", str(ctx.exception.code))
        self.assertFalse(self.log.exists())

    def test_final_run_with_matching_hash_is_logged(self):
        self.hash.write_text(f"{sha256_file(LABELS)}  labels.csv\n")
        with mock.patch("sys.stdout"):
            results = run_eval.main(self.args + ["--final"])
        self.assertEqual(results["system"]["n"], 23)
        entry = json.loads(self.log.read_text().splitlines()[-1])
        self.assertEqual(entry["labels_sha256"], sha256_file(LABELS))

    def test_dev_split_runs_freely(self):
        args = [a if a != "test" else "dev" for a in self.args]
        with mock.patch("sys.stdout"):
            self.assertIn("baseline: keyword", run_eval.main(args))


class ConfidenceTests(unittest.TestCase):
    def test_clean_bill_is_full_confidence(self):
        meal = load_claims(CLAIMS)[0]["bills"][0]["text"]
        self.assertEqual(bill_confidence(extract_regex(meal)), (1.0, []))

    def test_each_warning_lowers_confidence(self):
        score, why = bill_confidence(extract_regex("Some text\nRs 250.00\nRs 100.00"))
        self.assertLess(score, 0.5)
        self.assertIn("missing amount", why)

    def test_llm_regex_disagreement_and_fallback(self):
        regex = extract_regex("Olive Kitchen\nDate: 11/03/2026\nTotal Rs 650.00")
        llm = regex.model_copy(update={"amount": 560.0, "source": "llm+regex"})
        score, why = claim_confidence([llm], [regex], "engine")
        self.assertIn("LLM and regex disagree on amount", why)
        self.assertEqual(claim_confidence([regex], [regex], "keyword")[0], 0.3)

    def test_coverage_table(self):
        gold = {"a": ("approve", "R0"), "b": ("reject", "R4")}
        pred = {"a": ("approve", "R0", ""), "b": ("approve", "R0", "")}
        table = coverage.coverage_table(gold, pred, {"a": 0.9, "b": 0.2}, thresholds=[0.0, 0.5])
        self.assertEqual(table, [(0.0, 1.0, 0.5, 2), (0.5, 0.5, 1.0, 1)])

    def test_predict_writes_trace_used_by_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "p.csv"
            with mock.patch.object(predict, "load_engine", return_value=None):
                predict.run(str(CLAIMS), str(out), use_llm=False)
            with mock.patch("sys.stdout"):
                table = coverage.main(["--labels", str(LABELS), "--pred", str(out)])
            self.assertEqual(table[0][1], 1.0)          # threshold 0 covers every claim


class InjectionEvalTests(unittest.TestCase):
    def test_detector_has_no_false_alarms_on_the_set(self):
        with mock.patch("sys.stdout"):
            result = injection_eval.main()
        self.assertEqual(result["false_alarms"], [])
        self.assertGreater(result["recall"], 0.5)


class RetrievalEvalTests(unittest.TestCase):
    def test_reports_both_retrievers(self):
        with mock.patch("sys.stdout"):
            results = retrieval_eval.main()
        self.assertEqual(set(results), {"keyword", "bm25"})
        self.assertTrue(all(0 <= v <= 1 for pair in results.values() for v in pair))


class ErrorBreakdownTests(unittest.TestCase):
    def test_each_wrong_decision_has_a_named_consequence(self):
        self.assertEqual(error_type("reject", "R7", "approve", "R0"), "false_approval")
        self.assertEqual(error_type("needs_more_info", "R1", "approve", "R0"), "false_approval")
        self.assertEqual(error_type("approve", "R0", "reject", "R7"), "false_rejection")
        self.assertEqual(error_type("needs_more_info", "R13", "reject", "R7"), "premature_rejection")
        self.assertEqual(error_type("approve", "R0", "needs_more_info", "R14"), "unnecessary_info_request")
        self.assertEqual(error_type("reject", "R8", "needs_more_info", "R1"), "delayed_rejection")
        self.assertEqual(error_type("reject", "R8", "reject", "R7"), "wrong_rule")
        self.assertEqual(error_type("reject", "R8", "<missing>", "<missing>"), "missing_prediction")
        self.assertIsNone(error_type("approve", "R0", "approve", "R0"))

    def test_breakdown_counts_and_lists_claims(self):
        rows = [("a", "approve", "R0", "approve", "R0"), ("b", "reject", "R7", "approve", "R0"),
                ("c", "approve", "R0", "needs_more_info", "R14"), ("d", "reject", "R7", "approve", "R0")]
        b = error_breakdown(rows)
        self.assertEqual(b["false_approval"], {"count": 2, "claims": ["b", "d"]})
        self.assertEqual(b["unnecessary_info_request"]["count"], 1)
        self.assertEqual(b["false_rejection"]["count"], 0)

    def test_evaluate_reports_breakdown(self):
        m = evaluate({"x": ("approve", "R0")}, {"x": ("reject", "R7", "")})
        self.assertEqual(m["error_breakdown"]["false_rejection"]["claims"], ["x"])


class ExtractionEvalTests(unittest.TestCase):
    def test_field_matching(self):
        from datetime import date
        self.assertTrue(extraction_eval.field_correct(date(2026, 3, 11), "2026-03-11"))
        self.assertTrue(extraction_eval.field_correct("Blue  Mango cafe", "Blue Mango Cafe"))
        self.assertTrue(extraction_eval.field_correct(399, 399.0))
        self.assertTrue(extraction_eval.field_correct(None, ["4521313", None]))
        self.assertFalse(extraction_eval.field_correct(None, "TR-03"))
        self.assertFalse(extraction_eval.field_correct(True, None))

    def test_gold_rows_have_every_field(self):
        for row in extraction_eval.load_gold():
            self.assertIn(row["split"], ("dev", "test"))
            self.assertTrue(set(extraction_eval.FIELDS) <= set(row), row["bill_id"])

    def test_rank_metrics(self):
        m = rank_metrics([1, 2, None, 4])
        self.assertEqual((m["top1"], m["top3"]), (0.25, 0.5))
        self.assertAlmostEqual(m["mrr"], (1 + 0.5 + 0.25) / 4)


if __name__ == "__main__":
    unittest.main()
