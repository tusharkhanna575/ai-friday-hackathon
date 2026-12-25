"""Hybrid retrieval: BM25 for exact terms, embeddings for paraphrases.

The knowledge base is a few dozen passages, so an exact in-memory search is
instant and always in sync with the files. A persisted vector index would only
add staleness. Revisit that if the corpus grows to tens of thousands of passages.
"""

import logging
import math
from collections import Counter
from typing import Callable, Optional

import numpy as np

from backend.services.knowledge import Passage
from backend.services.text import tokenize

RRF_K = 60
# Cosine similarity below which a purely semantic match is ignored.
MIN_COSINE = 0.35

Encoder = Callable[[list[str]], np.ndarray]


def load_encoder() -> Optional[Encoder]:
    """MiniLM encoder, or None (keyword-only retrieval) if it can't be loaded."""
    try:
        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer("all-MiniLM-L6-v2")
    except Exception as err:
        logging.warning("Embedding model unavailable, using keyword search only: %s", err)
        return None
    return lambda texts: np.asarray(model.encode(texts, normalize_embeddings=True))


class HybridRetriever:
    def __init__(self, passages: list[Passage], encoder: Optional[Encoder] = None):
        self.passages = passages
        self.encoder = encoder
        self._term_counts = [Counter(tokenize(p.text)) for p in passages]
        self._lengths = [sum(c.values()) for c in self._term_counts]
        self._avg_length = (sum(self._lengths) / len(passages)) if passages else 0.0
        self._doc_freq = Counter(term for counts in self._term_counts for term in counts)
        self._vectors = encoder([p.text for p in passages]) if encoder and passages else None

    def _bm25(self, query: str, k1: float = 1.5, b: float = 0.75) -> list[float]:
        n = len(self.passages)
        scores = [0.0] * n
        for term in set(tokenize(query)):
            df = self._doc_freq.get(term, 0)
            if not df:
                continue
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for i, counts in enumerate(self._term_counts):
                tf = counts.get(term, 0)
                if tf:
                    norm = k1 * (1 - b + b * self._lengths[i] / self._avg_length)
                    scores[i] += idf * tf * (k1 + 1) / (tf + norm)
        return scores

    def search(self, query: str, k: int = 4) -> list[Passage]:
        """Top-k passages, or [] when nothing in the knowledge base matches."""
        if not self.passages:
            return []
        keyword = self._bm25(query)
        rankings = [[i for i in np.argsort(-np.array(keyword), kind="stable") if keyword[i] > 0]]
        if self._vectors is not None:
            cosine = self._vectors @ self.encoder([query])[0]
            rankings.append([i for i in np.argsort(-cosine, kind="stable") if cosine[i] >= MIN_COSINE])

        # Reciprocal rank fusion: the two score scales aren't comparable, ranks are.
        fused: Counter = Counter()
        for ranking in rankings:
            for rank, i in enumerate(ranking, start=1):
                fused[int(i)] += 1 / (RRF_K + rank)
        return [self.passages[i] for i, _ in fused.most_common(k)]
