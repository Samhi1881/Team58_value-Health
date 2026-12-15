"""Field-level extraction accuracy against hand-written gold fields (eval/extraction_gold.jsonl).

    python -m eval.extraction_eval            # regex only
    python -m eval.extraction_eval --llm      # regex and regex+LLM side by side

The gold set holds one entry per distinct bill text (24 dev, 51 test): dev claims clone the
reviewed fixtures, so scoring every dev bill would count the same text many times. Gold values
were read off the printed bill text, not copied from extractor output. Where the text is
genuinely ambiguous the gold lists every acceptable value (e.g. a PNR as bill number or null).
The extractor was not changed after these scores were seen.

The LLM path repeats app.extraction.llm_extractor.extract_bill step by step so that each call's
outcome (ok / error / skipped because the injection detector fired) and its latency are counted
instead of being hidden by the fallback.
"""
import argparse
import json
import time
from datetime import date
from pathlib import Path

from app.extraction import llm_extractor
from app.extraction.regex_extractor import extract_regex

GOLD = Path(__file__).with_name("extraction_gold.jsonl")
CLAIMS = {"dev": "data/dev_claims.jsonl", "test": "data/test_claims.jsonl"}
FIELDS = ["vendor", "bill_number", "bill_date", "bill_time", "amount", "category", "gst_number",
          "train_class", "nights", "approval_ref", "airport_trip", "has_prohibited_item"]


def load_gold(path=GOLD):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def bill_texts(paths=CLAIMS):
    texts = {}
    for path in paths.values():
        for line in open(path, encoding="utf-8"):
            if line.strip():
                for bill in json.loads(line).get("bills") or []:
                    texts[bill["bill_id"]] = bill.get("text") or ""
    return texts


def norm(value):
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        value = " ".join(value.split()).lower()
        return value or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return round(float(value), 2)
    return value


def field_correct(predicted, gold):
    accepted = gold if isinstance(gold, list) else [gold]
    return norm(predicted) in [norm(g) for g in accepted]


def llm_extract(text, cfg):
    """(record, status, seconds or None). status: ok | cached | error | injection_skip."""
    regex_rec = extract_regex(text)
    if regex_rec.injection_flag:
        return regex_rec, "injection_skip", None
    raw_key = (f"{llm_extractor.PROMPT_VERSION}|{cfg['provider']}|{cfg['model']}|"
               f"{llm_extractor.SYSTEM_PROMPT}|bill|{text}")
    import hashlib
    cached = (llm_extractor.CACHE_DIR / f"{hashlib.sha256(raw_key.encode()).hexdigest()}.json").exists()
    start = time.perf_counter()
    try:
        fields = llm_extractor.call_llm(cfg, text)
    except Exception as err:
        return regex_rec, f"error: {getattr(err, 'code', None) or type(err).__name__}", None
    seconds = None if cached else time.perf_counter() - start
    return llm_extractor.merge(regex_rec, fields, text), "cached" if cached else "ok", seconds


def score(records, gold_rows):
    """records: {bill_id: BillRecord}. Per-field and per-bill accuracy, split by dev/test."""
    out = {}
    for split in ("dev", "test", "all"):
        rows = [g for g in gold_rows if split == "all" or g["split"] == split]
        per_field = {f: sum(field_correct(getattr(records[g["bill_id"]], f), g[f]) for g in rows) / len(rows)
                     for f in FIELDS}
        all_right = sum(all(field_correct(getattr(records[g["bill_id"]], f), g[f]) for f in FIELDS)
                        for g in rows)
        out[split] = {"n_bills": len(rows), "per_field": per_field,
                      "field_accuracy": sum(per_field.values()) / len(FIELDS),
                      "bill_exact_match": all_right / len(rows)}
    return out


def errors(records, gold_rows):
    return [{"bill_id": g["bill_id"], "field": f, "gold": g[f],
             "predicted": norm(getattr(records[g["bill_id"]], f))}
            for g in gold_rows for f in FIELDS
            if not field_correct(getattr(records[g["bill_id"]], f), g[f])]


def run(use_llm=False):
    gold_rows, texts = load_gold(), bill_texts()
    regex = {g["bill_id"]: extract_regex(texts[g["bill_id"]]) for g in gold_rows}
    result = {"fields": FIELDS, "regex": score(regex, gold_rows), "regex_errors": errors(regex, gold_rows)}
    if not use_llm:
        return result
    cfg = llm_extractor.llm_config()
    if cfg is None:
        result["llm"] = None
        result["llm_note"] = "LLM not configured (.env); only regex was scored"
        return result
    llm, calls = {}, []
    for g in gold_rows:
        record, status, seconds = llm_extract(texts[g["bill_id"]], cfg)
        llm[g["bill_id"]] = record
        calls.append({"bill_id": g["bill_id"], "status": status, "seconds": seconds})
    latencies = sorted(c["seconds"] for c in calls if c["seconds"] is not None)
    result.update({
        "llm": score(llm, gold_rows), "llm_errors": errors(llm, gold_rows),
        "llm_model": f"{cfg['provider']}/{cfg['model']}",
        "llm_calls": {s: sum(c["status"] == s for c in calls)
                      for s in sorted({c["status"] for c in calls})},
        "llm_latency_s": {"n_uncached": len(latencies),
                          "median": latencies[len(latencies) // 2] if latencies else None,
                          "p90": latencies[int(len(latencies) * 0.9) - 1] if latencies else None,
                          "max": latencies[-1] if latencies else None},
        "llm_call_log": calls,
    })
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", action="store_true", help="also score regex+LLM (uses the API)")
    args = parser.parse_args()
    res = run(args.llm)
    systems = ["regex"] + (["llm"] if res.get("llm") else [])
    print("| field | " + " | ".join(f"{s} dev | {s} test" for s in systems) + " |")
    print("|---|" + "---:|" * (2 * len(systems)))
    for f in FIELDS + ["field_accuracy", "bill_exact_match"]:
        cells = []
        for s in systems:
            for split in ("dev", "test"):
                block = res[s][split]
                cells.append(f"{(block['per_field'].get(f) if f in FIELDS else block[f]):.3f}")
        print(f"| {f} | " + " | ".join(cells) + " |")
    if res.get("llm"):
        print("LLM calls:", res["llm_calls"], "latency:", res["llm_latency_s"])


if __name__ == "__main__":
    main()
