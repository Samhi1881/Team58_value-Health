"""Create a reproducible employee-grouped 70/30 claim split."""
import csv
import random
from collections import defaultdict
from pathlib import Path

SEED = 58
ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "generated" / "claims.csv"
OUT = ROOT / "data" / "sealed"


def split_claim_rows(rows, seed=SEED):
    """Split claims by employee so no employee crosses the split."""
    if not rows:
        raise ValueError("No claims supplied.")

    groups = defaultdict(list)
    for row in rows:
        groups[row["employee_id"]].append(row)

    employee_ids = list(groups)
    random.Random(seed).shuffle(employee_ids)

    target_test_count = max(30, round(len(rows) * 0.30))
    test_rows = []
    test_employees = set()

    for employee_id in employee_ids:
        if len(test_rows) >= target_test_count:
            break
        test_rows.extend(groups[employee_id])
        test_employees.add(employee_id)

    dev_rows = [
        row for row in rows
        if row["employee_id"] not in test_employees
    ]

    dev_employees = {row["employee_id"] for row in dev_rows}
    overlap = dev_employees.intersection(test_employees)
    if overlap:
        raise RuntimeError(f"Employee leakage detected: {sorted(overlap)}")

    return dev_rows, test_rows


def save(name, data, fields):
    with (OUT / name).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(data)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with SOURCE.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))

    if not rows:
        raise ValueError("No claims found. Run scripts/generate_data.py first.")

    dev_rows, test_rows = split_claim_rows(rows)
    save("dev_claims.csv", dev_rows, list(rows[0]))
    save("sealed_test.csv", test_rows, list(rows[0]))

    dev_employees = {row["employee_id"] for row in dev_rows}
    test_employees = {row["employee_id"] for row in test_rows}
    print(f"Development claims: {len(dev_rows)}")
    print(f"Sealed test claims: {len(test_rows)}")
    print(f"Development employees: {len(dev_employees)}")
    print(f"Sealed test employees: {len(test_employees)}")
    print("Employee overlap: 0")
    print("Do not inspect or tune against sealed_test.csv.")


if __name__ == "__main__":
    main()
