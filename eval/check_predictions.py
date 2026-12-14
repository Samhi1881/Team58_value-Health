"""Check a predictions CSV before submitting.

    python -m eval.check_predictions --claims data/test_claims.jsonl --pred predictions/test_predictions.csv
Exit code 0 = OK, 1 = problems (each printed).
"""
import argparse
import csv
import sys

from app.policy.loader import load_policy
from eval.data_io import PRED_HEADER, load_claims


def check(claims_path, pred_path, policy=None):
    """Returns a list of problems; empty means the file is valid."""
    policy = policy or load_policy()
    problems = []
    claim_ids = [c.get("claim_id") for c in load_claims(claims_path) if c.get("claim_id")]
    with open(pred_path, newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        rows = list(reader)
    if header != PRED_HEADER:
        return [f"header is {header}, expected {PRED_HEADER}"]
    if len(rows) != len(claim_ids):
        problems.append(f"{len(rows)} rows but {len(claim_ids)} claims")
    seen = set()
    for n, row in enumerate(rows, 2):
        if len(row) != 4:
            problems.append(f"line {n}: {len(row)} columns")
            continue
        cid, decision, rule_no, reason = row
        if cid in seen:
            problems.append(f"line {n}: duplicate claim_id {cid}")
        seen.add(cid)
        if decision not in policy.labels:
            problems.append(f"line {n}: invalid decision {decision!r}")
        if not policy.is_active(rule_no):
            problems.append(f"line {n}: rule {rule_no!r} does not exist or is not active")
        if not reason.strip() or "\n" in reason:
            problems.append(f"line {n}: reason must be one non-empty line")
    if seen != set(claim_ids):
        missing, extra = set(claim_ids) - seen, seen - set(claim_ids)
        if missing:
            problems.append(f"missing claim ids: {sorted(missing)[:10]}")
        if extra:
            problems.append(f"unknown claim ids: {sorted(extra)[:10]}")
    return problems


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--claims", required=True)
    parser.add_argument("--pred", required=True)
    args = parser.parse_args()
    problems = check(args.claims, args.pred)
    for p in problems:
        print("PROBLEM:", p)
    print("OK" if not problems else f"{len(problems)} problem(s)")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
