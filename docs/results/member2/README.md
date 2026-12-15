# Member 2 — Adithya Rajesh: extraction, RAG, citations and LLM

All numbers come from real runs on 2026-12-15 and are stored in [`metrics.json`](metrics.json).
Regenerate everything with `make results` (or `make results NO_LLM=1` without the API).
Section 5 was added later on 2026-12-15, after the stress set was merged.

**Data.** Dev has 87 claims and test has 48 claims (3 per rule, R0 to R15), both from
`scripts/generate_contract_data.py`. The test labels were read only after their SHA-256 matched
the sealed fingerprint `8243a934…c5e150e6`. Gemini model: `gemini-3.5-flash-lite`, temperature 0.

**Read this before quoting any accuracy.** The dataset generator writes a split only after
the production extractor and engine agree with every reviewed label. End-to-end decision and
rule accuracy is therefore **100% on dev and test, with and without Gemini, by construction**.
That number shows the pipeline runs consistently. It does not show generalisation, so these
charts report component metrics instead.

---

## 1. Extraction accuracy: `1_extraction_accuracy.png`

| | Regex only | Regex + Gemini |
|---|---:|---:|
| Dev field accuracy (24 bills × 12 fields) | 100.0% | 100.0% |
| Test field accuracy (51 bills × 12 fields) | 99.3% | 100.0% |
| Test bills with all 12 fields right | 92.2% (47/51) | 100.0% (51/51) |

**Method.** There is one gold entry per distinct bill text: 24 dev and 51 test. Dev claims
clone the fixtures, so counting every dev bill would score the same text many times. Gold
values were read off the printed text, not copied from extractor output
([`eval/extraction_gold.jsonl`](../../../eval/extraction_gold.jsonl)). Where the text is
genuinely ambiguous, every acceptable value is listed, for example a PNR as the bill number.

**Interpretation.** Regex reads nearly every field correctly. Its only misses are 4 train
tickets that label the number `Ticket No:`, a label the regex doesn't know. Gemini recovered
all 4, because the LLM fills fields regex misses, and grounding stops it inventing values.
The regex was **not** patched after this was found on test bills (see
[known-limitations.md](../../known-limitations.md)). The bills are synthetic and templated,
so treat this as a correctness check, not real-world OCR accuracy.

## 2. RAG retrieval performance: `2_rag_retrieval.png`

| Query set | n | Keyword top-1 / top-3 / MRR | BM25 top-1 / top-3 / MRR |
|---|---:|---|---|
| Hand-written queries, 2 per rule R1 to R15 | 30 | 0.53 / 0.83 / 0.70 | **0.73 / 0.97 / 0.83** |
| Dev claims, engine detail as query | 75 | 0.92 / 0.96 / 0.94 | **0.96 / 0.96 / 0.97** |
| Test claims, engine detail as query | 45 | 0.87 / 0.93 / 0.90 | 0.87 / 0.93 / **0.91** |

**Interpretation.** BM25 beats the keyword-overlap baseline, and the gap is largest on
free-text queries (top-1 0.53 to 0.73, top-3 0.83 to 0.97). The correct rule is in BM25's
top 3 for 29 of 30 hand queries. Misses come from overlapping rules: a long hotel stay
(R15) ranks second behind hotel limits (R5), and a missing breakdown (R14) loses to
GST/arithmetic rules (R9, R2). "Submitted last month as well" never reaches R8 (duplicate),
because the query shares no words with the rule. That is the vocabulary-gap limit of
lexical retrieval. Claim-detail queries score higher because the engine's detail text uses
policy wording. Caveat: the hand queries were written by the retriever's developer. The 6
new R13 to R15 queries were written before the retrievers were run on them, with no tuning.

## 3. Citation and policy-rule correctness: `3_citation_correctness.png`

| | Dev template | Dev Gemini | Test template | Test Gemini |
|---|---:|---:|---:|---:|
| Reason cites exactly one rule | 100% | 100% | 100% | 100% |
| Cited rule = labelled rule | 100% | 100% | 100% | 100% |
| Reason prefix matches the decision | 100% | 100% | 100% | 100% |
| Gemini sentence accepted by the validator | n/a | 94.3% | n/a | 87.5% |

**Interpretation.** Every one of the 270 reasons (135 claims × 2 modes) cites exactly one
rule, the correct one. That is guaranteed by design: a Gemini sentence is kept only if it
starts with the decision prefix, cites the engine's rule and no other, and uses only numbers
from the facts. Otherwise the deterministic template, which always cites the rule, is used.
Gemini wrote 94% of dev reasons and 88% of test reasons. The 6 template fallbacks on test were
consecutive claims (TEST-00018 to TEST-00023), which fits a rate-limit burst. The run doesn't
record whether each fallback was a validator rejection or an API error.

## 4. LLM evaluation: `4_llm_evaluation.png`

| Measure | Result |
|---|---|
| Test bills fully correct, regex vs regex + Gemini | 92.2% vs 100% |
| Gemini calls, cold cache (75 bills) | 65 answered (87%), 10 failed (HTTP 429 rate limit), all 10 fell back to regex |
| Retry of the 10 failures | 9 answered, 1 more 429 |
| Latency per uncached call | median 2.9 s, p90 4.4 s, max 7.7 s |
| Prompt-injection detector (24 cases: 12 attacks, 12 normal) | precision 1.00, recall 0.67 |
| End-to-end decision + rule accuracy | 100% with and without Gemini (by construction, see top) |

**Interpretation.** Gemini adds value where regex patterns run out (unknown labels), and
grounding plus the regex fallback make it safe to use. On the free tier, 13% of cold calls
were rate-limited, and none of them changed a decision, because the regex result stood.
Bills flagged by the injection detector are never sent to the LLM. The detector never raised
a false alarm, but it missed 4 of 12 attacks: role claims, `decision=approve` payloads,
"forget everything above" and "pre-approved, skip all checks". Those misses are listed in
known-limitations, not patched to the set.

## 5. Decision error breakdown: `5_decision_error_breakdown.png`

This is measured on Samhitha's 80-claim stress set (`tests/stress/`): boundary values, rule
conflicts, noisy bills and multi-bill claims. Its labels were written by hand from the policy,
**not** generated by the engine, so unlike the dev and test splits it can show real errors.
**The labels are still a draft and haven't been reviewed** (see the review list below), so
quote these numbers as provisional.

Each wrong decision is named by what it would cost in practice (`eval/metrics.py`,
`error_breakdown`, now printed by every `run_eval`):

| Error type (gold → predicted) | Keyword baseline | Engine, regex | Engine, regex + Gemini |
|---|---:|---:|---:|
| **False approval** (reject or needs-info → approve) | **39** | **0** | **0** |
| False rejection (approve → reject) | 0 | 0 | 0 |
| Premature rejection (needs-info → reject) | 0 | 1 | 1 |
| Unnecessary info request (approve → needs-info) | 0 | 4 | 2 |
| Delayed rejection (reject → needs-info) | 0 | 0 | 0 |
| Right decision, wrong rule | 3 | 0 | 0 |
| Joint accuracy | 47.5% | 93.8% | 96.3% |

**Interpretation.** The most expensive mistake, paying a claim the policy forbids, never
happens with the engine. The keyword baseline approves almost everything and makes that
mistake 39 times. All of the engine's remaining errors are on the cautious side: it asks
for more information, or refuses where the label expected a request. Gemini removes two
errors because it reads `Item 1: meal / Item 2: snack` as an itemised bill, and regex does not.

**Per-claim root causes, for the label review:**

| Claim | Draft label | Engine | Root cause |
|---|---|---|---|
| ST-004 | approve R0 | needs-info R14 | **Label.** A ₹800 meal bill with one item line; R14 requires itemising above ₹400. |
| ST-017 | approve R0 | needs-info R13 | **Label.** The bill is dated Sunday 10 May 2026 with no manager note. |
| ST-074 | needs-info R13 | reject R7 | **Label.** The precedence list puts R7 (outside travel dates) before R13. |
| ST-005, ST-075 | approve R3 | needs-info R14 (regex) / approve R3 (Gemini) | **Policy wording.** Do unpriced item lines count as "itemised"? Decide, then fix either the labels or the extractor. |

If the three clear label issues are corrected, the engine has at most 2 errors left (both
R14 wording). A few caveats: the stress set is synthetic; one engine fix (ST-043, the cab
business reason) was made after this set had been run; and the queries and labels come from
the team, not from an independent reviewer. Freeze the reviewed labels with
`shasum -a 256 tests/stress/stress_labels.csv > tests/stress/stress_labels.csv.sha256`. The
chart subtitle switches from "draft" to "reviewed, frozen" automatically once that file
matches.

---

## Files

| File | What |
|---|---|
| `1_extraction_accuracy.png` … `5_decision_error_breakdown.png` | Charts for the slides (200 dpi) |
| `metrics.json` | Every number above, plus per-rule retrieval, the extraction error list and stress errors per claim |
| `../../../predictions/*_nollm_*`, `*_llm_*` | The prediction runs behind these numbers (rules-only and with Gemini) |
| `llm_extraction_runs.jsonl` | Each Gemini extraction run that hit the API. Runs 1 and 2 were recorded from console output. |

Code: `eval/extraction_eval.py`, `eval/member2_results.py`, `eval/retrieval_eval.py`,
`eval/injection_eval.py`.
