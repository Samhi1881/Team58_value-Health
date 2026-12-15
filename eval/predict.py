"""Make predictions for a claims file: `make predict`.

    python -m eval.predict --claims data/test_claims.jsonl --out predictions/test_predictions.csv [--no-llm]

For each claim: extract every bill (LLM if configured, else regex), call Member 3's
app.engine.decide(claim, bills); if the engine is missing or fails on a claim, use the keyword
baseline for that claim. One bad claim never stops the run. Output is sorted by claim_id.
Also writes <out>.trace.jsonl: per claim the source, a confidence score and the extracted bills
(used by eval/coverage.py and for error analysis).
"""
import argparse
import json
import os
import sys

from app.extraction.confidence import claim_confidence
from app.extraction.llm_extractor import extract_bill
from app.extraction.regex_extractor import extract_regex
from app.policy.loader import load_policy
from app.rag.reason import make_reason
from eval.baselines import keyword_baseline
from eval.data_io import load_claims, write_predictions

LAST_RESORT = ("needs_more_info", "R1", "the claim could not be read")


def load_engine():
    """app.engine.decide, or None. A broken engine is reported, not hidden."""
    try:
        from app.engine import decide
        return decide
    except ModuleNotFoundError as err:
        if err.name not in ("app.engine",):
            print(f"WARNING: app.engine failed to import ({err}); using keyword baseline", file=sys.stderr)
        return None
    except Exception as err:
        print(f"WARNING: app.engine failed to import ({err!r}); using keyword baseline", file=sys.stderr)
        return None


def valid(result, policy):
    return (isinstance(result, tuple) and len(result) == 3 and result[0] in policy.labels
            and policy.is_active(result[1]))


def extract_all(claim, use_llm):
    """(final bills, regex-only bills). Empty lists if the claim's bills cannot be read."""
    try:
        texts = [b.get("text") or "" for b in claim.get("bills") or []]
        regex = [extract_regex(t) for t in texts]
        final = [extract_bill(t) for t in texts] if use_llm else regex
        return final, regex
    except Exception as err:
        print(f"WARNING: {claim.get('claim_id')}: bills could not be read ({err!r})", file=sys.stderr)
        return [], []


def predict_claim(claim, decide, policy, use_llm, bills=None):
    """Returns (decision, rule_no, detail, source) and never raises."""
    if decide is not None:
        try:
            if bills is None:
                bills = extract_all(claim, use_llm)[0]
            result = decide(claim, bills)
            if valid(result, policy):
                return (*result, "engine")
            print(f"WARNING: {claim.get('claim_id')}: engine returned {result!r}", file=sys.stderr)
        except Exception as err:
            print(f"WARNING: {claim.get('claim_id')}: engine failed ({err!r})", file=sys.stderr)
    try:
        return (*keyword_baseline(claim, policy), "keyword")
    except Exception:
        return (*LAST_RESORT, "last_resort")


def run(claims_path, out_path, use_llm=True):
    policy = load_policy()
    decide = load_engine()
    rows, sources, trace = [], {}, []
    for claim in load_claims(claims_path):
        cid = claim.get("claim_id")
        if not cid:
            print(f"WARNING: skipped a claim without claim_id ({claim.get('_error', 'no id')})", file=sys.stderr)
            continue
        finals, regexes = extract_all(claim, use_llm)
        decision, rule_no, detail, source = predict_claim(claim, decide, policy, use_llm, finals)
        confidence, why = claim_confidence(finals, regexes, source)
        trace.append({"claim_id": cid, "source": source, "confidence": confidence, "why": why,
                      "decision": decision, "rule_no": rule_no, "detail": detail,
                      "bills": [b.model_dump(mode="json") for b in finals]})
        try:
            reason = make_reason(decision, rule_no, detail, use_llm=use_llm, policy=policy)
        except Exception:
            reason = f"{decision} under {rule_no}"
        rows.append((cid, decision, rule_no, reason))
        sources[source] = sources.get(source, 0) + 1
    rows.sort(key=lambda r: r[0])
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    write_predictions(out_path, rows)
    with open(trace_path(out_path), "w", encoding="utf-8") as handle:
        for entry in sorted(trace, key=lambda e: e["claim_id"]):
            handle.write(json.dumps(entry) + "\n")
    print(f"wrote {len(rows)} predictions to {out_path}; sources: {sources}")
    return rows


def trace_path(out_path):
    return os.path.splitext(out_path)[0] + ".trace.jsonl"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--claims", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--no-llm", action="store_true", help="regex extraction and template reasons only")
    args = parser.parse_args()
    run(args.claims, args.out, use_llm=not args.no_llm)


if __name__ == "__main__":
    main()
