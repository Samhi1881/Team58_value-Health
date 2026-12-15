"""Engine entry point satisfying docs/data-contract.md and eval/predict.py."""
from __future__ import annotations

from datetime import date
from typing import Any

from app.extraction.schema import BillRecord
from app.policy.loader import Policy
from app.rule_engine import (
    ClaimData,
    DuplicateMatch,
    RuleContext,
    bill_record_to_bill_data,
    evaluate_claim,
)


def _parse_iso_date(val: Any) -> date | None:
    if isinstance(val, date):
        return val
    if not isinstance(val, str) or not val.strip():
        return None
    try:
        return date.fromisoformat(val.strip())
    except ValueError:
        return None


def decide(
    claim: dict[str, Any],
    bills: list[BillRecord],
    *,
    policy: Policy | None = None,
    duplicate_matches: tuple[DuplicateMatch, ...] = (),
    existing_meal_totals: dict[date, Any] | None = None,
) -> tuple[str, str, str]:
    """Evaluate a claim and extracted BillRecords -> (decision, rule_no, detail)."""
    form = claim.get("form") or {}
    raw_bills = claim.get("bills") or []

    bill_data_list = []
    for idx, record in enumerate(bills):
        raw_entry = raw_bills[idx] if idx < len(raw_bills) and isinstance(raw_bills[idx], dict) else {}
        bill_id = str(raw_entry.get("bill_id") or f"B{idx + 1}")
        bill_data_list.append(bill_record_to_bill_data(bill_id, record))

    claim_data = ClaimData(
        claim_id=str(claim.get("claim_id") or "CLM"),
        employee_id=form.get("employee_id"),
        grade=form.get("grade"),
        trip_purpose=form.get("trip_purpose"),
        travel_start=_parse_iso_date(form.get("travel_start")),
        travel_end=_parse_iso_date(form.get("travel_end")),
        submitted_at=_parse_iso_date(form.get("submitted_at")),
        bills=tuple(bill_data_list),
    )

    context = RuleContext(
        existing_meal_totals_by_date=existing_meal_totals or {},
        duplicate_matches=duplicate_matches,
        policy=policy,
    )
    result = evaluate_claim(claim_data, context)
    return result.decision, result.primary_rule_no, result.detail
