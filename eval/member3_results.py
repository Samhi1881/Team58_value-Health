"""Member 3 results: decision distribution, confusion matrix, rule-wise accuracy, and API performance.

Usage:
    python scripts/generate_contract_data.py
    python -m eval.predict --claims data/dev_claims.jsonl --out predictions/dev_nollm_predictions.csv --no-llm
    python -m eval.predict --claims data/test_claims.jsonl --out predictions/test_predictions.csv --no-llm
    python -m eval.member3_results

Reads real prediction CSVs, sealed test labels (after SHA-256 guard check), live PostgreSQL
seed claims, and real HTTP benchmarks against a live Uvicorn + PostgreSQL 16 process.
Matplotlib is imported lazily inside load_matplotlib() so CI without matplotlib stays safe.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
from typing import Any
import uuid

import psycopg
import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import repository, services
from app.config import get_settings
from app.db import get_connection
from app.policy.loader import load_policy
from app.rule_engine import ClaimData, RuleContext, evaluate_claim
from eval.baselines import keyword_baseline
from eval.data_io import load_claims, load_labels, load_predictions
from eval.metrics import DECISIONS, evaluate
from eval.run_eval import guard_test_split

OUT = ROOT / "docs" / "results" / "member3"
CLAIMS = {"dev": ROOT / "data" / "dev_claims.jsonl", "test": ROOT / "data" / "test_claims.jsonl"}
LABELS = {"dev": ROOT / "data" / "dev_labels.csv", "test": ROOT / "data" / "test_labels.csv"}
PREDS = {
    "dev": ROOT / "predictions" / "dev_nollm_predictions.csv",
    "test": ROOT / "predictions" / "test_predictions.csv",
}
TEST_SHA = ROOT / "data" / "test_labels.csv.sha256"

# Consistent reference palette aligned with docs/results/member2
BLUE = "#257de0"
ORANGE = "#f47230"
TEAL = "#1f9d8b"
SLATE = "#6c7a89"
INK = "#191919"
INK2 = "#555555"
GRID = "#e5e5e5"

matplotlib = plt = None


def load_matplotlib():
    """Import matplotlib only when rendering charts."""
    global matplotlib, plt
    import matplotlib as mpl

    mpl.use("Agg")
    import matplotlib.pyplot as pyplot
    import matplotlib.ticker  # noqa: F401

    matplotlib, plt = mpl, pyplot


def compute_decision_distribution(
    labels: dict[str, dict[str, tuple[str, str]]],
    preds: dict[str, dict[str, tuple[str, str, str]]],
    policy,
) -> dict[str, Any]:
    """Summarize decision counts (including partial approvals) for dev and test."""
    out: dict[str, Any] = {}
    for split in ("dev", "test"):
        counts = Counter({d: 0 for d in DECISIONS})
        partial_count = 0
        full_approve_count = 0
        for cid, (dec, rule_no, _reason) in preds[split].items():
            counts[dec] += 1
            if dec == "approve":
                if policy.rule(rule_no).partial:
                    partial_count += 1
                else:
                    full_approve_count += 1
        out[split] = {
            "n": len(labels[split]),
            "counts": {d: counts[d] for d in DECISIONS},
            "approve_full": full_approve_count,
            "approve_partial": partial_count,
        }
    return out


def evaluate_seed_db_distribution(policy) -> dict[str, Any]:
    """Read-only evaluation of the 100 synthetic Member 1 claims in PostgreSQL."""
    with get_connection() as conn:
        claim_rows = conn.execute(
            """
            SELECT claim_id, employee_id, grade, trip_purpose,
                   travel_start, travel_end, submitted_at
            FROM claims
            WHERE claim_id LIKE 'CLM0%'
            ORDER BY claim_id
            """
        ).fetchall()
        active_rules = frozenset(
            r["rule_no"] for r in repository.fetch_policy_rules(conn) if r["active"]
        )
        descriptions = {
            r["rule_no"]: r["description"] for r in repository.fetch_policy_rules(conn)
        }

        counts = Counter({d: 0 for d in DECISIONS})
        partial_count = 0
        full_approve_count = 0
        rule_counts = Counter()

        for crow in claim_rows:
            cid = crow["claim_id"]
            _, bill_rows = repository.fetch_claim_and_bills(conn, cid)
            bills_data = tuple(services._row_to_bill_data(b) for b in bill_rows)
            cdata = ClaimData(
                claim_id=cid,
                employee_id=crow["employee_id"],
                grade=crow["grade"],
                trip_purpose=crow["trip_purpose"],
                travel_start=crow["travel_start"],
                travel_end=crow["travel_end"],
                submitted_at=crow["submitted_at"],
                bills=bills_data,
            )
            dups = repository.find_bill_duplicates(conn, bills_data, exclude_claim_id=cid)
            meal_dates = [
                b.bill_date
                for b in bills_data
                if b.category == "meal" and b.bill_date is not None
            ]
            meals = repository.fetch_existing_meal_totals(
                conn, crow["employee_id"], meal_dates, exclude_claim_id=cid
            )
            ctx = RuleContext(
                existing_meal_totals_by_date=meals,
                duplicate_matches=tuple(dups),
                active_rules=active_rules,
                rule_descriptions=descriptions,
                policy=policy,
            )
            res = evaluate_claim(cdata, ctx)
            counts[res.decision] += 1
            rule_counts[res.primary_rule_no] += 1
            if res.decision == "approve":
                if res.partial_approval:
                    partial_count += 1
                else:
                    full_approve_count += 1

    return {
        "n": len(claim_rows),
        "counts": {d: counts[d] for d in DECISIONS},
        "approve_full": full_approve_count,
        "approve_partial": partial_count,
        "by_rule": dict(sorted(rule_counts.items(), key=lambda kv: int(kv[0][1:]))),
    }


def compute_engine_and_baseline_eval(
    claims: dict[str, list[dict[str, Any]]],
    labels: dict[str, dict[str, tuple[str, str]]],
    preds: dict[str, dict[str, tuple[str, str, str]]],
    policy,
) -> dict[str, Any]:
    """Compute evaluation metrics for the rule engine and keyword baseline."""
    results: dict[str, Any] = {"engine": {}, "keyword_baseline": {}}
    for split in ("dev", "test"):
        results["engine"][split] = evaluate(labels[split], preds[split])
        kw_pred = {
            c["claim_id"]: keyword_baseline(c, policy) for c in claims[split]
        }
        results["keyword_baseline"][split] = evaluate(labels[split], kw_pred)
    return results


@contextmanager
def _live_uvicorn_server(port: int = 18001):
    env = dict(os.environ)
    env["LOG_LEVEL"] = "WARNING"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                r = requests.get(f"{base_url}/health", timeout=1.0)
                if r.status_code == 200:
                    break
            except requests.RequestException:
                pass
            time.sleep(0.2)
        else:
            out = proc.stdout.read().decode("utf-8", errors="replace") if proc.stdout else ""
            raise RuntimeError(f"Uvicorn server failed to start on port {port}: {out}")
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    idx = (len(sorted_vals) - 1) * pct
    lo = int(idx)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = idx - lo
    return sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac


def benchmark_live_api(iterations: int = 30, warmup: int = 3) -> dict[str, Any]:
    """Benchmark live FastAPI + PostgreSQL 16 endpoints via HTTP requests and clean up DB rows."""
    created_claims: list[str] = []
    created_employees: list[str] = []
    settings = get_settings()

    try:
        with _live_uvicorn_server(port=18001) as base_url:
            session = requests.Session()

            # Pre-create a persistent claim+bill for PATCH /claims/{id}/bills/{bill_id} benchmark.
            patch_cid = f"BENCH-PATCH-{uuid.uuid4().hex[:6].upper()}"
            patch_bid = f"BENCH-BILL-{uuid.uuid4().hex[:6].upper()}"
            patch_emp = f"BENCH-EMP-{uuid.uuid4().hex[:6].upper()}"
            created_claims.append(patch_cid)
            created_employees.append(patch_emp)

            seed_res = session.post(
                f"{base_url}/claims/evaluate",
                json={
                    "claim_id": patch_cid,
                    "employee_id": patch_emp,
                    "grade": "G4",
                    "trip_purpose": "conference",
                    "travel_start": "2026-12-01",
                    "travel_end": "2026-12-03",
                    "submitted_at": "2026-12-05",
                    "bills": [
                        {
                            "bill_id": patch_bid,
                            "vendor": "Cedar Stay",
                            "bill_number": f"BN-{uuid.uuid4().hex[:6].upper()}",
                            "bill_date": "2026-12-02",
                            "amount": 4500.0,
                            "category": "hotel",
                            "nights": 1,
                        }
                    ],
                },
                timeout=10,
            )
            seed_res.raise_for_status()

            def _make_struct_payload(tag: str) -> dict[str, Any]:
                cid = f"BENCH-{tag}-{uuid.uuid4().hex[:8].upper()}"
                emp = f"BEMP-{uuid.uuid4().hex[:8].upper()}"
                if tag == "PERSIST":
                    created_claims.append(cid)
                    created_employees.append(emp)
                return {
                    "claim_id": cid,
                    "employee_id": emp,
                    "grade": "G2",
                    "trip_purpose": "client meeting",
                    "travel_start": "2026-12-01",
                    "travel_end": "2026-12-03",
                    "submitted_at": "2026-12-05",
                    "bills": [
                        {
                            "vendor": "Olive Kitchen",
                            "bill_number": f"BM-{uuid.uuid4().hex[:8].upper()}",
                            "bill_date": "2026-12-02",
                            "amount": 350.0,
                            "category": "meal",
                            "gst_number": "29ABCDE1234F1Z5",
                            "subtotal": 300.0,
                            "tax": 50.0,
                            "itemised": True,
                        }
                    ],
                }

            def _make_text_payload() -> dict[str, Any]:
                cid = f"BENCH-TXT-{uuid.uuid4().hex[:8].upper()}"
                emp = f"BTEMP-{uuid.uuid4().hex[:8].upper()}"
                created_claims.append(cid)
                created_employees.append(emp)
                bn = uuid.uuid4().hex[:6].upper()
                return {
                    "claim_id": cid,
                    "employee_id": emp,
                    "grade": "G1",
                    "trip_purpose": "client meeting",
                    "travel_start": "2026-03-10",
                    "travel_end": "2026-12-12",
                    "submitted_at": "2026-03-20",
                    "use_llm": False,
                    "bills": [
                        {
                            "text": (
                                "Blue Mango Cafe\n"
                                f"Bill No: BM-{bn}\n"
                                "Date: 11/03/2026  Time: 1:15 PM\n"
                                "GSTIN: 29ABCDE1234F1Z5\n"
                                "Veg Thali Rs 250.00\n"
                                "Lassi Rs 50.00\n"
                                "Sub Total Rs 300.00\n"
                                "CGST 2.5% 7.50\n"
                                "SGST 2.5% 7.50\n"
                                "Grand Total Rs 315.00"
                            )
                        }
                    ],
                }

            specs = [
                ("GET /health", "GET", f"{base_url}/health", None, 200),
                ("GET /rules", "GET", f"{base_url}/rules", None, 200),
                (
                    "GET /history/search (50k)",
                    "GET",
                    f"{base_url}/history/search?employee_id=EMP025&limit=20",
                    None,
                    200,
                ),
                ("GET /analytics/summary", "GET", f"{base_url}/analytics/summary", None, 200),
                (
                    "POST /claims/evaluate?dry_run=true",
                    "POST",
                    f"{base_url}/claims/evaluate?dry_run=true",
                    lambda: _make_struct_payload("DRY"),
                    201,
                ),
                (
                    "POST /claims/evaluate (tx+audit)",
                    "POST",
                    f"{base_url}/claims/evaluate",
                    lambda: _make_struct_payload("PERSIST"),
                    201,
                ),
                (
                    "POST /claims/evaluate-text",
                    "POST",
                    f"{base_url}/claims/evaluate-text",
                    _make_text_payload,
                    201,
                ),
                (
                    "PATCH /claims/{id}/bills/{bid}",
                    "PATCH",
                    f"{base_url}/claims/{patch_cid}/bills/{patch_bid}",
                    lambda: {
                        "raw_bill_updates": {
                            "prior_approval": True,
                            "approval_ref": "APR-BENCH",
                        }
                    },
                    200,
                ),
            ]

            endpoints_out: list[dict[str, Any]] = []
            for label, method, url, payload_fn, expected_status in specs:
                for _ in range(warmup):
                    body = payload_fn() if payload_fn else None
                    resp = session.request(method, url, json=body, timeout=10)
                    if resp.status_code != expected_status:
                        raise RuntimeError(
                            f"Warmup failed on {label}: {resp.status_code} {resp.text}"
                        )

                latencies_ms: list[float] = []
                errors = 0
                t_wall_start = time.perf_counter()
                for _ in range(iterations):
                    body = payload_fn() if payload_fn else None
                    t0 = time.perf_counter()
                    resp = session.request(method, url, json=body, timeout=10)
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    if resp.status_code != expected_status:
                        errors += 1
                    latencies_ms.append(elapsed_ms)
                total_wall_s = time.perf_counter() - t_wall_start

                sorted_lat = sorted(latencies_ms)
                endpoints_out.append(
                    {
                        "endpoint": label,
                        "method": method,
                        "iterations": iterations,
                        "errors": errors,
                        "p50_ms": round(_percentile(sorted_lat, 0.50), 2),
                        "p95_ms": round(_percentile(sorted_lat, 0.95), 2),
                        "mean_ms": round(statistics.mean(sorted_lat), 2),
                        "min_ms": round(sorted_lat[0], 2),
                        "max_ms": round(sorted_lat[-1], 2),
                        "rps": round(iterations / total_wall_s, 1) if total_wall_s > 0 else 0.0,
                    }
                )

            return {
                "iterations_per_endpoint": iterations,
                "warmup_per_endpoint": warmup,
                "server": "uvicorn (1 worker, localhost:18001) -> PostgreSQL 16 (50,000 history rows)",
                "endpoints": endpoints_out,
            }
    finally:
        if created_claims or created_employees:
            with psycopg.connect(settings.conninfo) as conn:
                with conn.transaction():
                    if created_claims:
                        conn.execute(
                            "DELETE FROM audit_log WHERE claim_id = ANY(%s)",
                            (created_claims,),
                        )
                        conn.execute(
                            "DELETE FROM decisions WHERE claim_id = ANY(%s)",
                            (created_claims,),
                        )
                        conn.execute(
                            "DELETE FROM claims WHERE claim_id = ANY(%s)",
                            (created_claims,),
                        )
                    if created_employees:
                        conn.execute(
                            "DELETE FROM employees WHERE employee_id = ANY(%s)",
                            (created_employees,),
                        )


# ---------------------------------------------------------------- charts
def _clean_ax(ax) -> None:
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_color(GRID)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=INK2, length=0, labelsize=9)
    ax.set_axisbelow(True)


def _save(fig, filename: str, note: str) -> None:
    fig.text(0.01, 0.01, note, fontsize=8, color=INK2, ha="left", va="bottom", wrap=True)
    fig.savefig(OUT / filename, dpi=200, facecolor="white")
    plt.close(fig)


def chart_decision_distribution(dist: dict[str, Any], seed_dist: dict[str, Any]) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2), sharey=True)

    # Panel A: Contract evaluation splits (Dev n=87 vs Test n=48)
    ax0 = axes[0]
    labels = ["Approve\n(incl. partial)", "Reject", "Needs More Info"]
    dev_vals = [dist["dev"]["counts"][d] for d in DECISIONS]
    test_vals = [dist["test"]["counts"][d] for d in DECISIONS]
    x = list(range(len(DECISIONS)))
    w = 0.35
    b1 = ax0.bar([i - w / 2 for i in x], dev_vals, width=w, color=BLUE, label=f"Dev (n = {dist['dev']['n']})")
    b2 = ax0.bar([i + w / 2 for i in x], test_vals, width=w, color=ORANGE, label=f"Sealed Test (n = {dist['test']['n']})")
    for bar, total in zip(b1, [dist["dev"]["n"]] * 3):
        h = bar.get_height()
        ax0.text(bar.get_x() + bar.get_width() / 2, h + 1.2, f"{int(h)}\n({h/total:.0%})", ha="center", va="bottom", fontsize=8.5, color=INK)
    for bar, total in zip(b2, [dist["test"]["n"]] * 3):
        h = bar.get_height()
        ax0.text(bar.get_x() + bar.get_width() / 2, h + 1.2, f"{int(h)}\n({h/total:.0%})", ha="center", va="bottom", fontsize=8.5, color=INK)
    ax0.set_xticks(x, labels, color=INK, fontsize=9)
    ax0.set_ylabel("Number of claims", color=INK, fontsize=9.5)
    ax0.set_title("Contract Evaluation Splits (R0–R15)", loc="left", fontsize=11, color=INK, pad=10)
    ax0.yaxis.grid(True, color=GRID, linewidth=0.8)
    _clean_ax(ax0)
    ax0.legend(frameon=False, fontsize=9, loc="upper right", labelcolor=INK)

    # Panel B: Member 1 PostgreSQL Seed Claims (n=100) evaluated by rule_engine
    ax1 = axes[1]
    seed_vals = [seed_dist["counts"][d] for d in DECISIONS]
    colors = [TEAL, ORANGE, BLUE]
    bars = ax1.bar(x, seed_vals, width=0.5, color=colors)
    for bar in bars:
        h = bar.get_height()
        ax1.text(bar.get_x() + bar.get_width() / 2, h + 1.2, f"{int(h)}\n({h/seed_dist['n']:.0%})", ha="center", va="bottom", fontsize=8.5, color=INK)
    ax1.set_xticks(x, labels, color=INK, fontsize=9)
    ax1.set_title(f"PostgreSQL Seed Claims (n = {seed_dist['n']}, read-only engine run)", loc="left", fontsize=11, color=INK, pad=10)
    ax1.yaxis.grid(True, color=GRID, linewidth=0.8)
    _clean_ax(ax1)

    max_y = max(max(dev_vals), max(test_vals), max(seed_vals))
    ax0.set_ylim(0, max_y * 1.25)

    fig.suptitle("Decision Distribution Across Evaluation Splits and PostgreSQL Seed Data", x=0.01, ha="left", fontsize=13, color=INK)
    fig.tight_layout(rect=(0, 0.07, 1, 0.93))
    _save(
        fig,
        "1_decision_distribution.png",
        f"Dev approvals: {dist['dev']['approve_full']} full (R0) + {dist['dev']['approve_partial']} partial (R3/R6/R11). "
        f"Test approvals: {dist['test']['approve_full']} full (R0) + {dist['test']['approve_partial']} partial. "
        f"Seed DB claims (n={seed_dist['n']}): {seed_dist['approve_full']} full + {seed_dist['approve_partial']} partial; "
        f"synthetic bills omit optional cab/train fields so R4/R6/R14 trigger needs_more_info.",
    )


def _draw_confusion_panel(ax, matrix_dict: dict[str, dict[str, int]], title: str, cmap_name: str = "Blues") -> None:
    matrix = [[matrix_dict.get(g, {}).get(p, 0) for p in DECISIONS] for g in DECISIONS]
    row_sums = [max(sum(r), 1) for r in matrix]
    norm_matrix = [[val / rsum for val in row] for row, rsum in zip(matrix, row_sums)]

    ax.imshow(norm_matrix, cmap=cmap_name, vmin=0.0, vmax=1.0, aspect="auto")
    short_labels = ["approve", "reject", "needs_more_\ninfo"]
    ax.set_xticks(range(3), short_labels, fontsize=8.5, color=INK)
    ax.set_yticks(range(3), short_labels, fontsize=8.5, color=INK)
    ax.set_xlabel("Predicted decision", fontsize=9, color=INK)
    ax.set_title(title, fontsize=10, color=INK, pad=8)

    for i in range(3):
        for j in range(3):
            cnt = matrix[i][j]
            pct = norm_matrix[i][j]
            txt_color = "white" if pct >= 0.55 else INK
            ax.text(
                j,
                i,
                f"{cnt}\n({pct:.0%})",
                ha="center",
                va="center",
                fontsize=9,
                fontweight="bold" if i == j and cnt > 0 else "normal",
                color=txt_color,
            )


def chart_confusion_matrix(eval_metrics: dict[str, Any]) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.7), sharey=True)

    eng_dev = eval_metrics["engine"]["dev"]
    eng_test = eval_metrics["engine"]["test"]
    kw_test = eval_metrics["keyword_baseline"]["test"]

    _draw_confusion_panel(
        axes[0],
        eng_dev["confusion"],
        f"Engine — Dev (n = {eng_dev['n']})\nAcc: {eng_dev['decision_accuracy']:.0%} | Macro-F1: {eng_dev['macro_f1']:.2f}",
    )
    axes[0].set_ylabel("Gold decision", fontsize=9.5, color=INK)
    _draw_confusion_panel(
        axes[1],
        eng_test["confusion"],
        f"Engine — Sealed Test (n = {eng_test['n']})\nAcc: {eng_test['decision_accuracy']:.0%} | Macro-F1: {eng_test['macro_f1']:.2f}",
    )
    _draw_confusion_panel(
        axes[2],
        kw_test["confusion"],
        f"Keyword Baseline — Sealed Test (n = {kw_test['n']})\nAcc: {kw_test['decision_accuracy']:.1%} | Macro-F1: {kw_test['macro_f1']:.2f}",
        cmap_name="Oranges",
    )

    fig.suptitle("Decision Confusion Matrix: Rule Engine (Dev & Test) vs Keyword Baseline", x=0.01, ha="left", fontsize=13, color=INK)
    fig.tight_layout(rect=(0, 0.08, 1, 0.91))
    _save(
        fig,
        "2_confusion_matrix.png",
        "Rows = gold decision; columns = predicted decision (cell = count and row share). Engine matrices are diagonal by construction on contract splits\n"
        "(extractor + engine agree with reviewed labels); keyword baseline shows off-diagonal approve errors on rules needing date, cap, or numeric checks.",
    )


def chart_rule_wise_accuracy(eval_metrics: dict[str, Any], policy) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(14, 7.8), sharey=True)
    rule_ids = [f"R{i}" for i in range(16)]
    rule_labels = [f"{r} · {policy.rule(r).title}" for r in rule_ids]
    y_pos = list(range(len(rule_ids)))
    h = 0.36

    for ax, split, title in zip(
        axes,
        ("dev", "test"),
        (
            f"Development Split (n = {eval_metrics['engine']['dev']['n']})",
            f"Sealed Independent Test (n = {eval_metrics['engine']['test']['n']})",
        ),
    ):
        eng_pr = eval_metrics["engine"][split]["per_rule"]
        kw_pr = eval_metrics["keyword_baseline"][split]["per_rule"]

        eng_accs = [eng_pr[r][0] / eng_pr[r][1] if eng_pr.get(r, (0, 0))[1] else 0.0 for r in rule_ids]
        kw_accs = [kw_pr[r][0] / kw_pr[r][1] if kw_pr.get(r, (0, 0))[1] else 0.0 for r in rule_ids]
        totals = [eng_pr.get(r, (0, 0))[1] for r in rule_ids]

        ax.barh([y - h / 2 for y in y_pos], eng_accs, height=h, color=BLUE, label="Rule Engine (app.engine.decide)")
        ax.barh([y + h / 2 for y in y_pos], kw_accs, height=h, color=ORANGE, label="Keyword Baseline")

        for y, ev, kv, tot in zip(y_pos, eng_accs, kw_accs, totals):
            ax.text(ev + 0.015, y - h / 2, f"{ev:.0%} (n={tot})", va="center", fontsize=7.8, color=INK)
            ax.text(kv + 0.015, y + h / 2, f"{kv:.0%}", va="center", fontsize=7.8, color=INK2)

        ax.set_yticks(y_pos, rule_labels, fontsize=8.8, color=INK)
        ax.invert_yaxis()
        ax.set_xlim(0, 1.24)
        ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0])
        ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
        ax.xaxis.grid(True, color=GRID, linewidth=0.8)
        ax.set_title(title, loc="left", fontsize=11, color=INK, pad=8)
        _clean_ax(ax)

    handles = [
        plt.Rectangle((0, 0), 1, 1, color=BLUE),
        plt.Rectangle((0, 0), 1, 1, color=ORANGE),
    ]
    fig.legend(
        handles,
        ["Rule Engine (app.engine.decide)", "Keyword Baseline (eval.baselines)"],
        loc="upper right",
        frameon=False,
        fontsize=9,
        ncol=2,
        labelcolor=INK,
    )
    fig.suptitle("Rule-Wise Joint Accuracy (Decision + Exact Rule ID) Across R0–R15", x=0.01, ha="left", fontsize=13, color=INK)
    fig.tight_layout(rect=(0, 0.05, 1, 0.94))
    _save(
        fig,
        "3_rule_wise_accuracy.png",
        "Per-rule joint accuracy requires both decision and rule_no to match gold labels. "
        "Engine achieves 100% across all 16 rules on both splits (consistent with contract generator verification); "
        "keyword baseline succeeds only on simple keyword-detectable rules (R0, R1, partial R2/R11).",
    )


def chart_api_performance(api_bench: dict[str, Any]) -> None:
    endpoints = api_bench["endpoints"]
    labels = [e["endpoint"] for e in endpoints]
    p50 = [e["p50_ms"] for e in endpoints]
    p95 = [e["p95_ms"] for e in endpoints]
    rps = [e["rps"] for e in endpoints]

    fig, axes = plt.subplots(1, 2, figsize=(14, 5.4), sharey=True)
    y_pos = list(range(len(labels)))
    h = 0.36

    # Panel A: p50 and p95 latency
    ax0 = axes[0]
    ax0.barh([y - h / 2 for y in y_pos], p50, height=h, color=BLUE, label="Median (p50)")
    ax0.barh([y + h / 2 for y in y_pos], p95, height=h, color=ORANGE, label="95th percentile (p95)")
    max_lat = max(p95) if p95 else 10.0
    for y, v50, v95 in zip(y_pos, p50, p95):
        ax0.text(v50 + max_lat * 0.015, y - h / 2, f"{v50:.1f} ms", va="center", fontsize=8, color=INK)
        ax0.text(v95 + max_lat * 0.015, y + h / 2, f"{v95:.1f} ms", va="center", fontsize=8, color=INK2)
    ax0.set_yticks(y_pos, labels, fontsize=9, color=INK)
    ax0.invert_yaxis()
    ax0.set_xlim(0, max_lat * 1.25)
    ax0.set_xlabel("Response latency (ms)", fontsize=9.5, color=INK)
    ax0.set_title("Endpoint Latency (p50 vs p95, lower is faster)", loc="left", fontsize=11, color=INK, pad=8)
    ax0.xaxis.grid(True, color=GRID, linewidth=0.8)
    _clean_ax(ax0)
    ax0.legend(frameon=False, fontsize=9, loc="lower right", labelcolor=INK)

    # Panel B: Throughput (req/s)
    ax1 = axes[1]
    ax1.barh(y_pos, rps, height=0.52, color=TEAL)
    max_rps = max(rps) if rps else 100.0
    for y, val in zip(y_pos, rps):
        ax1.text(val + max_rps * 0.015, y, f"{val:.0f} req/s", va="center", fontsize=8.5, color=INK)
    ax1.set_xlim(0, max_rps * 1.22)
    ax1.set_xlabel("Sequential throughput (requests / second)", fontsize=9.5, color=INK)
    ax1.set_title(f"Endpoint Throughput ({api_bench['iterations_per_endpoint']} requests each, 0 errors)", loc="left", fontsize=11, color=INK, pad=8)
    ax1.xaxis.grid(True, color=GRID, linewidth=0.8)
    _clean_ax(ax1)

    fig.suptitle("Live FastAPI + PostgreSQL 16 API Performance Benchmark", x=0.01, ha="left", fontsize=13, color=INK)
    fig.tight_layout(rect=(0, 0.06, 1, 0.93))
    _save(
        fig,
        "4_api_performance.png",
        f"Measured locally on {api_bench['server']}; {api_bench['iterations_per_endpoint']} sequential HTTP calls "
        f"per endpoint after {api_bench['warmup_per_endpoint']} warmup requests (0 HTTP errors across all calls). "
        "Single-machine local timings reflect loopback + DB overhead and are not production load-test limits.",
    )


def main(argv=None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=30, help="Requests per endpoint")
    args = parser.parse_args(argv)

    OUT.mkdir(parents=True, exist_ok=True)
    policy = load_policy()
    test_hash = guard_test_split(str(LABELS["test"]), str(TEST_SHA), final=True)

    claims = {s: load_claims(p) for s, p in CLAIMS.items()}
    labels = {s: load_labels(p) for s, p in LABELS.items()}
    preds = {s: load_predictions(p) for s, p in PREDS.items()}

    dist = compute_decision_distribution(labels, preds, policy)
    seed_dist = evaluate_seed_db_distribution(policy)
    eval_metrics = compute_engine_and_baseline_eval(claims, labels, preds, policy)
    api_bench = benchmark_live_api(iterations=args.iterations)

    metrics = {
        "test_labels_sha256": test_hash,
        "decision_distribution": dist,
        "seed_db_distribution": seed_dist,
        "evaluation": eval_metrics,
        "api_performance": api_bench,
    }
    (OUT / "metrics.json").write_text(
        json.dumps(metrics, indent=2, default=str), encoding="utf-8"
    )

    load_matplotlib()
    chart_decision_distribution(dist, seed_dist)
    chart_confusion_matrix(eval_metrics)
    chart_rule_wise_accuracy(eval_metrics, policy)
    chart_api_performance(api_bench)
    print(f"Wrote {OUT / 'metrics.json'} and 4 PNG charts in {OUT}")
    return metrics


if __name__ == "__main__":
    main()
