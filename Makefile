# Member 2 targets. SPLIT=dev or test (default test). LLM is used only if configured in .env;
# add NO_LLM=1 for the rules-only run.
PY ?= $(shell [ -x .venv/bin/python ] && echo .venv/bin/python || echo python)
SPLIT ?= test
LLM_FLAG = $(if $(NO_LLM),--no-llm,)

.PHONY: predict check audit eval-dev coverage retrieval injection extraction results test review-check policy-doc

predict:
	$(PY) -m eval.predict --claims data/$(SPLIT)_claims.jsonl --out predictions/$(SPLIT)_predictions.csv $(LLM_FLAG)
	$(PY) -m eval.check_predictions --claims data/$(SPLIT)_claims.jsonl --pred predictions/$(SPLIT)_predictions.csv

check:
	$(PY) -m eval.check_predictions --claims data/$(SPLIT)_claims.jsonl --pred predictions/$(SPLIT)_predictions.csv

audit:
	$(PY) -m eval.audit_run --claims data/$(SPLIT)_claims.jsonl --pred predictions/$(SPLIT)_predictions.csv

eval-dev:
	$(MAKE) predict SPLIT=dev
	$(PY) -m eval.run_eval --split dev

coverage:
	$(PY) -m eval.coverage --labels data/dev_labels.csv --pred predictions/dev_predictions.csv

injection:
	$(PY) -m eval.injection_eval

retrieval:
	$(PY) -m eval.retrieval_eval

extraction:
	$(PY) -m eval.extraction_eval $(if $(NO_LLM),,--llm)

# Final-presentation charts and metrics (docs/results/member2/). Needs data/*_claims.jsonl
# (python scripts/generate_contract_data.py) and matplotlib (pip install -r requirements-results.txt);
# reads the sealed test labels only after a hash check.
results:
	for s in dev test; do \
	  $(PY) -m eval.predict --claims data/$${s}_claims.jsonl --out predictions/$${s}_nollm_predictions.csv --no-llm; \
	  $(PY) -m eval.predict --claims data/$${s}_claims.jsonl --out predictions/$${s}_predictions.csv $(LLM_FLAG); \
	done
	$(PY) -m eval.member2_results $(if $(NO_LLM),--no-llm-extraction,)

test:
	$(PY) -m pytest -q tests/test_policy.py tests/test_extraction.py tests/test_rag.py tests/test_eval.py tests/test_split_data.py tests/test_audit_run.py tests/test_review_validation.py

review-check:
	$(PY) -m eval.review_validation $(REVIEW_A) $(REVIEW_B)

policy-doc:
	$(PY) -m app.policy.loader --markdown > docs/policy_v1.md
