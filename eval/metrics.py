"""Scores for predictions against labels. A claim with no prediction counts as wrong."""
from collections import Counter

DECISIONS = ["approve", "reject", "needs_more_info"]

# What each kind of mistake costs in practice, keyed by (gold decision, predicted decision).
# Ordered from most to least harmful; a right decision under the wrong rule is listed last.
ERROR_TYPES = {
    ("reject", "approve"): "false_approval",                # money paid that policy forbids
    ("needs_more_info", "approve"): "false_approval",       # paid without the required document
    ("approve", "reject"): "false_rejection",               # a valid claim refused
    ("needs_more_info", "reject"): "premature_rejection",   # refused where the employee could fix it
    ("approve", "needs_more_info"): "unnecessary_info_request",
    ("reject", "needs_more_info"): "delayed_rejection",     # asks for more when it should refuse
}
ERROR_ORDER = ["false_approval", "false_rejection", "premature_rejection",
               "unnecessary_info_request", "delayed_rejection", "wrong_rule", "missing_prediction"]


def macro_f1(pairs):
    """pairs: list of (gold_decision, predicted_decision). Mean F1 over the 3 decisions."""
    scores = []
    for d in DECISIONS:
        tp = sum(1 for g, p in pairs if g == d and p == d)
        fp = sum(1 for g, p in pairs if g != d and p == d)
        fn = sum(1 for g, p in pairs if g == d and p != d)
        scores.append(0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn))
    return sum(scores) / len(scores)


def error_type(g_dec, g_rule, p_dec, p_rule):
    """Name of the mistake for one claim, or None if decision and rule are both right."""
    if p_dec not in DECISIONS:
        return "missing_prediction"
    if g_dec != p_dec:
        return ERROR_TYPES[(g_dec, p_dec)]
    return "wrong_rule" if g_rule != p_rule else None


def error_breakdown(rows):
    """rows: (claim_id, gold_dec, gold_rule, pred_dec, pred_rule). Count and claim ids per error type."""
    out = {t: [] for t in ERROR_ORDER}
    for cid, g_dec, g_rule, p_dec, p_rule in rows:
        kind = error_type(g_dec, g_rule, p_dec, p_rule)
        if kind:
            out[kind].append(cid)
    return {t: {"count": len(ids), "claims": ids} for t, ids in out.items()}


def evaluate(gold, pred):
    """gold: {id: (decision, rule)}; pred: {id: (decision, rule, ...)}. Returns a dict of metrics."""
    ids = sorted(gold)
    n = len(ids)
    rows = []
    for cid in ids:
        g_dec, g_rule = gold[cid]
        p_dec, p_rule = pred[cid][:2] if cid in pred else ("<missing>", "<missing>")
        rows.append((cid, g_dec, g_rule, p_dec, p_rule))

    confusion = {g: Counter() for g in DECISIONS}
    for _, g_dec, _, p_dec, _ in rows:
        confusion.setdefault(g_dec, Counter())[p_dec] += 1

    per_rule = {}
    for _, g_dec, g_rule, p_dec, p_rule in rows:
        correct, total = per_rule.get(g_rule, (0, 0))
        per_rule[g_rule] = (correct + (g_dec == p_dec and g_rule == p_rule), total + 1)

    return {
        "n": n,
        "decision_accuracy": sum(r[1] == r[3] for r in rows) / n,
        "rule_accuracy": sum(r[2] == r[4] for r in rows) / n,
        "joint_accuracy": sum(r[1] == r[3] and r[2] == r[4] for r in rows) / n,
        "macro_f1": macro_f1([(r[1], r[3]) for r in rows]),
        "confusion": {g: dict(c) for g, c in confusion.items()},
        "per_rule": dict(sorted(per_rule.items(), key=lambda kv: int(kv[0][1:]))),
        "errors": [r for r in rows if r[1] != r[3] or r[2] != r[4]],
        "error_breakdown": error_breakdown(rows),
        "unexpected_ids": sorted(set(pred) - set(gold)),
    }


def format_report(m, title="results"):
    lines = [f"## {title} (n={m['n']})", "",
             f"decision accuracy {m['decision_accuracy']:.3f} | rule accuracy {m['rule_accuracy']:.3f} | "
             f"joint accuracy {m['joint_accuracy']:.3f} | macro-F1 {m['macro_f1']:.3f}", "",
             "confusion (rows = gold, cols = predicted):",
             "gold \\ pred | " + " | ".join(DECISIONS + ["<missing>"])]
    for g in DECISIONS:
        c = m["confusion"].get(g, {})
        lines.append(f"{g} | " + " | ".join(str(c.get(p, 0)) for p in DECISIONS + ["<missing>"]))
    lines += ["", "per-rule joint accuracy: " +
              ", ".join(f"{r} {c}/{t}" for r, (c, t) in m["per_rule"].items())]
    lines += ["", "error breakdown: " + ", ".join(
        f"{t} {v['count']}" for t, v in m["error_breakdown"].items() if v["count"] or t == "false_approval")]
    if m["errors"]:
        lines += ["", "errors (claim, gold, predicted):"]
        lines += [f"  {cid}: {gd}/{gr} -> {pd}/{pr}" for cid, gd, gr, pd, pr in m["errors"]]
    return "\n".join(lines)
