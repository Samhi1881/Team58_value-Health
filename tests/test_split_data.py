"""Tests for the employee-grouped sealed data split."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from split_data import split_claim_rows


class SplitDataTests(unittest.TestCase):
    def test_employee_ids_do_not_overlap_between_splits(self):
        rows = []
        for employee_number in range(1, 16):
            for claim_number in range(3):
                rows.append({
                    "claim_id": f"CLM{employee_number:02d}{claim_number}",
                    "employee_id": f"EMP{employee_number:02d}",
                })

        dev_rows, test_rows = split_claim_rows(rows, seed=58)

        dev_employees = {row["employee_id"] for row in dev_rows}
        test_employees = {row["employee_id"] for row in test_rows}

        self.assertTrue(dev_rows)
        self.assertTrue(test_rows)
        self.assertEqual(dev_employees.intersection(test_employees), set())
        self.assertEqual(len(dev_rows) + len(test_rows), len(rows))

    def test_split_is_reproducible_for_same_seed(self):
        rows = [
            {"claim_id": f"CLM{i:03d}", "employee_id": f"EMP{i % 8:02d}"}
            for i in range(40)
        ]

        first = split_claim_rows(rows, seed=58)
        second = split_claim_rows(rows, seed=58)

        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
