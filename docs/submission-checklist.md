# Submission checklist — ValueHealth Track A

The repository is the submission artifact. Only the last commit on main before the announced 18:00 freeze is evaluated. Do not assume a later commit will count.

| Requirement | Evidence / action | Status |
|---|---|---|
| Starter-template repository and reviewer access | Verify repository visibility/access and team form | Team to verify |
| Commits from each member's own GitHub account | Verify commit history for all three member accounts; do not impersonate another member | Team action |
| Test-set predictions in template format | Generate predictions/test_predictions.csv with make predict SPLIT=test NO_LLM=1, run the format checker, and commit it | Must verify before freeze |
| Database schema, seed/load, indexes/migrations | sql/schema.sql, sql/indexes.sql, sql/migrations/, scripts/, docker-compose.yml | Present; verify clean setup |
| Architecture, data model, API, evaluation/error analysis, runbook, limitations | docs/architecture.md, docs/data-model.md, docs/api-reference.md, docs/evaluation.md, docs/error-analysis.md, docs/runbook.md, docs/known-limitations.md | Present |
| Pinned dependencies | requirements.txt currently uses ranges for most dependencies, not a fully resolved lock file | Needs pinning |
| .env.example with no secrets | Inspect before freeze; keep real keys out of Git | Present; verify |
| Automated tests | tests/; locally verified subset: 54 tests passed across database, extraction, and rule engine | Run full discovery |
| Health and version endpoints | GET /health and GET /version | Verify API tests |
| README | Approach, run instructions, dev results, limitations, schema/index rationale, query plans, member roles | Update root README |
| AI usage disclosure | AI_USAGE.md and supporting AI_LOG.md | Present |

## Final checks
1. Generate and validate the actual test predictions file. Do not submit the 80-case stress predictions as official test-set predictions.
2. Run the full test suite, including API integration tests.
3. Confirm reproducibly pinned dependencies and inspect .env.example for credentials.
4. Confirm the repository is public or shared with reviewers.
5. Confirm each member has authored at least one commit using their own GitHub account.
6. Confirm the final main commit timestamp is before 18:00 local hackathon time.
7. Do not push documentation or code after freeze and expect it to be evaluated.
