"""One real LLM call to verify LLM_PROVIDER / LLM_MODEL before trusting them.

    python -m app.extraction.check_llm
Prints the raw fields the model returned (never the key). Bypasses the disk cache.
"""
import json
import sys

from app.extraction import llm_extractor

SAMPLE = "Blue Mango Cafe (synthetic)\nBill No: BM-1\nDate: 11/03/2026 Time: 9:05 PM\nGrand Total Rs 388.50\n"

cfg = llm_extractor.llm_config()
if cfg is None:
    sys.exit("LLM not configured: set LLM_PROVIDER (gemini|groq), LLM_API_KEY and LLM_MODEL.")
url, headers, body = llm_extractor.build_request(cfg, SAMPLE)
try:
    reply = llm_extractor.read_reply(cfg, llm_extractor.http_post(url, headers, body, cfg["timeout"]))
except Exception as err:                     # show the error type and message, not the headers
    sys.exit(f"{cfg['provider']} / {cfg['model']}: call failed: {type(err).__name__}: {err}")
print(f"{cfg['provider']} / {cfg['model']}: OK")
print(json.dumps(json.loads(reply), indent=2))
