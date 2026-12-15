"""Validate independent review CSVs and compare two reviewers without adjudicating them."""
import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path


EXPECTED_CASES = {"ST-004", "ST-005", "ST-017", "ST-074", "ST-075"}
EXPECTED_HEADER = [
    "case_id", "reviewer_id", "reviewed_at", "policy_version", "decision",
    "primary_rule", "secondary_findings", "required_evidence", "rationale",
    "policy_owner_resolution",
]
DECISIONS = {"approve", "reject", "needs_more_info"}
RULES = {f"R{i}" for i in range(16)}


def validate_review(path):
    problems = []
    try:
        with Path(path).open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != EXPECTED_HEADER:
                return [f"header must exactly match review_template.csv: {EXPECTED_HEADER}"], {}
            rows = list(reader)
    except OSError as err:
        return [f"cannot read review file: {err}"], {}

    reviews = {}
    reviewers = set()
    for line, row in enumerate(rows, 2):
        case_id = (row.get("case_id") or "").strip()
        if case_id not in EXPECTED_CASES:
            problems.append(f"line {line}: unknown or blank case_id {case_id!r}")
            continue
        if case_id in reviews:
            problems.append(f"line {line}: duplicate case {case_id}")
        reviews[case_id] = row
        reviewer = (row.get("reviewer_id") or "").strip()
        if reviewer:
            reviewers.add(reviewer)
        else:
            problems.append(f"{case_id}: reviewer_id is required")
        for field in ("reviewed_at", "policy_version", "decision", "primary_rule",
                      "required_evidence", "rationale"):
            if not (row.get(field) or "").strip():
                problems.append(f"{case_id}: {field} is required")
        if (row.get("decision") or "").strip() not in DECISIONS:
            problems.append(f"{case_id}: invalid decision")
        if (row.get("primary_rule") or "").strip() not in RULES:
            problems.append(f"{case_id}: invalid primary_rule")
        stamp = (row.get("reviewed_at") or "").strip()
        if stamp:
            try:
                parsed_stamp = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if parsed_stamp.tzinfo is None or parsed_stamp.utcoffset() is None:
                    raise ValueError("timezone offset is required")
            except ValueError:
                problems.append(f"{case_id}: reviewed_at must be ISO-8601")
    if len(rows) != len(EXPECTED_CASES):
        problems.append(f"expected exactly {len(EXPECTED_CASES)} review rows, found {len(rows)}")
    missing = EXPECTED_CASES - set(reviews)
    if missing:
        problems.append("missing cases: " + ", ".join(sorted(missing)))
    if len(reviewers) > 1:
        problems.append("one review file must contain only one reviewer_id")
    return problems, reviews


def compare_reviews(path_a, path_b):
    problems_a, a = validate_review(path_a)
    problems_b, b = validate_review(path_b)
    problems = [f"reviewer A: {p}" for p in problems_a]
    problems.extend(f"reviewer B: {p}" for p in problems_b)
    if problems:
        return problems, []
    reviewer_a = next(iter(a.values()))["reviewer_id"].strip()
    reviewer_b = next(iter(b.values()))["reviewer_id"].strip()
    if reviewer_a == reviewer_b:
        return ["the two files must come from different reviewer IDs"], []
    disagreements = []
    for case_id in sorted(EXPECTED_CASES):
        left, right = a[case_id], b[case_id]
        if (left["decision"].strip(), left["primary_rule"].strip()) != (
                right["decision"].strip(), right["primary_rule"].strip()):
            disagreements.append(case_id)
    return [], disagreements


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reviewer_a")
    parser.add_argument("reviewer_b", nargs="?")
    args = parser.parse_args(argv)
    if args.reviewer_b:
        problems, disagreements = compare_reviews(args.reviewer_a, args.reviewer_b)
        for problem in problems:
            print("PROBLEM:", problem)
        if not problems:
            print("Compared 5 cases; primary decision/rule disagreements:",
                  ", ".join(disagreements) if disagreements else "none")
    else:
        problems, _ = validate_review(args.reviewer_a)
        for problem in problems:
            print("PROBLEM:", problem)
        if not problems:
            print("Review file is complete and valid.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
