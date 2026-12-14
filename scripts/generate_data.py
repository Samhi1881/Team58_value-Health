"""Generate fictional expense claims and 50,000 history rows."""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 58
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "generated"
OUT.mkdir(parents=True, exist_ok=True)

random.seed(SEED)
vendors = ["Blue Mango Cafe", "Metro Cabs", "Cedar Stay", "Rapid Rail", "Olive Kitchen"]
categories = ["meal", "cab", "hotel", "train"]
grades = ["G1", "G2", "G3", "G4"]
purposes = ["client meeting", "training", "conference", "site visit"]
base_date = date(2026, 1, 1)

def write_csv(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

claims = []
bills = []
for i in range(1, 101):
    claim_id = f"CLM{i:04d}"
    employee_id = f"EMP{random.randint(1, 25):03d}"
    start = base_date + timedelta(days=random.randint(0, 300))
    end = start + timedelta(days=random.randint(0, 4))
    category = random.choice(categories)
    vendor = random.choice(vendors)
    amount = random.choice([350, 650, 799, 801, 1200, 2500, 4200, 5500])
    bill_date = start + timedelta(days=random.randint(0, (end - start).days))
    bill_number = f"BILL-{i:05d}"
    # Add a few deliberate exact duplicates for duplicate-rule testing.
    if i in (20, 45, 70):
        previous = bills[i - 2]
        vendor, bill_number, bill_date, amount = (
            previous["vendor"], previous["bill_number"],
            previous["bill_date"], previous["amount"]
        )
    # Duplicate rows reuse a date string from the earlier bill; convert it
    # back to a date before doing date arithmetic.
    submission_base = bill_date if isinstance(bill_date, date) else date.fromisoformat(bill_date)
    claims.append({
        "claim_id": claim_id, "employee_id": employee_id,
        "grade": random.choice(grades), "trip_purpose": random.choice(purposes),
        "travel_start": start.isoformat(), "travel_end": end.isoformat(),
        "submitted_at": (submission_base + timedelta(days=random.randint(1, 20))).isoformat()
    })
    bills.append({
        "bill_id": f"BILLROW{i:04d}", "claim_id": claim_id,
        "vendor": vendor, "bill_number": bill_number,
        "bill_date": bill_date if isinstance(bill_date, str) else bill_date.isoformat(),
        "amount": f"{float(amount):.2f}",
        "category": category, "gst_number": "" if i % 13 == 0 else "29ABCDE1234F1Z5",
        "raw_bill": '{"source":"synthetic","ocr_quality":"normal"}'
    })

history = []
for i in range(1, 50001):
    history.append({
        "employee_id": f"EMP{random.randint(1, 500):03d}",
        "bill_date": (base_date + timedelta(days=random.randint(0, 900))).isoformat(),
        "vendor": random.choice(vendors),
        "bill_number": f"HIST-{i:06d}",
        "amount": f"{random.randint(150, 12000)}.00",
        "category": random.choice(categories)
    })

write_csv(OUT / "claims.csv", claims, list(claims[0]))
write_csv(OUT / "bills.csv", bills, list(bills[0]))
write_csv(OUT / "claims_history.csv", history, list(history[0]))
print(f"Generated {len(claims)} claims, {len(bills)} bills and {len(history)} history rows.")
print(f"Seed: {SEED}. Output: {OUT}")
