"""FastAPI application for ValueHealth Expense Claim Checker."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
import os
from typing import AsyncIterator

from fastapi import FastAPI, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import psycopg
from psycopg_pool import PoolTimeout

from app import services
from app.db import check_database_health, close_pool, open_pool
from app.schemas import (
    AnalyticsSummaryOut,
    AuditLogOut,
    BatchEvaluateRequest,
    BatchEvaluateResponse,
    BillInput,
    BillPatchRequest,
    ClaimDetailOut,
    ClaimEvaluationResponse,
    ClaimListResponse,
    ClaimSubmissionRequest,
    DecisionType,
    HealthOut,
    HistoryRecordOut,
    RawClaimTextRequest,
    RuleOut,
    RuleUpdateRequest,
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Open PostgreSQL connection pool on startup and close it on shutdown."""
    open_pool()
    try:
        yield
    finally:
        close_pool()


app = FastAPI(
    title="ValueHealth Expense Claim Checker API",
    description=(
        "Policy rule engine, transactional PostgreSQL persistence, duplicate conflict "
        "handling, and structured audit logging for travel & expense claims."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

cors_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "*").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(services.ClaimNotFoundError)
async def _handle_claim_not_found(_, exc: services.ClaimNotFoundError) -> JSONResponse:
    return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(exc)})


@app.exception_handler(services.BillNotFoundError)
async def _handle_bill_not_found(_, exc: services.BillNotFoundError) -> JSONResponse:
    return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(exc)})


@app.exception_handler(services.RuleNotFoundError)
async def _handle_rule_not_found(_, exc: services.RuleNotFoundError) -> JSONResponse:
    return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(exc)})


@app.exception_handler(services.ClaimAlreadyExistsError)
async def _handle_claim_exists(_, exc: services.ClaimAlreadyExistsError) -> JSONResponse:
    return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)})


@app.exception_handler(services.InvalidRuleOperationError)
async def _handle_invalid_rule_op(
    _, exc: services.InvalidRuleOperationError
) -> JSONResponse:
    return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"detail": str(exc)})


@app.exception_handler(PoolTimeout)
@app.exception_handler(psycopg.OperationalError)
async def _handle_db_unavailable(_, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": f"Database service unavailable: {exc}"},
    )


@app.exception_handler(psycopg.Error)
async def _handle_db_error(_, exc: psycopg.Error) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": f"Database error: {exc}"},
    )


@app.get("/health", response_model=HealthOut, tags=["Health"])
def health_check() -> HealthOut | JSONResponse:
    """Verify PostgreSQL readiness and rule catalog availability."""
    if not check_database_health():
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "degraded", "database": "unavailable", "rules_loaded": 0},
        )
    rules = services.list_rules()
    return HealthOut(status="ok", database="connected", rules_loaded=len(rules))


def _commit_sha() -> str:
    """GIT_COMMIT from the environment (set at Docker build), else the local git checkout."""
    sha = os.getenv("GIT_COMMIT", "").strip()
    if sha and sha != "unknown":
        return sha
    try:
        import subprocess
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                             timeout=2, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        return out.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


@app.get("/version", tags=["Health"])
def version_info() -> dict[str, str]:
    """Release version, the commit being served, and the model versions behind each decision."""
    from app.extraction import llm_extractor
    from app.policy.loader import load_policy

    cfg = llm_extractor.llm_config()
    return {
        "name": app.title,
        "version": app.version,
        "commit": _commit_sha(),
        "policy_version": f"v{load_policy().version}",
        "decision_model": "deterministic rule engine (R0-R15)",
        "llm_model": f"{cfg['provider']}/{cfg['model']}" if cfg else "none (rules-only)",
        "llm_prompt_version": llm_extractor.PROMPT_VERSION,
    }


@app.get("/rules", response_model=list[RuleOut], tags=["Rules"])
def get_rules() -> list[RuleOut]:
    """List policy rules R0-R12 from PostgreSQL."""
    return services.list_rules()


@app.patch("/rules/{rule_no}", response_model=RuleOut, tags=["Rules"])
def patch_rule(rule_no: str, payload: RuleUpdateRequest) -> RuleOut:
    """Enable/disable a policy rule or update its description."""
    return services.update_rule(rule_no.upper(), payload)


@app.post(
    "/claims/evaluate",
    response_model=ClaimEvaluationResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Evaluation"],
)
def submit_and_evaluate(
    payload: ClaimSubmissionRequest,
    dry_run: bool = Query(
        default=False,
        description="Preview rule evaluation against DB state without committing changes.",
    ),
) -> ClaimEvaluationResponse:
    """Submit a new claim with bills, run policy checks, and record decision & audit logs."""
    return services.submit_and_evaluate_claim(payload, dry_run=dry_run)


@app.post(
    "/claims/evaluate-text",
    response_model=ClaimEvaluationResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Evaluation"],
)
def extract_and_evaluate_text(
    payload: RawClaimTextRequest,
    dry_run: bool = Query(
        default=False,
        description="Preview extraction + rule evaluation without committing changes.",
    ),
) -> ClaimEvaluationResponse:
    """Extract fields from raw receipt text (Member 2), evaluate rules (Member 3), and log."""
    return services.extract_and_evaluate_text_claim(payload, dry_run=dry_run)


@app.post(
    "/claims/evaluate-batch",
    response_model=BatchEvaluateResponse,
    tags=["Evaluation"],
)
def evaluate_batch(payload: BatchEvaluateRequest) -> BatchEvaluateResponse:
    """Evaluate stored claims in PostgreSQL (default: unevaluated claims)."""
    return services.batch_evaluate_claims(payload)


@app.post(
    "/claims/{claim_id}/evaluate",
    response_model=ClaimEvaluationResponse,
    tags=["Evaluation"],
)
def evaluate_existing(claim_id: str) -> ClaimEvaluationResponse:
    """Evaluate or re-evaluate an already-persisted claim."""
    return services.evaluate_existing_claim(claim_id)


@app.get("/claims", response_model=ClaimListResponse, tags=["Claims"])
def list_claims(
    employee_id: str | None = Query(default=None),
    decision: DecisionType | None = Query(default=None),
    grade: str | None = Query(default=None),
    only_unevaluated: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ClaimListResponse:
    """List claims with latest decision summary and filters."""
    return services.list_claims(
        employee_id=employee_id,
        decision=decision,
        grade=grade,
        only_unevaluated=only_unevaluated,
        limit=limit,
        offset=offset,
    )


@app.get("/claims/{claim_id}", response_model=ClaimDetailOut, tags=["Claims"])
def get_claim(claim_id: str) -> ClaimDetailOut:
    """Get claim details, attached bills, decision history, and audit log timeline."""
    return services.get_claim_detail(claim_id)


@app.post(
    "/claims/{claim_id}/bills",
    response_model=ClaimEvaluationResponse,
    tags=["Claims"],
)
def add_bill_to_claim(claim_id: str, bill: BillInput) -> ClaimEvaluationResponse:
    """Add a bill to an existing claim and automatically re-evaluate."""
    return services.add_bill_and_reevaluate(claim_id, bill)


@app.patch(
    "/claims/{claim_id}/bills/{bill_id}",
    response_model=ClaimEvaluationResponse,
    tags=["Claims"],
)
def update_bill_and_reevaluate(
    claim_id: str, bill_id: str, payload: BillPatchRequest
) -> ClaimEvaluationResponse:
    """Update a bill's metadata (e.g., approvals or cab time) and re-evaluate the claim."""
    return services.patch_bill_and_reevaluate(claim_id, bill_id, payload)


@app.get("/audit-logs", response_model=list[AuditLogOut], tags=["Audit & Analytics"])
def get_audit_logs(
    claim_id: str | None = Query(default=None),
    action: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[AuditLogOut]:
    """Query structured audit log events."""
    return services.list_audit_logs(
        claim_id=claim_id, action=action, limit=limit, offset=offset
    )


@app.get("/analytics/summary", response_model=AnalyticsSummaryOut, tags=["Audit & Analytics"])
def get_analytics() -> AnalyticsSummaryOut:
    """Aggregate claim decisions, rule violations, and cross-claim daily meal cap hits."""
    return services.get_analytics_summary()


@app.get("/history/search", response_model=list[HistoryRecordOut], tags=["History"])
def search_history(
    employee_id: str | None = Query(default=None),
    vendor: str | None = Query(default=None),
    bill_number: str | None = Query(default=None),
    bill_date: date | None = Query(default=None),
    amount: Decimal | None = Query(default=None, gt=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[HistoryRecordOut]:
    """Search the 50,000-row claims_history table using Member 1's indexes."""
    return services.search_history(
        employee_id=employee_id,
        vendor=vendor,
        bill_number=bill_number,
        bill_date=bill_date,
        amount=amount,
        limit=limit,
    )
