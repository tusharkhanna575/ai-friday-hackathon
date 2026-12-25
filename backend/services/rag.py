"""Grounded maintenance Q&A: retrieve passages, answer only from them, cite them."""

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from backend.services.guardrails import (
    Screening,
    mask_personal_data,
    screen_with_llm,
    suggests_unsafe_act,
    unsupported_numbers,
)
from backend.services.knowledge import Passage, load_passages
from backend.services.prompts import NO_ANSWER, answer_prompt, as_data, load_skills
from backend.services.retriever import HybridRetriever, load_encoder
from backend.settings import ROOT

TOP_K = 4
class Retriever(Protocol):
    def search(self, query: str, k: int) -> list[Passage]: ...


@dataclass
class Answer:
    text: str
    sources: list[str] = field(default_factory=list)
    grounded: bool = True


def build_llm():
    """Chat model from the environment, or None if no API key is set."""
    api_key = os.getenv("GENAI_API_KEY") or os.getenv("OPENAI_API_KEY") or os.getenv("API_KEY")
    if not api_key:
        logging.warning("No API key set; answering with retrieved passages only.")
        return None

    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        base_url=os.getenv("GENAI_BASE_URL") or None,
        model=os.getenv("GENAI_MODEL") or "gpt-4o-mini",
        api_key=api_key,
        temperature=0,
        timeout=30,
        max_retries=2,
    )


def build_retriever() -> Retriever:
    """Bedrock KB if BEDROCK_KB_ID is set, otherwise files from KNOWLEDGE_SOURCE."""
    kb_id = os.getenv("BEDROCK_KB_ID")
    if kb_id:
        from backend.services.bedrock_kb import BedrockKBRetriever

        return BedrockKBRetriever(kb_id)
    source = os.getenv("KNOWLEDGE_SOURCE") or str(ROOT / "backend" / "data")
    return HybridRetriever(load_passages(source), load_encoder())


def _split_citations(text: str) -> str:
    """Rewrite '[1, 2]' as '[1][2]'."""
    return re.sub(r"\[(\d+(?:\s*,\s*\d+)+)\]", lambda m: "".join(f"[{n}]" for n in re.findall(r"\d+", m[1])), text)


class MaintenanceRAG:
    def __init__(self, retriever: Retriever, llm=None):
        self.retriever = retriever
        self.llm = llm

    @classmethod
    def from_env(cls) -> "MaintenanceRAG":
        load_skills()  # a broken skill file should fail at startup, not mid-chat
        return cls(build_retriever(), build_llm())

    def screen(self, question: str) -> Screening:
        """LLM safety check and skill choice. Run guardrails.check_query first; it is instant."""
        return screen_with_llm(question, self.llm) if self.llm is not None else Screening()

    def query(
        self,
        question: str,
        context: list[Passage] | None = None,
        context_is_evidence: bool = False,
        skill: str | None = None,
    ) -> Answer:
        """Answer a question.

        context: passages from the app itself, such as machine status and suggested slots.
        context_is_evidence: True when those passages alone are enough to answer from.
        skill: which prompt skill to add. None uses the base prompt.
        """
        question = mask_personal_data(question)
        found = self.retriever.search(question, k=TOP_K)
        if not found and not context_is_evidence:
            return Answer(NO_ANSWER, grounded=False)
        passages = (context or []) + found

        if self.llm is not None:
            try:
                answer = self._generate(question, passages, skill)
                if answer is not None:
                    return answer
                logging.warning("Model answer failed a check; returning passages instead.")
            except Exception:
                logging.exception("LLM call failed; returning passages instead.")
        return self._extract(passages)

    def _generate(self, question: str, passages: list[Passage], skill: str | None) -> Answer | None:
        numbered = "\n".join(f"[{i}] ({p.source}) {p.text}" for i, p in enumerate(passages, start=1))
        today = f"{date.today():%A %Y-%m-%d}"
        reply = self.llm.invoke([
            ("system", answer_prompt(skill)),
            ("human", f"{as_data('passages', numbered)}\n\nToday is {today}.\n\n{as_data('question', question)}"),
        ])
        logging.info("LLM call skill=%s passages=%d usage=%s", skill, len(passages),
                     getattr(reply, "usage_metadata", None))
        text = _split_citations(str(reply.content).strip())

        cited = list(dict.fromkeys(int(n) for n in re.findall(r"\[(\d+)\]", text)))
        if not cited and NO_ANSWER.rstrip(".").lower() in text.lower():
            return Answer(NO_ANSWER, grounded=False)
        # An uncited answer, or one citing a passage we never sent, can't be trusted.
        if not cited or any(not 1 <= n <= len(passages) for n in cited):
            return None
        evidence = "\n".join(passages[n - 1].text for n in cited)
        if unsupported_numbers(text, evidence, f"{question}\n{today}") or suggests_unsafe_act(text):
            return None
        return Answer(text, [f"[{n}] {passages[n - 1].source}" for n in cited])

    @staticmethod
    def _extract(passages: list[Passage]) -> Answer:
        lines = [f"[{i}] {p.text}" for i, p in enumerate(passages, start=1)]
        return Answer(
            "\n".join(["Most relevant entries in the knowledge base:", *lines]),
            [f"[{i}] {p.source}" for i, p in enumerate(passages, start=1)],
        )
