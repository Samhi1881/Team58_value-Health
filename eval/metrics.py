"""Scores for predictions against labels. A claim with no prediction counts as wrong."""
from collections import Counter

DECISIONS = ["approve", "reject", "needs_more_info"]


def macro_f1(pairs):
    """pairs: list of (gold_decision, predicted_decision). Mean F1 over the 3 decisions."""
    scores = []
    for d in DECISIONS:
        tp = sum(1 for g, p in pairs if g == d and p == d)
        fp = sum(1 for g, p in pairs if g != d and p == d)
        fn = sum(1 for g, p in pairs if g == d and p != d)
        scores.append(0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn))
    return sum(scores) / len(scores)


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
    if m["errors"]:
        lines += ["", "errors (claim, gold, predicted):"]
        lines += [f"  {cid}: {gd}/{gr} -> {pd}/{pr}" for cid, gd, gr, pd, pr in m["errors"]]
    return "\n".join(lines)
