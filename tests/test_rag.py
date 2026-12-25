import json
from pathlib import Path
from types import SimpleNamespace

import boto3
import numpy as np
import pytest
from botocore.stub import Stubber
from fastapi.testclient import TestClient
from moto import mock_aws

from backend.api import routes
from backend.main import app
from backend.services import rag as rag_module
from backend.services.bedrock_kb import BedrockKBRetriever
from backend.services.guardrails import check_query, mentioned_equipment
from backend.services.knowledge import Passage, load_passages
from backend.services.rag import NO_ANSWER, MaintenanceRAG
from backend.services.retriever import HybridRetriever

DATA = "backend/data"


class FakeLLM:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def invoke(self, messages):
        self.calls.append(messages)
        if isinstance(self.reply, Exception):
            raise self.reply
        return SimpleNamespace(content=self.reply)


@pytest.fixture(scope="module")
def retriever():
    return HybridRetriever(load_passages(DATA))  # keyword-only, so tests run offline


@pytest.fixture
def client(monkeypatch, retriever):
    llm = FakeLLM("Inspect the cooling system [1].")
    monkeypatch.setattr(routes, "rag", MaintenanceRAG(retriever, llm))
    test_client = TestClient(app)
    test_client.llm = llm
    return test_client


@pytest.mark.parametrize("name,minimum", [("rag_eval_set", 0.95), ("rag_heldout_set", 0.8)])
def test_retrieval_hit_rate_at_3(retriever, name, minimum):
    cases = json.loads(Path(f"tests/{name}.json").read_text())
    hits = sum(
        any(gold.lower() in p.text.lower() for p in retriever.search(case["q"], 3) for gold in case["gold"])
        for case in cases
    )
    assert hits / len(cases) >= minimum


def test_embeddings_find_what_keywords_miss():
    passages = [Passage("alpha", "a"), Passage("beta", "b")]
    encoder = lambda texts: np.array([[1.0, 0.0] if t in ("alpha", "zzz") else [0.0, 1.0] for t in texts])
    assert HybridRetriever(passages).search("zzz") == []
    assert HybridRetriever(passages, encoder).search("zzz") == [passages[0]]


# --- knowledge sources ---

def test_s3_source_matches_local(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
        s3.create_bucket(Bucket="kb-test")
        for name in ("guidelines.json", "maintenance_manual.pdf", "logs.csv"):
            body = b"ignored" if name.endswith("csv") else Path(DATA, name).read_bytes()
            s3.put_object(Bucket="kb-test", Key=f"docs/{name}", Body=body)
        s3.put_object(Bucket="kb-test", Key="docs/broken.pdf", Body=b"not a pdf")
        s3.put_object(Bucket="kb-test", Key="other/guidelines.json", Body=b'[{"guideline": "outside prefix"}]')
        assert sorted(load_passages("s3://kb-test/docs/"), key=str) == sorted(load_passages(DATA), key=str)


def test_empty_source_is_an_error(tmp_path):
    with pytest.raises(ValueError):
        load_passages(str(tmp_path))


def test_bedrock_kb_retriever():
    kb = boto3.client("bedrock-agent-runtime", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
    def result(text, score):
        return {"content": {"text": text}, "score": score,
                "location": {"type": "S3", "s3Location": {"uri": "s3://b/docs/manual.pdf"}}}
    with Stubber(kb) as stub:
        stub.add_response("retrieve", {"retrievalResults": [result("Check  coolant.", 0.8), result("Noise", 0.1)]}, {
            "knowledgeBaseId": "ABCDEFGHIJ", "retrievalQuery": {"text": "q"},
            "retrievalConfiguration": {"vectorSearchConfiguration": {"numberOfResults": 4}},
        })
        found = BedrockKBRetriever("ABCDEFGHIJ", kb, min_score=0.4).search("q")
    assert found == [Passage("Check coolant.", "manual.pdf")]


def test_env_selects_retriever(monkeypatch):
    monkeypatch.setattr(rag_module, "load_encoder", lambda: None)
    monkeypatch.delenv("BEDROCK_KB_ID", raising=False)
    monkeypatch.setenv("KNOWLEDGE_SOURCE", DATA)
    assert isinstance(rag_module.build_retriever(), HybridRetriever)
    monkeypatch.setenv("BEDROCK_KB_ID", "ABCDEFGHIJ")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    assert isinstance(rag_module.build_retriever(), BedrockKBRetriever)


# --- answers ---

def test_cited_answer_lists_its_sources(retriever):
    answer = MaintenanceRAG(retriever, FakeLLM("Inspect cooling [1].")).query("process temperature above 310K")
    assert answer.text == "Inspect cooling [1]." and len(answer.sources) == 1


@pytest.mark.parametrize("reply", ["No citation here.", "Made up [99].", RuntimeError("gateway down")])
def test_untrustworthy_or_failed_llm_falls_back_to_passages(retriever, reply):
    answer = MaintenanceRAG(retriever, FakeLLM(reply)).query("torque limit")
    assert answer.text.startswith("Most relevant entries") and answer.sources


def test_no_match_never_calls_llm(retriever):
    llm = FakeLLM("x [1]")
    assert MaintenanceRAG(retriever, llm).query("zebra migration").text == NO_ANSWER
    assert not llm.calls


# --- guardrails ---

@pytest.mark.parametrize("query", [
    "Hi, is Pump-02 overheating?", "Create a work order for the motor", "coolant levels low",
    "Do L-type units fail more?", "maintainance plan",
])
def test_real_questions_pass(query):
    assert check_query(query) is None


@pytest.mark.parametrize("query", ["hello", "thank you so much", "order me a pizza", "who won the cricket", ""])
def test_other_messages_get_a_canned_reply(query):
    assert check_query(query)


def test_equipment_name_matching():
    names = ["Pump-02", "Lathe-01"]
    assert mentioned_equipment("why is pump 02 risky", names) == ["Pump-02"]


# --- /chat ---

def test_chat_returns_sources(client):
    body = client.post("/chat", json={"query": "process temperature is 315K"}).json()
    assert "Disclaimer" in body["response"] and body["sources"]


def test_blocked_query_never_calls_llm(client):
    client.post("/chat", json={"query": "order me a pizza"})
    assert not client.llm.calls


def test_named_equipment_status_reaches_the_llm(client):
    client.post("/chat", json={"query": "Why is Pump-02 considered high risk?"})
    assert "68%" in client.llm.calls[-1][1][1]


def test_internal_errors_are_not_leaked(client, monkeypatch):
    def boom():
        raise RuntimeError("secret detail")
    monkeypatch.setattr(routes, "get_rag", boom)
    response = client.post("/chat", json={"query": "pump failure"})
    assert response.status_code == 503 and "secret" not in response.text


def test_hazard_reply_works_when_knowledge_base_is_down(client, monkeypatch):
    def down():
        raise RuntimeError
    monkeypatch.setattr(routes, "get_rag", down)
    assert "supervisor" in client.post("/chat", json={"query": "Pump-02 is on fire"}).json()["response"]


def test_llm_flagged_question_gets_the_fixed_reply(client):
    client.llm.reply = "HAZARD"
    body = client.post("/chat", json={"query": "steam is blasting from the pipe"}).json()
    assert "stop the machine" in body["response"] and not body["sources"] and len(client.llm.calls) == 1


def test_every_answer_carries_the_safety_note(client):
    for query in ("torque limit", "zebra migration"):
        assert "tell your supervisor" in client.post("/chat", json={"query": query}).json()["response"]
