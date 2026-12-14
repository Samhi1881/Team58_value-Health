"""Rule retrieval over the policy: one chunk per rule from rules.yaml.

Two retrievers with the same interface, search(query, k) -> [(rule_id, score), ...]:
    KeywordRetriever  counts query words that appear in the rule chunk (baseline)
    BM25Retriever     classic BM25 ranking, in memory (k1=1.5, b=0.75)
"""
import math
import re
from collections import Counter

from app.policy.loader import load_policy

STOPWORDS = {"a", "an", "the", "and", "or", "of", "to", "for", "in", "on", "at", "is", "are", "be",
             "by", "with", "as", "it", "its", "this", "that", "from", "than", "per", "was", "has", "not"}


def tokenize(text):
    """Lowercase words and numbers; a trailing plural 's' is dropped (cabs -> cab)."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    words = [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words]
    return [w for w in words if w not in STOPWORDS]


def build_chunks(policy=None, include_inactive=False):
    """{rule_id: chunk text}. R0 is not a rule to retrieve; drafts only on request."""
    policy = policy or load_policy()
    return {r.id: f"{r.id} {r.title}. {r.text} {' '.join(r.keywords)}"
            for r in policy.rules if r.id != "R0" and (r.active or include_inactive)}


class KeywordRetriever:
    def __init__(self, chunks):
        self.docs = {rule_id: set(tokenize(text)) for rule_id, text in chunks.items()}

    def search(self, query, k=3):
        q = set(tokenize(query))
        scored = [(rule_id, len(q & words)) for rule_id, words in self.docs.items()]
        scored = [s for s in scored if s[1] > 0]
        return sorted(scored, key=lambda s: (-s[1], rule_number(s[0])))[:k]


class BM25Retriever:
    def __init__(self, chunks, k1=1.5, b=0.75):
        self.k1, self.b = k1, b
        self.docs = {rule_id: Counter(tokenize(text)) for rule_id, text in chunks.items()}
        self.lengths = {rule_id: sum(c.values()) for rule_id, c in self.docs.items()}
        self.avg_len = sum(self.lengths.values()) / len(self.docs)
        n = len(self.docs)
        df = Counter(word for counts in self.docs.values() for word in counts)
        self.idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}

    def score(self, query_words, rule_id):
        counts, length = self.docs[rule_id], self.lengths[rule_id]
        total = 0.0
        for w in query_words:
            tf = counts.get(w, 0)
            if tf:
                norm = tf + self.k1 * (1 - self.b + self.b * length / self.avg_len)
                total += self.idf[w] * tf * (self.k1 + 1) / norm
        return total

    def search(self, query, k=3):
        q = tokenize(query)
        scored = [(rule_id, round(self.score(q, rule_id), 4)) for rule_id in self.docs]
        scored = [s for s in scored if s[1] > 0]
        return sorted(scored, key=lambda s: (-s[1], rule_number(s[0])))[:k]


def rule_number(rule_id):
    """Ties break by rule number so results are deterministic."""
    return int(rule_id[1:])
