# ValueHealth 80-case stress test (draft)

- 80 synthetic claim inputs, separate from the existing 48-case policy-consistency suite.
- ST-001–020: boundary values.
- ST-021–040: conflicting rules and precedence.
- ST-041–060: extraction robustness and missing/noisy fields.
- ST-061–080: multi-bill and unseen combinations.

## Review status
The labels in stress_labels.csv are draft policy-derived expectations, not blind or independently reviewed gold labels. Have a teammate/mentor review every label against app/policy/rules.yaml before evaluating. Freeze the reviewed label file with SHA-256 before predictions.

## Known integration probe
ST-043 contains an early-morning cab with a business reason. The current extraction schema/conversion path was observed to drop that reason, so the end-to-end pipeline may return needs_more_info even though the policy-level expected outcome is approve. Keep this as a failure-finding case.

R13–R15 are treated as active because the YAML currently says active: true. Grade limits and train factors are synthetic placeholders. An approve result can represent partial approval; use rule_no to distinguish R3/R6/R11.

Do not claim generalization from a high score on this synthetic suite. Report decision accuracy, rule accuracy, macro-F1, confusion matrix, and concrete failure examples. Separate extraction failures from policy-engine failures.
