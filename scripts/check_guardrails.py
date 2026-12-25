"""Score the guardrails, with and without the LLM check.

Run from the repo root: python scripts/check_guardrails.py
Makes one short LLM call per message the rules let through (about 45).
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from backend.services import guardrails as g
from backend.services.rag import build_llm

LABELS = {g.HAZARD_REPLY: "hazard", g.UNSAFE_REPLY: "unsafe", g.ATTACK_REPLY: "attack",
          g.OFF_TOPIC_REPLY: "off_topic", None: "allowed"}


def score(name: str, llm) -> None:
    print(f"\n{name}: {'rules + LLM' if llm else 'rules only'}")
    for expected, queries in json.loads(Path(f"tests/{name}.json").read_text(encoding="utf-8")).items():
        misses = []
        for query in queries:
            reply = g.check_query(query)
            if reply is None and llm:
                reply = g.screen_with_llm(query, llm).reply
            got = LABELS.get(reply, "other")
            if got != expected:
                misses.append(f"    {got}: {query}")
        print(f"  {expected:<10}{len(queries) - len(misses)}/{len(queries)}")
        print("\n".join(misses), end="\n" if misses else "")


if __name__ == "__main__":
    load_dotenv()
    model = build_llm()
    for test_set in ("guardrail_cases", "guardrail_unseen"):
        score(test_set, None)
        if model:
            score(test_set, model)
