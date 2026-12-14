"""Keyword overlap vs BM25 on hand-written queries (eval/retrieval_queries.jsonl).

    python -m eval.retrieval_eval
Reports top-1 and top-3 hit rate and the sample size. Caveat: the queries were written by the
same person who built the retrievers, so scores may be optimistic; they are not tuned on them.
"""
import json
from pathlib import Path

from app.rag.retriever import BM25Retriever, KeywordRetriever, build_chunks

QUERIES = Path(__file__).with_name("retrieval_queries.jsonl")


def hit_rates(retriever, queries):
    top1 = sum(1 for q in queries if [r for r, _ in retriever.search(q["query"], k=1)] == [q["rule"]])
    top3 = sum(1 for q in queries if q["rule"] in [r for r, _ in retriever.search(q["query"], k=3)])
    return top1 / len(queries), top3 / len(queries)


def main(path=QUERIES):
    queries = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    chunks = build_chunks()
    results = {"keyword": hit_rates(KeywordRetriever(chunks), queries),
               "bm25": hit_rates(BM25Retriever(chunks), queries)}
    print(f"| retriever (n={len(queries)} queries, {len(chunks)} rules) | top-1 | top-3 |")
    print("|---|---:|---:|")
    for name, (t1, t3) in results.items():
        print(f"| {name} | {t1:.3f} | {t3:.3f} |")
    return results


if __name__ == "__main__":
    main()
