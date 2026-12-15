"""Audit a prediction run and its trace before submission.

    python -m eval.audit_run --claims data/test_claims.jsonl --pred predictions/test_predictions.csv

Checks one-to-one claim coverage, duplicate IDs, trace validity, confidence bounds, and
agreement between each trace entry and its submitted prediction. Fallback sources are
reported explicitly; they are warnings, not silently counted as engine predictions.
"""
import argparse
import csv
import json
import math
import os
import sys

from eval.data_io import PRED_HEADER, load_claims


SOURCES = {"engine", "keyword", "last_resort"}
VALID_DECISIONS = {"approve", "reject", "needs_more_info"}
VALID_RULES = {f"R{i}" for i in range(16)}


def audit(claims_path, pred_path, trace_file=None):
    problems, warnings = [], []
    from app.policy.loader import load_policy
    policy = load_policy()
    allowed_by_rule = {
        rule.id: {rule.decision} | ({rule.alt_decision} if rule.alt_decision else set())
        for rule in policy.rules
    }
    claim_rows = load_claims(claims_path)
    claim_ids = [c.get("claim_id") for c in claim_rows if c.get("claim_id")]
    if any(not c.get("claim_id") for c in claim_rows):
        problems.append("one or more input claims could not be parsed or have no claim_id")
    if len(claim_ids) != len(set(claim_ids)):
        problems.append("duplicate claim_id values in claims input")

    predictions = {}
    with open(pred_path, newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        if header != PRED_HEADER:
            problems.append(f"prediction header is {header}, expected {PRED_HEADER}")
        for line, row in enumerate(reader, 2):
            if len(row) != 4:
                problems.append(f"prediction line {line}: expected 4 columns, got {len(row)}")
                continue
            cid, decision, rule_no, reason = row
            if not cid.strip():
                problems.append(f"prediction line {line}: claim_id is empty")
            if not reason.strip():
                problems.append(f"prediction line {line}: reason is empty")
            if cid in predictions:
                problems.append(f"duplicate prediction for {cid}")
            if not isinstance(decision, str) or decision not in VALID_DECISIONS:
                problems.append(f"prediction line {line}: invalid decision {decision!r}")
            if not isinstance(rule_no, str) or rule_no not in VALID_RULES:
                problems.append(f"prediction line {line}: invalid rule_no {rule_no!r}")
            elif isinstance(decision, str) and decision in VALID_DECISIONS and decision not in allowed_by_rule.get(rule_no, set()):
                problems.append(f"prediction line {line}: decision {decision!r} is not allowed for {rule_no}")
            predictions[cid] = (decision, rule_no, reason)

    expected = set(claim_ids)
    actual = set(predictions)
    if expected != actual:
        problems.append(f"prediction ID mismatch: {len(expected - actual)} missing, {len(actual - expected)} extra")

    trace_file = trace_file or os.path.splitext(pred_path)[0] + ".trace.jsonl"
    traces = {}
    try:
        with open(trace_file, encoding="utf-8") as handle:
            for line, raw in enumerate(handle, 1):
                try:
                    entry = json.loads(raw)
                except json.JSONDecodeError as err:
                    problems.append(f"trace line {line}: invalid JSON ({err})")
                    continue
                if not isinstance(entry, dict):
                    problems.append(f"trace line {line}: each JSON value must be an object")
                    continue
                cid = entry.get("claim_id")
                if not isinstance(cid, str) or not cid:
                    problems.append(f"trace line {line}: missing or invalid claim_id")
                    continue
                if cid in traces:
                    problems.append(f"duplicate trace for {cid}")
                traces[cid] = entry
    except OSError as err:
        problems.append(f"cannot read trace file {trace_file}: {err}")
        return {"problems": problems, "warnings": warnings, "sources": {}, "claims": len(expected)}

    if set(traces) != expected:
        problems.append(f"trace ID mismatch: {len(expected - set(traces))} missing, "
                        f"{len(set(traces) - expected)} extra")

    source_counts = {}
    for cid, entry in traces.items():
        source = entry.get("source")
        if not isinstance(source, str) or source not in SOURCES:
            problems.append(f"{cid}: unknown prediction source {source!r}")
        else:
            source_counts[source] = source_counts.get(source, 0) + 1
            if source != "engine":
                warnings.append(f"{cid}: prediction used {source} fallback")
        decision = entry.get("decision")
        rule_no = entry.get("rule_no")
        if not isinstance(decision, str) or decision not in VALID_DECISIONS:
            problems.append(f"{cid}: invalid trace decision {decision!r}")
        if rule_no not in VALID_RULES:
            problems.append(f"{cid}: invalid trace rule_no {rule_no!r}")
        elif isinstance(decision, str) and decision in VALID_DECISIONS and decision not in allowed_by_rule.get(rule_no, set()):
            problems.append(f"{cid}: trace decision {decision!r} is not allowed for {rule_no}")
        confidence = entry.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            problems.append(f"{cid}: confidence must be a finite number between 0 and 1")
        pred = predictions.get(cid)
        if pred and (entry.get("decision"), entry.get("rule_no")) != pred[:2]:
            problems.append(f"{cid}: trace decision/rule does not match prediction CSV")

    return {"problems": problems, "warnings": warnings, "sources": source_counts, "claims": len(expected)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claims", required=True)
    parser.add_argument("--pred", required=True)
    parser.add_argument("--trace")
    args = parser.parse_args(argv)
    result = audit(args.claims, args.pred, args.trace)
    print(f"Audited {result['claims']} claims; sources: {result['sources']}")
    for warning in result["warnings"]:
        print("WARNING:", warning)
    for problem in result["problems"]:
        print("PROBLEM:", problem)
    print("OK" if not result["problems"] else f"{len(result['problems'])} problem(s)")
    return 1 if result["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
