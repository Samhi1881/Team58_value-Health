"""Load and validate the expense policy from rules.yaml.

Usage:
    from app.policy.loader import load_policy
    policy = load_policy()
    policy.params["meal_daily_cap"]   # 800
    policy.rule("R3").text

    python -m app.policy.loader --markdown > docs/policy_v1.md
"""
import sys
from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel, model_validator

POLICY_PATH = Path(__file__).with_name("rules.yaml")


class Rule(BaseModel):
    id: str
    title: str
    decision: str
    active: bool
    partial: bool = False              # approve up to the limit; the excess is not reimbursed
    alt_decision: Optional[str] = None # a second outcome for a named situation (alt_when)
    alt_when: Optional[str] = None
    text: str
    keywords: list[str] = []


class Policy(BaseModel):
    version: int
    labels: list[str]
    params: dict
    precedence: list[str]
    rules: list[Rule]

    @model_validator(mode="after")
    def check_consistency(self):
        ids = [r.id for r in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate rule id in rules.yaml")
        for r in self.rules:
            if r.decision not in self.labels:
                raise ValueError(f"{r.id}: decision {r.decision!r} is not a label")
            if r.partial and r.decision != "approve":
                raise ValueError(f"{r.id}: a partial rule must approve")
            if (r.alt_decision is None) != (r.alt_when is None):
                raise ValueError(f"{r.id}: alt_decision and alt_when go together")
            if r.alt_decision is not None and r.alt_decision not in self.labels:
                raise ValueError(f"{r.id}: alt_decision {r.alt_decision!r} is not a label")
        if self.rule("R0").decision != "approve":
            raise ValueError("R0 must be the approve rule")
        # Every rule except R0 appears exactly once in the precedence list.
        if sorted(self.precedence) != sorted(i for i in ids if i != "R0"):
            raise ValueError("precedence must list every rule except R0 exactly once")
        classes = {c for allowed in self.params["train_class_by_grade"].values() for c in allowed}
        if not classes <= set(self.params["train_class_factor"]):
            raise ValueError("train_class_factor must cover every class in train_class_by_grade")
        return self

    def rule(self, rule_id):
        for r in self.rules:
            if r.id == rule_id:
                return r
        raise KeyError(rule_id)

    def is_active(self, rule_id):
        return any(r.id == rule_id and r.active for r in self.rules)

    def active_rules(self):
        return [r for r in self.rules if r.active]

    def train_payable(self, grade, travelled_class, ticket_amount, distance_km=None):
        """R6: amount payable for a train ticket. Returns (payable, is_partial).

        Allowed class: the full ticket. Higher class: the share the best allowed class
        would have cost, capped by distance. Example: G1 (best 3A = 2.6) in 2A (3.8),
        ticket 2000 -> 2000 * 2.6 / 3.8 = 1368.42, under the 1500 cap for <= 500 km.
        """
        allowed = self.params["train_class_by_grade"][grade]
        if travelled_class in allowed:
            return round(ticket_amount, 2), False
        factor = self.params["train_class_factor"]
        best = max(factor[c] for c in allowed)
        share = ticket_amount * min(1.0, best / factor[travelled_class])
        if distance_km is None:
            cap = self.params["train_partial_cap_no_distance"]
        else:
            cap = next(c for km, c in self.params["train_partial_cap_by_km"] if km is None or distance_km <= km)
        return round(min(share, cap), 2), True

    def ordered_active_ids(self):
        """Active rule ids in precedence order (first match wins), R0 excluded."""
        return [i for i in self.precedence if self.is_active(i)]


def load_policy(path=POLICY_PATH):
    with open(path, encoding="utf-8") as handle:
        return Policy(**yaml.safe_load(handle))


def to_markdown(policy):
    """Render the policy as the human-readable document docs/policy_v1.md."""
    p = policy.params
    lines = [
        f"# Expense policy v{policy.version}",
        "",
        "Generated from `app/policy/rules.yaml` by `python -m app.policy.loader --markdown`.",
        "Do not edit by hand; a test fails if this file and the yaml differ.",
        "",
        f"Decisions: {', '.join(policy.labels)}. Every decision cites exactly one rule.",
        "",
        "## Rules",
        "",
    ]
    for r in policy.rules:
        status = "" if r.active else " (draft, not active)"
        outcome = f"On violation: `{r.decision}`"
        if r.partial:
            outcome += " (partial: paid up to the limit)"
        if r.alt_decision:
            outcome += f"; `{r.alt_decision}` when {r.alt_when}"
        lines.append(f"**{r.id}. {r.title}**{status}. {r.text} {outcome}.")
        lines.append("")
    lines += [
        "## Precedence",
        "",
        "When a claim violates several rules, the first active rule in this order decides:",
        "",
        " > ".join(policy.precedence),
        "",
        "1. Completeness first: no other check can be trusted without the data.",
        "2. Fraud and bill integrity (duplicate, arithmetic).",
        "3. Hard rejects.",
        "4. Fixable cases that only need an approval, a document or a reason.",
        "5. Partial approval (paid up to the limit) last, so any problem above wins over it.",
        "",
        "R0 applies only when no other rule matched.",
        "",
        "## Parameters",
        "",
    ]
    for key, value in p.items():
        lines.append(f"- `{key}`: {value}")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    if "--markdown" in sys.argv:
        sys.stdout.write(to_markdown(load_policy()))
    else:
        pol = load_policy()
        print(f"policy v{pol.version}: {len(pol.active_rules())} active rules, "
              f"order {pol.ordered_active_ids()}")
