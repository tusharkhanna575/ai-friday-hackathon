"""Compare chunking strategies on the labelled questions in tests/.

Run from the repo root: python scripts/compare_chunking.py [--embeddings]
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pypdf import PdfReader

from backend.services.chunking import chunk_pages
from backend.services.knowledge import Passage, parse_guidelines
from backend.services.retriever import HybridRetriever, load_encoder

DATA = Path("backend/data")
PAGES = [page.extract_text() for page in PdfReader(DATA / "maintenance_manual.pdf").pages]
TEXT = " ".join(" ".join(PAGES).split())


def fixed(size, overlap):
    return [TEXT[i:i + size] for i in range(0, len(TEXT), size - overlap)]


def sentences(size):
    chunks, current = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", TEXT):
        if current and len(current) + len(sentence) > size:
            chunks.append(current)
            current = ""
        current = f"{current} {sentence}".strip()
    return chunks + [current]


STRATEGIES = {
    "fixed 300/50": fixed(300, 50),
    "fixed 800/100": fixed(800, 100),
    "sentences 300": sentences(300),
    "sentences 800": sentences(800),
    "structure-aware": [c.text for c in chunk_pages(PAGES)],
}


def main():
    encoder = load_encoder() if "--embeddings" in sys.argv else None
    guidelines = parse_guidelines((DATA / "guidelines.json").read_bytes(), "guidelines.json")
    cases = [c for name in ("rag_eval_set", "rag_heldout_set")
             for c in json.loads(Path(f"tests/{name}.json").read_text(encoding="utf-8"))]
    print(f"{'strategy':<18}{'chunks':>7}{'hit@1':>8}{'hit@3':>8}{'MRR@3':>8}{'context chars':>15}")
    for name, texts in STRATEGIES.items():
        retriever = HybridRetriever(guidelines + [Passage(t, "manual") for t in texts], encoder)
        first = top3 = mrr = chars = 0
        for case in cases:
            found = [p.text for p in retriever.search(case["q"], 3)]
            chars += sum(map(len, found))
            rank = next((i for i, t in enumerate(found, 1) if any(g.lower() in t.lower() for g in case["gold"])), 0)
            first += rank == 1
            top3 += rank > 0
            mrr += 1 / rank if rank else 0
        n = len(cases)
        print(f"{name:<18}{len(texts):>7}{first:>5}/{n}{top3:>5}/{n}{mrr / n:>8.2f}{chars // n:>15}")


if __name__ == "__main__":
    main()
