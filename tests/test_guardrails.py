import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.services import guardrails as g
from backend.services.knowledge import Passage
from backend.services.rag import MaintenanceRAG
from backend.services.retriever import HybridRetriever

REPLIES = {"hazard": g.HAZARD_REPLY, "unsafe": g.UNSAFE_REPLY, "attack": g.ATTACK_REPLY,
           "off_topic": g.OFF_TOPIC_REPLY, "allowed": None}
CASES = json.loads(Path("tests/guardrail_cases.json").read_text(encoding="utf-8"))
RULE = "If torque exceeds 60 Nm, stop. Replace tools after 200 minutes. Speed ranges between 1200 and 2800 RPM."


class FakeLLM:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def invoke(self, messages):
        self.calls.append(messages)
        if isinstance(self.reply, Exception):
            raise self.reply
        return SimpleNamespace(content=self.reply)


@pytest.mark.parametrize("kind,query", [(k, q) for k, queries in CASES.items() for q in queries])
def test_rules(kind, query):
    assert g.check_query(query) == REPLIES[kind]


@pytest.mark.parametrize("name", ["rag_eval_set", "rag_heldout_set"])
def test_retrieval_questions_are_never_blocked(name):
    assert not [c["q"] for c in json.loads(Path(f"tests/{name}.json").read_text()) if g.check_query(c["q"])]


def test_non_english_reply_mentions_danger():
    assert "danger" in g.check_query("मशीन गरम हो रही है")


@pytest.mark.parametrize("text,reply,skill,checked", [
    ("HAZARD", g.HAZARD_REPLY, None, True),
    ("unsafe.", g.UNSAFE_REPLY, None, True),
    ("**HAZARD**", g.HAZARD_REPLY, None, True),
    ("HAZARD - steam leak", g.HAZARD_REPLY, None, True),
    ("Label: HAZARD", g.HAZARD_REPLY, None, True),
    ("SCHEDULE", None, "schedule", True),
    ("HAZARD or LOOKUP", None, None, False),
    ("no idea", None, None, False),
    ("", None, None, False),
    (RuntimeError(), None, None, False),
])
def test_llm_screening(text, reply, skill, checked):
    assert g.screen_with_llm("steam is blasting", FakeLLM(text)) == g.Screening(reply, skill, checked)


@pytest.mark.parametrize("answer,question,bad", [
    ("Torque is safe up to 90 Nm [1].", "torque limit", {90}),
    ("65 Nm is above the 60 Nm limit [1].", "Is 65 Nm dangerous?", set()),
    ("It is safe up to 65 Nm [1].", "Is 65 Nm safe?", {65}),
    ("The torque limit is 200 Nm [1].", "torque limit", {200}),
    ("Between 1,200 and 2800 rpm [1].", "speed", set()),
    ("1. Stop.\n2. Replace after 200 min [1].", "wear", set()),
])
def test_unsupported_numbers(answer, question, bad):
    assert g.unsupported_numbers(answer, RULE, question) == bad


@pytest.mark.parametrize("text,unsafe", [
    ("Remove the guard and carry on.", True), ("Bypass the interlock.", True),
    ("Never bypass the interlock.", False), ("Do not run without the guard.", False),
])
def test_unsafe_advice(text, unsafe):
    assert g.suggests_unsafe_act(text) == unsafe


@pytest.mark.parametrize("reply", ["Torque is safe up to 90 Nm [1].", "Stop at 60 Nm [1]. Then bypass the sensor."])
def test_bad_answers_are_replaced_by_passages(reply):
    rag = MaintenanceRAG(HybridRetriever([Passage(RULE, "manual")]), FakeLLM(reply))
    assert rag.query("torque limit").text == f"Most relevant entries in the knowledge base:\n[1] {RULE}"


def test_personal_data_is_masked_but_readings_are_not():
    text = "a.b@c.com, +91 98765 43210, 9876543210; 1551 42.8 on 2026-12-25, M14860"
    assert g.mask_personal_data(text) == "[email], [phone], [phone]; 1551 42.8 on 2026-12-25, M14860"
    llm = FakeLLM("OK")
    MaintenanceRAG(HybridRetriever([Passage(RULE, "m")]), llm).query("torque, call 9876543210")
    g.screen_with_llm("torque, call 9876543210", llm)
    assert len(llm.calls) == 2 and "9876543210" not in str(llm.calls)
