# AI_USAGE — ValueHealth Track A

## AI tools used
The team used ChatGPT/OpenAI and Google Gemini as development assistants for code review, debugging suggestions, documentation drafting, test-case brainstorming, and bill-text extraction experiments. The final reimbursement decision is made by the deterministic policy rule engine, not by a generative model. Optional LLM extraction is constrained by validation and the policy engine.

## Three verified cases where AI assistance was wrong
These examples are recorded in AI_LOG.md.

1. **Vendor extraction guessed from an item line.** An early regex heuristic could treat “Veg Thali Rs 250.00” as a vendor. The team caught this with the missing-fields regression test, changed the parser so money-bearing lines cannot become vendor names, and reran the test.
2. **Invalid structured values were accepted.** train_class and bill_time were initially plain strings, allowing values such as “first” or “9 PM”. Tests and review exposed the issue. The fields were restricted to supported train classes and HH:MM; invalid LLM values are discarded.
3. **A fixture label contradicted its arithmetic.** A meal-cap case was labelled above the INR 800 daily cap even though its bills totalled INR 798. Self-review caught the contradiction; the fixture amount was corrected and a regression test now verifies the sum.

Further dated examples, fixes, and regression-test references are in AI_LOG.md.

## Guardrails
- The LLM may extract candidate fields; it does not choose the final decision or rule.
- Missing and conflicting values are not silently guessed.
- Prediction traces record whether results came from the engine, keyword fallback, or last-resort fallback.
- Synthetic evaluation labels are not represented as independently reviewed real-world ground truth.
