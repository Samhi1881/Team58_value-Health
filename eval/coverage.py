"""Accuracy vs coverage: what if claims below a confidence threshold go to a person instead?

    python -m eval.coverage --labels data/dev_labels.csv --pred predictions/dev_predictions.csv
Reads the confidence from <pred>.trace.jsonl (written by eval/predict.py).
coverage = share of claims decided automatically; accuracy = joint accuracy on those claims.
"""
import argparse
import json

from eval.data_io import load_labels, load_predictions
from eval.predict import trace_path

THRESHOLDS = [0.0, 0.3, 0.5, 0.7, 0.9]


def coverage_table(gold, pred, confidence, thresholds=THRESHOLDS):
    """[(threshold, coverage, accuracy_on_covered or None, n_covered)]"""
    table = []
    for t in thresholds:
        covered = [cid for cid in gold if confidence.get(cid, 0.0) >= t]
        correct = sum(1 for cid in covered if cid in pred and tuple(pred[cid][:2]) == gold[cid])
        accuracy = correct / len(covered) if covered else None
        table.append((t, len(covered) / len(gold), accuracy, len(covered)))
    return table


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--labels", required=True)
    parser.add_argument("--pred", required=True)
    args = parser.parse_args(argv)
    gold, pred = load_labels(args.labels), load_predictions(args.pred)
    with open(trace_path(args.pred), encoding="utf-8") as handle:
        confidence = {e["claim_id"]: e["confidence"] for e in map(json.loads, handle)}
    table = coverage_table(gold, pred, confidence)
    print(f"| min confidence (n={len(gold)}) | coverage | joint accuracy on covered | claims covered |")
    print("|---:|---:|---:|---:|")
    for t, cov, acc, n in table:
        print(f"| {t:.1f} | {cov:.3f} | {'-' if acc is None else f'{acc:.3f}'} | {n} |")
    return table


if __name__ == "__main__":
    main()
