"""Score predictions next to the baselines. Offline: reads files only, never calls an LLM.

    python -m eval.run_eval --split dev
    python -m eval.run_eval --split test --final      # only for the one final run

Test split guard: refuses without --final; aborts if the SHA-256 of the test labels differs
from the committed .sha256 file; appends every test run to eval/test_runs.log.
"""
import argparse
import datetime
import json
import subprocess
import sys

from eval.baselines import keyword_baseline, majority_baseline
from eval.data_io import load_claims, load_labels, load_predictions, sha256_file
from eval.metrics import evaluate, format_report

DEFAULTS = {
    "dev": {"claims": "data/dev_claims.jsonl", "labels": "data/dev_labels.csv",
            "pred": "predictions/dev_predictions.csv"},
    "test": {"claims": "data/test_claims.jsonl", "labels": "data/test_labels.csv",
             "pred": "predictions/test_predictions.csv"},
}
DEV_LABELS = "data/dev_labels.csv"
TEST_LOG = "eval/test_runs.log"


def git_commit():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except Exception:
        return "unknown"


def guard_test_split(labels_path, hash_path, final):
    """Raises SystemExit unless this is an allowed final test run with untouched labels."""
    if not final:
        sys.exit("Refusing to score the test split without --final. Tune on dev only.")
    try:
        expected = open(hash_path, encoding="utf-8").read().split()[0].lower()
    except (FileNotFoundError, IndexError):
        sys.exit(f"Missing or empty {hash_path}; record the test labels hash first.")
    actual = sha256_file(labels_path)
    if actual != expected:
        sys.exit(f"ABORT: {labels_path} SHA-256 {actual} does not match {hash_path} ({expected}).")
    return actual


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test"], required=True)
    parser.add_argument("--final", action="store_true")
    parser.add_argument("--claims")
    parser.add_argument("--labels")
    parser.add_argument("--pred")
    parser.add_argument("--train-labels", default=DEV_LABELS, help="labels the majority baseline learns from")
    parser.add_argument("--hash-file")
    parser.add_argument("--log", default=TEST_LOG)
    parser.add_argument("--json-out", help="optional: write all metrics as JSON")
    args = parser.parse_args(argv)
    paths = {k: getattr(args, k) or v for k, v in DEFAULTS[args.split].items()}

    labels_hash = None
    if args.split == "test":
        labels_hash = guard_test_split(paths["labels"], args.hash_file or paths["labels"] + ".sha256", args.final)

    gold = load_labels(paths["labels"])
    claims = {c["claim_id"]: c for c in load_claims(paths["claims"]) if c.get("claim_id")}
    majority = majority_baseline(load_labels(args.train_labels))
    systems = {
        "system": load_predictions(paths["pred"]),
        "baseline: majority": {cid: majority for cid in gold},
        "baseline: keyword": {cid: keyword_baseline(claims[cid])[:2] for cid in gold if cid in claims},
    }
    results = {name: evaluate(gold, pred) for name, pred in systems.items()}

    print(f"| {args.split} (n={len(gold)}) | decision acc | rule acc | joint acc | macro-F1 |")
    print("|---|---:|---:|---:|---:|")
    for name, m in results.items():
        print(f"| {name} | {m['decision_accuracy']:.3f} | {m['rule_accuracy']:.3f} | "
              f"{m['joint_accuracy']:.3f} | {m['macro_f1']:.3f} |")
    print()
    print(format_report(results["system"], f"system on {args.split}"))

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump(results, handle, indent=2, default=list)
    if args.split == "test":
        entry = {"time": datetime.datetime.now().isoformat(timespec="seconds"), "commit": git_commit(),
                 "labels_sha256": labels_hash, "pred_sha256": sha256_file(paths["pred"]),
                 "scores": {k: {m: round(v[m], 4) for m in ("decision_accuracy", "rule_accuracy",
                                                              "joint_accuracy", "macro_f1")}
                            for k, v in results.items()}}
        with open(args.log, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
    return results


if __name__ == "__main__":
    main()
