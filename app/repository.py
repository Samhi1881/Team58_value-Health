"""PostgreSQL repository queries and savepoint-safe persistence helpers."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Sequence

import psycopg
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from app.rule_engine import BillData, ClaimData, DuplicateMatch


def fetch_policy_rules(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Return all policy rules ordered numerically (R0..R12)."""
    return conn.execute(
        """
        SELECT rule_no, description, active
        FROM policy_rules
        ORDER BY NULLIF(REGEXP_REPLACE(rule_no, '[^0-9]', '', 'g'), '')::INT, rule_no
        """
    ).fetchall()


def update_policy_rule(
    conn: psycopg.Connection,
    rule_no: str,
    active: bool | None = None,
    description: str | None = None,
) -> dict[str, Any] | None:
    """Update active flag or description on a policy rule."""
    updates: list[str] = []
    params: list[Any] = []
    if active is not None:
        updates.append("active = %s")
        params.append(active)
    if description is not None:
        updates.append("description = %s")
        params.append(description)
    if not updates:
        return conn.execute(
            "SELECT rule_no, description, active FROM policy_rules WHERE rule_no = %s",
            (rule_no,),
        ).fetchone()

    params.append(rule_no)
    return conn.execute(
        f"""
        UPDATE policy_rules
        SET {', '.join(updates)}
        WHERE rule_no = %s
        RETURNING rule_no, description, active
        """,
        params,
    ).fetchone()


def ensure_employee(conn: psycopg.Connection, employee_id: str, grade: str) -> None:
    """Ensure the employee exists before inserting a claim."""
    conn.execute(
        """
        INSERT INTO employees (employee_id, grade)
        VALUES (%s, %s)
        ON CONFLICT (employee_id) DO NOTHING
        """,
        (employee_id, grade),
    )


def claim_exists(conn: psycopg.Connection, claim_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 AS found FROM claims WHERE claim_id = %s",
        (claim_id,),
    ).fetchone()
    return row is not None


def insert_claim(conn: psycopg.Connection, claim: ClaimData) -> dict[str, Any]:
    """Insert a new claim row and return it."""
    return conn.execute(
        """
        INSERT INTO claims (
            claim_id, employee_id, grade, trip_purpose,
            travel_start, travel_end, submitted_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING claim_id, employee_id, grade, trip_purpose,
                  travel_start, travel_end, submitted_at
        """,
        (
            claim.claim_id,
            claim.employee_id,
            claim.grade,
            claim.trip_purpose,
            claim.travel_start,
            claim.travel_end,
            claim.submitted_at,
        ),
    ).fetchone()


def insert_bill_with_savepoint(
    conn: psycopg.Connection,
    claim_id: str,
    bill: BillData,
) -> tuple[dict[str, Any] | None, DuplicateMatch | None]:
    """Insert a bill inside a savepoint, converting uq_bills_duplicate_key conflicts cleanly."""
    try:
        with conn.transaction():
            row = conn.execute(
                """
                INSERT INTO bills (
                    bill_id, claim_id, vendor, bill_number, bill_date,
                    amount, category, gst_number, raw_bill
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING bill_id, claim_id, vendor, bill_number, bill_date,
                          amount, category, gst_number, raw_bill
                """,
                (
                    bill.bill_id,
                    claim_id,
                    bill.vendor,
                    bill.bill_number,
                    bill.bill_date,
                    bill.amount,
                    bill.category,
                    bill.gst_number,
                    Jsonb(bill.raw_bill or {}),
                ),
            ).fetchone()
            return row, None
    except UniqueViolation as exc:
        constraint = getattr(getattr(exc, "diag", None), "constraint_name", None)
        if constraint == "uq_bills_duplicate_key" or (
            constraint is None and "uq_bills_duplicate_key" in str(exc)
        ):
            existing = conn.execute(
                """
                SELECT bill_id, claim_id
                FROM bills
                WHERE LOWER(vendor) = LOWER(%s)
                  AND bill_number = %s
                  AND bill_date = %s
                  AND amount = %s
                LIMIT 1
                """,
                (bill.vendor, bill.bill_number, bill.bill_date, bill.amount),
            ).fetchone()
            matched_id = (
                f"{existing['claim_id']}:{existing['bill_id']}"
                if existing
                else None
            )
            return (
                None,
                DuplicateMatch(
                    bill_id=bill.bill_id,
                    source="db_unique_constraint",
                    matched_id=matched_id,
                    vendor=bill.vendor,
                    bill_number=bill.bill_number,
                    bill_date=bill.bill_date,
                    amount=bill.amount,
                ),
            )
        raise


def find_bill_duplicates(
    conn: psycopg.Connection,
    bills: Sequence[BillData],
    exclude_claim_id: str | None = None,
) -> list[DuplicateMatch]:
    """Check bills and claims_history tables for exact duplicate keys."""
    matches: list[DuplicateMatch] = []
    for bill in bills:
        if not (bill.vendor and bill.bill_number and bill.bill_date and bill.amount is not None):
            continue

        if exclude_claim_id:
            existing_bill = conn.execute(
                """
                SELECT bill_id, claim_id
                FROM bills
                WHERE LOWER(vendor) = LOWER(%s)
                  AND bill_number = %s
                  AND bill_date = %s
                  AND amount = %s
                  AND claim_id <> %s
                LIMIT 1
                """,
                (
                    bill.vendor,
                    bill.bill_number,
                    bill.bill_date,
                    bill.amount,
                    exclude_claim_id,
                ),
            ).fetchone()
        else:
            existing_bill = conn.execute(
                """
                SELECT bill_id, claim_id
                FROM bills
                WHERE LOWER(vendor) = LOWER(%s)
                  AND bill_number = %s
                  AND bill_date = %s
                  AND amount = %s
                LIMIT 1
                """,
                (bill.vendor, bill.bill_number, bill.bill_date, bill.amount),
            ).fetchone()

        if existing_bill:
            matches.append(
                DuplicateMatch(
                    bill_id=bill.bill_id,
                    source="bills_table",
                    matched_id=f"{existing_bill['claim_id']}:{existing_bill['bill_id']}",
                    vendor=bill.vendor,
                    bill_number=bill.bill_number,
                    bill_date=bill.bill_date,
                    amount=bill.amount,
                )
            )

        history_hit = conn.execute(
            """
            SELECT history_id, employee_id
            FROM claims_history
            WHERE LOWER(vendor) = LOWER(%s)
              AND bill_number = %s
              AND bill_date = %s
              AND amount = %s
            LIMIT 1
            """,
            (bill.vendor, bill.bill_number, bill.bill_date, bill.amount),
        ).fetchone()
        if history_hit:
            matches.append(
                DuplicateMatch(
                    bill_id=bill.bill_id,
                    source="claims_history",
                    matched_id=f"history:{history_hit['history_id']} ({history_hit['employee_id']})",
                    vendor=bill.vendor,
                    bill_number=bill.bill_number,
                    bill_date=bill.bill_date,
                    amount=bill.amount,
                )
            )
    return matches


def fetch_existing_meal_totals(
    conn: psycopg.Connection,
    employee_id: str,
    bill_dates: Sequence[date],
    exclude_claim_id: str | None = None,
) -> dict[date, Decimal]:
    """Sum stored meal bills for an employee on the specified bill dates."""
    if not bill_dates:
        return {}
    unique_dates = list(dict.fromkeys(bill_dates))

    if exclude_claim_id:
        rows = conn.execute(
            """
            SELECT b.bill_date, COALESCE(SUM(b.amount), 0) AS total
            FROM bills b
            JOIN claims c ON c.claim_id = b.claim_id
            WHERE c.employee_id = %s
              AND b.category = 'meal'
              AND b.bill_date = ANY(%s)
              AND b.claim_id <> %s
            GROUP BY b.bill_date
            """,
            (employee_id, unique_dates, exclude_claim_id),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT b.bill_date, COALESCE(SUM(b.amount), 0) AS total
            FROM bills b
            JOIN claims c ON c.claim_id = b.claim_id
            WHERE c.employee_id = %s
              AND b.category = 'meal'
              AND b.bill_date = ANY(%s)
            GROUP BY b.bill_date
            """,
            (employee_id, unique_dates),
        ).fetchall()

    return {row["bill_date"]: Decimal(str(row["total"])) for row in rows}


def insert_decision(
    conn: psycopg.Connection,
    claim_id: str,
    decision: str,
    rule_no: str,
    reason: str,
) -> dict[str, Any]:
    """Persist an evaluation decision row."""
    return conn.execute(
        """
        INSERT INTO decisions (claim_id, decision, rule_no, reason)
        VALUES (%s, %s, %s, %s)
        RETURNING decision_id, claim_id, decision, rule_no, reason, decided_at
        """,
        (claim_id, decision, rule_no, reason),
    ).fetchone()


def insert_audit_log(
    conn: psycopg.Connection,
    claim_id: str,
    action: str,
    details: dict[str, Any],
) -> dict[str, Any]:
    """Persist a structured JSONB audit log event."""
    return conn.execute(
        """
        INSERT INTO audit_log (claim_id, action, details)
        VALUES (%s, %s, %s)
        RETURNING audit_id, claim_id, action, details, created_at
        """,
        (claim_id, action, Jsonb(details)),
    ).fetchone()


def fetch_claim_and_bills(
    conn: psycopg.Connection, claim_id: str
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Fetch a claim header and all attached bills."""
    claim = conn.execute(
        """
        SELECT claim_id, employee_id, grade, trip_purpose,
               travel_start, travel_end, submitted_at
        FROM claims
        WHERE claim_id = %s
        """,
        (claim_id,),
    ).fetchone()
    if claim is None:
        return None, []
    bills = conn.execute(
        """
        SELECT bill_id, claim_id, vendor, bill_number, bill_date,
               amount, category, gst_number, raw_bill
        FROM bills
        WHERE claim_id = %s
        ORDER BY bill_date, bill_id
        """,
        (claim_id,),
    ).fetchall()
    return claim, bills


def update_bill_metadata(
    conn: psycopg.Connection,
    claim_id: str,
    bill_id: str,
    raw_bill_updates: dict[str, Any],
    gst_number: str | None = None,
) -> dict[str, Any] | None:
    """Merge JSONB updates into bills.raw_bill and optionally update gst_number."""
    existing = conn.execute(
        """
        SELECT bill_id, claim_id, vendor, bill_number, bill_date,
               amount, category, gst_number, raw_bill
        FROM bills
        WHERE claim_id = %s AND bill_id = %s
        """,
        (claim_id, bill_id),
    ).fetchone()
    if existing is None:
        return None

    merged_raw = dict(existing["raw_bill"] or {})
    merged_raw.update(raw_bill_updates)
    new_gst = gst_number if gst_number is not None else existing["gst_number"]

    return conn.execute(
        """
        UPDATE bills
        SET raw_bill = %s,
            gst_number = %s
        WHERE claim_id = %s AND bill_id = %s
        RETURNING bill_id, claim_id, vendor, bill_number, bill_date,
                  amount, category, gst_number, raw_bill
        """,
        (Jsonb(merged_raw), new_gst, claim_id, bill_id),
    ).fetchone()


def fetch_claim_decisions(conn: psycopg.Connection, claim_id: str) -> list[dict[str, Any]]:
    return conn.execute(
        """
        SELECT decision_id, claim_id, decision, rule_no, reason, decided_at
        FROM decisions
        WHERE claim_id = %s
        ORDER BY decided_at DESC, decision_id DESC
        """,
        (claim_id,),
    ).fetchall()


def fetch_logged_duplicate_conflicts(
    conn: psycopg.Connection, claim_id: str
) -> list[DuplicateMatch]:
    """Reconstruct duplicate conflicts previously recorded in audit_log for a claim."""
    rows = conn.execute(
        """
        SELECT details
        FROM audit_log
        WHERE claim_id = %s AND action = 'bill_duplicate_conflict'
        ORDER BY audit_id ASC
        """,
        (claim_id,),
    ).fetchall()
    matches: list[DuplicateMatch] = []
    for row in rows:
        details = row.get("details") or {}
        raw_date = details.get("bill_date")
        parsed_date = date.fromisoformat(raw_date) if isinstance(raw_date, str) else raw_date
        raw_amount = details.get("amount")
        parsed_amount = Decimal(str(raw_amount)) if raw_amount is not None else None
        matches.append(
            DuplicateMatch(
                bill_id=str(details.get("bill_id") or "DUPLICATE"),
                source="db_unique_constraint",
                matched_id=details.get("matched_id"),
                vendor=str(details.get("vendor") or ""),
                bill_number=str(details.get("bill_number") or ""),
                bill_date=parsed_date,
                amount=parsed_amount,
            )
        )
    return matches


def fetch_audit_logs(
    conn: psycopg.Connection,
    claim_id: str | None = None,
    action: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if claim_id:
        clauses.append("claim_id = %s")
        params.append(claim_id)
    if action:
        clauses.append("action = %s")
        params.append(action)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.extend([limit, offset])
    return conn.execute(
        f"""
        SELECT audit_id, claim_id, action, details, created_at
        FROM audit_log
        {where_sql}
        ORDER BY created_at DESC, audit_id DESC
        LIMIT %s OFFSET %s
        """,
        params,
    ).fetchall()


def list_claims_with_latest_decision(
    conn: psycopg.Connection,
    employee_id: str | None = None,
    decision: str | None = None,
    grade: str | None = None,
    only_unevaluated: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    clauses: list[str] = []
    params: list[Any] = []
    if employee_id:
        clauses.append("c.employee_id = %s")
        params.append(employee_id)
    if grade:
        clauses.append("c.grade = %s")
        params.append(grade)
    if decision:
        clauses.append("ld.decision = %s")
        params.append(decision)
    if only_unevaluated:
        clauses.append("ld.decision IS NULL")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    base_cte = """
        WITH latest_decisions AS (
            SELECT DISTINCT ON (claim_id)
                   claim_id, decision, rule_no, reason, decided_at
            FROM decisions
            ORDER BY claim_id, decided_at DESC, decision_id DESC
        ),
        bill_agg AS (
            SELECT claim_id,
                   COUNT(*)::INT AS bill_count,
                   COALESCE(SUM(amount), 0)::NUMERIC(12, 2) AS total_amount
            FROM bills
            GROUP BY claim_id
        )
    """

    total_row = conn.execute(
        f"""
        {base_cte}
        SELECT COUNT(*)::INT AS total
        FROM claims c
        LEFT JOIN latest_decisions ld ON ld.claim_id = c.claim_id
        {where_sql}
        """,
        params,
    ).fetchone()
    total = total_row["total"] if total_row else 0

    query_params = list(params) + [limit, offset]
    rows = conn.execute(
        f"""
        {base_cte}
        SELECT c.claim_id,
               c.employee_id,
               c.grade,
               c.trip_purpose,
               c.travel_start,
               c.travel_end,
               c.submitted_at,
               COALESCE(ba.bill_count, 0) AS bill_count,
               COALESCE(ba.total_amount, 0.00) AS total_amount,
               ld.decision AS latest_decision,
               ld.rule_no AS latest_rule_no,
               ld.reason AS latest_reason,
               ld.decided_at AS decided_at
        FROM claims c
        LEFT JOIN latest_decisions ld ON ld.claim_id = c.claim_id
        LEFT JOIN bill_agg ba ON ba.claim_id = c.claim_id
        {where_sql}
        ORDER BY c.submitted_at DESC, c.claim_id ASC
        LIMIT %s OFFSET %s
        """,
        query_params,
    ).fetchall()
    return rows, total


def fetch_analytics_summary(conn: psycopg.Connection) -> dict[str, Any]:
    counts = conn.execute(
        """
        WITH latest_decisions AS (
            SELECT DISTINCT ON (claim_id) claim_id, decision, rule_no
            FROM decisions
            ORDER BY claim_id, decided_at DESC, decision_id DESC
        )
        SELECT
            (SELECT COUNT(*)::INT FROM claims) AS total_claims,
            (SELECT COUNT(*)::INT FROM bills) AS total_bills,
            (SELECT COUNT(*)::INT FROM claims_history) AS total_history_rows,
            (SELECT COUNT(*)::INT FROM latest_decisions) AS evaluated_claims
        """
    ).fetchone()

    breakdown_rows = conn.execute(
        """
        WITH latest_decisions AS (
            SELECT DISTINCT ON (claim_id) claim_id, decision, rule_no
            FROM decisions
            ORDER BY claim_id, decided_at DESC, decision_id DESC
        )
        SELECT decision, COUNT(*)::INT AS count
        FROM latest_decisions
        GROUP BY decision
        """
    ).fetchall()
    decisions_breakdown = {"approve": 0, "reject": 0, "needs_more_info": 0}
    for r in breakdown_rows:
        decisions_breakdown[r["decision"]] = r["count"]

    top_rules = conn.execute(
        """
        WITH latest_decisions AS (
            SELECT DISTINCT ON (claim_id) claim_id, decision, rule_no
            FROM decisions
            ORDER BY claim_id, decided_at DESC, decision_id DESC
        )
        SELECT ld.rule_no, pr.description, ld.decision, COUNT(*)::INT AS count
        FROM latest_decisions ld
        JOIN policy_rules pr ON pr.rule_no = ld.rule_no
        GROUP BY ld.rule_no, pr.description, ld.decision
        ORDER BY count DESC, ld.rule_no ASC
        """
    ).fetchall()

    meal_violations = conn.execute(
        """
        SELECT c.employee_id, b.bill_date,
               SUM(b.amount)::NUMERIC(12, 2) AS daily_meal_total
        FROM bills b
        JOIN claims c ON c.claim_id = b.claim_id
        WHERE b.category = 'meal'
        GROUP BY c.employee_id, b.bill_date
        HAVING SUM(b.amount) > 800
        ORDER BY daily_meal_total DESC, b.bill_date DESC
        LIMIT 50
        """
    ).fetchall()

    total_claims = counts["total_claims"]
    evaluated_claims = counts["evaluated_claims"]
    return {
        "total_claims": total_claims,
        "total_bills": counts["total_bills"],
        "total_history_rows": counts["total_history_rows"],
        "evaluated_claims": evaluated_claims,
        "unevaluated_claims": max(total_claims - evaluated_claims, 0),
        "decisions_breakdown": decisions_breakdown,
        "top_rules": top_rules,
        "daily_meal_cap_violations": meal_violations,
    }


def search_claims_history(
    conn: psycopg.Connection,
    employee_id: str | None = None,
    vendor: str | None = None,
    bill_number: str | None = None,
    bill_date: date | None = None,
    amount: Decimal | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if employee_id:
        clauses.append("employee_id = %s")
        params.append(employee_id)
    if vendor:
        clauses.append("LOWER(vendor) = LOWER(%s)")
        params.append(vendor)
    if bill_number:
        clauses.append("bill_number = %s")
        params.append(bill_number)
    if bill_date:
        clauses.append("bill_date = %s")
        params.append(bill_date)
    if amount is not None:
        clauses.append("amount = %s")
        params.append(amount)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    return conn.execute(
        f"""
        SELECT history_id, employee_id, bill_date, vendor, bill_number, amount, category
        FROM claims_history
        {where_sql}
        ORDER BY bill_date DESC, history_id DESC
        LIMIT %s
        """,
        params,
    ).fetchall()
