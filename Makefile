# Member 2 targets. SPLIT=dev or test (default test). LLM is used only if configured in .env;
# add NO_LLM=1 for the rules-only run.
PY ?= $(shell [ -x .venv/bin/python ] && echo .venv/bin/python || echo python)
SPLIT ?= test
LLM_FLAG = $(if $(NO_LLM),--no-llm,)

.PHONY: predict check eval-dev coverage retrieval injection extraction results test policy-doc

predict:
	$(PY) -m eval.predict --claims data/$(SPLIT)_claims.jsonl --out predictions/$(SPLIT)_predictions.csv $(LLM_FLAG)
	$(PY) -m eval.check_predictions --claims data/$(SPLIT)_claims.jsonl --pred predictions/$(SPLIT)_predictions.csv

check:
	$(PY) -m eval.check_predictions --claims data/$(SPLIT)_claims.jsonl --pred predictions/$(SPLIT)_predictions.csv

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
	  $(if $(NO_LLM),true,$(PY) -m eval.predict --claims data/$${s}_claims.jsonl --out predictions/$${s}_llm_predictions.csv); \
	done
	$(PY) -m eval.predict --claims tests/stress/stress_claims.jsonl --out predictions/stress_nollm_predictions.csv --no-llm
	$(if $(NO_LLM),,$(PY) -m eval.predict --claims tests/stress/stress_claims.jsonl --out predictions/stress_llm_predictions.csv)
	$(PY) -m eval.member2_results $(if $(NO_LLM),--no-llm,)

test:
	$(PY) -m pytest -q tests/test_policy.py tests/test_extraction.py tests/test_rag.py tests/test_eval.py tests/test_split_data.py

policy-doc:
	$(PY) -m app.policy.loader --markdown > docs/policy_v1.md
