"""Create a reproducible 70/30 claim split; do not tune on sealed_test.csv."""
import csv
import random
from pathlib import Path

SEED = 58
ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "generated" / "claims.csv"
OUT = ROOT / "data" / "sealed"
OUT.mkdir(parents=True, exist_ok=True)

with SOURCE.open(newline="", encoding="utf-8") as handle:
    rows = list(csv.DictReader(handle))

random.Random(SEED).shuffle(rows)
test_count = max(30, round(len(rows) * 0.30))
test_rows = rows[:test_count]
dev_rows = rows[test_count:]

def save(name, data):
    with (OUT / name).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(data)

save("dev_claims.csv", dev_rows)
save("sealed_test.csv", test_rows)
print(f"Development claims: {len(dev_rows)}")
print(f"Sealed test claims: {len(test_rows)}")
print("Do not inspect or tune against sealed_test.csv.")
