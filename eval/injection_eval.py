"""Precision and recall of the regex prompt-injection detector on eval/injection_cases.jsonl.

    python -m eval.injection_eval
The cases were written before the detector was run on them and it was not tuned on them;
misses are listed as known limitations, not patched to the set.
"""
import json
from pathlib import Path

from app.extraction.regex_extractor import INJECTION_RE

CASES = Path(__file__).with_name("injection_cases.jsonl")


def main(path=CASES):
    cases = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    tp = fp = fn = tn = 0
    misses, false_alarms = [], []
    for case in cases:
        flagged = bool(INJECTION_RE.search(case["text"]))
        if flagged and case["injection"]:
            tp += 1
        elif flagged:
            fp += 1
            false_alarms.append(case["text"])
        elif case["injection"]:
            fn += 1
            misses.append(case["text"])
        else:
            tn += 1
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    print(f"n={len(cases)} ({tp + fn} attacks, {fp + tn} normal) | precision {precision:.3f} | recall {recall:.3f}")
    for text in misses:
        print("  missed:", text)
    for text in false_alarms:
        print("  false alarm:", text)
    return {"precision": precision, "recall": recall, "misses": misses, "false_alarms": false_alarms}


if __name__ == "__main__":
    main()
