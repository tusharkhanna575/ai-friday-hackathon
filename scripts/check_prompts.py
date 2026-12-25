"""Score the prompts with your real LLM: right skill picked, right facts in the answer.

Run from the repo root: python scripts/check_prompts.py
Makes about 24 LLM calls. Read the answers too: the checks only look for key facts.
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv()

from backend.api import routes
from backend.api.schemas import ChatRequest


def main() -> None:
    assistant = routes.get_rag()
    if assistant.llm is None:
        sys.exit("Set GENAI_API_KEY first: this scores a real model.")
    cases = json.loads(Path("tests/answer_cases.json").read_text(encoding="utf-8"))
    picked = []
    original = assistant.screen

    def recording_screen(question):
        picked.append(original(question))
        return picked[-1]

    assistant.screen = recording_screen
    skills = facts = fallbacks = 0
    for case in cases:
        picked.clear()
        text = routes.chat(ChatRequest(query=case["q"])).response
        body = text.split("\n\nIf anyone could be at risk")[0]
        skill = picked[0].skill if picked else None
        missing = [m for m in case["must"] if not re.search(m, body, re.I)]
        fallback = "Most relevant entries" in body
        skills += skill == case["skill"]
        facts += not missing and not fallback
        fallbacks += fallback
        print(f"\nQ: {case['q']}\n   skill: {skill} (expected {case['skill']})")
        if missing:
            print(f"   MISSING: {missing}")
        print("   " + body.replace("\n", "\n   "))
    n = len(cases)
    print(f"\nRight skill {skills}/{n} | right facts {facts}/{n} | answers rejected by the checks {fallbacks}/{n}")


if __name__ == "__main__":
    main()
