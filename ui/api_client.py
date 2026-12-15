"""HTTP client wrapper used by the Streamlit UI to call the FastAPI backend."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests


class ApiClientError(Exception):
    """Raised when the FastAPI backend returns an error or is unreachable."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class ClaimApiClient:
    """Thin typed client for ValueHealth Expense Claim Checker API."""

    base_url: str
    timeout_seconds: float = 15.0

    def _url(self, path: str) -> str:
        return f"{self.base_url.rstrip('/')}{path}"

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            resp = requests.request(
                method,
                self._url(path),
                timeout=self.timeout_seconds,
                **kwargs,
            )
        except requests.RequestException as exc:
            raise ApiClientError(
                f"Cannot reach FastAPI server at {self.base_url}: {exc}"
            ) from exc

        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except ValueError:
                detail = resp.text
            raise ApiClientError(f"API {resp.status_code}: {detail}", resp.status_code)

        return resp.json()

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health")

    def analytics_summary(self) -> dict[str, Any]:
        return self._request("GET", "/analytics/summary")

    def list_rules(self) -> list[dict[str, Any]]:
        return self._request("GET", "/rules")

    def update_rule(
        self, rule_no: str, active: bool | None = None, description: str | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if active is not None:
            payload["active"] = active
        if description is not None:
            payload["description"] = description
        return self._request("PATCH", f"/rules/{rule_no}", json=payload)

    def submit_and_evaluate(
        self, payload: dict[str, Any], dry_run: bool = False
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/claims/evaluate",
            params={"dry_run": str(dry_run).lower()},
            json=payload,
        )

    def evaluate_text(
        self, payload: dict[str, Any], dry_run: bool = False
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/claims/evaluate-text",
            params={"dry_run": str(dry_run).lower()},
            json=payload,
        )

    def evaluate_existing(self, claim_id: str) -> dict[str, Any]:
        return self._request("POST", f"/claims/{claim_id}/evaluate")

    def batch_evaluate(
        self, only_unevaluated: bool = True, limit: int = 100
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/claims/evaluate-batch",
            json={"only_unevaluated": only_unevaluated, "limit": limit},
        )

    def list_claims(
        self,
        employee_id: str | None = None,
        decision: str | None = None,
        grade: str | None = None,
        only_unevaluated: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "limit": limit,
            "offset": offset,
            "only_unevaluated": str(only_unevaluated).lower(),
        }
        if employee_id:
            params["employee_id"] = employee_id
        if decision:
            params["decision"] = decision
        if grade:
            params["grade"] = grade
        return self._request("GET", "/claims", params=params)

    def get_claim(self, claim_id: str) -> dict[str, Any]:
        return self._request("GET", f"/claims/{claim_id}")

    def add_bill(self, claim_id: str, bill_payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/claims/{claim_id}/bills", json=bill_payload)

    def patch_bill(
        self,
        claim_id: str,
        bill_id: str,
        raw_bill_updates: dict[str, Any],
        gst_number: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"raw_bill_updates": raw_bill_updates}
        if gst_number is not None:
            payload["gst_number"] = gst_number
        return self._request(
            "PATCH", f"/claims/{claim_id}/bills/{bill_id}", json=payload
        )

    def list_audit_logs(
        self,
        claim_id: str | None = None,
        action: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if claim_id:
            params["claim_id"] = claim_id
        if action:
            params["action"] = action
        return self._request("GET", "/audit-logs", params=params)

    def search_history(
        self,
        employee_id: str | None = None,
        vendor: str | None = None,
        bill_number: str | None = None,
        bill_date: str | None = None,
        amount: float | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if employee_id:
            params["employee_id"] = employee_id
        if vendor:
            params["vendor"] = vendor
        if bill_number:
            params["bill_number"] = bill_number
        if bill_date:
            params["bill_date"] = bill_date
        if amount is not None and amount > 0:
            params["amount"] = amount
        return self._request("GET", "/history/search", params=params)
