"""Load generated CSV files into the local PostgreSQL database."""
import csv
import json
import os
from pathlib import Path
import psycopg

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "generated"
DB = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": int(os.getenv("DB_PORT", "5432")),
    "dbname": os.getenv("DB_NAME", "valuehealth"),
    "user": os.getenv("DB_USER", "valuehealth"),
    "password": os.getenv("DB_PASSWORD", "valuehealth_local"),
}

def read_rows(filename):
    with (DATA / filename).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))

claims = read_rows("claims.csv")
bills = read_rows("bills.csv")
history = read_rows("claims_history.csv")

with psycopg.connect(**DB) as conn:
    with conn.cursor() as cur:
        for row in claims:
            cur.execute(
                """INSERT INTO employees (employee_id, grade) VALUES (%s, %s)
                   ON CONFLICT (employee_id) DO NOTHING""",
                (row["employee_id"], row["grade"])
            )
            cur.execute(
                """INSERT INTO claims
                   (claim_id, employee_id, grade, trip_purpose, travel_start, travel_end, submitted_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (claim_id) DO NOTHING""",
                (row["claim_id"], row["employee_id"], row["grade"], row["trip_purpose"],
                 row["travel_start"], row["travel_end"], row["submitted_at"])
            )
        for row in bills:
            cur.execute(
                """INSERT INTO bills
                   (bill_id, claim_id, vendor, bill_number, bill_date, amount, category, gst_number, raw_bill)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (bill_id) DO NOTHING""",
                (row["bill_id"], row["claim_id"], row["vendor"], row["bill_number"],
                 row["bill_date"], row["amount"], row["category"], row["gst_number"],
                 json.dumps(json.loads(row["raw_bill"])))
            )
        # History has no natural unique key; truncate before deterministic reload.
        cur.execute("TRUNCATE claims_history RESTART IDENTITY")
        with cur.copy(
            "COPY claims_history (employee_id, bill_date, vendor, bill_number, amount, category) FROM STDIN"
        ) as copy:
            for row in history:
                copy.write_row((row["employee_id"], row["bill_date"], row["vendor"],
                                row["bill_number"], row["amount"], row["category"]))
print(f"Loaded {len(claims)} claims, {len(bills)} bills and {len(history)} history rows.")
