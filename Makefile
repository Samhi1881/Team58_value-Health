# Member 2 targets. SPLIT=dev or test (default test). LLM is used only if configured in .env;
# add NO_LLM=1 for the rules-only run.
PY ?= $(shell [ -x .venv/bin/python ] && echo .venv/bin/python || echo python)
SPLIT ?= test
LLM_FLAG = $(if $(NO_LLM),--no-llm,)

.PHONY: predict check eval-dev coverage retrieval injection test policy-doc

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

test:
	$(PY) -m pytest -q tests/test_policy.py tests/test_extraction.py tests/test_rag.py tests/test_eval.py tests/test_split_data.py

policy-doc:
	$(PY) -m app.policy.loader --markdown > docs/policy_v1.md
