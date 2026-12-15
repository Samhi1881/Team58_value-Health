"""A simple, explainable confidence score for one claim's prediction (0 to 1).

It measures how much we trust the extracted facts, not the policy. Start at 1.0 per bill and
subtract a fixed penalty for each warning sign; the claim gets its weakest bill's score.
The penalties are hand-set, not learned or calibrated: eval/coverage.py shows how accuracy
changes if low-confidence claims are sent to a person (abstain) instead.
"""
PENALTY = {
    "missing_field": 0.3,        # per R2 field we could not read
    "missing_bill_number": 0.2,  # duplicate matching is weaker without a bill identifier
    "invalid_gstin": 0.2,         # malformed GSTIN needs manual verification
    "no_category": 0.2,
    "arithmetic_unknown": 0.1,   # no item lines, so totals could not be cross-checked
    "injection": 0.5,            # the text tries to instruct the system
    "llm_regex_disagree": 0.2,   # per field where the LLM and regex read different values
}
COMPARED_FIELDS = ["amount", "bill_date", "category", "bill_time"]
FALLBACK_CONFIDENCE = 0.3        # the engine was not used for this claim (baseline answer)


def bill_confidence(final, regex=None):
    """Returns (score, reasons). final: the BillRecord used; regex: the regex-only record, if different."""
    score, reasons = 1.0, []
    for field in final.missing:
        score -= PENALTY["missing_field"]
        reasons.append(f"missing {field}")
    if final.bill_number is None:
        score -= PENALTY["missing_bill_number"]
        reasons.append("missing bill_number (duplicate matching may be incomplete)")
    if final.gst_valid is False:
        score -= PENALTY["invalid_gstin"]
        reasons.append("invalid GSTIN (tax identity needs verification)")
    if final.category is None:
        score -= PENALTY["no_category"]
        reasons.append("no category")
    if final.arithmetic_ok is None:
        score -= PENALTY["arithmetic_unknown"]
        reasons.append("arithmetic not checkable")
    if final.injection_flag:
        score -= PENALTY["injection"]
        reasons.append("injection text")
    if regex is not None and final.source != "regex":
        for field in COMPARED_FIELDS:
            a, b = getattr(final, field), getattr(regex, field)
            if a is not None and b is not None and a != b:
                score -= PENALTY["llm_regex_disagree"]
                reasons.append(f"LLM and regex disagree on {field}")
    return max(0.0, round(score, 2)), reasons


def claim_confidence(finals, regexes, source):
    """Weakest bill wins. A claim with no bills, or not decided by the engine, is low confidence."""
    if source != "engine":
        return FALLBACK_CONFIDENCE, [f"decided by {source}"]
    if not finals:
        return 0.0, ["no bills"]
    if len(finals) != len(regexes):
        return 0.0, [f"extraction alignment error: {len(finals)} final bill(s) but {len(regexes)} regex bill(s); manual review required"]
    scored = [bill_confidence(f, r) for f, r in zip(finals, regexes)]
    score = min(s for s, _ in scored)
    reasons = sorted({reason for _, rs in scored for reason in rs})
    return score, reasons
