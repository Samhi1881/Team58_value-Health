"""Tests for rule retrieval and reason writing (Member 2). Queries are synthetic fixtures."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.extraction import llm_extractor
from app.policy.loader import load_policy
from app.rag.reason import make_reason, template_reason
from app.rag.retriever import BM25Retriever, KeywordRetriever, build_chunks, tokenize


class RetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chunks = build_chunks()
        cls.bm25 = BM25Retriever(cls.chunks)
        cls.keyword = KeywordRetriever(cls.chunks)

    def test_one_chunk_per_active_rule_without_r0(self):
        self.assertEqual(sorted(self.chunks, key=lambda r: int(r[1:])), [f"R{n}" for n in range(1, 13)])
        self.assertIn("R13", build_chunks(include_inactive=True))

    def test_tokenize_plural_and_stopwords(self):
        self.assertEqual(tokenize("The Cabs at night"), ["cab", "night"])

    def test_bm25_top1_on_clear_queries(self):
        cases = {"taxi ride at 8 pm to the office": "R4",
                 "same bill already claimed last month": "R8",
                 "beer and whisky on the dinner bill": "R11",
                 "hotel room tariff 5500 per night no approval": "R5",
                 "submitted 45 days after the trip ended": "R10"}
        for query, rule_id in cases.items():
            self.assertEqual(self.bm25.search(query, k=1)[0][0], rule_id, query)

    def test_results_are_deterministic_and_bounded(self):
        self.assertEqual(self.bm25.search("meal", k=3), self.bm25.search("meal", k=3))
        self.assertLessEqual(len(self.keyword.search("meal cab hotel train", k=3)), 3)
        self.assertEqual(self.bm25.search("zzzz qqqq"), [])


class ReasonTests(unittest.TestCase):
    def setUp(self):
        self.policy = load_policy()
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [
            mock.patch.object(llm_extractor, "CACHE_DIR", Path(self.tmp.name)),
            mock.patch.object(llm_extractor, "ENV_PATH", Path(self.tmp.name) / "no.env"),
            mock.patch.dict(os.environ, {"LLM_PROVIDER": "gemini", "LLM_API_KEY": "test", "LLM_MODEL": "m"}),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def llm_says(self, text):
        reply = {"candidates": [{"content": {"parts": [{"text": '{"reason": "%s"}' % text}]}}]}
        return mock.patch.object(llm_extractor, "http_post", return_value=reply)

    def test_template_cites_rule_and_decision(self):
        reason = make_reason("reject", "R4", "cab at 20:59")
        self.assertTrue(reason.startswith("Rejected under R4 (Cab timing):"))
        self.assertIn("Cab at 20:59. Policy: Cab fares", reason)
        self.assertNotIn("\n", reason)

    def test_partial_and_approve_wording(self):
        self.assertTrue(make_reason("approve", "R3").startswith("Approved in part under R3"))
        self.assertTrue(make_reason("approve", "R0").startswith("Approved (R0)"))
        self.assertTrue(make_reason("needs_more_info", "R2").startswith("More information needed under R2"))

    def test_good_llm_reason_is_used(self):
        good = "Rejected under R4: the cab started at 20:59, before the 21:00 night window."
        with self.llm_says(good):
            self.assertEqual(make_reason("reject", "R4", "cab at 20:59", use_llm=True), good)

    def test_llm_reason_that_contradicts_or_miscites_falls_back(self):
        template = template_reason("reject", self.policy.rule("R4"), "cab at 20:59")
        bad = ["Approved under R4: cab is fine.",                          # contradicts decision
               "Rejected under R3: meal cap exceeded.",                    # wrong rule
               "Rejected under R4 and R7: cab and dates.",                 # extra rule
               "Rejected under R4: the cab fare of 950 is too high."]      # invented number
        for text in bad:
            with self.llm_says(text):
                self.assertEqual(make_reason("reject", "R4", "cab at 20:59", use_llm=True), template, text)

    def test_llm_failure_falls_back_to_template(self):
        with mock.patch.object(llm_extractor, "http_post", side_effect=TimeoutError()), \
                mock.patch.object(llm_extractor.time, "sleep", lambda s: None):
            self.assertTrue(make_reason("reject", "R8", use_llm=True).startswith("Rejected under R8"))


if __name__ == "__main__":
    unittest.main()
