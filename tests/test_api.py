"""Integration tests for FastAPI endpoints, PostgreSQL transactions, duplicate conflicts, and audit logs."""
from __future__ import annotations

from datetime import date
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import uuid

from fastapi.testclient import TestClient
import psycopg

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import get_settings
from app.main import app
from app.schemas import ClaimSubmissionRequest
from ui.api_client import ApiClientError, ClaimApiClient
from ui.presets import get_preset_scenarios


class ApiIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_cm = TestClient(app)
        cls.client = cls.client_cm.__enter__()
        cls.settings = get_settings()

    @classmethod
    def tearDownClass(cls):
        cls.client_cm.__exit__(None, None, None)

    def setUp(self):
        self.created_claims: list[str] = []
        self.created_employees: list[str] = []

    def tearDown(self):
        if not (self.created_claims or self.created_employees):
            return
        with psycopg.connect(self.settings.conninfo) as conn:
            with conn.transaction():
                if self.created_claims:
                    conn.execute(
                        "DELETE FROM audit_log WHERE claim_id = ANY(%s)",
                        (self.created_claims,),
                    )
                    conn.execute(
                        "DELETE FROM decisions WHERE claim_id = ANY(%s)",
                        (self.created_claims,),
                    )
                    conn.execute(
                        "DELETE FROM claims WHERE claim_id = ANY(%s)",
                        (self.created_claims,),
                    )
                if self.created_employees:
                    conn.execute(
                        "DELETE FROM employees WHERE employee_id = ANY(%s)",
                        (self.created_employees,),
                    )

    def _uid(self, prefix: str) -> str:
        return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"

    def test_version_endpoint(self):
        response = self.client.get("/version")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["version"], app.version)
        self.assertIn("ValueHealth", response.json()["name"])
        body = response.json()
        for key in ("commit", "policy_version", "decision_model", "llm_model", "llm_prompt_version"):
            self.assertTrue(body[key], key)

    def test_health_and_rules_endpoints(self):
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        body = health.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["database"], "connected")
        self.assertGreaterEqual(body["rules_loaded"], 13)

        rules_resp = self.client.get("/rules")
        self.assertEqual(rules_resp.status_code, 200)
        rule_nos = [r["rule_no"] for r in rules_resp.json()]
        self.assertIn("R0", rule_nos)
        self.assertIn("R12", rule_nos)

        # Toggle R12 off then restore it
        try:
            off_resp = self.client.patch("/rules/R12", json={"active": False})
            self.assertEqual(off_resp.status_code, 200)
            self.assertFalse(off_resp.json()["active"])
        finally:
            on_resp = self.client.patch("/rules/R12", json={"active": True})
            self.assertEqual(on_resp.status_code, 200)
            self.assertTrue(on_resp.json()["active"])

        # R0 cannot be deactivated
        r0_resp = self.client.patch("/rules/R0", json={"active": False})
        self.assertEqual(r0_resp.status_code, 400)

    def test_submit_compliant_claim_persists_decision_and_audit_logs(self):
        claim_id = self._uid("CLMAPI")
        emp_id = self._uid("EMPAPI")
        self.created_claims.append(claim_id)
        self.created_employees.append(emp_id)

        payload = {
            "claim_id": claim_id,
            "employee_id": emp_id,
            "grade": "G3",
            "trip_purpose": "airport client meeting",
            "travel_start": "2026-12-01",
            "travel_end": "2026-12-03",
            "submitted_at": "2026-12-05",
            "bills": [
                {
                    "vendor": "Olive Kitchen",
                    "bill_number": self._uid("BILL"),
                    "bill_date": "2026-12-02",
                    "amount": 350.0,
                    "category": "meal",
                    "gst_number": "29ABCDE1234F1Z5",
                    "subtotal": 300.0,
                    "tax": 50.0,
                },
                {
                    "vendor": "Metro Cabs",
                    "bill_number": self._uid("CAB"),
                    "bill_date": "2026-12-03",
                    "amount": 750.0,
                    "category": "cab",
                    "trip_time": "22:00",
                    "is_airport_trip": True,
                },
            ],
        }
        resp = self.client.post("/claims/evaluate", json=payload)
        self.assertEqual(resp.status_code, 201, resp.text)
        data = resp.json()
        self.assertEqual(data["decision"], "approve")
        self.assertEqual(data["primary_rule_no"], "R0")
        self.assertFalse(data["dry_run"])
        self.assertEqual(len(data["bills"]), 2)
        actions = [a["action"] for a in data["audit_entries"]]
        self.assertEqual(actions, ["claim_submitted", "claim_evaluated"])

        detail_resp = self.client.get(f"/claims/{claim_id}")
        self.assertEqual(detail_resp.status_code, 200)
        detail = detail_resp.json()
        self.assertEqual(detail["claim"]["latest_decision"], "approve")
        self.assertEqual(len(detail["decisions"]), 1)
        self.assertEqual(len(detail["audit_logs"]), 2)

        # Duplicate claim_id returns 409 Conflict
        dup_claim = self.client.post("/claims/evaluate", json=payload)
        self.assertEqual(dup_claim.status_code, 409)

    def test_dry_run_does_not_persist_rows(self):
        claim_id = self._uid("CLMDRY")
        emp_id = self._uid("EMPDRY")
        payload = {
            "claim_id": claim_id,
            "employee_id": emp_id,
            "grade": "G1",
            "trip_purpose": "training",
            "travel_start": "2026-12-01",
            "travel_end": "2026-12-02",
            "submitted_at": "2026-12-04",
            "bills": [
                {
                    "vendor": "Blue Mango Cafe",
                    "bill_number": self._uid("DRY"),
                    "bill_date": "2026-12-01",
                    "amount": 350.0,
                    "category": "meal",
                }
            ],
        }
        resp = self.client.post("/claims/evaluate?dry_run=true", json=payload)
        self.assertEqual(resp.status_code, 201, resp.text)
        data = resp.json()
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["decision"], "approve")
        self.assertIsNone(data["decision_record"])

        missing = self.client.get(f"/claims/{claim_id}")
        self.assertEqual(missing.status_code, 404)

    def test_duplicate_bill_conflict_handled_via_savepoint_and_logged(self):
        # Fetch one real stored bill from PostgreSQL to trigger uq_bills_duplicate_key.
        with psycopg.connect(self.settings.conninfo) as conn:
            existing_bill = conn.execute(
                """
                SELECT vendor, bill_number, bill_date, amount, category
                FROM bills
                LIMIT 1
                """
            ).fetchone()
        self.assertIsNotNone(existing_bill, "Expected loaded bills in PostgreSQL.")
        vendor, bill_number, bill_date, amount, category = existing_bill

        claim_id = self._uid("CLMDUP")
        emp_id = self._uid("EMPDUP")
        self.created_claims.append(claim_id)
        self.created_employees.append(emp_id)

        payload = {
            "claim_id": claim_id,
            "employee_id": emp_id,
            "grade": "G4",
            "trip_purpose": "site visit",
            "travel_start": bill_date.isoformat(),
            "travel_end": bill_date.isoformat(),
            "submitted_at": bill_date.isoformat(),
            "bills": [
                {
                    "vendor": vendor.upper(),
                    "bill_number": bill_number,
                    "bill_date": bill_date.isoformat(),
                    "amount": float(amount),
                    "category": category,
                }
            ],
        }
        resp = self.client.post("/claims/evaluate", json=payload)
        self.assertEqual(resp.status_code, 201, resp.text)
        data = resp.json()
        self.assertEqual(data["decision"], "reject")
        self.assertEqual(data["primary_rule_no"], "R8")
        self.assertFalse(data["bills"][0]["persisted"])
        actions = [a["action"] for a in data["audit_entries"]]
        self.assertIn("bill_duplicate_conflict", actions)
        self.assertIn("claim_evaluated", actions)

    def test_duplicate_against_claims_history_rejected_r8(self):
        with psycopg.connect(self.settings.conninfo) as conn:
            hist = conn.execute(
                """
                SELECT vendor, bill_number, bill_date, amount, category
                FROM claims_history
                LIMIT 1
                """
            ).fetchone()
        self.assertIsNotNone(hist)
        vendor, bill_number, bill_date, amount, category = hist

        claim_id = self._uid("CLMHST")
        emp_id = self._uid("EMPHST")
        self.created_claims.append(claim_id)
        self.created_employees.append(emp_id)

        payload = {
            "claim_id": claim_id,
            "employee_id": emp_id,
            "grade": "G4",
            "trip_purpose": "conference",
            "travel_start": bill_date.isoformat(),
            "travel_end": bill_date.isoformat(),
            "submitted_at": bill_date.isoformat(),
            "bills": [
                {
                    "vendor": vendor,
                    "bill_number": bill_number,
                    "bill_date": bill_date.isoformat(),
                    "amount": float(amount),
                    "category": category,
                }
            ],
        }
        resp = self.client.post("/claims/evaluate", json=payload)
        self.assertEqual(resp.status_code, 201, resp.text)
        data = resp.json()
        self.assertEqual(data["decision"], "reject")
        self.assertEqual(data["primary_rule_no"], "R8")
        sources = {m["source"] for m in data["duplicate_matches"]}
        self.assertIn("claims_history", sources)

    def test_cross_claim_daily_meal_cap_r3(self):
        emp_id = self._uid("EMPMEAL")
        claim1 = self._uid("CLMM1")
        claim2 = self._uid("CLMM2")
        self.created_claims.extend([claim1, claim2])
        self.created_employees.append(emp_id)

        r1 = self.client.post(
            "/claims/evaluate",
            json={
                "claim_id": claim1,
                "employee_id": emp_id,
                "grade": "G2",
                "trip_purpose": "client lunch",
                "travel_start": "2026-12-01",
                "travel_end": "2026-12-02",
                "submitted_at": "2026-12-03",
                "bills": [
                    {
                        "vendor": "Olive Kitchen",
                        "bill_number": self._uid("M1"),
                        "bill_date": "2026-12-01",
                        "amount": 500.0,
                        "category": "meal",
                        "itemised": True,
                    }
                ],
            },
        )
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r1.json()["decision"], "approve")

        r2 = self.client.post(
            "/claims/evaluate",
            json={
                "claim_id": claim2,
                "employee_id": emp_id,
                "grade": "G2",
                "trip_purpose": "client dinner",
                "travel_start": "2026-12-01",
                "travel_end": "2026-12-02",
                "submitted_at": "2026-12-03",
                "bills": [
                    {
                        "vendor": "Blue Mango Cafe",
                        "bill_number": self._uid("M2"),
                        "bill_date": "2026-12-01",
                        "amount": 400.0,
                        "category": "meal",
                    }
                ],
            },
        )
        self.assertEqual(r2.status_code, 201)
        body2 = r2.json()
        self.assertEqual(body2["decision"], "approve")
        self.assertTrue(body2["partial_approval"])
        self.assertEqual(body2["primary_rule_no"], "R3")
        self.assertEqual(body2["daily_meal_totals"]["2026-12-01"], "900.00")

    def test_needs_more_info_resolution_and_bill_patch_reevaluation(self):
        claim_id = self._uid("CLMPATCH")
        bill_id = self._uid("BILLP")
        emp_id = self._uid("EMPPATCH")
        self.created_claims.append(claim_id)
        self.created_employees.append(emp_id)

        submit_resp = self.client.post(
            "/claims/evaluate",
            json={
                "claim_id": claim_id,
                "employee_id": emp_id,
                "grade": "G4",
                "trip_purpose": "conference",
                "travel_start": "2026-12-01",
                "travel_end": "2026-12-02",
                "submitted_at": "2026-12-05",
                "bills": [
                    {
                        "bill_id": bill_id,
                        "vendor": "Cedar Stay",
                        "bill_number": self._uid("HTL"),
                        "bill_date": "2026-12-01",
                        "amount": 4600.0,
                        "category": "hotel",
                        "nights": 1,
                    }
                ],
            },
        )
        self.assertEqual(submit_resp.status_code, 201)
        self.assertEqual(submit_resp.json()["decision"], "needs_more_info")
        self.assertEqual(submit_resp.json()["primary_rule_no"], "R5")

        patch_resp = self.client.patch(
            f"/claims/{claim_id}/bills/{bill_id}",
            json={"raw_bill_updates": {"prior_approval": True, "prior_approval_id": "APR-99"}},
        )
        self.assertEqual(patch_resp.status_code, 200, patch_resp.text)
        patched = patch_resp.json()
        self.assertEqual(patched["decision"], "approve")
        self.assertEqual(patched["primary_rule_no"], "R0")

        # Attach another compliant bill and verify automatic re-evaluation
        add_resp = self.client.post(
            f"/claims/{claim_id}/bills",
            json={
                "vendor": "Olive Kitchen",
                "bill_number": self._uid("ADD"),
                "bill_date": "2026-12-02",
                "amount": 400.0,
                "category": "meal",
            },
        )
        self.assertEqual(add_resp.status_code, 200)
        self.assertEqual(add_resp.json()["decision"], "approve")
        self.assertEqual(len(add_resp.json()["bills"]), 2)

        detail = self.client.get(f"/claims/{claim_id}").json()
        self.assertEqual(len(detail["decisions"]), 3)
        self.assertGreaterEqual(len(detail["audit_logs"]), 5)

    def test_transaction_rolls_back_atomically_on_unexpected_error(self):
        claim_id = self._uid("CLMRBK")
        emp_id = self._uid("EMPRBK")

        payload = {
            "claim_id": claim_id,
            "employee_id": emp_id,
            "grade": "G1",
            "trip_purpose": "site visit",
            "travel_start": "2026-12-01",
            "travel_end": "2026-12-02",
            "submitted_at": "2026-12-03",
            "bills": [
                {
                    "vendor": "Olive Kitchen",
                    "bill_number": self._uid("RBK"),
                    "bill_date": "2026-12-01",
                    "amount": 300.0,
                    "category": "meal",
                }
            ],
        }
        with patch(
            "app.repository.insert_decision",
            side_effect=RuntimeError("simulated mid-transaction failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post("/claims/evaluate", json=payload)

        # Verify claim, bills, and audit_log rolled back completely
        self.assertEqual(self.client.get(f"/claims/{claim_id}").status_code, 404)
        audits = self.client.get(f"/audit-logs?claim_id={claim_id}").json()
        self.assertEqual(audits, [])

    def test_list_analytics_history_and_validation_errors(self):
        claims_list = self.client.get("/claims?limit=5")
        self.assertEqual(claims_list.status_code, 200)
        self.assertGreater(claims_list.json()["total"], 0)

        analytics = self.client.get("/analytics/summary")
        self.assertEqual(analytics.status_code, 200)
        summary = analytics.json()
        self.assertGreaterEqual(summary["total_history_rows"], 50000)
        self.assertGreater(len(summary["daily_meal_cap_violations"]), 0)

        hist = self.client.get("/history/search?employee_id=EMP025&limit=10")
        self.assertEqual(hist.status_code, 200)
        self.assertEqual(len(hist.json()), 10)

        bad_dates = self.client.post(
            "/claims/evaluate",
            json={
                "employee_id": "EMP001",
                "grade": "G1",
                "trip_purpose": "test",
                "travel_start": "2026-12-10",
                "travel_end": "2026-12-01",
                "submitted_at": "2026-12-11",
                "bills": [],
            },
        )
        self.assertEqual(bad_dates.status_code, 422)

        missing_claim = self.client.post("/claims/CLM_DOES_NOT_EXIST/evaluate")
        self.assertEqual(missing_claim.status_code, 404)

    def test_in_claim_duplicate_bill_savepoint_and_batch_evaluation(self):
        claim1 = self._uid("CLMB1")
        claim2 = self._uid("CLMB2")
        emp_id = self._uid("EMPBATCH")
        self.created_claims.extend([claim1, claim2])
        self.created_employees.append(emp_id)

        # In-claim duplicate bills: first bill persists, second hits savepoint uq_bills_duplicate_key.
        dup_resp = self.client.post(
            "/claims/evaluate",
            json={
                "claim_id": claim1,
                "employee_id": emp_id,
                "grade": "G2",
                "trip_purpose": "training",
                "travel_start": "2026-12-01",
                "travel_end": "2026-12-02",
                "submitted_at": "2026-12-03",
                "bills": [
                    {
                        "vendor": "Blue Mango Cafe",
                        "bill_number": self._uid("SAME"),
                        "bill_date": "2026-12-01",
                        "amount": 350.0,
                        "category": "meal",
                    },
                ],
            },
        )
        self.assertEqual(dup_resp.status_code, 201)
        same_bill_num = dup_resp.json()["bills"][0]["bill_number"]

        in_claim_dup = self.client.post(
            "/claims/evaluate",
            json={
                "claim_id": claim2,
                "employee_id": emp_id,
                "grade": "G2",
                "trip_purpose": "training",
                "travel_start": "2026-12-01",
                "travel_end": "2026-12-02",
                "submitted_at": "2026-12-03",
                "bills": [
                    {
                        "vendor": "Olive Kitchen",
                        "bill_number": self._uid("IN1"),
                        "bill_date": "2026-12-02",
                        "amount": 300.0,
                        "category": "meal",
                    },
                    {
                        "vendor": "Blue Mango Cafe",
                        "bill_number": same_bill_num,
                        "bill_date": "2026-12-01",
                        "amount": 350.0,
                        "category": "meal",
                    },
                ],
            },
        )
        self.assertEqual(in_claim_dup.status_code, 201)
        self.assertEqual(in_claim_dup.json()["decision"], "reject")
        self.assertEqual(in_claim_dup.json()["primary_rule_no"], "R8")
        persisted_flags = [b["persisted"] for b in in_claim_dup.json()["bills"]]
        self.assertEqual(persisted_flags, [True, False])

        # Also test two identical bills inside a single submission
        claim3 = self._uid("CLMB3")
        self.created_claims.append(claim3)
        dup_within_num = self._uid("SELF")
        self_dup = self.client.post(
            "/claims/evaluate",
            json={
                "claim_id": claim3,
                "employee_id": emp_id,
                "grade": "G2",
                "trip_purpose": "training",
                "travel_start": "2026-12-01",
                "travel_end": "2026-12-02",
                "submitted_at": "2026-12-03",
                "bills": [
                    {
                        "vendor": "Blue Mango Cafe",
                        "bill_number": dup_within_num,
                        "bill_date": "2026-12-02",
                        "amount": 250.0,
                        "category": "meal",
                    },
                    {
                        "vendor": "Blue Mango Cafe",
                        "bill_number": dup_within_num,
                        "bill_date": "2026-12-02",
                        "amount": 250.0,
                        "category": "meal",
                    },
                ],
            },
        )
        self.assertEqual(self_dup.status_code, 201)
        self.assertEqual(self_dup.json()["decision"], "reject")
        self.assertEqual(self_dup.json()["primary_rule_no"], "R8")
        self.assertEqual([b["persisted"] for b in self_dup.json()["bills"]], [True, False])

        # Re-evaluate single claim and batch-evaluate all three claims
        single_re = self.client.post(f"/claims/{claim1}/evaluate")
        self.assertEqual(single_re.status_code, 200)
        self.assertEqual(single_re.json()["decision"], "approve")

        batch_resp = self.client.post(
            "/claims/evaluate-batch",
            json={"claim_ids": [claim1, claim2, claim3], "limit": 10},
        )
        self.assertEqual(batch_resp.status_code, 200)
        batch_data = batch_resp.json()
        self.assertEqual(batch_data["evaluated_count"], 3)
        self.assertEqual(batch_data["counts_by_decision"]["approve"], 1)
        self.assertEqual(batch_data["counts_by_decision"]["reject"], 2)

    def test_streamlit_preset_scenarios_and_api_client_error_handling(self):
        scenarios = get_preset_scenarios()
        self.assertGreaterEqual(len(scenarios), 5)
        for name, preset in scenarios.items():
            normalized_bills = []
            for bill in preset["bills"]:
                b = dict(bill)
                if isinstance(b.get("bill_date"), date):
                    b["bill_date"] = b["bill_date"].isoformat()
                if b.get("trip_time") == "":
                    b["trip_time"] = None
                if b.get("train_class") == "":
                    b["train_class"] = None
                normalized_bills.append(b)
            model = ClaimSubmissionRequest(
                employee_id=preset["employee_id"],
                grade=preset["grade"],
                trip_purpose=preset["trip_purpose"],
                travel_start=preset["travel_start"],
                travel_end=preset["travel_end"],
                submitted_at=preset["submitted_at"],
                bills=normalized_bills,
            )
            self.assertGreater(len(model.bills), 0, f"Preset {name} had no bills")

        unreachable_client = ClaimApiClient(
            base_url="http://127.0.0.1:1", timeout_seconds=0.2
        )
        with self.assertRaises(ApiClientError):
            unreachable_client.health()

    def test_raw_text_extraction_and_evaluation_endpoint(self):
        claim_id = self._uid("CLMTXT")
        emp_id = self._uid("EMPTXT")
        self.created_claims.append(claim_id)
        self.created_employees.append(emp_id)

        resp = self.client.post(
            "/claims/evaluate-text",
            json={
                "claim_id": claim_id,
                "employee_id": emp_id,
                "grade": "G1",
                "trip_purpose": "client meeting",
                "travel_start": "2026-03-10",
                "travel_end": "2026-03-12",
                "submitted_at": "2026-03-20",
                "use_llm": False,
                "bills": [
                    {
                        "text": (
                            "Rapid Rail e-ticket\n"
                            "PNR: 4521313\n"
                            "Date of journey: Mar 11, 2026\n"
                            "Class: AC 2 Tier\n"
                            "Distance: 420 km\n"
                            "Train fare         Rs 2,000.00\n"
                            "Total              Rs 2,000.00"
                        )
                    }
                ],
            },
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        body = resp.json()
        self.assertEqual(body["decision"], "approve")
        self.assertTrue(body["partial_approval"])
        self.assertEqual(body["primary_rule_no"], "R6")
        self.assertIn("Approved in part under R6", body["reason"])
        self.assertEqual(len(body["bills"]), 1)
        self.assertTrue(body["bills"][0]["persisted"])


if __name__ == "__main__":
    unittest.main()
