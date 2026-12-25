from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api import routes
from backend.api.security import RateLimiter
from backend.main import app
from backend.services.storage import Storage
from backend.settings import load_settings

SAMPLE = Path("backend/data/logs.csv").read_bytes()
TOMORROW = date.today() + timedelta(days=1)


@pytest.fixture
def client(tmp_path):
    saved = (app.state.settings, app.state.storage, app.state.chat_limiter)
    app.state.settings = replace(app.state.settings, data_dir=tmp_path)
    app.state.storage = Storage(tmp_path / "app.db")
    yield TestClient(app)
    app.state.settings, app.state.storage, app.state.chat_limiter = saved


def bulk(client, when=TOMORROW, **item):
    item = {"equipment": "Pump-02", "day": when.day, "time": "10:00", "priority": "HIGH", **item}
    return client.post("/api/v1/scheduler/events/bulk", json={"year": when.year, "month": when.month, "items": [item]})


# --- security ---

def test_api_key_guards_every_data_route(client):
    app.state.settings = replace(app.state.settings, api_keys=("k" * 24,))
    for path in ("/schedules", "/schedule", "/machine/1", "/api/v1/equipment/list"):
        assert client.get(path).status_code == 401
    assert client.post("/chat", json={"query": "hi"}).status_code == 401
    assert client.post("/upload", files={"file": ("a.csv", b"x")}).status_code == 401
    assert client.get("/schedules", headers={"X-API-Key": "k" * 24}).status_code == 200
    assert client.get("/health").status_code == 200


@pytest.mark.parametrize("env", [
    {"APP_API_KEYS": ""}, {"APP_API_KEYS": "short"}, {"APP_API_KEYS": "k" * 24, "CORS_ORIGINS": "*"},
])
def test_production_refuses_unsafe_settings(monkeypatch, env):
    monkeypatch.setenv("APP_ENV", "production")
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError):
        load_settings()


def test_chat_rate_limit_ignores_unverified_keys(client):
    app.state.chat_limiter = RateLimiter(2)
    codes = [client.post("/chat", json={"query": "hi"}, headers={"X-API-Key": str(i)}).status_code for i in range(3)]
    assert codes == [200, 200, 429]


def test_oversized_query_rejected(client):
    assert client.post("/chat", json={"query": "a" * 1001}).status_code == 422


# --- uploads ---

def test_upload_ignores_the_client_filename(client, tmp_path):
    response = client.post("/upload", files={"file": ("../../evil.csv", SAMPLE)})
    assert response.status_code == 200
    assert {p.name for p in tmp_path.iterdir() if not p.name.startswith("app.db")} == {"logs.csv"}


def test_upload_replaces_cached_logs(client):
    assert client.get("/machine/1").json()["data"]["torque"] == 42.8
    client.post("/upload", files={"file": ("a.csv", SAMPLE.replace(b"1551,42.8,", b"1551,50.5,", 1))})
    assert client.get("/machine/1").json()["data"]["torque"] == 50.5


@pytest.mark.parametrize("content", [b"", b"a,b\n1,2\n", b"\xff\xfe\x00binary", SAMPLE.splitlines(True)[0]])
def test_bad_upload_keeps_current_logs(client, content):
    assert client.post("/upload", files={"file": ("a.csv", content)}).status_code == 422
    assert client.get("/machine/1").status_code == 200


def test_upload_size_limit(client):
    app.state.settings = replace(app.state.settings, max_upload_bytes=10)
    assert client.post("/upload", files={"file": ("a.csv", SAMPLE)}).status_code == 413


# --- schedule and machines ---

def test_schedule_ranks_machines(client):
    items = client.get("/schedule?limit=5").json()["schedule"]
    assert len(items) == 5
    assert [i["priority"] for i in items] == sorted((i["priority"] for i in items), reverse=True)
    assert items[0]["scheduled_date"] == TOMORROW.isoformat()


def test_machine_lookup(client):
    assert client.get("/machine/1").json()["data"]["torque"] == 42.8
    assert client.get("/machine/999999").status_code == 404


# --- calendar ---

def test_events_survive_a_restart(client, tmp_path):
    created = bulk(client).json()["created"][0]
    app.state.storage = Storage(tmp_path / "app.db")
    url = f"/api/v1/scheduler/events?year={TOMORROW.year}&month={TOMORROW.month}"
    assert client.get(url).json()["events"] == [created]


def test_event_update(client):
    event = bulk(client).json()["created"][0]
    url = f"/api/v1/scheduler/events/{{}}?year={TOMORROW.year}&month={TOMORROW.month}"
    body = {"id": event["id"], "day": TOMORROW.day, "time": "14:00", "durationMins": 60}
    updated = client.put(url.format(event["id"]), json=body).json()
    assert (updated["time"], updated["equipment"]) == ("14:00", "Pump-02")
    assert client.put(url.format("evt_999"), json=body).status_code == 404
    assert client.put(url.format("nonsense"), json=body).status_code == 404


@pytest.mark.parametrize("item", [{"equipment": "<img src=x onerror=alert(1)>"}, {"time": "25:00"}, {"day": 32}])
def test_invalid_events_rejected(client, item):
    assert bulk(client, **item).status_code in (400, 422)


def test_past_events_rejected(client):
    assert bulk(client, date.today() - timedelta(days=1)).status_code == 400


def test_schedule_crud(client):
    body = {"week_number": 1, "month_number": 1, "day_number": 1, "time": "09:00"}
    created = client.post("/schedules", json=body).json()
    assert client.get("/schedules").json() == [created]
    assert client.delete(f"/schedules/{created['id']}").status_code == 200
    assert client.delete(f"/schedules/{created['id']}").status_code == 404


# --- recommendations ---

@pytest.mark.parametrize("prompt,expected", [
    ("schedule pump-02 next friday", date(2027, 1, 1)),
    ("schedule pump-02 on saturday", date(2026, 12, 26)),
    ("schedule pump-02 tomorrow", date(2026, 12, 26)),
    ("schedule pump-02", date(2027, 1, 25)),
])
def test_recommendation_uses_the_requested_day(monkeypatch, prompt, expected):
    class Friday(date):
        @classmethod
        def today(cls):
            return date(2026, 12, 25)
    monkeypatch.setattr(routes, "date", Friday)
    [item] = routes._build_recommendations(prompt, ["Lathe-01"])
    assert item.equipment == "Pump-02" and (item.year, item.month, item.day) == expected.timetuple()[:3]


# --- operations ---

def test_ready_reflects_knowledge_base(client, monkeypatch):
    monkeypatch.setattr(routes, "rag", None)
    assert client.get("/ready").status_code == 503
    monkeypatch.setattr(routes, "rag", object())
    assert client.get("/ready").status_code == 200


def test_frontend_served(client):
    assert client.get("/app/scheduler.html").status_code == 200
