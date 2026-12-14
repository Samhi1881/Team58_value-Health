"""Two simple baselines our system must beat.

majority:  always predict the most common (decision, rule) in the development labels.
keyword:   looks only at words in the bill text and the form, no extraction, no numbers:
           a missing form field -> R1; no money figure -> R2; the word "duplicate" -> R8;
           alcohol / personal words -> R11; otherwise approve R0. Decisions come from rules.yaml.
"""
import re
from collections import Counter

from app.extraction.regex_extractor import PROHIBITED_RE
from app.policy.loader import load_policy

FORM_FIELDS = ["employee_id", "grade", "trip_purpose", "travel_start", "travel_end", "submitted_at"]
MONEY_WORD_RE = re.compile(r"₹|\brs\b|\binr\b|\btotal\b", re.I)


def majority_baseline(train_labels):
    """Most common (decision, rule) pair; ties break alphabetically so it is deterministic."""
    counts = Counter(train_labels.values())
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


def keyword_baseline(claim, policy=None):
    """Returns (decision, rule_no, detail)."""
    policy = policy or load_policy()
    form = claim.get("form") or {}
    texts = [b.get("text") or "" for b in claim.get("bills") or []]
    joined = "\n".join(texts)

    def hit(rule_no, detail):
        return policy.rule(rule_no).decision, rule_no, detail

    if any(not form.get(f) for f in FORM_FIELDS):
        return hit("R1", "a claim form field is empty")
    if not texts or any(not MONEY_WORD_RE.search(t) for t in texts):
        return hit("R2", "a bill shows no amount")
    if re.search(r"\bduplicate\b", joined, re.I):
        return hit("R8", "the bill says duplicate")
    if PROHIBITED_RE.search(joined):
        return hit("R11", "the bill mentions alcohol or a personal item")
    return "approve", "R0", ""
