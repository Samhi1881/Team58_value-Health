# Error analysis — V4 synthetic stress test

## Scope and result
The V4 run evaluates 80 designed synthetic stress cases (ST-001–ST-080) against draft policy-derived labels in tests/stress/stress_labels.csv. Predictions were generated with regex extraction and the rule engine (--no-llm).

| Metric | Result |
|---|---:|
| Cases | 80 |
| Correct decisions | 75 |
| Decision accuracy | 93.75% |
| Macro F1 | 0.9411 |
| Mismatches | 5 |

Prediction file: eval/stress_predictions_v4.csv. Machine-readable metrics: eval/stress_evaluation_v4.json. The cases and plan are under tests/stress/.

## Remaining mismatches

| Case | Draft label | Engine prediction | Interpretation to verify |
|---|---|---|---|
| ST-004 | approve / R0 | needs_more_info / R14 | Meal bill above INR 400 is not itemised; current R14 behavior asks for more information. |
| ST-005 | approve / R3 | needs_more_info / R14 | R14 is evaluated before the daily meal-cap rule; verify itemisation and label. |
| ST-017 | approve / R0 | needs_more_info / R13 | Weekend bill has no manager note; verify whether R13 should apply. |
| ST-074 | needs_more_info / R13 | reject / R7 | Bill date is outside travel dates; R7 precedes R13 in configured precedence. |
| ST-075 | approve / R3 | needs_more_info / R14 | Same R14 itemisation-versus-R3 precedence question as ST-005. |

These are not automatically software defects. The policy owner/team should review the source text, expected rule, and precedence. Do not change labels or code merely to improve the metric.

## Human review follow-up

A blind review pack for the five mismatches is available at [tests/stress/review_pack_v4](../tests/stress/review_pack_v4/README.md), with a blank [review template](../tests/stress/review_pack_v4/review_template.csv). Reviewers must record independent decisions before consulting the draft labels or engine predictions. Until completed and adjudicated, the V4 labels remain draft expectations and the five mismatches remain unresolved.

## Interpretation limits
- Labels are draft policy-derived expectations, not blind or independently reviewed gold labels.
- Cases are synthetic and deliberately cover known rules and edge cases.
- This score is not a real-world accuracy estimate and does not establish generalization.
- Only the first triggered rule is emitted as the primary outcome.
- R13–R15 are active in the current policy configuration; the team should confirm their final status before freeze.

## Regression context
The earlier V3 run had 92.5% decision accuracy (74/80). The ST-043 early-morning cab business-reason extraction fix changed that case from a false R4 information request to approve/R0, resulting in V4 accuracy of 93.75% (75/80).
