"""Read and write the files in docs/data-contract.md."""
import csv
import hashlib
import json

PRED_HEADER = ["claim_id", "decision", "rule_no", "reason"]
LABEL_HEADER = ["claim_id", "decision", "rule_no"]


def load_claims(path):
    """List of claim dicts. A line that is not valid JSON is kept as {"claim_id": None, "_error": ...}."""
    claims = []
    with open(path, encoding="utf-8") as handle:
        for n, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                claims.append(json.loads(line))
            except json.JSONDecodeError as err:
                claims.append({"claim_id": None, "_error": f"line {n}: {err}"})
    return claims


def load_labels(path):
    """{claim_id: (decision, rule_no)}"""
    with open(path, newline="", encoding="utf-8") as handle:
        return {r["claim_id"]: (r["decision"], r["rule_no"]) for r in csv.DictReader(handle)}


def load_predictions(path):
    """{claim_id: (decision, rule_no, reason)}"""
    with open(path, newline="", encoding="utf-8") as handle:
        return {r["claim_id"]: (r["decision"], r["rule_no"], r["reason"]) for r in csv.DictReader(handle)}


def write_predictions(path, rows):
    """rows: list of (claim_id, decision, rule_no, reason)."""
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(PRED_HEADER)
        writer.writerows(rows)


def sha256_file(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()
