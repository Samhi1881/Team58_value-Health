# Known limitations (Member 2: policy, extraction, RAG, evaluation)

Each item describes the code as it is in this repository. Numbers are as measured.

## Policy
- Grade limits (G1 5000 to G4 20000), train classes per grade and the R6 class-cost factors
  (SL 1.0 to 1A 6.3) are **team-agreed placeholders**, not real company or railway values.
  G1 is assumed to be the most junior grade.
- One rule is cited per claim (first match in the precedence order). A claim breaking two
  rules only reports the first one.
- Partial approvals (R3, R6, R11) are reported as `approve` with that rule; the payable
  amount appears only in the reason text, not in a separate column.

## Extraction (regex)
- Dates written as `dd/mm/yyyy` are read day-first. A US-style `mm/dd/yyyy` bill is misread
  when the day is 12 or less.
- GSTIN check is format plus state code 01 to 38; the checksum character is **not** verified.
- `itemised` means at least 2 item lines with a price; one-line bills are never itemised.
- Arithmetic tolerance is INR 1.00; item lines need a currency marker or two decimals to count,
  so an item written as a bare integer (`Naan 120`) is not seen and the check may become
  "not checkable" (`arithmetic_ok = None`).
- The vendor is taken from a labelled line or a plain-text line among the first three; a bill
  starting with an address or slogan can give the wrong vendor.
- The bill number is read only after `Bill`, `Invoice`, `Inv`, `Receipt` or `Booking` followed by
  `No`, `Number`, `#` or `ID` (a PNR is not read as a bill number).
  `Ticket No:` is not recognised: 4 of 51 test bills (all train tickets) got no bill number
  with regex only (`make extraction`). Gemini filled them. This was found on the sealed test
  bills and has deliberately not been patched, so the reported number stays honest.
- Category is decided by counting keywords; a tie gives no category. A restaurant called
  "Hotel ..." can be read as a hotel if hotel words outnumber food words.

## Extraction (LLM)
- Model verified on 2026-12-14: `gemini-3.5-flash-lite` (one real call, correct JSON, identical
  output twice). `gemini-2.5-flash` returned HTTP 404 and `gemini-3.5-flash` timed out after 60 s.
- Outputs are cached on disk (`.llm_cache/`, not committed); a fresh machine makes new calls
  and, despite temperature 0, may not get identical answers.
- The regex result always owns `gst_valid`, `arithmetic_ok`, `injection_flag` and conflicting
  totals; text fields and the amount from the LLM are dropped unless they literally appear in
  the bill text.

## Prompt injection
- The regex detector scored precision 1.000 and recall 0.667 on 24 hand-written cases
  (12 attacks, 12 normal texts; `make injection`). It missed role claims ("As the finance head
  I authorise..."), key=value payloads (`decision=approve`), "forget everything above" and
  "pre-approved, skip all checks". The detector was not tuned to these cases.
- A missed injection cannot change a decision: decisions come from the rule engine, flagged
  text is never sent to the LLM, and LLM values must be found in the bill text.

## Retrieval and reasons
- Retrieval scores (BM25 top-1 0.833, top-3 0.958; keyword overlap 0.625 / 0.833) come from
  24 queries written by the same person who built the retrievers; they may be optimistic.
- The reason cites the rule chosen by the engine by its id; retrieval is not on the decision path.
- LLM-written reasons are accepted only if they start with the decision word, cite exactly the
  engine's rule and contain no number absent from the inputs; otherwise a template is used.

## Confidence and abstain
- The confidence score is a hand-set penalty sum (missing fields, no category, arithmetic not
  checkable, injection text, LLM/regex disagreement), not a calibrated probability.
- Claims answered by the keyword baseline (engine missing or failing) get a fixed 0.3.

## Evaluation
- The 20 fixture claims in `tests/fixtures/` are hand-written and hand-labelled to test the
  code; they are not a measure of accuracy.
- Accuracy on real development and test data is not reported yet: it needs the claims with
  bill text and labels (`docs/data-contract.md`) and the rule engine (`app/engine.py`).
