"""Transactional application services bridging FastAPI, PostgreSQL, and the rule engine."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
import uuid

import psycopg

from app import repository
from app.db import get_connection
from app.extraction.llm_extractor import extract_bill
from app.extraction.regex_extractor import extract_regex
from app.rag.reason import make_reason
from app.rule_engine import (
    BillData,
    ClaimData,
    DuplicateMatch,
    EvaluationResult,
    RuleContext,
    bill_record_to_bill_data,
    evaluate_claim,
)
from app.schemas import (
    AnalyticsSummaryOut,
    AuditLogOut,
    BatchEvaluateItem,
    BatchEvaluateRequest,
    BatchEvaluateResponse,
    BillInput,
    BillOut,
    BillPatchRequest,
    BillReimbursementOut,
    ClaimDetailOut,
    ClaimEvaluationResponse,
    ClaimListResponse,
    ClaimSubmissionRequest,
    ClaimSummaryOut,
    DecisionRecordOut,
    DuplicateMatchOut,
    HistoryRecordOut,
    MealCapViolationOut,
    RawClaimTextRequest,
    RuleFindingOut,
    RuleOut,
    RuleUpdateRequest,
)


class AppError(Exception):
    """Base application domain exception."""


class ClaimNotFoundError(AppError):
    """Raised when a requested claim ID does not exist."""


class ClaimAlreadyExistsError(AppError):
    """Raised when attempting to create a claim with an existing ID."""


class BillNotFoundError(AppError):
    """Raised when a requested bill ID does not exist for a claim."""


class RuleNotFoundError(AppError):
    """Raised when a requested policy rule number does not exist."""


class InvalidRuleOperationError(AppError):
    """Raised when an invalid update is attempted on a policy rule."""


def _build_rule_context_inputs(
    conn: psycopg.Connection,
) -> tuple[frozenset[str], dict[str, str]]:
    rules = repository.fetch_policy_rules(conn)
    active = frozenset(r["rule_no"] for r in rules if r["active"])
    descriptions = {r["rule_no"]: r["description"] for r in rules}
    return active, descriptions


def _bill_input_to_data(bill: BillInput) -> BillData:
    bill_id = (bill.bill_id or f"BILL-{uuid.uuid4().hex[:8].upper()}").strip()
    raw = bill.merged_raw_bill()
    prohibited_raw = raw.get("prohibited_amount")
    gst_raw = raw.get("gst_amount")
    return BillData(
        bill_id=bill_id,
        vendor=bill.vendor,
        bill_number=bill.bill_number,
        bill_date=bill.bill_date,
        amount=Decimal(str(bill.amount)),
        category=bill.category,
        gst_number=bill.gst_number,
        raw_bill=raw,
        gst_amount=Decimal(str(gst_raw)) if gst_raw is not None else Decimal("0.00"),
        itemised=raw.get("itemised") if isinstance(raw.get("itemised"), bool) else None,
        approval_ref=raw.get("approval_ref"),
        distance_km=raw.get("distance_km"),
        nights=raw.get("nights"),
        prohibited_amount=(
            Decimal(str(prohibited_raw)) if prohibited_raw is not None else None
        ),
    )


def _row_to_bill_data(row: dict[str, Any]) -> BillData:
    raw = dict(row.get("raw_bill") or {})
    prohibited_raw = raw.get("prohibited_amount")
    gst_raw = raw.get("gst_amount")
    return BillData(
        bill_id=row["bill_id"],
        vendor=row["vendor"],
        bill_number=row["bill_number"],
        bill_date=row["bill_date"],
        amount=Decimal(str(row["amount"])),
        category=row["category"],
        gst_number=row.get("gst_number"),
        raw_bill=raw,
        bill_time=raw.get("bill_time"),
        gst_valid=raw.get("gst_valid") if isinstance(raw.get("gst_valid"), bool) else None,
        gst_amount=Decimal(str(gst_raw)) if gst_raw is not None else Decimal("0.00"),
        airport_trip=raw.get("airport_trip")
        if isinstance(raw.get("airport_trip"), bool)
        else None,
        itemised=raw.get("itemised") if isinstance(raw.get("itemised"), bool) else None,
        has_prohibited_item=raw.get("has_prohibited_item")
        if isinstance(raw.get("has_prohibited_item"), bool)
        else None,
        prohibited_amount=(
            Decimal(str(prohibited_raw)) if prohibited_raw is not None else None
        ),
        approval_ref=raw.get("approval_ref"),
        train_class=raw.get("train_class"),
        nights=raw.get("nights"),
        distance_km=raw.get("distance_km"),
        arithmetic_ok=raw.get("arithmetic_ok")
        if isinstance(raw.get("arithmetic_ok"), bool)
        else None,
        missing_fields=tuple(raw.get("missing") or ()),
    )


def _evaluation_details_payload(result: EvaluationResult, source_action: str) -> dict[str, Any]:
    return {
        "source_action": source_action,
        "decision": result.decision,
        "partial_approval": result.partial_approval,
        "primary_rule_no": result.primary_rule_no,
        "reason": result.reason,
        "claimed_amount": f"{result.claimed_amount:.2f}",
        "reimbursable_amount": f"{result.reimbursable_amount:.2f}",
        "non_reimbursable_amount": f"{result.non_reimbursable_amount:.2f}",
        "bill_reimbursements": [
            {
                "bill_id": br.bill_id,
                "category": br.category,
                "claimed_amount": f"{br.claimed_amount:.2f}",
                "payable_amount": f"{br.payable_amount:.2f}",
                "deducted_amount": f"{br.deducted_amount:.2f}",
                "adjustments": list(br.adjustments),
            }
            for br in result.bill_reimbursements
        ],
        "daily_meal_totals": result.daily_meal_totals,
        "duplicate_matches": [
            {
                "bill_id": m.bill_id,
                "source": m.source,
                "matched_id": m.matched_id,
                "vendor": m.vendor,
                "bill_number": m.bill_number,
                "bill_date": m.bill_date.isoformat() if m.bill_date else None,
                "amount": str(m.amount) if m.amount is not None else None,
            }
            for m in result.duplicate_matches
        ],
        "violations": [
            {
                "rule_no": f.rule_no,
                "status": f.status,
                "message": f.message,
                "bill_ids": list(f.bill_ids),
                "evidence": f.evidence,
            }
            for f in result.violations
        ],
        "findings_summary": {f.rule_no: f.status for f in result.findings},
    }


def _dedupe_duplicate_matches(matches: list[DuplicateMatch]) -> tuple[DuplicateMatch, ...]:
    seen: set[tuple[str, str, str | None]] = set()
    unique: list[DuplicateMatch] = []
    for m in matches:
        key = (m.bill_id, m.source, m.matched_id)
        if key not in seen:
            seen.add(key)
            unique.append(m)
    return tuple(unique)


def _build_evaluation_response(
    claim: ClaimData,
    bills_out: list[BillOut],
    result: EvaluationResult,
    dry_run: bool,
    decision_row: dict[str, Any] | None,
    audit_rows: list[dict[str, Any]],
) -> ClaimEvaluationResponse:
    return ClaimEvaluationResponse(
        claim_id=claim.claim_id,
        employee_id=claim.employee_id,
        grade=claim.grade,
        trip_purpose=claim.trip_purpose,
        travel_start=claim.travel_start,
        travel_end=claim.travel_end,
        submitted_at=claim.submitted_at,
        dry_run=dry_run,
        decision=result.decision,
        partial_approval=result.partial_approval,
        primary_rule_no=result.primary_rule_no,
        reason=result.reason,
        claimed_amount=result.claimed_amount,
        reimbursable_amount=result.reimbursable_amount,
        non_reimbursable_amount=result.non_reimbursable_amount,
        bill_reimbursements=[
            BillReimbursementOut(
                bill_id=br.bill_id,
                category=br.category,
                claimed_amount=br.claimed_amount,
                payable_amount=br.payable_amount,
                deducted_amount=br.deducted_amount,
                adjustments=list(br.adjustments),
            )
            for br in result.bill_reimbursements
        ],
        bills=bills_out,
        violations=[
            RuleFindingOut(
                rule_no=f.rule_no,
                rule_description=f.rule_description,
                status=f.status,
                message=f.message,
                bill_ids=list(f.bill_ids),
                evidence=f.evidence,
            )
            for f in result.violations
        ],
        findings=[
            RuleFindingOut(
                rule_no=f.rule_no,
                rule_description=f.rule_description,
                status=f.status,
                message=f.message,
                bill_ids=list(f.bill_ids),
                evidence=f.evidence,
            )
            for f in result.findings
        ],
        daily_meal_totals=result.daily_meal_totals,
        duplicate_matches=[
            DuplicateMatchOut(
                bill_id=m.bill_id,
                source=m.source,
                matched_id=m.matched_id,
                vendor=m.vendor,
                bill_number=m.bill_number,
                bill_date=m.bill_date,
                amount=m.amount,
            )
            for m in result.duplicate_matches
        ],
        decision_record=DecisionRecordOut(**decision_row) if decision_row else None,
        audit_entries=[AuditLogOut(**row) for row in audit_rows],
    )


def _evaluate_loaded_claim_in_tx(
    conn: psycopg.Connection,
    claim_row: dict[str, Any],
    bill_rows: list[dict[str, Any]],
    action_label: str,
    extra_duplicates: list[DuplicateMatch] | None = None,
    prior_audits: list[dict[str, Any]] | None = None,
) -> ClaimEvaluationResponse:
    claim_id = claim_row["claim_id"]
    bills_data = tuple(_row_to_bill_data(row) for row in bill_rows)
    claim_data = ClaimData(
        claim_id=claim_id,
        employee_id=claim_row["employee_id"],
        grade=claim_row["grade"],
        trip_purpose=claim_row["trip_purpose"],
        travel_start=claim_row["travel_start"],
        travel_end=claim_row["travel_end"],
        submitted_at=claim_row["submitted_at"],
        bills=bills_data,
    )

    active_rules, descriptions = _build_rule_context_inputs(conn)
    db_duplicates = repository.find_bill_duplicates(
        conn, bills_data, exclude_claim_id=claim_id
    )
    db_duplicates.extend(repository.fetch_logged_duplicate_conflicts(conn, claim_id))
    if extra_duplicates:
        db_duplicates.extend(extra_duplicates)

    meal_dates = [
        b.bill_date for b in bills_data if b.category == "meal" and b.bill_date is not None
    ]
    existing_meals = repository.fetch_existing_meal_totals(
        conn, claim_data.employee_id, meal_dates, exclude_claim_id=claim_id
    )

    context = RuleContext(
        existing_meal_totals_by_date=existing_meals,
        duplicate_matches=_dedupe_duplicate_matches(db_duplicates),
        active_rules=active_rules,
        rule_descriptions=descriptions,
    )
    result = evaluate_claim(claim_data, context)

    decision_row = repository.insert_decision(
        conn, claim_id, result.decision, result.primary_rule_no, result.reason
    )
    eval_audit = repository.insert_audit_log(
        conn,
        claim_id,
        action_label,
        _evaluation_details_payload(result, action_label),
    )

    bills_out = [BillOut(**row, persisted=True) for row in bill_rows]
    audit_rows = list(prior_audits or []) + [eval_audit]
    return _build_evaluation_response(
        claim=claim_data,
        bills_out=bills_out,
        result=result,
        dry_run=False,
        decision_row=decision_row,
        audit_rows=audit_rows,
    )


def submit_and_evaluate_claim(
    payload: ClaimSubmissionRequest,
    dry_run: bool = False,
) -> ClaimEvaluationResponse:
    """Submit a new claim, handle duplicate conflicts via savepoints, evaluate, and log."""
    claim_id = (payload.claim_id or f"CLM-{uuid.uuid4().hex[:8].upper()}").strip()
    bills_data = tuple(_bill_input_to_data(b) for b in payload.bills)
    claim_data = ClaimData(
        claim_id=claim_id,
        employee_id=payload.employee_id.strip(),
        grade=payload.grade,
        trip_purpose=payload.trip_purpose,
        travel_start=payload.travel_start,
        travel_end=payload.travel_end,
        submitted_at=payload.submitted_at,
        bills=bills_data,
    )

    with get_connection() as conn:
        with conn.transaction():
            active_rules, descriptions = _build_rule_context_inputs(conn)

            if not dry_run and repository.claim_exists(conn, claim_id):
                raise ClaimAlreadyExistsError(
                    f"Claim {claim_id!r} already exists. Use POST /claims/{claim_id}/evaluate to re-evaluate."
                )

            db_duplicates = repository.find_bill_duplicates(conn, bills_data)
            meal_dates: list[date] = [
                b.bill_date for b in bills_data if b.category == "meal" and b.bill_date is not None
            ]
            existing_meals = repository.fetch_existing_meal_totals(
                conn, claim_data.employee_id, meal_dates
            )

            audit_rows: list[dict[str, Any]] = []
            bills_out: list[BillOut] = []

            if dry_run:
                for b in bills_data:
                    bills_out.append(
                        BillOut(
                            bill_id=b.bill_id,
                            claim_id=claim_id,
                            vendor=b.vendor,
                            bill_number=b.bill_number,
                            bill_date=b.bill_date,
                            amount=b.amount,
                            category=b.category,
                            gst_number=b.gst_number,
                            raw_bill=b.raw_bill,
                            persisted=False,
                        )
                    )
                context = RuleContext(
                    existing_meal_totals_by_date=existing_meals,
                    duplicate_matches=_dedupe_duplicate_matches(db_duplicates),
                    active_rules=active_rules,
                    rule_descriptions=descriptions,
                )
                result = evaluate_claim(claim_data, context)
                return _build_evaluation_response(
                    claim=claim_data,
                    bills_out=bills_out,
                    result=result,
                    dry_run=True,
                    decision_row=None,
                    audit_rows=[],
                )

            repository.ensure_employee(conn, claim_data.employee_id, claim_data.grade)
            repository.insert_claim(conn, claim_data)
            audit_rows.append(
                repository.insert_audit_log(
                    conn,
                    claim_id,
                    "claim_submitted",
                    {
                        "employee_id": claim_data.employee_id,
                        "grade": claim_data.grade,
                        "bill_count": len(bills_data),
                        "travel_start": claim_data.travel_start.isoformat()
                        if claim_data.travel_start
                        else None,
                        "travel_end": claim_data.travel_end.isoformat()
                        if claim_data.travel_end
                        else None,
                        "submitted_at": claim_data.submitted_at.isoformat()
                        if claim_data.submitted_at
                        else None,
                    },
                )
            )

            pre_dup_bill_ids = {m.bill_id for m in db_duplicates if m.source == "bills_table"}
            for b in bills_data:
                inserted_row, savepoint_dup = repository.insert_bill_with_savepoint(
                    conn, claim_id, b
                )
                if savepoint_dup is not None:
                    if b.bill_id not in pre_dup_bill_ids:
                        db_duplicates.append(savepoint_dup)
                    audit_rows.append(
                        repository.insert_audit_log(
                            conn,
                            claim_id,
                            "bill_duplicate_conflict",
                            {
                                "bill_id": b.bill_id,
                                "vendor": b.vendor,
                                "bill_number": b.bill_number,
                                "bill_date": b.bill_date.isoformat() if b.bill_date else None,
                                "amount": str(b.amount) if b.amount is not None else None,
                                "matched_id": savepoint_dup.matched_id,
                                "constraint": "uq_bills_duplicate_key",
                            },
                        )
                    )
                    bills_out.append(
                        BillOut(
                            bill_id=b.bill_id,
                            claim_id=claim_id,
                            vendor=b.vendor,
                            bill_number=b.bill_number,
                            bill_date=b.bill_date,
                            amount=b.amount,
                            category=b.category,
                            gst_number=b.gst_number,
                            raw_bill=b.raw_bill,
                            persisted=False,
                        )
                    )
                else:
                    bills_out.append(BillOut(**inserted_row, persisted=True))

            context = RuleContext(
                existing_meal_totals_by_date=existing_meals,
                duplicate_matches=_dedupe_duplicate_matches(db_duplicates),
                active_rules=active_rules,
                rule_descriptions=descriptions,
            )
            result = evaluate_claim(claim_data, context)

            decision_row = repository.insert_decision(
                conn, claim_id, result.decision, result.primary_rule_no, result.reason
            )
            audit_rows.append(
                repository.insert_audit_log(
                    conn,
                    claim_id,
                    "claim_evaluated",
                    _evaluation_details_payload(result, "claim_evaluated"),
                )
            )

            return _build_evaluation_response(
                claim=claim_data,
                bills_out=bills_out,
                result=result,
                dry_run=False,
                decision_row=decision_row,
                audit_rows=audit_rows,
            )


def extract_and_evaluate_text_claim(
    payload: RawClaimTextRequest,
    dry_run: bool = False,
) -> ClaimEvaluationResponse:
    """Extract raw receipt text via Member 2 extractors, evaluate, and persist atomically."""
    claim_id = (payload.claim_id or f"CLM-{uuid.uuid4().hex[:8].upper()}").strip()
    extractor = extract_bill if payload.use_llm else extract_regex

    extracted_bills: list[BillData] = []
    for item in payload.bills:
        bill_id = (item.bill_id or f"BILL-{uuid.uuid4().hex[:8].upper()}").strip()
        record = extractor(item.text)
        bd = bill_record_to_bill_data(bill_id, record)
        raw_payload = record.model_dump(mode="json")
        raw_payload["raw_text"] = item.text
        extracted_bills.append(
            BillData(
                bill_id=bd.bill_id,
                vendor=bd.vendor,
                bill_number=bd.bill_number,
                bill_date=bd.bill_date,
                amount=bd.amount,
                category=bd.category,
                gst_number=bd.gst_number,
                raw_bill=raw_payload,
                bill_time=bd.bill_time,
                gst_valid=bd.gst_valid,
                gst_amount=bd.gst_amount,
                airport_trip=bd.airport_trip,
                itemised=bd.itemised,
                has_prohibited_item=bd.has_prohibited_item,
                prohibited_amount=bd.prohibited_amount,
                approval_ref=bd.approval_ref,
                train_class=bd.train_class,
                nights=bd.nights,
                distance_km=bd.distance_km,
                arithmetic_ok=bd.arithmetic_ok,
                missing_fields=bd.missing_fields,
            )
        )

    claim_data = ClaimData(
        claim_id=claim_id,
        employee_id=payload.employee_id.strip(),
        grade=payload.grade,
        trip_purpose=payload.trip_purpose,
        travel_start=payload.travel_start,
        travel_end=payload.travel_end,
        submitted_at=payload.submitted_at,
        bills=tuple(extracted_bills),
    )

    with get_connection() as conn:
        with conn.transaction():
            active_rules, descriptions = _build_rule_context_inputs(conn)
            if not dry_run and repository.claim_exists(conn, claim_id):
                raise ClaimAlreadyExistsError(
                    f"Claim {claim_id!r} already exists. Use POST /claims/{claim_id}/evaluate to re-evaluate."
                )

            db_duplicates = repository.find_bill_duplicates(conn, claim_data.bills)
            meal_dates = [
                b.bill_date
                for b in claim_data.bills
                if b.category == "meal" and b.bill_date is not None
            ]
            existing_meals = repository.fetch_existing_meal_totals(
                conn, claim_data.employee_id or "", meal_dates
            )

            audit_rows: list[dict[str, Any]] = []
            bills_out: list[BillOut] = []

            def _is_db_valid_bill(b: BillData) -> bool:
                return bool(
                    b.vendor
                    and b.bill_date is not None
                    and b.amount is not None
                    and b.amount > 0
                    and b.category in {"meal", "cab", "hotel", "train"}
                )

            if dry_run:
                for b in claim_data.bills:
                    if _is_db_valid_bill(b):
                        bills_out.append(
                            BillOut(
                                bill_id=b.bill_id,
                                claim_id=claim_id,
                                vendor=b.vendor or "UNKNOWN",
                                bill_number=b.bill_number or "UNREADABLE",
                                bill_date=b.bill_date,
                                amount=b.amount,
                                category=b.category,
                                gst_number=b.gst_number,
                                raw_bill=b.raw_bill,
                                persisted=False,
                            )
                        )
            else:
                repository.ensure_employee(
                    conn, claim_data.employee_id or "UNKNOWN", claim_data.grade or "G1"
                )
                repository.insert_claim(conn, claim_data)
                audit_rows.append(
                    repository.insert_audit_log(
                        conn,
                        claim_id,
                        "claim_submitted",
                        {
                            "employee_id": claim_data.employee_id,
                            "grade": claim_data.grade,
                            "bill_count": len(claim_data.bills),
                            "extraction_mode": "llm" if payload.use_llm else "regex",
                        },
                    )
                )
                pre_dup_ids = {
                    m.bill_id for m in db_duplicates if m.source == "bills_table"
                }
                for b in claim_data.bills:
                    if not _is_db_valid_bill(b):
                        continue
                    persist_b = BillData(
                        bill_id=b.bill_id,
                        vendor=b.vendor,
                        bill_number=b.bill_number or b.bill_id,
                        bill_date=b.bill_date,
                        amount=b.amount,
                        category=b.category,
                        gst_number=b.gst_number,
                        raw_bill=b.raw_bill,
                    )
                    inserted_row, savepoint_dup = repository.insert_bill_with_savepoint(
                        conn, claim_id, persist_b
                    )
                    if savepoint_dup is not None:
                        if b.bill_id not in pre_dup_ids:
                            db_duplicates.append(savepoint_dup)
                        audit_rows.append(
                            repository.insert_audit_log(
                                conn,
                                claim_id,
                                "bill_duplicate_conflict",
                                {
                                    "bill_id": b.bill_id,
                                    "vendor": b.vendor,
                                    "bill_number": b.bill_number,
                                    "bill_date": b.bill_date.isoformat()
                                    if b.bill_date
                                    else None,
                                    "amount": str(b.amount) if b.amount else None,
                                    "matched_id": savepoint_dup.matched_id,
                                    "constraint": "uq_bills_duplicate_key",
                                },
                            )
                        )
                        bills_out.append(
                            BillOut(
                                bill_id=b.bill_id,
                                claim_id=claim_id,
                                vendor=b.vendor or "",
                                bill_number=persist_b.bill_number or "",
                                bill_date=b.bill_date,
                                amount=b.amount,
                                category=b.category or "meal",
                                gst_number=b.gst_number,
                                raw_bill=b.raw_bill,
                                persisted=False,
                            )
                        )
                    else:
                        bills_out.append(BillOut(**inserted_row, persisted=True))

            context = RuleContext(
                existing_meal_totals_by_date=existing_meals,
                duplicate_matches=_dedupe_duplicate_matches(db_duplicates),
                active_rules=active_rules,
                rule_descriptions=descriptions,
            )
            result = evaluate_claim(claim_data, context)
            rag_reason = make_reason(
                result.decision,
                result.primary_rule_no,
                result.detail,
                use_llm=payload.use_llm,
            )
            final_result = EvaluationResult(
                claim_id=result.claim_id,
                decision=result.decision,
                primary_rule_no=result.primary_rule_no,
                reason=rag_reason,
                detail=result.detail,
                partial_approval=result.partial_approval,
                violations=result.violations,
                findings=result.findings,
                daily_meal_totals=result.daily_meal_totals,
                duplicate_matches=result.duplicate_matches,
                claimed_amount=result.claimed_amount,
                reimbursable_amount=result.reimbursable_amount,
                non_reimbursable_amount=result.non_reimbursable_amount,
                bill_reimbursements=result.bill_reimbursements,
            )

            decision_row = None
            if not dry_run:
                decision_row = repository.insert_decision(
                    conn,
                    claim_id,
                    final_result.decision,
                    final_result.primary_rule_no,
                    final_result.reason,
                )
                audit_rows.append(
                    repository.insert_audit_log(
                        conn,
                        claim_id,
                        "claim_evaluated",
                        _evaluation_details_payload(final_result, "claim_evaluated_text"),
                    )
                )

            return _build_evaluation_response(
                claim=claim_data,
                bills_out=bills_out,
                result=final_result,
                dry_run=dry_run,
                decision_row=decision_row,
                audit_rows=audit_rows,
            )


def evaluate_existing_claim(claim_id: str) -> ClaimEvaluationResponse:
    """Evaluate or re-evaluate an existing claim stored in PostgreSQL."""
    with get_connection() as conn:
        with conn.transaction():
            claim_row, bill_rows = repository.fetch_claim_and_bills(conn, claim_id)
            if claim_row is None:
                raise ClaimNotFoundError(f"Claim {claim_id!r} not found.")
            return _evaluate_loaded_claim_in_tx(
                conn, claim_row, bill_rows, action_label="claim_reevaluated"
            )


def add_bill_and_reevaluate(
    claim_id: str, bill_input: BillInput
) -> ClaimEvaluationResponse:
    """Attach a bill to an existing claim (with savepoint duplicate handling) and re-evaluate."""
    bill_data = _bill_input_to_data(bill_input)
    with get_connection() as conn:
        with conn.transaction():
            claim_row, _ = repository.fetch_claim_and_bills(conn, claim_id)
            if claim_row is None:
                raise ClaimNotFoundError(f"Claim {claim_id!r} not found.")

            audits: list[dict[str, Any]] = []
            extra_dups: list[DuplicateMatch] = []
            inserted_row, savepoint_dup = repository.insert_bill_with_savepoint(
                conn, claim_id, bill_data
            )
            if savepoint_dup is not None:
                extra_dups.append(savepoint_dup)
                audits.append(
                    repository.insert_audit_log(
                        conn,
                        claim_id,
                        "bill_duplicate_conflict",
                        {
                            "bill_id": bill_data.bill_id,
                            "vendor": bill_data.vendor,
                            "bill_number": bill_data.bill_number,
                            "matched_id": savepoint_dup.matched_id,
                            "constraint": "uq_bills_duplicate_key",
                        },
                    )
                )
            else:
                audits.append(
                    repository.insert_audit_log(
                        conn,
                        claim_id,
                        "bill_added",
                        {
                            "bill_id": inserted_row["bill_id"],
                            "vendor": inserted_row["vendor"],
                            "amount": str(inserted_row["amount"]),
                            "category": inserted_row["category"],
                        },
                    )
                )

            claim_row, updated_bills = repository.fetch_claim_and_bills(conn, claim_id)
            return _evaluate_loaded_claim_in_tx(
                conn,
                claim_row,
                updated_bills,
                action_label="claim_reevaluated",
                extra_duplicates=extra_dups,
                prior_audits=audits,
            )


def patch_bill_and_reevaluate(
    claim_id: str, bill_id: str, patch: BillPatchRequest
) -> ClaimEvaluationResponse:
    """Update a bill's JSONB metadata (e.g., approvals or cab time) and re-evaluate."""
    with get_connection() as conn:
        with conn.transaction():
            if not repository.claim_exists(conn, claim_id):
                raise ClaimNotFoundError(f"Claim {claim_id!r} not found.")

            updated = repository.update_bill_metadata(
                conn,
                claim_id,
                bill_id,
                patch.raw_bill_updates,
                gst_number=patch.gst_number,
            )
            if updated is None:
                raise BillNotFoundError(
                    f"Bill {bill_id!r} not found under claim {claim_id!r}."
                )

            audit = repository.insert_audit_log(
                conn,
                claim_id,
                "bill_metadata_updated",
                {
                    "bill_id": bill_id,
                    "updated_keys": sorted(patch.raw_bill_updates.keys()),
                    "gst_updated": patch.gst_number is not None,
                },
            )

            claim_row, bill_rows = repository.fetch_claim_and_bills(conn, claim_id)
            return _evaluate_loaded_claim_in_tx(
                conn,
                claim_row,
                bill_rows,
                action_label="claim_reevaluated",
                prior_audits=[audit],
            )


def batch_evaluate_claims(req: BatchEvaluateRequest) -> BatchEvaluateResponse:
    """Evaluate multiple existing claims in PostgreSQL."""
    with get_connection() as conn:
        if req.claim_ids:
            target_ids = list(dict.fromkeys(req.claim_ids))[: req.limit]
        else:
            rows, _ = repository.list_claims_with_latest_decision(
                conn,
                only_unevaluated=req.only_unevaluated,
                limit=req.limit,
                offset=0,
            )
            target_ids = [r["claim_id"] for r in rows]

    results: list[BatchEvaluateItem] = []
    by_decision: dict[str, int] = {"approve": 0, "reject": 0, "needs_more_info": 0}
    by_rule: dict[str, int] = {}

    for cid in target_ids:
        evaluated = evaluate_existing_claim(cid)
        by_decision[evaluated.decision] = by_decision.get(evaluated.decision, 0) + 1
        by_rule[evaluated.primary_rule_no] = by_rule.get(evaluated.primary_rule_no, 0) + 1
        results.append(
            BatchEvaluateItem(
                claim_id=evaluated.claim_id,
                decision=evaluated.decision,
                primary_rule_no=evaluated.primary_rule_no,
                reason=evaluated.reason,
            )
        )

    return BatchEvaluateResponse(
        evaluated_count=len(results),
        counts_by_decision=by_decision,
        counts_by_rule=by_rule,
        results=results,
    )


def list_rules() -> list[RuleOut]:
    with get_connection() as conn:
        rows = repository.fetch_policy_rules(conn)
        return [RuleOut(**row) for row in rows]


def update_rule(rule_no: str, payload: RuleUpdateRequest) -> RuleOut:
    if rule_no == "R0" and payload.active is False:
        raise InvalidRuleOperationError("Baseline approval rule R0 cannot be deactivated.")
    with get_connection() as conn:
        with conn.transaction():
            updated = repository.update_policy_rule(
                conn,
                rule_no=rule_no,
                active=payload.active,
                description=payload.description,
            )
            if updated is None:
                raise RuleNotFoundError(f"Policy rule {rule_no!r} not found.")
            return RuleOut(**updated)


def list_claims(
    employee_id: str | None = None,
    decision: str | None = None,
    grade: str | None = None,
    only_unevaluated: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> ClaimListResponse:
    with get_connection() as conn:
        rows, total = repository.list_claims_with_latest_decision(
            conn,
            employee_id=employee_id,
            decision=decision,
            grade=grade,
            only_unevaluated=only_unevaluated,
            limit=limit,
            offset=offset,
        )
        return ClaimListResponse(
            items=[ClaimSummaryOut(**r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )


def get_claim_detail(claim_id: str) -> ClaimDetailOut:
    with get_connection() as conn:
        claim_row, bill_rows = repository.fetch_claim_and_bills(conn, claim_id)
        if claim_row is None:
            raise ClaimNotFoundError(f"Claim {claim_id!r} not found.")
        decisions = repository.fetch_claim_decisions(conn, claim_id)
        audits = repository.fetch_audit_logs(conn, claim_id=claim_id, limit=200)

        latest = decisions[0] if decisions else None
        total_amount = sum((Decimal(str(b["amount"])) for b in bill_rows), Decimal("0.00"))
        summary = ClaimSummaryOut(
            **claim_row,
            bill_count=len(bill_rows),
            total_amount=total_amount,
            latest_decision=latest["decision"] if latest else None,
            latest_rule_no=latest["rule_no"] if latest else None,
            latest_reason=latest["reason"] if latest else None,
            decided_at=latest["decided_at"] if latest else None,
        )
        return ClaimDetailOut(
            claim=summary,
            bills=[BillOut(**b, persisted=True) for b in bill_rows],
            decisions=[DecisionRecordOut(**d) for d in decisions],
            audit_logs=[AuditLogOut(**a) for a in audits],
        )


def list_audit_logs(
    claim_id: str | None = None,
    action: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[AuditLogOut]:
    with get_connection() as conn:
        rows = repository.fetch_audit_logs(
            conn, claim_id=claim_id, action=action, limit=limit, offset=offset
        )
        return [AuditLogOut(**r) for r in rows]


def get_analytics_summary() -> AnalyticsSummaryOut:
    with get_connection() as conn:
        data = repository.fetch_analytics_summary(conn)
        return AnalyticsSummaryOut(
            total_claims=data["total_claims"],
            total_bills=data["total_bills"],
            total_history_rows=data["total_history_rows"],
            evaluated_claims=data["evaluated_claims"],
            unevaluated_claims=data["unevaluated_claims"],
            decisions_breakdown=data["decisions_breakdown"],
            top_rules=data["top_rules"],
            daily_meal_cap_violations=[
                MealCapViolationOut(**v) for v in data["daily_meal_cap_violations"]
            ],
        )


def search_history(
    employee_id: str | None = None,
    vendor: str | None = None,
    bill_number: str | None = None,
    bill_date: date | None = None,
    amount: Decimal | None = None,
    limit: int = 50,
) -> list[HistoryRecordOut]:
    with get_connection() as conn:
        rows = repository.search_claims_history(
            conn,
            employee_id=employee_id,
            vendor=vendor,
            bill_number=bill_number,
            bill_date=bill_date,
            amount=amount,
            limit=limit,
        )
        return [HistoryRecordOut(**r) for r in rows]
