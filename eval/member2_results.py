"""Member 2 results for the final presentation: metrics.json + four PNG charts.

    make predict SPLIT=dev && make predict SPLIT=test                 # with the LLM
    make predict SPLIT=dev NO_LLM=1 ... (see Makefile target `results`)
    python -m eval.member2_results [--no-llm-extraction]

Reads only real run outputs: the prediction CSVs and traces in predictions/, the gold extraction
fields, the hand-written retrieval queries and the injection cases. Nothing is typed in by hand.
Test labels are read only after their SHA-256 matches data/test_labels.csv.sha256.
"""
import argparse
import csv
import json
import re
from pathlib import Path

from app.policy.loader import load_policy
from app.rag.reason import PARTIAL_PREFIX, PREFIX, template_reason
from app.rag.retriever import BM25Retriever, KeywordRetriever, build_chunks
from eval import extraction_eval, injection_eval
from eval.data_io import load_labels, load_predictions
from eval.metrics import evaluate
from eval.retrieval_eval import QUERIES
from eval.run_eval import guard_test_split

OUT = Path("docs/results/member2")
LABELS = {"dev": "data/dev_labels.csv", "test": "data/test_labels.csv"}
PRED = {("dev", "llm"): "predictions/dev_predictions.csv",
        ("test", "llm"): "predictions/test_predictions.csv",
        ("dev", "rules"): "predictions/dev_nollm_predictions.csv",
        ("test", "rules"): "predictions/test_nollm_predictions.csv"}
RULE_RE = re.compile(r"\bR\d+\b")

# Palette: reference categorical slots 1-2 (blue, orange) on a white slide surface.
BLUE, ORANGE, INK, INK2, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e5e5e5"


# ---------------------------------------------------------------- metrics
def trace(pred_path):
    path = Path(pred_path).with_suffix("").as_posix() + ".trace.jsonl"
    return {e["claim_id"]: e for e in map(json.loads, open(path, encoding="utf-8"))}


def ranks(retriever, queries, k):
    out = []
    for q in queries:
        found = [r for r, _ in retriever.search(q["query"], k=k)]
        out.append(found.index(q["rule"]) + 1 if q["rule"] in found else None)
    return out


def rank_metrics(rank_list):
    n = len(rank_list)
    return {"n": n,
            "top1": sum(r == 1 for r in rank_list if r) / n,
            "top3": sum(r <= 3 for r in rank_list if r) / n,
            "mrr": sum(1 / r for r in rank_list if r) / n}


def retrieval_metrics(labels):
    chunks = build_chunks()
    k = len(chunks)
    systems = {"keyword": KeywordRetriever(chunks), "bm25": BM25Retriever(chunks)}
    hand = [json.loads(line) for line in open(QUERIES, encoding="utf-8") if line.strip()]
    result = {"n_rules_indexed": k, "hand_queries": {}, "claim_detail_queries": {}}
    for name, retriever in systems.items():
        r = ranks(retriever, hand, k)
        result["hand_queries"][name] = rank_metrics(r)
        result["hand_queries"][name]["per_rule_top1"] = {
            rule: sum(rr == 1 for rr, q in zip(r, hand) if q["rule"] == rule) / sum(q["rule"] == rule for q in hand)
            for rule in sorted({q["rule"] for q in hand}, key=lambda x: int(x[1:]))}
    # Realistic queries: the engine's own detail text for each claim, target = labelled rule.
    for split in ("dev", "test"):
        tr = trace(PRED[(split, "rules")])
        queries = [{"query": tr[cid]["detail"], "rule": rule} for cid, (_, rule) in labels[split].items()
                   if rule != "R0" and tr.get(cid, {}).get("detail")]
        result["claim_detail_queries"][split] = {
            name: rank_metrics(ranks(retriever, queries, k)) for name, retriever in systems.items()}
    return result


def citation_metrics(labels, policy):
    """Per split and mode: does the one-line reason cite the right rule, and who wrote it."""
    out = {}
    for (split, mode), path in PRED.items():
        preds, tr, gold = load_predictions(path), trace(path), labels[split]
        rows = {"n": len(gold), "one_rule_cited": 0, "cites_labelled_rule": 0, "cites_predicted_rule": 0,
                "prefix_matches_decision": 0, "llm_sentence_accepted": 0, "template": 0}
        for cid, (g_dec, g_rule) in gold.items():
            dec, rule, reason = preds[cid]
            cited = set(RULE_RE.findall(reason))
            rule_obj = policy.rule(rule)
            prefix = PARTIAL_PREFIX if dec == "approve" and rule_obj.partial else PREFIX[dec]
            rows["one_rule_cited"] += len(cited) == 1
            rows["cites_labelled_rule"] += cited == {g_rule}
            rows["cites_predicted_rule"] += cited == {rule}
            rows["prefix_matches_decision"] += reason.startswith(prefix)
            is_template = reason == template_reason(dec, rule_obj, tr[cid]["detail"])
            rows["template"] += is_template
            rows["llm_sentence_accepted"] += not is_template
        n = rows["n"]
        out[f"{split}_{mode}"] = {k: (v / n if k != "n" else v) for k, v in rows.items()}
    return out


def decision_metrics(labels):
    out = {}
    for (split, mode), path in PRED.items():
        m = evaluate(labels[split], load_predictions(path))
        out[f"{split}_{mode}"] = {k: m[k] for k in ("n", "decision_accuracy", "rule_accuracy",
                                                    "joint_accuracy", "macro_f1")}
        out[f"{split}_{mode}"]["errors"] = m["errors"]
        out[f"{split}_{mode}"]["sources"] = _sources(path)
    return out


def _sources(path):
    counts = {}
    for e in trace(path).values():
        counts[e["source"]] = counts.get(e["source"], 0) + 1
    return counts


# ---------------------------------------------------------------- charts
matplotlib = plt = None


def load_matplotlib():
    """Imported only when drawing, so the metric code (and its tests) need no matplotlib."""
    global matplotlib, plt
    import matplotlib as mpl
    mpl.use("Agg")
    import matplotlib.pyplot as pyplot
    import matplotlib.ticker  # noqa: F401
    matplotlib, plt = mpl, pyplot


def style(ax, xmax=1.0, pct=True):
    ax.set_xlim(0, xmax)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=INK2, length=0, labelsize=9)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    if pct:
        ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))


def hbars(ax, labels, series, title, xmax=1.0, pct=True, fmt="{:.0%}"):
    """Grouped horizontal bars. series: [(name, values, color)]. Values labelled at bar ends."""
    n = len(series)
    height = 0.8 / n
    for i, (name, values, color) in enumerate(series):
        ys = [y + (i - (n - 1) / 2) * height for y in range(len(labels))]
        ax.barh(ys, values, height=height * 0.85, color=color, label=name)
        for y, v in zip(ys, values):
            ax.text(v + xmax * 0.01, y, fmt.format(v), va="center", fontsize=8, color=INK)
    ax.set_yticks(range(len(labels)), labels, color=INK, fontsize=9)
    if not ax.yaxis_inverted():
        ax.invert_yaxis()
    ax.set_title(title, loc="left", fontsize=11, color=INK, pad=8)
    style(ax, xmax * 1.12 if pct else xmax, pct)
    if pct:
        ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0])


def legend(fig, series):
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for _, _, c in series]
    fig.legend(handles, [s[0] for s in series], loc="upper right", frameon=False, fontsize=9,
               ncol=len(series), labelcolor=INK)


def save(fig, name, note):
    fig.text(0.01, 0.01, note, fontsize=8, color=INK2, ha="left", va="bottom", wrap=True)
    fig.savefig(OUT / name, dpi=200, facecolor="white")
    plt.close(fig)


def chart_extraction(ex):
    fields = ex["fields"]
    has_llm = bool(ex.get("llm"))
    fig, axes = plt.subplots(1, 2, figsize=(11, 6), sharey=True)
    for ax, split in zip(axes, ("dev", "test")):
        series = [("Regex only", [ex["regex"][split]["per_field"][f] for f in fields], BLUE)]
        if has_llm:
            series.append(("Regex + Gemini", [ex["llm"][split]["per_field"][f] for f in fields], ORANGE))
        hbars(ax, fields, series, f"{split.capitalize()} bills (n = {ex['regex'][split]['n_bills']} distinct texts)")
    legend(fig, series)
    fig.suptitle("Bill extraction: per-field accuracy against hand-labelled fields", x=0.01, ha="left",
                 fontsize=13, color=INK)
    r, l = ex["regex"]["test"], (ex["llm"] or {}).get("test")
    note = (f"Test bills, all fields right: regex {r['bill_exact_match']:.1%}"
            + (f", regex+Gemini {l['bill_exact_match']:.1%}." if l else ".")
            + " Synthetic, templated bills; gold read off the printed text by the extractor's developer.")
    fig.tight_layout(rect=(0, 0.04, 1, 0.95))
    save(fig, "1_extraction_accuracy.png", note)


def chart_retrieval(rt):
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.2), sharey=True)
    metrics = ["top1", "top3", "mrr"]
    names = ["Top-1 hit", "Top-3 hit", "MRR"]
    blocks = [("Hand-written queries", rt["hand_queries"]),
              ("Dev claims: engine detail as query", rt["claim_detail_queries"]["dev"]),
              ("Test claims: engine detail as query", rt["claim_detail_queries"]["test"])]
    for ax, (title, block) in zip(axes, blocks):
        series = [("Keyword overlap (baseline)", [block["keyword"][m] for m in metrics], BLUE),
                  ("BM25", [block["bm25"][m] for m in metrics], ORANGE)]
        hbars(ax, names, series, f"{title} (n = {block['bm25']['n']})", fmt="{:.2f}")
        ax.xaxis.set_major_formatter(matplotlib.ticker.FormatStrFormatter("%.2f"))
    legend(fig, series)
    fig.suptitle(f"RAG rule retrieval over {rt['n_rules_indexed']} citable policy rules (R1-R15)", x=0.01,
                 ha="left", fontsize=13, color=INK)
    fig.tight_layout(rect=(0, 0.05, 1, 0.92))
    save(fig, "2_rag_retrieval.png",
         "MRR = mean of 1/rank of the correct rule. Hand queries: 2 per rule R1-R15, written by the retriever's "
         "developer (may be optimistic). Claim queries exclude R0 (approve, no rule to cite).")


def chart_citation(ct):
    keys = ["dev_rules", "dev_llm", "test_rules", "test_llm"]
    names = ["Dev, template reasons", "Dev, Gemini reasons", "Test, template reasons", "Test, Gemini reasons"]
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), sharey=True)
    series = [("Cites exactly one rule", [ct[k]["one_rule_cited"] for k in keys], BLUE),
              ("Cites the labelled rule", [ct[k]["cites_labelled_rule"] for k in keys], ORANGE)]
    hbars(axes[0], names, series, "Rule citation in the one-line reason")
    axes[0].legend(frameon=False, fontsize=9, loc="upper left", bbox_to_anchor=(0, -0.1), ncol=2, labelcolor=INK)
    src = [("Gemini sentence accepted", [ct[k]["llm_sentence_accepted"] for k in keys], ORANGE),
           ("Template (rejected or API failed)", [ct[k]["template"] for k in keys], BLUE)]
    hbars(axes[1], names, src, "Who wrote the reason (validator outcome)")
    axes[1].legend(frameon=False, fontsize=9, loc="upper left", bbox_to_anchor=(0, -0.1), ncol=2, labelcolor=INK)
    fig.suptitle("Citation and policy-rule correctness of generated reasons", x=0.01, ha="left",
                 fontsize=13, color=INK)
    fig.tight_layout(rect=(0, 0.05, 1, 0.92))
    save(fig, "3_citation_correctness.png",
         "An LLM sentence is kept only if it starts with the decision prefix, cites the engine's rule and no other, "
         "and uses only numbers from the facts; otherwise the template (which always cites the rule) is used.")


def chart_llm(dm, ex, inj):
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.8))
    keys = [("dev", "Dev"), ("test", "Test")]
    series = [("Regex only", [ex["regex"][s]["bill_exact_match"] for s, _ in keys], BLUE)]
    if ex.get("llm"):
        series.append(("Regex + Gemini", [ex["llm"][s]["bill_exact_match"] for s, _ in keys], ORANGE))
    hbars(axes[0], [f"{n} (n = {ex['regex'][s]['n_bills']} bills)" for s, n in keys], series,
          "Bills with all 12 fields right")
    axes[0].legend(frameon=False, fontsize=9, loc="upper left", bbox_to_anchor=(0, -0.1), ncol=2, labelcolor=INK)

    runs = ex.get("llm_runs") or []
    labels = [r["label"] for r in runs]
    ok = [r["ok"] / r["total"] for r in runs]
    fail = [r["failed"] / r["total"] for r in runs]
    hbars(axes[1], labels, [("Answered", ok, ORANGE), ("Failed, regex fallback used", fail, BLUE)],
          "Gemini extraction calls (75 bills)")
    axes[1].legend(frameon=False, fontsize=9, loc="upper left", bbox_to_anchor=(0, -0.1), ncol=2, labelcolor=INK)

    hbars(axes[2], ["Precision", "Recall"], [("Regex injection detector",
                                             [inj["precision"], inj["recall"]], BLUE)],
          f"Prompt-injection detector (n = {inj['n']})")
    fig.suptitle("LLM evaluation: accuracy, reliability and safety", x=0.01, ha="left", fontsize=13, color=INK)
    fig.tight_layout(rect=(0, 0.06, 1, 0.92))
    lat = ex.get("llm_latency_first_run") or {}
    save(fig, "4_llm_evaluation.png",
         f"Gemini model {ex.get('llm_model', 'n/a')}; median latency {lat.get('median', 0):.1f} s, "
         f"p90 {lat.get('p90', 0):.1f} s per uncached bill. Failures were HTTP 429 (rate limit); every "
         "failed call fell back to regex. Injected bills are never sent to the LLM. End-to-end decision accuracy "
         f"is {dm['test_llm']['joint_accuracy']:.0%} with and without Gemini, by construction (see README).")


# ---------------------------------------------------------------- main
def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-llm-extraction", action="store_true", help="score regex extraction only")
    args = parser.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    policy = load_policy()
    test_hash = guard_test_split(LABELS["test"], LABELS["test"] + ".sha256", final=True)
    labels = {s: load_labels(p) for s, p in LABELS.items()}

    ex = extraction_eval.run(use_llm=not args.no_llm_extraction)
    runs_path = OUT / "llm_extraction_runs.jsonl"
    if ex.get("llm"):
        calls = ex["llm_calls"]
        failed = sum(v for k, v in calls.items() if k.startswith("error"))
        if calls.get("cached", 0) < sum(calls.values()):     # only log runs that actually called the API
            with open(runs_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"calls": calls, "latency_s": ex["llm_latency_s"],
                                         "model": ex["llm_model"]}) + "\n")
    runs = [json.loads(line) for line in open(runs_path, encoding="utf-8")] if runs_path.exists() else []
    ex["llm_runs"] = []
    for i, run in enumerate(runs, 1):
        calls = run["calls"]
        failed = sum(v for k, v in calls.items() if k.startswith("error"))
        total = sum(calls.values())
        label = f"Run {i}: cold cache" if not calls.get("cached") else f"Run {i}: retry, cached ok"
        ex["llm_runs"].append({"label": label, "ok": total - failed - calls.get("injection_skip", 0),
                               "failed": failed, "total": total, "calls": calls})
    ex["llm_latency_first_run"] = runs[0]["latency_s"] if runs else None

    inj = injection_eval.main()
    inj["n"] = sum(1 for line in open(injection_eval.CASES, encoding="utf-8") if line.strip())
    rt = retrieval_metrics(labels)
    ct = citation_metrics(labels, policy)
    dm = decision_metrics(labels)

    metrics = {"test_labels_sha256": test_hash, "extraction": {k: v for k, v in ex.items() if k != "llm_call_log"},
               "retrieval": rt, "citation": ct, "decisions": dm, "injection": inj}
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=2, default=list), encoding="utf-8")
    load_matplotlib()
    chart_extraction(ex)
    chart_retrieval(rt)
    chart_citation(ct)
    chart_llm(dm, ex, inj)
    print(f"wrote {OUT}/metrics.json and 4 PNG charts")
    return metrics


if __name__ == "__main__":
    main()
