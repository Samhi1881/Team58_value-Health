"""Make predictions for a claims file: `make predict`.

    python -m eval.predict --claims data/test_claims.jsonl --out predictions/test_predictions.csv [--no-llm]

For each claim: extract every bill (LLM if configured, else regex), call Member 3's
app.engine.decide(claim, bills); if the engine is missing or fails on a claim, use the keyword
baseline for that claim. One bad claim never stops the run. Output is sorted by claim_id.
"""
import argparse
import os
import sys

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


def predict_claim(claim, decide, policy, use_llm):
    """Returns (decision, rule_no, detail, source) and never raises."""
    if decide is not None:
        try:
            extract = extract_bill if use_llm else extract_regex
            bills = [extract(b.get("text") or "") for b in claim.get("bills") or []]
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
    rows, sources = [], {}
    for claim in load_claims(claims_path):
        cid = claim.get("claim_id")
        if not cid:
            print(f"WARNING: skipped a claim without claim_id ({claim.get('_error', 'no id')})", file=sys.stderr)
            continue
        decision, rule_no, detail, source = predict_claim(claim, decide, policy, use_llm)
        try:
            reason = make_reason(decision, rule_no, detail, use_llm=use_llm, policy=policy)
        except Exception:
            reason = f"{decision} under {rule_no}"
        rows.append((cid, decision, rule_no, reason))
        sources[source] = sources.get(source, 0) + 1
    rows.sort(key=lambda r: r[0])
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    write_predictions(out_path, rows)
    print(f"wrote {len(rows)} predictions to {out_path}; sources: {sources}")
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--claims", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--no-llm", action="store_true", help="regex extraction and template reasons only")
    args = parser.parse_args()
    run(args.claims, args.out, use_llm=not args.no_llm)


if __name__ == "__main__":
    main()
