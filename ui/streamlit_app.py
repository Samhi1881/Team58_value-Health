"""Streamlit application for ValueHealth Expense Claim Checker."""
from __future__ import annotations

from datetime import date
import json
import os
from pathlib import Path
import sys
from typing import Any

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.api_client import ApiClientError, ClaimApiClient
from ui.presets import get_preset_scenarios

DEFAULT_API_URL = os.getenv("API_BASE_URL", "http://localhost:8000")

st.set_page_config(
    page_title="ValueHealth Expense Claim Checker",
    page_icon="🧾",
    layout="wide",
)


def _preset_scenarios() -> dict[str, dict[str, Any]]:
    return get_preset_scenarios()


def _render_decision_badge(
    decision: str, rule_no: str, reason: str, partial: bool = False
) -> None:
    if decision == "approve":
        label = "APPROVE IN PART" if partial else "APPROVE"
        st.success(f"**DECISION: {label}** ({rule_no}) — {reason}")
    elif decision == "reject":
        st.error(f"**DECISION: REJECT** ({rule_no}) — {reason}")
    else:
        st.warning(f"**DECISION: NEEDS MORE INFO** ({rule_no}) — {reason}")


def _render_evaluation_result(result: dict[str, Any]) -> None:
    prefix = "[DRY RUN PREVIEW] " if result.get("dry_run") else ""
    st.subheader(f"{prefix}Evaluation Result for {result['claim_id']}")
    _render_decision_badge(
        result["decision"],
        result["primary_rule_no"],
        result["reason"],
        partial=bool(result.get("partial_approval")),
    )

    col1, col2, col3 = st.columns(3)
    col1.metric("Bills Evaluated", len(result.get("bills", [])))
    col2.metric("Violations Triggered", len(result.get("violations", [])))
    col3.metric("Duplicate Matches", len(result.get("duplicate_matches", [])))

    if "reimbursable_amount" in result:
        r1, r2, r3 = st.columns(3)
        r1.metric("Claimed (INR)", f"{float(result['claimed_amount']):,.2f}")
        r2.metric("Reimbursable (INR)", f"{float(result['reimbursable_amount']):,.2f}")
        r3.metric("Deducted (INR)", f"{float(result['non_reimbursable_amount']):,.2f}")

    if result.get("bill_reimbursements"):
        st.markdown("**Reimbursement Breakdown**")
        reimb_df = pd.DataFrame(
            [
                {
                    "Bill ID": br["bill_id"],
                    "Category": br.get("category") or "-",
                    "Claimed (INR)": float(br["claimed_amount"]),
                    "Payable (INR)": float(br["payable_amount"]),
                    "Deducted (INR)": float(br["deducted_amount"]),
                    "Adjustments": "; ".join(br.get("adjustments", [])) or "None",
                }
                for br in result["bill_reimbursements"]
            ]
        )
        st.dataframe(reimb_df, width="stretch", hide_index=True)

    if result.get("daily_meal_totals"):
        st.caption(f"Daily meal totals (INR): {result['daily_meal_totals']}")

    if result.get("duplicate_matches"):
        st.markdown("**Duplicate Matches Detected**")
        st.dataframe(pd.DataFrame(result["duplicate_matches"]), width="stretch")

    findings = result.get("findings", [])
    if findings:
        st.markdown("**Policy Rule Breakdown (R1–R12)**")
        findings_df = pd.DataFrame(
            [
                {
                    "Rule": f["rule_no"],
                    "Status": f["status"],
                    "Description": f["rule_description"],
                    "Message": f["message"],
                    "Bills": ", ".join(f.get("bill_ids", [])),
                }
                for f in findings
            ]
        )
        st.dataframe(findings_df, width="stretch", hide_index=True)

    if result.get("audit_entries"):
        with st.expander("Recorded Audit Log Entries", expanded=False):
            st.json(result["audit_entries"])


def _init_form_state(preset_name: str) -> None:
    for key in list(st.session_state.keys()):
        if key.startswith(("b_", "rm_")):
            del st.session_state[key]
    preset = _preset_scenarios()[preset_name]
    st.session_state["form_preset"] = preset_name
    st.session_state["form_employee_id"] = preset["employee_id"]
    st.session_state["form_grade"] = preset["grade"]
    st.session_state["form_trip_purpose"] = preset["trip_purpose"]
    st.session_state["form_travel_start"] = preset["travel_start"]
    st.session_state["form_travel_end"] = preset["travel_end"]
    st.session_state["form_submitted_at"] = preset["submitted_at"]
    st.session_state["form_bills"] = [dict(b) for b in preset["bills"]]


def render_dashboard_tab(client: ClaimApiClient) -> None:
    st.header("System Overview & Analytics")
    try:
        summary = client.analytics_summary()
    except ApiClientError as exc:
        st.error(str(exc))
        return

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total Claims", summary["total_claims"])
    c2.metric("Total Bills", summary["total_bills"])
    c3.metric("History Rows", f"{summary['total_history_rows']:,}")
    c4.metric("Evaluated Claims", summary["evaluated_claims"])
    c5.metric("Unevaluated Claims", summary["unevaluated_claims"])

    breakdown = summary["decisions_breakdown"]
    d1, d2, d3 = st.columns(3)
    d1.metric("Approved", breakdown.get("approve", 0))
    d2.metric("Rejected", breakdown.get("reject", 0))
    d3.metric("Needs More Info", breakdown.get("needs_more_info", 0))

    st.divider()
    with st.expander("Batch Evaluate Stored Claims", expanded=summary["unevaluated_claims"] > 0):
        bcol1, bcol2, bcol3 = st.columns([2, 1, 1])
        only_uneval = bcol1.checkbox("Evaluate only unevaluated claims", value=True)
        batch_limit = bcol2.number_input("Batch limit", min_value=1, max_value=500, value=100)
        if bcol3.button("Run Batch Evaluation", type="primary", width="stretch"):
            try:
                batch_res = client.batch_evaluate(
                    only_unevaluated=only_uneval, limit=int(batch_limit)
                )
                st.success(
                    f"Evaluated {batch_res['evaluated_count']} claims: {batch_res['counts_by_decision']}"
                )
                if batch_res["results"]:
                    st.dataframe(
                        pd.DataFrame(batch_res["results"]),
                        width="stretch",
                        hide_index=True,
                    )
            except ApiClientError as exc:
                st.error(str(exc))

    col_left, col_right = st.columns(2)
    with col_left:
        st.subheader("Top Triggered Rules")
        if summary["top_rules"]:
            rules_df = pd.DataFrame(summary["top_rules"])
            st.dataframe(rules_df, width="stretch", hide_index=True)
            chart_df = rules_df.set_index("rule_no")[["count"]]
            st.bar_chart(chart_df)
        else:
            st.info("No evaluated claims yet. Run Batch Evaluation or submit a claim.")

    with col_right:
        st.subheader("Cross-Claim Daily Meal Cap Violations (> INR 800)")
        meal_rows = summary["daily_meal_cap_violations"]
        if meal_rows:
            st.dataframe(pd.DataFrame(meal_rows), width="stretch", hide_index=True)
        else:
            st.info("No daily meal cap violations detected.")


def render_submit_tab(client: ClaimApiClient) -> None:
    st.header("Submit & Evaluate Expense Claim")
    scenarios = list(_preset_scenarios().keys())

    if "form_preset" not in st.session_state:
        _init_form_state(scenarios[0])

    selected_preset = st.selectbox("Load Demo Scenario", scenarios, key="preset_selector")
    if st.button("Load Scenario into Form"):
        _init_form_state(selected_preset)
        st.rerun()

    col_id, col_emp, col_grade, col_purpose = st.columns(4)
    claim_id_input = col_id.text_input(
        "Claim ID (optional)",
        value="",
        placeholder="Auto-generated if blank",
    )
    employee_id = col_emp.text_input("Employee ID", key="form_employee_id")
    grade = col_grade.selectbox("Grade", ["G1", "G2", "G3", "G4"], key="form_grade")
    trip_purpose = col_purpose.text_input("Trip Purpose", key="form_trip_purpose")

    dcol1, dcol2, dcol3 = st.columns(3)
    travel_start = dcol1.date_input("Travel Start", key="form_travel_start")
    travel_end = dcol2.date_input("Travel End", key="form_travel_end")
    submitted_at = dcol3.date_input("Submitted At", key="form_submitted_at")

    st.subheader("Attached Bills")
    b_ctrl1, b_ctrl2 = st.columns([1, 5])
    if b_ctrl1.button("+ Add Bill"):
        st.session_state["form_bills"].append(
            {
                "vendor": "Blue Mango Cafe",
                "bill_number": f"BILL-NEW-{len(st.session_state['form_bills']) + 1}",
                "bill_date": travel_start,
                "amount": 400.0,
                "category": "meal",
                "gst_number": "",
            }
        )
        st.rerun()

    bills_payload: list[dict[str, Any]] = []
    bills_list = st.session_state["form_bills"]
    remove_idx: int | None = None

    for idx, bill in enumerate(bills_list):
        with st.expander(
            f"Bill #{idx + 1}: {bill.get('category', 'meal').upper()} — {bill.get('vendor', '')} (INR {bill.get('amount', 0)})",
            expanded=True,
        ):
            r1c1, r1c2, r1c3, r1c4 = st.columns(4)
            vendor = r1c1.text_input("Vendor", value=str(bill.get("vendor", "")), key=f"b_vendor_{idx}")
            bill_number = r1c2.text_input(
                "Bill Number", value=str(bill.get("bill_number", "")), key=f"b_num_{idx}"
            )
            default_bdate = bill.get("bill_date", travel_start)
            if isinstance(default_bdate, str):
                default_bdate = date.fromisoformat(default_bdate)
            bill_date = r1c3.date_input("Bill Date", value=default_bdate, key=f"b_date_{idx}")
            category = r1c4.selectbox(
                "Category",
                ["meal", "cab", "hotel", "train"],
                index=["meal", "cab", "hotel", "train"].index(bill.get("category", "meal")),
                key=f"b_cat_{idx}",
            )

            r2c1, r2c2, r2c3 = st.columns(3)
            amount = r2c1.number_input(
                "Amount (INR)",
                min_value=0.01,
                value=float(bill.get("amount", 100.0)),
                step=50.0,
                key=f"b_amt_{idx}",
            )
            gst_number = r2c2.text_input(
                "GST Number (optional)",
                value=str(bill.get("gst_number") or ""),
                key=f"b_gst_{idx}",
            )
            notes = r2c3.text_input(
                "Notes / Item Description",
                value=str(bill.get("notes") or ""),
                key=f"b_notes_{idx}",
            )

            bill_entry: dict[str, Any] = {
                "vendor": vendor,
                "bill_number": bill_number,
                "bill_date": bill_date.isoformat(),
                "amount": amount,
                "category": category,
                "gst_number": gst_number or None,
            }
            if notes.strip():
                bill_entry["notes"] = notes.strip()

            # Category-specific & optional policy fields
            r3c1, r3c2, r3c3, r3c4 = st.columns(4)
            if category == "cab":
                trip_time = r3c1.text_input(
                    "Cab Time (HH:MM)",
                    value=str(bill.get("trip_time") or ""),
                    key=f"b_time_{idx}",
                )
                is_airport = r3c2.checkbox(
                    "Airport Trip",
                    value=bool(bill.get("is_airport_trip", False)),
                    key=f"b_air_{idx}",
                )
                if trip_time.strip():
                    bill_entry["trip_time"] = trip_time.strip()
                bill_entry["is_airport_trip"] = is_airport
            elif category == "hotel":
                nights = r3c1.number_input(
                    "Nights",
                    min_value=1,
                    value=int(bill.get("nights") or 1),
                    key=f"b_nights_{idx}",
                )
                prior_choice = r3c2.selectbox(
                    "Prior Approval (>4000/night)",
                    ["Unspecified", "Approved", "Denied"],
                    index=(
                        1
                        if bill.get("prior_approval") is True
                        else (2 if bill.get("prior_approval") is False else 0)
                    ),
                    key=f"b_prior_{idx}",
                )
                bill_entry["nights"] = int(nights)
                if prior_choice == "Approved":
                    bill_entry["prior_approval"] = True
                elif prior_choice == "Denied":
                    bill_entry["prior_approval"] = False
            elif category == "train":
                train_class = r3c1.text_input(
                    "Train Class (SL/3A/2A/1A/CC/EC)",
                    value=str(bill.get("train_class") or ""),
                    key=f"b_tclass_{idx}",
                )
                if train_class.strip():
                    bill_entry["train_class"] = train_class.strip()

            mgr_choice = r3c3.selectbox(
                "Manager Approval (High Amount)",
                ["Unspecified", "Approved", "Denied"],
                index=(
                    1
                    if bill.get("manager_approval") is True
                    else (2 if bill.get("manager_approval") is False else 0)
                ),
                key=f"b_mgr_{idx}",
            )
            if mgr_choice == "Approved":
                bill_entry["manager_approval"] = True
            elif mgr_choice == "Denied":
                bill_entry["manager_approval"] = False

            has_alc = r3c4.checkbox(
                "Contains Alcohol / Personal",
                value=bool(bill.get("contains_alcohol_or_personal", False)),
                key=f"b_alc_{idx}",
            )
            if has_alc:
                bill_entry["contains_alcohol_or_personal"] = True

            a1, a2, a3 = st.columns(3)
            use_arith = a1.checkbox(
                "Verify Subtotal + Tax Arithmetic",
                value=bill.get("subtotal") is not None,
                key=f"b_use_arith_{idx}",
            )
            if use_arith:
                subtotal = a2.number_input(
                    "Subtotal",
                    min_value=0.0,
                    value=float(bill.get("subtotal") or amount),
                    key=f"b_sub_{idx}",
                )
                tax = a3.number_input(
                    "Tax / GST",
                    min_value=0.0,
                    value=float(bill.get("tax") or 0.0),
                    key=f"b_tax_{idx}",
                )
                bill_entry["subtotal"] = subtotal
                bill_entry["tax"] = tax

            if len(bills_list) > 1 and st.button(f"Remove Bill #{idx + 1}", key=f"rm_{idx}"):
                remove_idx = idx

            bills_payload.append(bill_entry)

    if remove_idx is not None:
        st.session_state["form_bills"] = bills_payload
        st.session_state["form_bills"].pop(remove_idx)
        for key in list(st.session_state.keys()):
            if key.startswith(("b_", "rm_")):
                del st.session_state[key]
        st.rerun()

    payload: dict[str, Any] = {
        "employee_id": employee_id,
        "grade": grade,
        "trip_purpose": trip_purpose,
        "travel_start": travel_start.isoformat(),
        "travel_end": travel_end.isoformat(),
        "submitted_at": submitted_at.isoformat(),
        "bills": bills_payload,
    }
    if claim_id_input.strip():
        payload["claim_id"] = claim_id_input.strip()

    act1, act2 = st.columns(2)
    if act1.button("Preview Evaluation (Dry Run)", width="stretch"):
        try:
            res = client.submit_and_evaluate(payload, dry_run=True)
            _render_evaluation_result(res)
        except ApiClientError as exc:
            st.error(str(exc))

    if act2.button("Submit & Save Decision", type="primary", width="stretch"):
        try:
            res = client.submit_and_evaluate(payload, dry_run=False)
            _render_evaluation_result(res)
        except ApiClientError as exc:
            st.error(str(exc))

    with st.expander("Or Paste Raw Receipt Text (Member 2 Extractor -> Member 3 Engine)", expanded=False):
        raw_text = st.text_area(
            "Receipt / Bill Text",
            value=(
                "Blue Mango Cafe\n"
                "Bill No: BM-DEMO-9\n"
                f"Date: {travel_start.isoformat()}  Time: 1:15 PM\n"
                "GSTIN: 29ABCDE1234F1Z5\n"
                "Veg Thali          Rs 300.00\n"
                "Sweet Lassi        Rs 80.00\n"
                "Sub Total          Rs 380.00\n"
                "CGST 2.5%          9.50\n"
                "SGST 2.5%          9.50\n"
                "Grand Total        Rs 399.00"
            ),
            height=180,
            key="raw_text_bill",
        )
        tcol1, tcol2 = st.columns(2)
        raw_dry = tcol1.checkbox("Dry Run Preview", value=True, key="raw_dry_run")
        if tcol2.button("Extract & Evaluate Raw Text", key="btn_raw_eval"):
            raw_payload: dict[str, Any] = {
                "employee_id": employee_id,
                "grade": grade,
                "trip_purpose": trip_purpose,
                "travel_start": travel_start.isoformat(),
                "travel_end": travel_end.isoformat(),
                "submitted_at": submitted_at.isoformat(),
                "bills": [{"text": raw_text}],
            }
            if claim_id_input.strip():
                raw_payload["claim_id"] = claim_id_input.strip()
            try:
                raw_res = client.evaluate_text(raw_payload, dry_run=raw_dry)
                _render_evaluation_result(raw_res)
            except ApiClientError as exc:
                st.error(str(exc))


def render_inspector_tab(client: ClaimApiClient) -> None:
    st.header("Inspect & Re-evaluate Stored Claims")
    f1, f2, f3, f4 = st.columns(4)
    emp_filter = f1.text_input("Filter Employee ID", value="")
    dec_filter = f2.selectbox("Filter Decision", ["All", "approve", "reject", "needs_more_info"])
    grade_filter = f3.selectbox("Filter Grade", ["All", "G1", "G2", "G3", "G4"])
    limit = f4.number_input("Rows", min_value=10, max_value=200, value=50)

    try:
        claims_resp = client.list_claims(
            employee_id=emp_filter.strip() or None,
            decision=None if dec_filter == "All" else dec_filter,
            grade=None if grade_filter == "All" else grade_filter,
            limit=int(limit),
        )
    except ApiClientError as exc:
        st.error(str(exc))
        return

    items = claims_resp["items"]
    st.caption(f"Showing {len(items)} of {claims_resp['total']} matching claims")
    if not items:
        st.info("No matching claims found.")
        return

    table_df = pd.DataFrame(
        [
            {
                "Claim ID": c["claim_id"],
                "Employee": c["employee_id"],
                "Grade": c["grade"],
                "Purpose": c["trip_purpose"],
                "Bills": c["bill_count"],
                "Amount (INR)": float(c["total_amount"]),
                "Decision": c["latest_decision"] or "unevaluated",
                "Rule": c["latest_rule_no"] or "-",
            }
            for c in items
        ]
    )
    st.dataframe(table_df, width="stretch", hide_index=True)

    claim_ids = [c["claim_id"] for c in items]
    selected_claim = st.selectbox("Select Claim ID to Inspect", claim_ids)
    if not selected_claim:
        return

    try:
        detail = client.get_claim(selected_claim)
    except ApiClientError as exc:
        st.error(str(exc))
        return

    claim_info = detail["claim"]
    if claim_info.get("latest_decision"):
        _render_decision_badge(
            claim_info["latest_decision"],
            claim_info.get("latest_rule_no") or "-",
            claim_info.get("latest_reason") or "",
        )
    else:
        st.info("This claim has not been evaluated yet.")

    if st.button(f"Re-evaluate {selected_claim}", type="primary"):
        try:
            eval_res = client.evaluate_existing(selected_claim)
            _render_evaluation_result(eval_res)
        except ApiClientError as exc:
            st.error(str(exc))

    st.subheader("Bills Attached")
    bills = detail["bills"]
    if bills:
        st.dataframe(pd.DataFrame(bills), width="stretch", hide_index=True)

        with st.expander("Update Bill Metadata & Re-evaluate (Resolve Missing Info)"):
            bill_ids = [b["bill_id"] for b in bills]
            target_bill = st.selectbox("Select Bill ID", bill_ids, key="patch_bill_id")
            p1, p2, p3 = st.columns(3)
            patch_prior = p1.selectbox(
                "prior_approval", ["(no change)", "True", "False"], key="p_prior"
            )
            patch_mgr = p2.selectbox(
                "manager_approval", ["(no change)", "True", "False"], key="p_mgr"
            )
            patch_air = p3.selectbox(
                "is_airport_trip", ["(no change)", "True", "False"], key="p_air"
            )
            p4, p5, p6 = st.columns(3)
            patch_time = p4.text_input("trip_time (e.g. 22:15)", key="p_time")
            patch_tclass = p5.text_input("train_class (e.g. 2A)", key="p_tclass")
            patch_nights = p6.text_input("nights (e.g. 2)", key="p_nights")
            custom_json = st.text_input(
                "Extra raw_bill JSON updates (optional)",
                value="{}",
                key="p_json",
            )
            if st.button("Save Metadata Update & Re-evaluate"):
                updates: dict[str, Any] = {}
                try:
                    parsed_extra = json.loads(custom_json or "{}")
                    if not isinstance(parsed_extra, dict):
                        st.error("Extra raw_bill JSON updates must be a JSON object.")
                        return
                    updates.update(parsed_extra)
                except json.JSONDecodeError as exc:
                    st.error(f"Invalid JSON: {exc}")
                    return
                if patch_prior != "(no change)":
                    updates["prior_approval"] = patch_prior == "True"
                if patch_mgr != "(no change)":
                    updates["manager_approval"] = patch_mgr == "True"
                if patch_air != "(no change)":
                    updates["is_airport_trip"] = patch_air == "True"
                if patch_time.strip():
                    updates["trip_time"] = patch_time.strip()
                if patch_tclass.strip():
                    updates["train_class"] = patch_tclass.strip()
                if patch_nights.strip():
                    updates["nights"] = int(patch_nights.strip())

                try:
                    patched_res = client.patch_bill(selected_claim, target_bill, updates)
                    _render_evaluation_result(patched_res)
                except (ApiClientError, ValueError) as exc:
                    st.error(str(exc))
    else:
        st.warning("No bills attached to this claim.")

    col_d, col_a = st.columns(2)
    with col_d:
        st.subheader("Decision History")
        if detail["decisions"]:
            st.dataframe(
                pd.DataFrame(detail["decisions"]), width="stretch", hide_index=True
            )
        else:
            st.info("No decisions recorded yet.")
    with col_a:
        st.subheader("Claim Audit Trail")
        if detail["audit_logs"]:
            st.json(detail["audit_logs"])
        else:
            st.info("No audit entries recorded yet.")


def render_rules_history_tab(client: ClaimApiClient) -> None:
    st.header("Policy Rules & Historical Lookup")
    col_rules, col_hist = st.columns([1, 1.3])

    with col_rules:
        st.subheader("Configured Policy Rules (R0–R12)")
        try:
            rules = client.list_rules()
            st.dataframe(pd.DataFrame(rules), width="stretch", hide_index=True)

            toggle_options = [r["rule_no"] for r in rules if r["rule_no"] != "R0"]
            sel_rule = st.selectbox("Toggle Rule Active Status", toggle_options)
            current = next((r for r in rules if r["rule_no"] == sel_rule), None)
            if current:
                new_state = not current["active"]
                label = "Activate" if new_state else "Deactivate"
                if st.button(f"{label} {sel_rule}"):
                    client.update_rule(sel_rule, active=new_state)
                    st.success(f"Updated {sel_rule} active={new_state}")
                    st.rerun()
        except ApiClientError as exc:
            st.error(str(exc))

    with col_hist:
        st.subheader("Search 50,000-Row Claims History")
        h1, h2 = st.columns(2)
        h_emp = h1.text_input("Employee ID (e.g. EMP025)", value="EMP025")
        h_vendor = h2.text_input("Vendor (optional)", value="")
        h3, h4, h5 = st.columns(3)
        h_bill_num = h3.text_input("Bill Number (optional)", value="")
        h_date = h4.text_input("Bill Date YYYY-MM-DD (optional)", value="")
        h_limit = h5.number_input("Max Results", min_value=5, max_value=200, value=25)

        if st.button("Search History"):
            try:
                rows = client.search_history(
                    employee_id=h_emp.strip() or None,
                    vendor=h_vendor.strip() or None,
                    bill_number=h_bill_num.strip() or None,
                    bill_date=h_date.strip() or None,
                    limit=int(h_limit),
                )
                st.caption(f"Returned {len(rows)} historical rows")
                if rows:
                    st.dataframe(
                        pd.DataFrame(rows), width="stretch", hide_index=True
                    )
                else:
                    st.info("No matching historical records.")
            except ApiClientError as exc:
                st.error(str(exc))


def render_audit_tab(client: ClaimApiClient) -> None:
    st.header("Audit Log Explorer")
    a1, a2, a3 = st.columns(3)
    claim_filter = a1.text_input("Filter by Claim ID", value="", key="audit_claim_filter")
    action_filter = a2.selectbox(
        "Filter by Action",
        [
            "All",
            "claim_submitted",
            "claim_evaluated",
            "claim_reevaluated",
            "bill_duplicate_conflict",
            "bill_added",
            "bill_metadata_updated",
        ],
    )
    limit = a3.number_input("Limit", min_value=10, max_value=500, value=50, key="audit_limit")

    try:
        logs = client.list_audit_logs(
            claim_id=claim_filter.strip() or None,
            action=None if action_filter == "All" else action_filter,
            limit=int(limit),
        )
    except ApiClientError as exc:
        st.error(str(exc))
        return

    if not logs:
        st.info("No audit log entries recorded yet.")
        return

    summary_df = pd.DataFrame(
        [
            {
                "Audit ID": row["audit_id"],
                "Claim ID": row["claim_id"],
                "Action": row["action"],
                "Timestamp": row["created_at"],
                "Decision": row["details"].get("decision", "-"),
                "Primary Rule": row["details"].get("primary_rule_no", "-"),
            }
            for row in logs
        ]
    )
    st.dataframe(summary_df, width="stretch", hide_index=True)

    with st.expander("Full Structured JSONB Details", expanded=False):
        st.json(logs)


def main() -> None:
    st.title("ValueHealth Expense Claim Checker")
    st.caption(
        "Member 3 — Python Rule Engine (R0–R12), FastAPI Transactions, Audit Logs & Streamlit UI"
    )

    with st.sidebar:
        st.subheader("Backend Connection")
        api_url = st.text_input("FastAPI URL", value=DEFAULT_API_URL)
        client = ClaimApiClient(base_url=api_url)
        try:
            health = client.health()
            st.success(
                f"API Connected | DB: {health['database']} | Rules: {health['rules_loaded']}"
            )
        except ApiClientError as exc:
            st.error(str(exc))

        st.markdown("---")
        st.markdown("**Decision Outcomes**")
        st.markdown("- `approve` (`R0`): Compliant")
        st.markdown("- `reject` (`R3`–`R11`): Policy violation")
        st.markdown("- `needs_more_info` (`R1`–`R6`, `R12`): Missing info/approval")

    tab1, tab2, tab3, tab4, tab5 = st.tabs(
        [
            "Dashboard & Batch",
            "Submit & Evaluate Claim",
            "Claim Inspector",
            "Rules & History",
            "Audit Logs",
        ]
    )

    with tab1:
        render_dashboard_tab(client)
    with tab2:
        render_submit_tab(client)
    with tab3:
        render_inspector_tab(client)
    with tab4:
        render_rules_history_tab(client)
    with tab5:
        render_audit_tab(client)


if __name__ == "__main__":
    main()
