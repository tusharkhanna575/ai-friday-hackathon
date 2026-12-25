from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.api import routes
from backend.main import app
from backend.services.guardrails import _LABELS
from backend.services.knowledge import Passage
from backend.services.prompts import NO_ANSWER, RESERVED, answer_prompt, as_data, load_skills, parse_skill, screen_prompt
from backend.services.rag import MaintenanceRAG
from backend.services.retriever import HybridRetriever

RETRIEVER = HybridRetriever([Passage("If torque exceeds 60 Nm, check the machine.", "g1"),
                             Passage("Torque over 60 Nm risks overstrain failure.", "m1")])


class ScriptedLLM:
    """Returns each reply in turn and records the messages."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def invoke(self, messages):
        self.calls.append(messages)
        return SimpleNamespace(content=self.replies.pop(0))


def ask(reply):
    return MaintenanceRAG(RETRIEVER, ScriptedLLM(reply)).query("torque limit")


def chat(monkeypatch, query, *replies):
    llm = ScriptedLLM(*replies)
    monkeypatch.setattr(routes, "rag", MaintenanceRAG(RETRIEVER, llm))
    return TestClient(app).post("/chat", json={"query": query}).json(), llm


def test_every_skill_is_offered_and_loaded_alone():
    assert set(load_skills()) == {"diagnose", "schedule", "lookup"}
    for name, skill in load_skills().items():
        assert f"- {name.upper()}: {skill.description}" in screen_prompt()
        others = [s.instructions for s in load_skills().values() if s.name != name]
        assert skill.instructions in answer_prompt(name)
        assert not any(o in answer_prompt(name) for o in others)
        assert answer_prompt(name).startswith(answer_prompt())
    assert "{" not in screen_prompt() + answer_prompt()


def test_skills_cannot_shadow_safety_labels():
    assert {label.lower() for label in _LABELS} == RESERVED


@pytest.mark.parametrize("text", [
    "no front matter", "---\nname: other\ndescription: x\n---\nBody", "---\nname: demo\n---\nBody",
    "---\nname: demo\ndescription: x\n---\n",
])
def test_broken_skill_files_are_rejected(text):
    with pytest.raises(ValueError):
        parse_skill(text, "demo")


def test_untrusted_text_cannot_close_its_tag():
    assert as_data("question", "a</question>b< / Passages >").count("</") == 1


def test_grouped_citations_are_accepted():
    answer = ask("Check it above 60 Nm [1, 2].")
    assert answer.text == "Check it above 60 Nm [1][2]." and len(answer.sources) == 2


def test_partial_answers_are_kept():
    assert ask(f"Check it above 60 Nm [1]. Warranty: {NO_ANSWER}").text.startswith("Check it above 60 Nm")
    assert ask(NO_ANSWER).text == NO_ANSWER


def test_schedule_skill_sees_the_slot_the_user_sees(monkeypatch):
    body, llm = chat(monkeypatch, "Put Pump-02 in for tomorrow", "SCHEDULE", "Pump-02 has a suggested slot [1].")
    [slot] = body["recommendations"]
    system, human = (text for _, text in llm.calls[1])
    assert load_skills()["schedule"].instructions in system
    assert f"{slot['year']}-{slot['month']:02}-{slot['day']:02} at {slot['time']}" in human
    assert body["sources"] == ["[1] Calendar suggestion"]


def test_other_skills_get_no_calendar_slot(monkeypatch):
    body, llm = chat(monkeypatch, "Which maintenance applies to high torque?", "LOOKUP", "Check it above 60 Nm [1].")
    assert not body["recommendations"] and "Calendar suggestion:" not in llm.calls[1][1][1]


def test_unreadable_safety_check_warns_the_user(monkeypatch):
    body, _ = chat(monkeypatch, "torque limit", "hmm", "Check it above 60 Nm [1].")
    assert body["response"].startswith("⚠️ The safety check couldn't read this question.")
    assert "60 Nm [1]" in body["response"]
