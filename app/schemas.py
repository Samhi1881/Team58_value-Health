"""Pydantic schemas for the ValueHealth Expense Claim Checker FastAPI service."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

GradeType = Literal["G1", "G2", "G3", "G4"]
CategoryType = Literal["meal", "cab", "hotel", "train"]
DecisionType = Literal["approve", "reject", "needs_more_info"]


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    return value


class BillInput(BaseModel):
    """Input payload for a single expense bill."""

    bill_id: str | None = Field(default=None, max_length=64)
    vendor: str = Field(..., max_length=255)
    bill_number: str = Field(..., max_length=128)
    bill_date: date
    amount: Decimal = Field(..., gt=0)
    category: CategoryType
    gst_number: str | None = Field(default=None, max_length=64)
    raw_bill: dict[str, Any] = Field(default_factory=dict)

    # Optional structured convenience fields merged into raw_bill when supplied.
    trip_time: str | None = None
    is_airport_trip: bool | None = None
    train_class: str | None = None
    distance_km: int | None = Field(default=None, gt=0)
    nights: int | None = Field(default=None, gt=0)
    prior_approval: bool | None = None
    prior_approval_id: str | None = None
    manager_approval: bool | None = None
    manager_approval_id: str | None = None
    approval_ref: str | None = None
    business_reason: str | None = None
    line_items: list[dict[str, Any]] | None = None
    itemised: bool | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    gst_amount: Decimal | None = None
    discount: Decimal | None = None
    service_charge: Decimal | None = None
    description: str | None = None
    notes: str | None = None
    contains_alcohol_or_personal: bool | None = None
    prohibited_amount: Decimal | None = None

    def merged_raw_bill(self) -> dict[str, Any]:
        """Combine explicit raw_bill with optional top-level structured fields."""
        merged = dict(_json_safe(self.raw_bill))
        optional_fields = (
            "trip_time",
            "is_airport_trip",
            "train_class",
            "distance_km",
            "nights",
            "prior_approval",
            "prior_approval_id",
            "manager_approval",
            "manager_approval_id",
            "approval_ref",
            "business_reason",
            "line_items",
            "itemised",
            "subtotal",
            "tax",
            "gst_amount",
            "discount",
            "service_charge",
            "description",
            "notes",
            "contains_alcohol_or_personal",
            "prohibited_amount",
        )
        for key in optional_fields:
            val = getattr(self, key)
            if val is not None and key not in merged:
                merged[key] = _json_safe(val)
        return merged


class ClaimSubmissionRequest(BaseModel):
    """Input payload to submit and evaluate an expense claim."""

    claim_id: str | None = Field(default=None, max_length=64)
    employee_id: str = Field(..., min_length=1, max_length=64)
    grade: GradeType
    trip_purpose: str = Field(..., max_length=500)
    travel_start: date
    travel_end: date
    submitted_at: date
    bills: list[BillInput] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_travel_dates(self) -> "ClaimSubmissionRequest":
        if self.travel_end < self.travel_start:
            raise ValueError("travel_end cannot precede travel_start")
        return self


class BillPatchRequest(BaseModel):
    """Patch bill metadata (e.g., missing approval or cab time) and re-evaluate."""

    raw_bill_updates: dict[str, Any] = Field(default_factory=dict)
    gst_number: str | None = Field(default=None, max_length=64)


class RuleOut(BaseModel):
    rule_no: str
    description: str
    active: bool


class RuleUpdateRequest(BaseModel):
    active: bool | None = None
    description: str | None = Field(default=None, min_length=3, max_length=500)


class BillOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    bill_id: str
    claim_id: str
    vendor: str
    bill_number: str
    bill_date: date
    amount: Decimal
    category: str
    gst_number: str | None = None
    raw_bill: dict[str, Any] = Field(default_factory=dict)
    persisted: bool = True


class RuleFindingOut(BaseModel):
    rule_no: str
    rule_description: str
    status: Literal["pass", "approve_partial", "reject", "needs_more_info", "skipped"]
    message: str
    bill_ids: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


class DuplicateMatchOut(BaseModel):
    bill_id: str
    source: str
    matched_id: str | None = None
    vendor: str
    bill_number: str
    bill_date: date | None = None
    amount: Decimal | None = None


class BillReimbursementOut(BaseModel):
    bill_id: str
    category: str | None = None
    claimed_amount: Decimal
    payable_amount: Decimal
    deducted_amount: Decimal
    adjustments: list[str] = Field(default_factory=list)


class DecisionRecordOut(BaseModel):
    decision_id: int | None = None
    claim_id: str
    decision: DecisionType
    rule_no: str
    reason: str
    decided_at: datetime | None = None


class AuditLogOut(BaseModel):
    audit_id: int
    claim_id: str
    action: str
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ClaimSummaryOut(BaseModel):
    claim_id: str
    employee_id: str
    grade: str
    trip_purpose: str
    travel_start: date
    travel_end: date
    submitted_at: date
    bill_count: int = 0
    total_amount: Decimal = Decimal("0.00")
    latest_decision: DecisionType | None = None
    latest_rule_no: str | None = None
    latest_reason: str | None = None
    decided_at: datetime | None = None


class ClaimListResponse(BaseModel):
    items: list[ClaimSummaryOut]
    total: int
    limit: int
    offset: int


class ClaimEvaluationResponse(BaseModel):
    claim_id: str
    employee_id: str
    grade: str
    trip_purpose: str
    travel_start: date
    travel_end: date
    submitted_at: date
    dry_run: bool = False
    decision: DecisionType
    partial_approval: bool = False
    primary_rule_no: str
    reason: str
    claimed_amount: Decimal = Decimal("0.00")
    reimbursable_amount: Decimal = Decimal("0.00")
    non_reimbursable_amount: Decimal = Decimal("0.00")
    bill_reimbursements: list[BillReimbursementOut] = Field(default_factory=list)
    bills: list[BillOut]
    violations: list[RuleFindingOut]
    findings: list[RuleFindingOut]
    daily_meal_totals: dict[str, str] = Field(default_factory=dict)
    duplicate_matches: list[DuplicateMatchOut] = Field(default_factory=list)
    decision_record: DecisionRecordOut | None = None
    audit_entries: list[AuditLogOut] = Field(default_factory=list)


class ClaimDetailOut(BaseModel):
    claim: ClaimSummaryOut
    bills: list[BillOut]
    decisions: list[DecisionRecordOut]
    audit_logs: list[AuditLogOut]


class BatchEvaluateRequest(BaseModel):
    claim_ids: list[str] | None = None
    only_unevaluated: bool = True
    limit: int = Field(default=100, ge=1, le=500)


class BatchEvaluateItem(BaseModel):
    claim_id: str
    decision: DecisionType
    primary_rule_no: str
    reason: str


class BatchEvaluateResponse(BaseModel):
    evaluated_count: int
    counts_by_decision: dict[str, int]
    counts_by_rule: dict[str, int]
    results: list[BatchEvaluateItem]


class MealCapViolationOut(BaseModel):
    employee_id: str
    bill_date: date
    daily_meal_total: Decimal


class AnalyticsSummaryOut(BaseModel):
    total_claims: int
    total_bills: int
    total_history_rows: int
    evaluated_claims: int
    unevaluated_claims: int
    decisions_breakdown: dict[str, int]
    top_rules: list[dict[str, Any]]
    daily_meal_cap_violations: list[MealCapViolationOut]


class HistoryRecordOut(BaseModel):
    history_id: int
    employee_id: str
    bill_date: date
    vendor: str
    bill_number: str
    amount: Decimal
    category: str


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["connected", "unavailable"]
    rules_loaded: int = 0


class RawBillTextItem(BaseModel):
    """Raw OCR/text bill matching Member 2's data contract."""

    bill_id: str | None = Field(default=None, max_length=64)
    text: str = Field(..., min_length=1)


class RawClaimTextRequest(BaseModel):
    """Claim submission carrying raw bill text for Member 2 extraction + Member 3 evaluation."""

    claim_id: str | None = Field(default=None, max_length=64)
    employee_id: str = Field(..., min_length=1, max_length=64)
    grade: GradeType
    trip_purpose: str = Field(..., max_length=500)
    travel_start: date
    travel_end: date
    submitted_at: date
    use_llm: bool = False
    bills: list[RawBillTextItem] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_travel_dates(self) -> "RawClaimTextRequest":
        if self.travel_end < self.travel_start:
            raise ValueError("travel_end cannot precede travel_start")
        return self
