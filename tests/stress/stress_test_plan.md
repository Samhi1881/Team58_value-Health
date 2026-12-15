# ValueHealth 80-case stress test (draft)

- 80 synthetic claim inputs, separate from the existing 48-case policy-consistency suite.
- ST-001–020: boundary values.
- ST-021–040: conflicting rules and precedence.
- ST-041–060: extraction robustness and missing/noisy fields.
- ST-061–080: multi-bill and unseen combinations.

## Added rule coverage
- ST-067: exact duplicate bills within one claim (R8).
- ST-071: G2 employee travelling in 2A on a 400 km journey (R6 partial approval).
- ST-074: Saturday bill without a manager note (R13).

## Review status
The labels in stress_labels.csv are draft policy-derived expectations, not blind or independently reviewed gold labels. Have a teammate/mentor review every label against app/policy/rules.yaml before evaluating. Freeze the reviewed label file with SHA-256 before predictions.

## Known integration probe
ST-043 contains an early-morning cab with a business reason. The current extraction schema/conversion path was observed to drop that reason, so the end-to-end pipeline may return needs_more_info even though the policy-level expected outcome is approve. Keep this as a failure-finding case.

R13–R15 are treated as active because the YAML currently says active: true. Grade limits and train factors are synthetic placeholders. An approve result can represent partial approval; use rule_no to distinguish R3/R6/R11. The R6 train case is expected to be partial approval under the configured placeholder factors and caps.

Do not claim generalization from a high score on this synthetic suite. Report decision accuracy, rule accuracy, macro-F1, confusion matrix, and concrete failure examples. Separate extraction failures from policy-engine failures.
