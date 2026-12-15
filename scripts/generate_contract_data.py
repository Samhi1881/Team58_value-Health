"""Generate contract-compatible dev/test JSONL claims and policy-derived labels.

The generator expands the team's reviewed 20-case fixture set, keeps employees
isolated between splits, adds missing-form-field variants, and labels every
claim by calling the production regex extractor and rule engine.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_CLAIMS = ROOT / "tests" / "fixtures" / "fixture_claims.jsonl"
FIXTURE_LABELS = ROOT / "tests" / "fixtures" / "fixture_labels.csv"
INDEPENDENT_TEST_CLAIMS = ROOT / "tests" / "fixtures" / "independent_test_claims.jsonl"
INDEPENDENT_TEST_LABELS = ROOT / "tests" / "fixtures" / "independent_test_labels.csv"
OUT = ROOT / "data"
# Running a script by path puts scripts/ on sys.path; add the repository root
# so imports such as `from app.engine import decide` work in PowerShell.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
ACTIVE_RULES = {f"R{i}" for i in range(16)}
LABEL_FIELDS = ["claim_id", "decision", "rule_no"]
REPEATS = 3
FORM_FIELDS = [
    "employee_id",
    "grade",
    "trip_purpose",
    "travel_start",
    "travel_end",
    "submitted_at",
]


def read_fixtures(path: Path = FIXTURE_CLAIMS) -> list[dict]:
    claims = []
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if line.strip():
                try:
                    claims.append(json.loads(line))
                except json.JSONDecodeError as err:
                    raise ValueError(f"Invalid fixture JSON on line {line_no}: {err}") from err
    if not claims:
        raise ValueError(f"No fixture claims found in {path}")
    return claims


def validate_fixture_labels(fixtures: list[dict], labels_path: Path = FIXTURE_LABELS) -> None:
    """Confirm the production engine agrees with independently reviewed labels."""
    with labels_path.open(encoding="utf-8-sig", newline="") as handle:
        expected = {
            row["claim_id"]: (row["decision"], row["rule_no"])
            for row in csv.DictReader(handle)
        }

    actual_ids = {claim["claim_id"] for claim in fixtures}
    if actual_ids != set(expected):
        raise RuntimeError("Fixture claims and reviewed fixture labels have different claim IDs")

    mismatches = []
    for claim in fixtures:
        decision, rule_no, _detail = label_claim(claim)
        expected_label = expected[claim["claim_id"]]
        if (decision, rule_no) != expected_label:
            mismatches.append(
                f"{claim['claim_id']}: reviewed={expected_label}, engine={(decision, rule_no)}"
            )
    if mismatches:
        raise RuntimeError("Engine does not match reviewed fixtures:\\n" + "\\n".join(mismatches))


def make_claim(source: dict, split: str, sequence: int, variant: str) -> dict:
    claim = deepcopy(source)
    claim_id = f"{split.upper()}-{sequence:05d}"
    claim["claim_id"] = claim_id
    form = claim.setdefault("form", {})
    # One employee per generated claim: grade is therefore stable, and the
    # employee-grouped split cannot leak identities between dev and test.
    if form.get("employee_id") is not None:
        form["employee_id"] = f"{split.upper()}EMP{sequence:05d}"
    for bill_no, bill in enumerate(claim.get("bills") or [], 1):
        bill["bill_id"] = f"{claim_id}-B{bill_no:02d}"
        # Keep repeated copies inside a claim identical, but avoid accidental
        # global duplicates caused by cloning the same fixture across splits.
        billText = bill.get("text") or ""
        bill["text"] = re.sub(
            r"(?im)^(\s*(?:bill|invoice|receipt)\s*(?:no\.?|number|#)?\s*[:#-]\s*)([A-Z0-9/-]+)",
            lambda match: f"{match.group(1)}{match.group(2)}-{claim_id}",
            billText,
        )
    if variant.startswith("missing:"):
        form[variant.split(":", 1)[1]] = None
    return claim


def build_claims(fixtures: list[dict], split: str) -> list[dict]:
    generated = []
    sequence = 1
    for fixture in fixtures:
        for repeat in range(REPEATS):
            generated.append(make_claim(fixture, split, sequence, f"fixture:{repeat}"))
            sequence += 1

    # Exercise every required form field, not only the missing-purpose fixture.
    complete = next(
        claim for claim in fixtures
        if all((claim.get("form") or {}).get(field) for field in FORM_FIELDS)
    )
    for field in FORM_FIELDS:
        for repeat in range(REPEATS):
            generated.append(make_claim(complete, split, sequence, f"missing:{field}"))
            sequence += 1
    return generated


def label_claim(claim: dict) -> tuple[str, str, str]:
    # Imports are deliberately local so the script's file-format helpers can
    # still be imported independently by tests and tooling.
    from app.engine import decide
    from app.extraction.regex_extractor import extract_regex

    bills = [extract_regex(item.get("text") or "") for item in claim.get("bills") or []]
    return decide(claim, bills)


def write_split(split: str, claims: list[dict]) -> Counter:
    OUT.mkdir(parents=True, exist_ok=True)
    claims_path = OUT / f"{split}_claims.jsonl"
    labels_path = OUT / f"{split}_labels.csv"
    labels = []
    counts = Counter()

    with claims_path.open("w", encoding="utf-8", newline="\n") as handle:
        for claim in claims:
            decision, rule_no, _detail = label_claim(claim)
            if rule_no not in ACTIVE_RULES:
                raise ValueError(f"{claim['claim_id']}: inactive or unknown label {rule_no}")
            if decision not in {"approve", "reject", "needs_more_info"}:
                raise ValueError(f"{claim['claim_id']}: invalid decision {decision}")
            handle.write(json.dumps(claim, ensure_ascii=False) + "\n")
            labels.append((claim["claim_id"], decision, rule_no))
            counts[rule_no] += 1

    with labels_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(LABEL_FIELDS)
        writer.writerows(labels)

    return counts


def validate_coverage(counts: Counter, split: str) -> None:
    missing = sorted(rule for rule in ACTIVE_RULES if counts[rule] < 3)
    if missing:
        raise RuntimeError(f"{split}: fewer than 3 generated examples for {', '.join(missing)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--seal-test",
        action="store_true",
        help="write the SHA256 fingerprint after generating and validating test labels",
    )
    args = parser.parse_args()

    # Fail clearly if the app package is not importable or the engine is broken.
    try:
        from app.policy.loader import load_policy
        policy = load_policy()
    except Exception as err:
        print(f"Could not load policy: {err}", file=sys.stderr)
        return 1

    active = {rule.id for rule in policy.active_rules()}
    if active != ACTIVE_RULES:
        print(
            f"Expected active rules R0-R15, found {sorted(active)}. "
            "Review the generator before using this policy version.",
            file=sys.stderr,
        )
        return 1

    dev_fixtures = read_fixtures()
    test_fixtures = read_fixtures(INDEPENDENT_TEST_CLAIMS)
    validate_fixture_labels(dev_fixtures, FIXTURE_LABELS)
    validate_fixture_labels(test_fixtures, INDEPENDENT_TEST_LABELS)
    print(f"Reviewed development fixture labels verified: {len(dev_fixtures)}")
    print(f"Independent test labels verified: {len(test_fixtures)}")
    all_counts = {}
    all_claim_ids = {}
    all_employees = {}

    for split in ("dev", "test"):
        if split == "dev":
            claims = build_claims(dev_fixtures, split)
        else:
            claims = [make_claim(claim, split, i, "independent") for i, claim in enumerate(test_fixtures, 1)]
        ids = [claim["claim_id"] for claim in claims]
        employees = [
            (claim.get("form") or {}).get("employee_id")
            for claim in claims
            if (claim.get("form") or {}).get("employee_id")
        ]
        if len(ids) != len(set(ids)):
            raise RuntimeError(f"{split}: duplicate claim IDs")
        # Missing employee IDs are intentional R1 test cases; ignore nulls
        # when checking uniqueness of IDs that are actually present.
        if len(employees) != len(set(employees)):
            raise RuntimeError(f"{split}: duplicate employee IDs")
        counts = write_split(split, claims)
        validate_coverage(counts, split)
        all_counts[split] = counts
        all_claim_ids[split] = set(ids)
        all_employees[split] = set(employees)

    if all_claim_ids["dev"] & all_claim_ids["test"]:
        raise RuntimeError("Claim ID leakage between dev and test")
    if all_employees["dev"] & all_employees["test"]:
        raise RuntimeError("Employee leakage between dev and test")

    print("Generated contract datasets:")
    for split in ("dev", "test"):
        total = sum(all_counts[split].values())
        print(f"  {split}: {total} claims; {len(all_counts[split])} labelled rule(s)")
        print("  rule coverage: " + ", ".join(
            f"{rule}={all_counts[split][rule]}" for rule in sorted(ACTIVE_RULES)
        ))
    print("Employee overlap: 0")
    print("Test split: independently authored scenarios; not cloned from development fixtures.")
    print(f"Files: {OUT / 'dev_claims.jsonl'}, {OUT / 'dev_labels.csv'}")
    print(f"       {OUT / 'test_claims.jsonl'}, {OUT / 'test_labels.csv'}")

    if args.seal_test:
        from eval.data_io import sha256_file
        digest = sha256_file(OUT / "test_labels.csv")
        (OUT / "test_labels.csv.sha256").write_text(
            f"{digest}  test_labels.csv\n", encoding="utf-8"
        )
        print(f"Test labels fingerprint written: {digest}")
    else:
        print("Test labels not sealed. Review the generated labels before using --seal-test.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
