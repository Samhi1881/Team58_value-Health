"""Integration tests for the ValueHealth PostgreSQL data layer.

Run from the repository root:
    py -m unittest discover -s tests -v

The tests use savepoints and roll back their changes; they do not alter
the generated dataset.
"""
import os
import unittest
import uuid

import psycopg
from psycopg.types.json import Jsonb
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation


def connect():
    return psycopg.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "valuehealth"),
        user=os.getenv("DB_USER", "valuehealth"),
        password=os.getenv("DB_PASSWORD", "valuehealth_local"),
    )


class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = connect()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def test_duplicate_bill_is_rejected(self):
        row = self.conn.execute(
            """
            SELECT claim_id, vendor, bill_number, bill_date, amount,
                   category, gst_number, raw_bill
            FROM bills
            LIMIT 1
            """
        ).fetchone()
        self.assertIsNotNone(row, "Load generated bills before running tests.")

        with self.assertRaises(UniqueViolation):
            with self.conn.transaction():
                self.conn.execute(
                    """
                    INSERT INTO bills
                    (bill_id, claim_id, vendor, bill_number, bill_date,
                     amount, category, gst_number, raw_bill)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (str(uuid.uuid4()), *row[:-1], Jsonb(row[-1])),
                )

    def test_daily_meal_cap_query_finds_violations(self):
        count = self.conn.execute(
            """
            SELECT COUNT(*)
            FROM (
                SELECT c.employee_id, b.bill_date
                FROM bills b
                JOIN claims c ON c.claim_id = b.claim_id
                WHERE b.category = 'meal'
                GROUP BY c.employee_id, b.bill_date
                HAVING SUM(b.amount) > 800
            ) AS violations
            """
        ).fetchone()[0]
        self.assertGreater(count, 0, "Expected synthetic data to contain meal-cap cases.")

    def test_manager_note_generated_column_tracks_raw_bill(self):
        row = self.conn.execute(
            "SELECT bill_id, raw_bill FROM bills LIMIT 1"
        ).fetchone()
        self.assertIsNotNone(row, "Load generated bills before running tests.")

        note = "Weekend client deployment support"
        with self.conn.transaction():
            self.conn.execute(
                """
                UPDATE bills
                SET raw_bill = COALESCE(raw_bill, '{}'::jsonb) || %s
                WHERE bill_id = %s
                """,
                (Jsonb({"manager_note": note}), row["bill_id"]),
            )
            generated = self.conn.execute(
                "SELECT manager_note FROM bills WHERE bill_id = %s",
                (row["bill_id"],),
            ).fetchone()
            self.assertEqual(generated["manager_note"], note)

    def test_non_positive_history_amount_is_rejected(self):
        with self.assertRaises(CheckViolation):
            with self.conn.transaction():
                self.conn.execute(
                    """
                    INSERT INTO claims_history
                    (employee_id, bill_date, vendor, bill_number, amount, category)
                    VALUES (%s, CURRENT_DATE, %s, %s, %s, %s)
                    """,
                    ("TEST_EMP", "Test Vendor", str(uuid.uuid4()), 0, "meal"),
                )

    def test_claim_requires_existing_employee(self):
        with self.assertRaises(ForeignKeyViolation):
            with self.conn.transaction():
                self.conn.execute(
                    """
                    INSERT INTO claims
                    (claim_id, employee_id, grade, trip_purpose,
                     travel_start, travel_end, submitted_at)
                    VALUES (%s, %s, %s, %s, CURRENT_DATE, CURRENT_DATE, CURRENT_DATE)
                    """,
                    (str(uuid.uuid4()), "EMP_DOES_NOT_EXIST", "G1", "test"),
                )

    def test_bill_requires_existing_claim(self):
        with self.assertRaises(ForeignKeyViolation):
            with self.conn.transaction():
                self.conn.execute(
                    """
                    INSERT INTO bills
                    (bill_id, claim_id, vendor, bill_number, bill_date,
                     amount, category, gst_number, raw_bill)
                    VALUES (%s, %s, %s, %s, CURRENT_DATE, %s, %s, %s, %s)
                    """,
                    (
                        str(uuid.uuid4()), "CLAIM_DOES_NOT_EXIST",
                        "Test Vendor", str(uuid.uuid4()), 100, "meal", None, Jsonb({}),
                    ),
                )

    def test_travel_end_cannot_precede_travel_start(self):
        employee_id = self.conn.execute(
            "SELECT employee_id FROM employees LIMIT 1"
        ).fetchone()
        self.assertIsNotNone(employee_id, "Load generated employees before running tests.")

        with self.assertRaises(CheckViolation):
            with self.conn.transaction():
                self.conn.execute(
                    """
                    INSERT INTO claims
                    (claim_id, employee_id, grade, trip_purpose,
                     travel_start, travel_end, submitted_at)
                    VALUES (%s, %s, %s, %s, DATE '2026-12-10',
                            DATE '2026-12-09', DATE '2026-12-11')
                    """,
                    (str(uuid.uuid4()), employee_id[0], "G1", "test"),
                )

    def test_invalid_history_category_is_rejected(self):
        with self.assertRaises(CheckViolation):
            with self.conn.transaction():
                self.conn.execute(
                    """
                    INSERT INTO claims_history
                    (employee_id, bill_date, vendor, bill_number, amount, category)
                    VALUES (%s, CURRENT_DATE, %s, %s, %s, %s)
                    """,
                    ("TEST_EMP", "Test Vendor", str(uuid.uuid4()), 100, "invalid"),
                )


if __name__ == "__main__":
    unittest.main()
