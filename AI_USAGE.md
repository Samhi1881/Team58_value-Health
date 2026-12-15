# AI_USAGE — ValueHealth Track A

## AI tools used

| Tool | Used by | Purpose |
|---|---|---|
| ChatGPT (OpenAI) | Team | Code review, debugging suggestions, documentation drafting, test-case brainstorming |
| Claude Code (Anthropic) | Member 2 | Coding agent for the policy file, extraction, RAG, evaluation harness, results charts and their documentation. Every change was run against the test suite and reviewed before commit. The agent's verified mistakes are logged in AI_LOG.md. |
| Google Gemini (`gemini-3.5-flash-lite`) | Product runtime | Optional bill-field extraction and reason wording inside the application, always validated (see Guardrails) |

Commits are authored by the team members' own GitHub accounts. AI assistance is disclosed here rather than in commit metadata. The final reimbursement decision is made by the deterministic policy rule engine, not by a generative model. Optional LLM extraction is constrained by validation and the policy engine.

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
