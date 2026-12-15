"""Deterministic Python policy rule engine aligned with app/policy/rules.yaml."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from typing import Any, Literal

from app.extraction.regex_extractor import GSTIN_RE, PROHIBITED_RE
from app.extraction.schema import BillRecord
from app.policy.loader import Policy, load_policy
from app.rag.reason import template_reason

DecisionOutcome = Literal["approve", "reject", "needs_more_info"]
FindingStatus = Literal["pass", "approve_partial", "reject", "needs_more_info", "skipped"]

VALID_CATEGORIES = frozenset({"meal", "cab", "hotel", "train"})
ARITHMETIC_TOLERANCE = Decimal("1.00")

TRAIN_CLASS_ALIASES: dict[str, str] = {
    "2S": "2S",
    "SL": "SL",
    "SLEEPER": "SL",
    "3A": "3A",
    "3AC": "3A",
    "3E": "3A",
    "AC 3 TIER": "3A",
    "3 TIER AC": "3A",
    "CC": "CC",
    "CHAIR CAR": "CC",
    "AC CHAIR CAR": "CC",
    "2A": "2A",
    "2AC": "2A",
    "AC 2 TIER": "2A",
    "2 TIER AC": "2A",
    "EC": "EC",
    "EXECUTIVE": "EC",
    "EXECUTIVE CHAIR CAR": "EC",
    "1A": "1A",
    "1AC": "1A",
    "FIRST AC": "1A",
    "AC FIRST CLASS": "1A",
}

_SAFE_PHRASES_RE = re.compile(
    r"\b(root\s+beer|ginger\s+ale|ginger\s+tea)\b", re.IGNORECASE
)
_EXTRA_PROHIBITED_RE = re.compile(
    r"\b("
    r"alcoholic|champagne|spirits|scotch|bourbon|minibar|mini-bar|"
    r"vape|spa|salon|massage|souvenir|personal\s+item|personal\s+items|"
    r"personal\s+care|personal\s+expense|pay-per-view"
    r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class BillData:
    """Normalized bill input consumed by the rule engine."""

    bill_id: str
    vendor: str | None = None
    bill_number: str | None = None
    bill_date: date | None = None
    amount: Decimal | None = None
    category: str | None = None
    gst_number: str | None = None
    raw_bill: dict[str, Any] = field(default_factory=dict)

    # Optional pre-extracted fields (e.g., from Member 2's BillRecord).
    bill_time: str | None = None
    gst_valid: bool | None = None
    gst_amount: Decimal = Decimal("0.00")
    airport_trip: bool | None = None
    itemised: bool | None = None
    has_prohibited_item: bool | None = None
    prohibited_amount: Decimal | None = None
    approval_ref: str | None = None
    train_class: str | None = None
    nights: int | None = None
    distance_km: int | None = None
    arithmetic_ok: bool | None = None
    missing_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class ClaimData:
    """Normalized claim input consumed by the rule engine."""

    claim_id: str
    employee_id: str | None = None
    grade: str | None = None
    trip_purpose: str | None = None
    travel_start: date | None = None
    travel_end: date | None = None
    submitted_at: date | None = None
    bills: tuple[BillData, ...] = ()


@dataclass(frozen=True)
class DuplicateMatch:
    """Details of an exact duplicate bill found locally or in PostgreSQL."""

    bill_id: str
    source: Literal[
        "current_claim",
        "bills_table",
        "claims_history",
        "db_unique_constraint",
        "known_claims",
    ]
    matched_id: str | None
    vendor: str
    bill_number: str
    bill_date: date | None
    amount: Decimal | None


@dataclass(frozen=True)
class RuleContext:
    """External context (policy config, DB meal totals, duplicate hits) for evaluation."""

    existing_meal_totals_by_date: dict[date, Decimal] = field(default_factory=dict)
    duplicate_matches: tuple[DuplicateMatch, ...] = ()
    active_rules: frozenset[str] | None = None
    rule_descriptions: dict[str, str] = field(default_factory=dict)
    policy: Policy | None = None


@dataclass(frozen=True)
class RuleFinding:
    """Single rule evaluation output with explainable evidence."""

    rule_no: str
    rule_description: str
    status: FindingStatus
    message: str
    bill_ids: tuple[str, ...] = ()
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BillReimbursement:
    """Reimbursement breakdown for a single bill after partial-approval rules."""

    bill_id: str
    category: str | None
    claimed_amount: Decimal
    payable_amount: Decimal
    deducted_amount: Decimal
    adjustments: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvaluationResult:
    """Complete claim decision and audit-ready evaluation breakdown."""

    claim_id: str
    decision: DecisionOutcome
    primary_rule_no: str
    reason: str
    detail: str
    partial_approval: bool
    violations: tuple[RuleFinding, ...]
    findings: tuple[RuleFinding, ...]
    daily_meal_totals: dict[str, str]
    duplicate_matches: tuple[DuplicateMatch, ...]
    claimed_amount: Decimal = Decimal("0.00")
    reimbursable_amount: Decimal = Decimal("0.00")
    non_reimbursable_amount: Decimal = Decimal("0.00")
    bill_reimbursements: tuple[BillReimbursement, ...] = ()


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None


def _quantize_money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _get_policy(context: RuleContext) -> Policy:
    return context.policy or load_policy()


def _rule_description(rule_no: str, policy: Policy, context: RuleContext) -> str:
    if rule_no in context.rule_descriptions:
        return context.rule_descriptions[rule_no]
    return policy.rule(rule_no).text


def _is_active(rule_no: str, policy: Policy, context: RuleContext) -> bool:
    if context.active_rules is not None:
        if rule_no in context.active_rules:
            return True
        # Draft rules (R13-R15) aren't in SQL seed; follow rules.yaml if not explicitly listed.
        if rule_no not in {"R0", *(f"R{i}" for i in range(1, 13))}:
            return policy.is_active(rule_no)
        return False
    return policy.is_active(rule_no)


def _is_valid_gstin(gstin: str) -> bool:
    cleaned = gstin.strip().upper()
    if not GSTIN_RE.match(cleaned):
        return False
    state_code = int(cleaned[:2])
    return 1 <= state_code <= 38


def _parse_time_str(raw_val: Any) -> tuple[time | None, bool]:
    if raw_val is None or str(raw_val).strip() == "":
        return None, False
    if isinstance(raw_val, time):
        return raw_val, False
    if isinstance(raw_val, int) and not isinstance(raw_val, bool):
        if 0 <= raw_val <= 23:
            return time(raw_val, 0), False
        return None, True

    text = str(raw_val).strip().upper()
    if text.isdigit() and len(text) == 4:
        hh, mm = int(text[:2]), int(text[2:])
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return time(hh, mm), False
        return None, True

    m12 = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(AM|PM)", text)
    if m12:
        hh = int(m12.group(1))
        mm = int(m12.group(2) or "0")
        mer = m12.group(3)
        if not (1 <= hh <= 12 and 0 <= mm <= 59):
            return None, True
        hh = (0 if hh == 12 else hh) if mer == "AM" else (12 if hh == 12 else hh + 12)
        return time(hh, mm), False

    m24 = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", text)
    if m24:
        hh, mm, ss = int(m24.group(1)), int(m24.group(2)), int(m24.group(3) or "0")
        if 0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59:
            return time(hh, mm, ss), False
        return None, True

    return None, True


def _extract_cab_time(bill: BillData) -> tuple[time | None, bool]:
    if bill.bill_time is not None:
        return _parse_time_str(bill.bill_time)
    raw = bill.raw_bill or {}
    for key in ("bill_time", "trip_time", "pickup_time", "cab_time", "time"):
        candidate = raw.get(key)
        if candidate is not None and str(candidate).strip() != "":
            return _parse_time_str(candidate)
    return None, False


def _is_airport_cab(claim: ClaimData, bill: BillData) -> bool:
    if bill.airport_trip is True:
        return True
    raw = bill.raw_bill or {}
    flag = raw.get("is_airport_trip")
    if flag is None:
        flag = raw.get("airport_trip")
    if flag is True or (isinstance(flag, str) and flag.strip().lower() in {"true", "yes", "1"}):
        return True
    if bill.airport_trip is False and flag is False:
        return False

    parts = [
        str(claim.trip_purpose or ""),
        str(raw.get("trip_type", "")),
        str(raw.get("pickup", "")),
        str(raw.get("dropoff", "")),
        str(raw.get("route", "")),
        str(raw.get("description", "")),
        str(raw.get("notes", "")),
    ]
    return "airport" in " ".join(parts).lower()


def _normalize_train_class(bill: BillData) -> tuple[str | None, bool]:
    raw = bill.raw_bill or {}
    raw_val = (
        bill.train_class
        or raw.get("train_class")
        or raw.get("travel_class")
        or raw.get("class")
    )
    if raw_val is None:
        return None, False
    cleaned = re.sub(r"\s+", " ", str(raw_val).strip().upper())
    if not cleaned:
        return None, False
    mapped = TRAIN_CLASS_ALIASES.get(cleaned, cleaned)
    return mapped, True


def _approval_state(
    bill: BillData,
    bool_keys: tuple[str, ...],
    ref_keys: tuple[str, ...],
) -> Literal["approved", "denied", "missing"]:
    raw = bill.raw_bill or {}
    for bkey in bool_keys:
        val = raw.get(bkey)
        if val is False:
            return "denied"
        if isinstance(val, str):
            norm = val.strip().lower()
            if norm in {"false", "no", "denied", "rejected", "0"}:
                return "denied"
            if norm in {"true", "yes", "approved", "1"}:
                return "approved"
        if val is True:
            return "approved"

    if bill.approval_ref and str(bill.approval_ref).strip():
        return "approved"
    for rkey in ref_keys:
        ref = raw.get(rkey)
        if isinstance(ref, str) and ref.strip():
            return "approved"
        if ref is True:
            return "approved"
    return "missing"


def _scan_prohibited_text(text: str) -> list[str]:
    if not text:
        return []
    cleaned = _SAFE_PHRASES_RE.sub(" ", text)
    hits = {m.group(0).lower() for m in PROHIBITED_RE.finditer(cleaned)}
    hits.update(m.group(0).lower() for m in _EXTRA_PROHIBITED_RE.finditer(cleaned))
    return sorted(hits)


def _is_itemised(bill: BillData) -> bool:
    if bill.itemised is not None:
        return bill.itemised
    raw = bill.raw_bill or {}
    if isinstance(raw.get("itemised"), bool):
        return raw["itemised"]
    for key in ("line_items", "items"):
        items = raw.get(key)
        if isinstance(items, list) and len(items) >= 2:
            return True
    return False


def _evaluate_r1(claim: ClaimData, policy: Policy, context: RuleContext) -> RuleFinding:
    missing: list[str] = []
    invalid: list[str] = []
    valid_grades = set(policy.params["train_class_by_grade"].keys())

    if not claim.employee_id or not claim.employee_id.strip():
        missing.append("employee_id")
    if not claim.grade or not claim.grade.strip():
        missing.append("grade")
    elif claim.grade.strip().upper() not in valid_grades:
        invalid.append(f"unsupported grade {claim.grade!r}")
    if not claim.trip_purpose or not claim.trip_purpose.strip():
        missing.append("trip_purpose")
    if claim.travel_start is None:
        missing.append("travel_start")
    if claim.travel_end is None:
        missing.append("travel_end")
    if claim.submitted_at is None:
        missing.append("submitted_at")
    if claim.travel_start and claim.travel_end and claim.travel_end < claim.travel_start:
        invalid.append("travel_end precedes travel_start")

    if missing or invalid:
        parts = []
        if missing:
            parts.append(f"missing form field(s): {', '.join(missing)}")
        if invalid:
            parts.append("; ".join(invalid))
        return RuleFinding(
            rule_no="R1",
            rule_description=_rule_description("R1", policy, context),
            status="needs_more_info",
            message="; ".join(parts),
            evidence={"missing": missing, "invalid": invalid},
        )
    return RuleFinding(
        rule_no="R1",
        rule_description=_rule_description("R1", policy, context),
        status="pass",
        message="claim form contains all required fields",
    )


def _evaluate_r2(claim: ClaimData, policy: Policy, context: RuleContext) -> RuleFinding:
    if not claim.bills:
        return RuleFinding(
            rule_no="R2",
            rule_description=_rule_description("R2", policy, context),
            status="needs_more_info",
            message="claim has no attached bills",
            evidence={"bill_count": 0},
        )

    issues: list[dict[str, Any]] = []
    affected: list[str] = []

    for bill in claim.bills:
        raw = bill.raw_bill or {}
        bill_missing = list(bill.missing_fields)
        if not bill.vendor or not bill.vendor.strip():
            if "vendor" not in bill_missing:
                bill_missing.append("vendor")
        if bill.bill_date is None:
            if "bill_date" not in bill_missing:
                bill_missing.append("bill_date")
        if bill.amount is None:
            if "amount" not in bill_missing:
                bill_missing.append("amount")
        elif bill.amount <= Decimal("0"):
            bill_missing.append("positive_amount")

        if bill.category is not None and bill.category.strip():
            if bill.category.strip().lower() not in VALID_CATEGORIES:
                bill_missing.append(f"category({bill.category})")

        # Determine GST amount charged from BillRecord or raw_bill.
        gst_charged = bill.gst_amount
        if gst_charged <= 0:
            for gkey in ("gst", "tax", "cgst", "sgst", "igst", "gst_amount"):
                val = _to_decimal(raw.get(gkey))
                if val is not None and val > 0:
                    gst_charged += val

        if gst_charged > 0 and (not bill.gst_number or not bill.gst_number.strip()):
            if "gst_number" not in bill_missing:
                bill_missing.append("gst_number")

        gst_invalid = False
        if bill.gst_valid is False:
            gst_invalid = True
        elif bill.gst_number and bill.gst_number.strip():
            if not _is_valid_gstin(bill.gst_number):
                gst_invalid = True

        if bill_missing or gst_invalid:
            affected.append(bill.bill_id)
            issues.append(
                {
                    "bill_id": bill.bill_id,
                    "missing": bill_missing,
                    "invalid_gstin": bill.gst_number if gst_invalid else None,
                }
            )

    if issues:
        detail_parts = []
        for iss in issues:
            sub = []
            if iss["missing"]:
                sub.append(f"missing {', '.join(iss['missing'])}")
            if iss["invalid_gstin"]:
                sub.append(f"invalid GSTIN {iss['invalid_gstin']}")
            detail_parts.append(f"{iss['bill_id']} ({'; '.join(sub)})")
        return RuleFinding(
            rule_no="R2",
            rule_description=_rule_description("R2", policy, context),
            status="needs_more_info",
            message=f"bill details incomplete: {', '.join(detail_parts)}",
            bill_ids=tuple(dict.fromkeys(affected)),
            evidence={"issues": issues},
        )

    return RuleFinding(
        rule_no="R2",
        rule_description=_rule_description("R2", policy, context),
        status="pass",
        message="all bills include required details and valid GSTIN where applicable",
    )


def _evaluate_r8(
    claim: ClaimData, policy: Policy, context: RuleContext
) -> tuple[RuleFinding, tuple[DuplicateMatch, ...]]:
    matches: list[DuplicateMatch] = list(context.duplicate_matches)
    seen: dict[tuple[str, str, date, Decimal], str] = {}

    for bill in claim.bills:
        if not (bill.vendor and bill.bill_number and bill.bill_date and bill.amount is not None):
            continue
        key = (
            bill.vendor.strip().lower(),
            bill.bill_number.strip(),
            bill.bill_date,
            _quantize_money(bill.amount),
        )
        if key in seen:
            matches.append(
                DuplicateMatch(
                    bill_id=bill.bill_id,
                    source="current_claim",
                    matched_id=seen[key],
                    vendor=bill.vendor,
                    bill_number=bill.bill_number,
                    bill_date=bill.bill_date,
                    amount=_quantize_money(bill.amount),
                )
            )
        else:
            seen[key] = bill.bill_id

    if matches:
        first = matches[0]
        return (
            RuleFinding(
                rule_no="R8",
                rule_description=_rule_description("R8", policy, context),
                status="reject",
                message=(
                    f"duplicate bill {first.bill_number} from {first.vendor} "
                    f"on {first.bill_date.isoformat() if first.bill_date else 'unknown date'} "
                    f"for INR {first.amount}"
                ),
                bill_ids=tuple(dict.fromkeys(m.bill_id for m in matches)),
                evidence={
                    "matches": [
                        {
                            "bill_id": m.bill_id,
                            "source": m.source,
                            "matched_id": m.matched_id,
                            "vendor": m.vendor,
                            "bill_number": m.bill_number,
                            "bill_date": m.bill_date.isoformat() if m.bill_date else None,
                            "amount": f"{m.amount:.2f}" if m.amount is not None else None,
                        }
                        for m in matches
                    ]
                },
            ),
            tuple(matches),
        )

    return (
        RuleFinding(
            rule_no="R8",
            rule_description=_rule_description("R8", policy, context),
            status="pass",
            message="no duplicate bills found",
        ),
        (),
    )


def _evaluate_r9(claim: ClaimData, policy: Policy, context: RuleContext) -> RuleFinding:
    mismatches: list[dict[str, Any]] = []

    for bill in claim.bills:
        raw = bill.raw_bill or {}
        if bill.arithmetic_ok is False or raw.get("arithmetic_verified") is False:
            mismatches.append(
                {
                    "bill_id": bill.bill_id,
                    "reason": "item amounts plus GST do not equal the bill total",
                }
            )
            continue

        if bill.amount is None:
            continue

        line_items = raw.get("line_items")
        items_sum: Decimal | None = None
        if isinstance(line_items, list) and line_items:
            running = Decimal("0.00")
            valid_items = 0
            for idx, item in enumerate(line_items):
                if not isinstance(item, dict):
                    continue
                qty = _to_decimal(item.get("qty") if "qty" in item else item.get("quantity"))
                unit_price = _to_decimal(
                    item.get("unit_price") if "unit_price" in item else item.get("rate")
                )
                item_amt = _to_decimal(
                    item.get("amount") if "amount" in item else item.get("total")
                )
                if qty is not None and unit_price is not None and item_amt is not None:
                    expected_line = qty * unit_price
                    if abs(expected_line - item_amt) > ARITHMETIC_TOLERANCE:
                        mismatches.append(
                            {
                                "bill_id": bill.bill_id,
                                "line_index": idx,
                                "reason": f"line item {expected_line:.2f} != {item_amt:.2f}",
                            }
                        )
                if item_amt is not None:
                    running += item_amt
                    valid_items += 1
                elif qty is not None and unit_price is not None:
                    running += qty * unit_price
                    valid_items += 1
            if valid_items > 0:
                items_sum = running

        subtotal = _to_decimal(raw.get("subtotal"))
        tax = _to_decimal(raw.get("tax") if "tax" in raw else raw.get("gst"))
        if tax is None:
            component_taxes = [_to_decimal(raw.get(k)) for k in ("cgst", "sgst", "igst")]
            if any(t is not None for t in component_taxes):
                tax = sum((t for t in component_taxes if t is not None), Decimal("0.00"))
        service_charge = _to_decimal(
            raw.get("service_charge") if "service_charge" in raw else raw.get("tip")
        )
        discount = _to_decimal(raw.get("discount")) or Decimal("0.00")

        if items_sum is not None and subtotal is not None:
            if abs(items_sum - subtotal) > ARITHMETIC_TOLERANCE:
                mismatches.append(
                    {
                        "bill_id": bill.bill_id,
                        "reason": f"items {items_sum:.2f} != subtotal {subtotal:.2f}",
                    }
                )

        base = subtotal if subtotal is not None else items_sum
        if base is not None:
            expected_total = (
                base + (tax or Decimal("0.00")) + (service_charge or Decimal("0.00")) - discount
            )
            if abs(expected_total - bill.amount) > ARITHMETIC_TOLERANCE:
                mismatches.append(
                    {
                        "bill_id": bill.bill_id,
                        "reason": f"expected {expected_total:.2f} != total {bill.amount:.2f}",
                    }
                )

        for tkey in ("total", "grand_total", "invoice_total"):
            declared = _to_decimal(raw.get(tkey))
            if declared is not None and abs(declared - bill.amount) > ARITHMETIC_TOLERANCE:
                mismatches.append(
                    {
                        "bill_id": bill.bill_id,
                        "reason": f"{tkey} {declared:.2f} != total {bill.amount:.2f}",
                    }
                )

    if mismatches:
        return RuleFinding(
            rule_no="R9",
            rule_description=_rule_description("R9", policy, context),
            status="needs_more_info",
            message=f"bill arithmetic mismatch on {mismatches[0]['bill_id']}: {mismatches[0]['reason']}",
            bill_ids=tuple(dict.fromkeys(m["bill_id"] for m in mismatches)),
            evidence={"mismatches": mismatches},
        )
    return RuleFinding(
        rule_no="R9",
        rule_description=_rule_description("R9", policy, context),
        status="pass",
        message="bill arithmetic is consistent",
    )


def _evaluate_r7(claim: ClaimData, policy: Policy, context: RuleContext) -> RuleFinding:
    if claim.travel_start is None or claim.travel_end is None:
        return RuleFinding(
            rule_no="R7",
            rule_description=_rule_description("R7", policy, context),
            status="pass",
            message="travel dates unavailable for comparison",
        )

    outside: list[dict[str, Any]] = []
    for bill in claim.bills:
        if bill.bill_date is None:
            continue
        if not (claim.travel_start <= bill.bill_date <= claim.travel_end):
            outside.append(
                {
                    "bill_id": bill.bill_id,
                    "bill_date": bill.bill_date.isoformat(),
                    "travel_start": claim.travel_start.isoformat(),
                    "travel_end": claim.travel_end.isoformat(),
                }
            )

    if outside:
        first = outside[0]
        return RuleFinding(
            rule_no="R7",
            rule_description=_rule_description("R7", policy, context),
            status="reject",
            message=(
                f"bill date {first['bill_date']} falls outside travel dates "
                f"{first['travel_start']} to {first['travel_end']}"
            ),
            bill_ids=tuple(o["bill_id"] for o in outside),
            evidence={"out_of_range": outside},
        )
    return RuleFinding(
        rule_no="R7",
        rule_description=_rule_description("R7", policy, context),
        status="pass",
        message="all bill dates fall within travel dates",
    )


def _evaluate_r10(claim: ClaimData, policy: Policy, context: RuleContext) -> RuleFinding:
    if claim.submitted_at is None or claim.travel_end is None:
        return RuleFinding(
            rule_no="R10",
            rule_description=_rule_description("R10", policy, context),
            status="pass",
            message="submission dates unavailable for comparison",
        )

    limit_days = int(policy.params["submit_within_days"])
    if claim.travel_start and claim.submitted_at < claim.travel_start:
        return RuleFinding(
            rule_no="R10",
            rule_description=_rule_description("R10", policy, context),
            status="reject",
            message=(
                f"submitted on {claim.submitted_at.isoformat()} before "
                f"travel start {claim.travel_start.isoformat()}"
            ),
            evidence={"submitted_at": claim.submitted_at.isoformat()},
        )

    days_elapsed = (claim.submitted_at - claim.travel_end).days
    if days_elapsed > limit_days:
        return RuleFinding(
            rule_no="R10",
            rule_description=_rule_description("R10", policy, context),
            status="reject",
            message=(
                f"submitted {days_elapsed} days after travel end "
                f"(exceeds {limit_days}-day deadline)"
            ),
            evidence={"days_elapsed": days_elapsed, "limit_days": limit_days},
        )
    return RuleFinding(
        rule_no="R10",
        rule_description=_rule_description("R10", policy, context),
        status="pass",
        message=f"submitted within {limit_days} days ({max(days_elapsed, 0)} days elapsed)",
        evidence={"days_elapsed": days_elapsed},
    )


def _evaluate_r4(claim: ClaimData, policy: Policy, context: RuleContext) -> RuleFinding:
    cab_bills = [
        b for b in claim.bills if (b.category or "").strip().lower() == "cab"
    ]
    if not cab_bills:
        return RuleFinding(
            rule_no="R4",
            rule_description=_rule_description("R4", policy, context),
            status="pass",
            message="no cab bills in claim",
        )

    allowed_from, _ = _parse_time_str(policy.params["cab_allowed_from"])
    night_until, _ = _parse_time_str(policy.params["cab_night_until"])
    allowed_from = allowed_from or time(21, 0)
    night_until = night_until or time(6, 0)

    rejected: list[dict[str, Any]] = []
    needs_info: list[dict[str, Any]] = []

    for bill in cab_bills:
        if _is_airport_cab(claim, bill):
            continue
        cab_time, unparseable = _extract_cab_time(bill)
        if unparseable or cab_time is None:
            needs_info.append(
                {
                    "bill_id": bill.bill_id,
                    "reason": "cab trip time or airport trip confirmation is missing",
                }
            )
            continue

        if cab_time >= allowed_from:
            continue  # 21:00 - 23:59 allowed

        raw = bill.raw_bill or {}
        if cab_time < night_until:
            reason_note = raw.get("business_reason") or raw.get("night_reason")
            if isinstance(reason_note, str) and reason_note.strip():
                continue
            needs_info.append(
                {
                    "bill_id": bill.bill_id,
                    "trip_time": cab_time.strftime("%H:%M"),
                    "reason": f"early-morning cab ride at {cab_time.strftime('%H:%M')} needs a business reason",
                }
            )
        else:
            rejected.append(
                {
                    "bill_id": bill.bill_id,
                    "trip_time": cab_time.strftime("%H:%M"),
                }
            )

    if rejected:
        first = rejected[0]
        return RuleFinding(
            rule_no="R4",
            rule_description=_rule_description("R4", policy, context),
            status="reject",
            message=f"daytime non-airport cab ride at {first['trip_time']} is not reimbursable",
            bill_ids=tuple(r["bill_id"] for r in rejected),
            evidence={"rejected": rejected, "needs_more_info": needs_info},
        )
    if needs_info:
        return RuleFinding(
            rule_no="R4",
            rule_description=_rule_description("R4", policy, context),
            status="needs_more_info",
            message=needs_info[0]["reason"],
            bill_ids=tuple(n["bill_id"] for n in needs_info),
            evidence={"needs_more_info": needs_info},
        )
    return RuleFinding(
        rule_no="R4",
        rule_description=_rule_description("R4", policy, context),
        status="pass",
        message="all cab rides meet timing or airport criteria",
    )


def _evaluate_r5(claim: ClaimData, policy: Policy, context: RuleContext) -> RuleFinding:
    hotel_bills = [
        b
        for b in claim.bills
        if (b.category or "").strip().lower() == "hotel" and b.amount is not None
    ]
    if not hotel_bills:
        return RuleFinding(
            rule_no="R5",
            rule_description=_rule_description("R5", policy, context),
            status="pass",
            message="no hotel bills in claim",
        )

    limit = Decimal(str(policy.params["hotel_approval_threshold"]))
    missing_approval: list[dict[str, Any]] = []
    denied_approval: list[dict[str, Any]] = []

    for bill in hotel_bills:
        raw = bill.raw_bill or {}
        per_night = _to_decimal(raw.get("per_night_amount") or raw.get("rate_per_night"))
        nights_val = (
            Decimal(str(bill.nights))
            if bill.nights and bill.nights > 0
            else _to_decimal(raw.get("nights") or raw.get("num_nights") or raw.get("stay_nights"))
        )
        if per_night is None or per_night <= 0:
            if nights_val is not None and nights_val > 0:
                per_night = _quantize_money(bill.amount / nights_val)
            else:
                per_night = _quantize_money(bill.amount)

        if per_night > limit:
            state = _approval_state(
                bill,
                ("prior_approval",),
                ("prior_approval_id", "approval_ref", "hotel_approval_id"),
            )
            entry = {
                "bill_id": bill.bill_id,
                "per_night_rate": f"{per_night:.2f}",
                "threshold": f"{limit:.2f}",
                "state": state,
            }
            if state == "denied":
                denied_approval.append(entry)
            elif state == "missing":
                missing_approval.append(entry)

    if denied_approval:
        first = denied_approval[0]
        return RuleFinding(
            rule_no="R5",
            rule_description=_rule_description("R5", policy, context),
            status="reject",
            message=f"hotel tariff INR {first['per_night_rate']}/night exceeds INR {limit} and prior approval was denied",
            bill_ids=tuple(d["bill_id"] for d in denied_approval),
            evidence={"denied": denied_approval},
        )
    if missing_approval:
        first = missing_approval[0]
        return RuleFinding(
            rule_no="R5",
            rule_description=_rule_description("R5", policy, context),
            status="needs_more_info",
            message=f"hotel tariff INR {first['per_night_rate']}/night exceeds INR {limit} without prior approval reference",
            bill_ids=tuple(m["bill_id"] for m in missing_approval),
            evidence={"missing_approval": missing_approval},
        )
    return RuleFinding(
        rule_no="R5",
        rule_description=_rule_description("R5", policy, context),
        status="pass",
        message="all hotel bills are within threshold or have prior approval",
    )


def _evaluate_r12(claim: ClaimData, policy: Policy, context: RuleContext) -> RuleFinding:
    grade = (claim.grade or "").strip().upper()
    limits = policy.params["single_bill_limit_by_grade"]
    if grade not in limits:
        return RuleFinding(
            rule_no="R12",
            rule_description=_rule_description("R12", policy, context),
            status="pass",
            message="grade unavailable for single-bill limit check",
        )
    limit = Decimal(str(limits[grade]))
    missing: list[dict[str, Any]] = []
    denied: list[dict[str, Any]] = []

    for bill in claim.bills:
        if bill.amount is None or bill.amount <= limit:
            continue
        state = _approval_state(
            bill,
            ("manager_approval",),
            ("manager_approval_id", "manager_approved_by", "approval_ref", "approval_id"),
        )
        entry = {
            "bill_id": bill.bill_id,
            "grade": grade,
            "amount": f"{_quantize_money(bill.amount):.2f}",
            "limit": f"{limit:.2f}",
            "state": state,
        }
        if state == "denied":
            denied.append(entry)
        elif state == "missing":
            missing.append(entry)

    if denied:
        first = denied[0]
        return RuleFinding(
            rule_no="R12",
            rule_description=_rule_description("R12", policy, context),
            status="reject",
            message=f"bill INR {first['amount']} exceeds {grade} limit INR {limit} and manager approval was denied",
            bill_ids=tuple(d["bill_id"] for d in denied),
            evidence={"denied": denied},
        )
    if missing:
        first = missing[0]
        return RuleFinding(
            rule_no="R12",
            rule_description=_rule_description("R12", policy, context),
            status="needs_more_info",
            message=f"single bill INR {first['amount']} exceeds {grade} limit INR {limit} without manager approval",
            bill_ids=tuple(m["bill_id"] for m in missing),
            evidence={"missing_approval": missing},
        )
    return RuleFinding(
        rule_no="R12",
        rule_description=_rule_description("R12", policy, context),
        status="pass",
        message=f"all bills are within {grade} limit (INR {limit}) or approved",
    )


def _evaluate_r14(claim: ClaimData, policy: Policy, context: RuleContext) -> RuleFinding:
    threshold = Decimal(str(policy.params["meal_itemised_threshold"]))
    flagged = [
        b.bill_id
        for b in claim.bills
        if (b.category or "").strip().lower() == "meal"
        and b.amount is not None
        and b.amount > threshold
        and not _is_itemised(b)
    ]
    if flagged:
        return RuleFinding(
            rule_no="R14",
            rule_description=_rule_description("R14", policy, context),
            status="needs_more_info",
            message=f"meal bill above INR {threshold} must be itemised",
            bill_ids=tuple(flagged),
        )
    return RuleFinding(
        rule_no="R14",
        rule_description=_rule_description("R14", policy, context),
        status="pass",
        message="meal itemisation check passed",
    )


def _evaluate_r13(claim: ClaimData, policy: Policy, context: RuleContext) -> RuleFinding:
    flagged = []
    for bill in claim.bills:
        if bill.bill_date and bill.bill_date.weekday() in (5, 6):
            raw = bill.raw_bill or {}
            note = raw.get("manager_note") or raw.get("weekend_note") or bill.approval_ref
            if not (isinstance(note, str) and note.strip()):
                flagged.append(bill.bill_id)
    if flagged:
        return RuleFinding(
            rule_no="R13",
            rule_description=_rule_description("R13", policy, context),
            status="needs_more_info",
            message="weekend bill requires a manager note explaining business purpose",
            bill_ids=tuple(flagged),
        )
    return RuleFinding(
        rule_no="R13",
        rule_description=_rule_description("R13", policy, context),
        status="pass",
        message="weekend claim note check passed",
    )


def _evaluate_r15(claim: ClaimData, policy: Policy, context: RuleContext) -> RuleFinding:
    max_nights = int(policy.params["hotel_max_nights_without_approval"])
    flagged = []
    for bill in claim.bills:
        if (bill.category or "").strip().lower() != "hotel":
            continue
        raw = bill.raw_bill or {}
        nights = bill.nights or raw.get("nights") or 1
        if int(nights) > max_nights:
            state = _approval_state(bill, ("prior_approval",), ("prior_approval_id", "approval_ref"))
            if state == "missing":
                flagged.append(bill.bill_id)
    if flagged:
        return RuleFinding(
            rule_no="R15",
            rule_description=_rule_description("R15", policy, context),
            status="needs_more_info",
            message=f"hotel stay exceeding {max_nights} nights requires prior approval",
            bill_ids=tuple(flagged),
        )
    return RuleFinding(
        rule_no="R15",
        rule_description=_rule_description("R15", policy, context),
        status="pass",
        message="hotel duration check passed",
    )


def _evaluate_r6(claim: ClaimData, policy: Policy, context: RuleContext) -> RuleFinding:
    train_bills = [
        b for b in claim.bills if (b.category or "").strip().lower() == "train"
    ]
    if not train_bills:
        return RuleFinding(
            rule_no="R6",
            rule_description=_rule_description("R6", policy, context),
            status="pass",
            message="no train bills in claim",
        )

    grade = (claim.grade or "").strip().upper()
    if grade not in policy.params["train_class_by_grade"]:
        return RuleFinding(
            rule_no="R6",
            rule_description=_rule_description("R6", policy, context),
            status="pass",
            message="grade unavailable for train class check",
        )

    known_classes = set(policy.params["train_class_factor"].keys())
    missing_bills: list[dict[str, Any]] = []
    partial_bills: list[dict[str, Any]] = []

    for bill in train_bills:
        tclass, was_provided = _normalize_train_class(bill)
        if not was_provided or tclass not in known_classes:
            missing_bills.append(
                {
                    "bill_id": bill.bill_id,
                    "provided": tclass,
                    "reason": "train travel class could not be read from ticket",
                }
            )
            continue

        raw = bill.raw_bill or {}
        dist = bill.distance_km
        if dist is None and raw.get("distance_km") is not None:
            try:
                dist = int(raw["distance_km"])
            except (TypeError, ValueError):
                dist = None

        amt = float(bill.amount or 0)
        payable, is_partial = policy.train_payable(grade, tclass, amt, dist)
        if is_partial:
            partial_bills.append(
                {
                    "bill_id": bill.bill_id,
                    "grade": grade,
                    "travelled_class": tclass,
                    "allowed_classes": policy.params["train_class_by_grade"][grade],
                    "ticket_amount": f"{amt:.2f}",
                    "payable_amount": f"{payable:.2f}",
                    "distance_km": dist,
                }
            )

    if missing_bills:
        return RuleFinding(
            rule_no="R6",
            rule_description=_rule_description("R6", policy, context),
            status="needs_more_info",
            message=missing_bills[0]["reason"],
            bill_ids=tuple(m["bill_id"] for m in missing_bills),
            evidence={"missing": missing_bills},
        )
    if partial_bills:
        first = partial_bills[0]
        return RuleFinding(
            rule_no="R6",
            rule_description=_rule_description("R6", policy, context),
            status="approve_partial",
            message=(
                f"train class {first['travelled_class']} for {first['grade']} capped at "
                f"INR {first['payable_amount']} of INR {first['ticket_amount']}"
            ),
            bill_ids=tuple(p["bill_id"] for p in partial_bills),
            evidence={"partial_adjustments": partial_bills},
        )
    return RuleFinding(
        rule_no="R6",
        rule_description=_rule_description("R6", policy, context),
        status="pass",
        message=f"train class complies with {grade} entitlement",
    )


def _evaluate_r11(claim: ClaimData, policy: Policy, context: RuleContext) -> RuleFinding:
    not_itemised: list[dict[str, Any]] = []
    partial_excluded: list[dict[str, Any]] = []

    for bill in claim.bills:
        raw = bill.raw_bill or {}
        prohibited_found = bool(bill.has_prohibited_item)
        prohibited_amt = bill.prohibited_amount or Decimal("0.00")

        if raw.get("contains_alcohol_or_personal") is True:
            prohibited_found = True

        matched_terms: set[str] = set()
        for fkey in ("description", "notes", "item_summary", "remarks"):
            val = raw.get(fkey)
            if isinstance(val, str):
                matched_terms.update(_scan_prohibited_text(val))

        for lkey in ("line_items", "items"):
            items = raw.get(lkey)
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, str):
                        matched_terms.update(_scan_prohibited_text(item))
                    elif isinstance(item, dict):
                        item_hit = False
                        cat = str(item.get("category", "")).strip().lower()
                        if cat in {"alcohol", "personal", "minibar"} or item.get("reimbursable") is False:
                            item_hit = True
                        for k in ("description", "name", "item", "title", "notes"):
                            v = item.get(k)
                            if isinstance(v, str):
                                hits = _scan_prohibited_text(v)
                                if hits:
                                    matched_terms.update(hits)
                                    item_hit = True
                        if item_hit:
                            prohibited_found = True
                            amt = _to_decimal(
                                item.get("amount") if "amount" in item else item.get("total")
                            )
                            if amt is not None and amt > 0 and bill.prohibited_amount is None:
                                prohibited_amt += amt

        if matched_terms:
            prohibited_found = True

        if not prohibited_found:
            continue

        if not _is_itemised(bill):
            not_itemised.append(
                {
                    "bill_id": bill.bill_id,
                    "terms": sorted(matched_terms),
                    "reason": "bill mentions alcohol or personal items and is not itemised",
                }
            )
        else:
            total_amt = bill.amount or Decimal("0.00")
            allowed_amt = max(Decimal("0.00"), _quantize_money(total_amt - prohibited_amt))
            partial_excluded.append(
                {
                    "bill_id": bill.bill_id,
                    "prohibited_amount": f"{_quantize_money(prohibited_amt):.2f}",
                    "allowed_amount": f"{allowed_amt:.2f}",
                }
            )

    if not_itemised:
        return RuleFinding(
            rule_no="R11",
            rule_description=_rule_description("R11", policy, context),
            status="needs_more_info",
            message=not_itemised[0]["reason"],
            bill_ids=tuple(n["bill_id"] for n in not_itemised),
            evidence={"not_itemised": not_itemised, "partial_excluded": partial_excluded},
        )
    if partial_excluded:
        first = partial_excluded[0]
        return RuleFinding(
            rule_no="R11",
            rule_description=_rule_description("R11", policy, context),
            status="approve_partial",
            message=(
                f"excluded INR {first['prohibited_amount']} for prohibited items; "
                f"payable INR {first['allowed_amount']}"
            ),
            bill_ids=tuple(p["bill_id"] for p in partial_excluded),
            evidence={
                "partial_excluded": partial_excluded,
                "per_bill_prohibited": {
                    p["bill_id"]: p["prohibited_amount"] for p in partial_excluded
                },
            },
        )
    return RuleFinding(
        rule_no="R11",
        rule_description=_rule_description("R11", policy, context),
        status="pass",
        message="no prohibited alcohol or personal items detected",
    )


def _evaluate_r3(
    claim: ClaimData, policy: Policy, context: RuleContext
) -> tuple[RuleFinding, dict[str, str]]:
    cap = Decimal(str(policy.params["meal_daily_cap"]))
    claim_meal_by_date: dict[date, Decimal] = defaultdict(lambda: Decimal("0.00"))
    bills_by_date: dict[date, list[str]] = defaultdict(list)

    for bill in claim.bills:
        if (bill.category or "").strip().lower() == "meal" and bill.bill_date and bill.amount:
            claim_meal_by_date[bill.bill_date] += bill.amount
            bills_by_date[bill.bill_date].append(bill.bill_id)

    daily_totals: dict[str, str] = {}
    exceeded: list[dict[str, Any]] = []
    affected_bills: list[str] = []

    for bill_date, claim_total in sorted(claim_meal_by_date.items()):
        prior = context.existing_meal_totals_by_date.get(bill_date, Decimal("0.00"))
        combined = _quantize_money(prior + claim_total)
        daily_totals[bill_date.isoformat()] = f"{combined:.2f}"
        if combined > cap:
            exceeded.append(
                {
                    "bill_date": bill_date.isoformat(),
                    "prior_stored_meals": f"{_quantize_money(prior):.2f}",
                    "claim_meals": f"{_quantize_money(claim_total):.2f}",
                    "combined_daily_total": f"{combined:.2f}",
                    "cap": f"{_quantize_money(cap):.2f}",
                }
            )
            affected_bills.extend(bills_by_date[bill_date])

    if exceeded:
        first = exceeded[0]
        return (
            RuleFinding(
                rule_no="R3",
                rule_description=_rule_description("R3", policy, context),
                status="approve_partial",
                message=(
                    f"daily meals on {first['bill_date']} total INR {first['combined_daily_total']}, "
                    f"capped at INR {int(cap)}"
                ),
                bill_ids=tuple(dict.fromkeys(affected_bills)),
                evidence={"exceeded": exceeded, "daily_meal_totals": daily_totals},
            ),
            daily_totals,
        )

    return (
        RuleFinding(
            rule_no="R3",
            rule_description=_rule_description("R3", policy, context),
            status="pass",
            message=f"daily employee meal totals are within INR {int(cap)} cap",
            evidence={"daily_meal_totals": daily_totals},
        ),
        daily_totals,
    )


def bill_record_to_bill_data(bill_id: str, record: BillRecord) -> BillData:
    """Convert Member 2's BillRecord into the rule engine's normalized BillData."""
    return BillData(
        bill_id=bill_id,
        vendor=record.vendor,
        bill_number=record.bill_number,
        bill_date=record.bill_date,
        amount=(
            _quantize_money(Decimal(str(record.amount)))
            if record.amount is not None
            else None
        ),
        category=record.category,
        gst_number=record.gst_number,
        raw_bill={
            "source": record.source,
            "manager_note": record.manager_note,
            "business_reason": record.business_reason,
        },
        bill_time=record.bill_time,
        gst_valid=record.gst_valid,
        gst_amount=Decimal(str(record.gst_amount or 0.0)),
        airport_trip=record.airport_trip,
        itemised=record.itemised,
        has_prohibited_item=record.has_prohibited_item,
        prohibited_amount=Decimal(str(record.prohibited_amount or 0.0)),
        approval_ref=record.approval_ref,
        train_class=record.train_class,
        nights=record.nights,
        distance_km=record.distance_km,
        arithmetic_ok=record.arithmetic_ok,
        missing_fields=tuple(record.missing or ()),
    )


def _compute_reimbursement(
    claim: ClaimData,
    decision: DecisionOutcome,
    primary_rule_no: str,
    findings: list[RuleFinding],
    policy: Policy,
    context: RuleContext,
) -> tuple[Decimal, Decimal, Decimal, tuple[BillReimbursement, ...]]:
    """Compute claimed, reimbursable, and deducted amounts per bill and for the claim."""
    findings_by_rule = {f.rule_no: f for f in findings}
    r6_adjustments: dict[str, dict[str, Any]] = {}
    if "R6" in findings_by_rule:
        for entry in findings_by_rule["R6"].evidence.get("partial_adjustments", []):
            r6_adjustments[entry["bill_id"]] = entry

    r11_prohibited: dict[str, Decimal] = {}
    if "R11" in findings_by_rule:
        for bid, amt_str in findings_by_rule["R11"].evidence.get(
            "per_bill_prohibited", {}
        ).items():
            r11_prohibited[bid] = _quantize_money(Decimal(str(amt_str)))

    meal_cap = Decimal(str(policy.params["meal_daily_cap"]))
    r3_active = _is_active("R3", policy, context)
    r6_active = _is_active("R6", policy, context)
    r11_active = _is_active("R11", policy, context)
    remaining_meal_cap: dict[date, Decimal] = {}

    bill_items: list[BillReimbursement] = []
    claimed_total = Decimal("0.00")
    payable_total = Decimal("0.00")

    for bill in claim.bills:
        claimed = (
            _quantize_money(bill.amount)
            if bill.amount is not None and bill.amount > 0
            else Decimal("0.00")
        )
        claimed_total += claimed

        if decision != "approve":
            bill_items.append(
                BillReimbursement(
                    bill_id=bill.bill_id,
                    category=bill.category,
                    claimed_amount=claimed,
                    payable_amount=Decimal("0.00"),
                    deducted_amount=claimed,
                    adjustments=(f"claim {decision} under {primary_rule_no}",),
                )
            )
            continue

        payable = claimed
        adjustments: list[str] = []

        if r6_active and bill.bill_id in r6_adjustments:
            entry = r6_adjustments[bill.bill_id]
            payable = _quantize_money(Decimal(str(entry["payable_amount"])))
            adjustments.append(
                f"R6 train class {entry['travelled_class']} share for {entry['grade']}"
            )

        if r11_active and bill.bill_id in r11_prohibited:
            prohibited_amt = r11_prohibited[bill.bill_id]
            if prohibited_amt > 0:
                payable = max(Decimal("0.00"), _quantize_money(payable - prohibited_amt))
                adjustments.append(f"R11 excluded prohibited INR {prohibited_amt:.2f}")

        if (
            r3_active
            and (bill.category or "").strip().lower() == "meal"
            and bill.bill_date is not None
        ):
            if bill.bill_date not in remaining_meal_cap:
                prior = context.existing_meal_totals_by_date.get(
                    bill.bill_date, Decimal("0.00")
                )
                remaining_meal_cap[bill.bill_date] = max(
                    Decimal("0.00"), _quantize_money(meal_cap - prior)
                )
            avail = remaining_meal_cap[bill.bill_date]
            if payable > avail:
                adjustments.append(
                    f"R3 daily meal cap INR {int(meal_cap)} ({bill.bill_date.isoformat()})"
                )
                payable = avail
            remaining_meal_cap[bill.bill_date] = max(
                Decimal("0.00"), _quantize_money(avail - payable)
            )

        payable = _quantize_money(payable)
        deducted = _quantize_money(claimed - payable)
        payable_total += payable
        bill_items.append(
            BillReimbursement(
                bill_id=bill.bill_id,
                category=bill.category,
                claimed_amount=claimed,
                payable_amount=payable,
                deducted_amount=deducted,
                adjustments=tuple(adjustments),
            )
        )

    claimed_total = _quantize_money(claimed_total)
    payable_total = _quantize_money(payable_total)
    deducted_total = _quantize_money(claimed_total - payable_total)
    return claimed_total, payable_total, deducted_total, tuple(bill_items)


def evaluate_claim(claim: ClaimData, context: RuleContext | None = None) -> EvaluationResult:
    """Evaluate a claim against active rules in rules.yaml precedence order."""
    ctx = context or RuleContext()
    policy = _get_policy(ctx)
    findings: list[RuleFinding] = []
    daily_meal_totals: dict[str, str] = {}
    all_duplicates: tuple[DuplicateMatch, ...] = ctx.duplicate_matches

    evaluators = {
        "R1": lambda: _evaluate_r1(claim, policy, ctx),
        "R2": lambda: _evaluate_r2(claim, policy, ctx),
        "R9": lambda: _evaluate_r9(claim, policy, ctx),
        "R7": lambda: _evaluate_r7(claim, policy, ctx),
        "R10": lambda: _evaluate_r10(claim, policy, ctx),
        "R4": lambda: _evaluate_r4(claim, policy, ctx),
        "R5": lambda: _evaluate_r5(claim, policy, ctx),
        "R12": lambda: _evaluate_r12(claim, policy, ctx),
        "R14": lambda: _evaluate_r14(claim, policy, ctx),
        "R13": lambda: _evaluate_r13(claim, policy, ctx),
        "R15": lambda: _evaluate_r15(claim, policy, ctx),
        "R6": lambda: _evaluate_r6(claim, policy, ctx),
        "R11": lambda: _evaluate_r11(claim, policy, ctx),
    }

    for rule_no in policy.precedence:
        if not _is_active(rule_no, policy, ctx):
            findings.append(
                RuleFinding(
                    rule_no=rule_no,
                    rule_description=_rule_description(rule_no, policy, ctx),
                    status="skipped",
                    message=f"rule {rule_no} is inactive",
                )
            )
            continue

        if rule_no == "R3":
            finding, daily_meal_totals = _evaluate_r3(claim, policy, ctx)
            findings.append(finding)
        elif rule_no == "R8":
            finding, all_duplicates = _evaluate_r8(claim, policy, ctx)
            findings.append(finding)
        elif rule_no in evaluators:
            findings.append(evaluators[rule_no]())

    triggered = [f for f in findings if f.status not in ("pass", "skipped")]
    if triggered:
        # First match in policy.precedence wins!
        primary = triggered[0]
        primary_rule_no = primary.rule_no
        detail = primary.message
        if primary.status == "approve_partial":
            decision: DecisionOutcome = "approve"
            partial_approval = True
        elif primary.status == "reject":
            decision = "reject"
            partial_approval = False
        else:
            decision = "needs_more_info"
            partial_approval = False
        reason = template_reason(decision, policy.rule(primary_rule_no), detail)
    else:
        decision = "approve"
        primary_rule_no = "R0"
        partial_approval = False
        detail = ""
        reason = template_reason(decision, policy.rule("R0"), detail)
        findings.append(
            RuleFinding(
                rule_no="R0",
                rule_description=_rule_description("R0", policy, ctx),
                status="pass",
                message=reason,
            )
        )

    claimed_amt, payable_amt, deducted_amt, bill_reimb = _compute_reimbursement(
        claim, decision, primary_rule_no, findings, policy, ctx
    )

    return EvaluationResult(
        claim_id=claim.claim_id,
        decision=decision,
        primary_rule_no=primary_rule_no,
        reason=reason,
        detail=detail,
        partial_approval=partial_approval,
        violations=tuple(triggered),
        findings=tuple(findings),
        daily_meal_totals=daily_meal_totals,
        duplicate_matches=all_duplicates,
        claimed_amount=claimed_amt,
        reimbursable_amount=payable_amt,
        non_reimbursable_amount=deducted_amt,
        bill_reimbursements=bill_reimb,
    )
