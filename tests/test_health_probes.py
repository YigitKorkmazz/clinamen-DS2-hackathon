"""Liveness and readiness probes, and the notice that a conversation's server-side context was lost."""

import json

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.models.function import FunctionModel

from app import health, main
from tests.test_api import scripted

QUESTION = "Which sensor had the highest PM10 average in the most recent week?"


def start(monkeypatch, tmp_path, **env):
    monkeypatch.setenv("DATA_MODE", "sample")
    monkeypatch.setenv("CACHE_DIR", str(tmp_path))
    for key, value in {"LLM_PROVIDER": "test", **env}.items():
        monkeypatch.setenv(key, value)
    main.get_settings.cache_clear()
    return TestClient(main.app)


@pytest.fixture(autouse=True)
def _clean_settings():
    yield
    main.get_settings.cache_clear()


def offline(monkeypatch, app):
    """Fail the test if a probe contacts the Connector or a model server."""
    def contacted(*args, **kwargs):
        raise AssertionError("a probe must not contact anything")
    monkeypatch.setattr(health.httpx, "get", contacted)
    monkeypatch.setattr(app.state.repo.client, "fetch", contacted)
    monkeypatch.setattr(app.state.repo.client, "fetch_object", contacted)


# ---- probes ----------------------------------------------------------------------------------------


def test_ready_and_live_in_the_normal_setup(monkeypatch, tmp_path):
    with start(monkeypatch, tmp_path) as c:
        offline(monkeypatch, c.app)
        res = c.get("/api/ready")
        assert res.status_code == 200 and res.json()["status"] == "ready"
        res = c.get("/api/live")
        assert res.status_code == 200 and res.json() == {"status": "alive"}


def test_a_model_that_failed_to_set_up_is_not_ready_but_alive(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    with start(monkeypatch, tmp_path, LLM_PROVIDER="anthropic", LLM_MODEL="some-model") as c:
        offline(monkeypatch, c.app)
        assert c.get("/api/live").status_code == 200
        res = c.get("/api/ready")
        assert res.status_code == 503
        body = res.json()
        assert body["status"] == "not_ready" and any("ANTHROPIC_API_KEY" in p for p in body["problems"])
        # /api/health stays backward compatible: 200 and the same fields, also when degraded.
        res = c.get("/api/health")
        assert res.status_code == 200 and res.json()["status"] == "degraded" and res.json()["model_ready"] is False


def test_connector_mode_without_air_measurements_is_not_ready(monkeypatch, tmp_path):
    monkeypatch.setenv("DS2_AIR_MEASUREMENTS_URL", "")
    monkeypatch.setenv("DS2_AIR_MEASUREMENTS_TOKEN", "secret-token-value")
    with start(monkeypatch, tmp_path, DATA_MODE="connector") as c:
        offline(monkeypatch, c.app)
        res = c.get("/api/ready")
        assert res.status_code == 503
        problems = res.json()["problems"]
        assert len(problems) == 1 and "DS2_AIR_MEASUREMENTS_URL" in problems[0]
        assert "secret-token-value" not in res.text
        assert c.get("/api/live").status_code == 200


def test_connector_mode_with_air_measurements_is_ready(monkeypatch, tmp_path):
    monkeypatch.setenv("DS2_AIR_MEASUREMENTS_URL", "http://connector.invalid/air")
    monkeypatch.setenv("DS2_AIR_MEASUREMENTS_TOKEN", "t")
    with start(monkeypatch, tmp_path, DATA_MODE="connector") as c:
        offline(monkeypatch, c.app)
        assert c.get("/api/ready").status_code == 200


# ---- a conversation the server no longer knows -----------------------------------------------------


@pytest.fixture
def client(monkeypatch, tmp_path, scripted_interpretation):
    with start(monkeypatch, tmp_path) as c:
        c.app.state.model = FunctionModel(scripted)
        yield c


def stream(c, payload) -> tuple[dict, dict]:
    res = c.post("/api/chat/stream", json=payload)
    events = [json.loads(line) for line in res.text.splitlines() if line]
    assert events[0]["type"] == "session" and events[-1]["type"] == "result", events[-1]
    return events[0], events[-1]["data"]


def test_chat_says_when_the_conversation_was_lost(client):
    new = client.post("/api/chat", json={"message": QUESTION}).json()
    assert "context_lost" not in new["meta"]  # a new chat lost nothing
    known = client.post("/api/chat", json={"message": QUESTION, "session_id": new["session_id"]}).json()
    assert "context_lost" not in known["meta"]

    lost = client.post("/api/chat", json={"message": QUESTION, "session_id": "from-before-a-restart"}).json()
    assert lost["session_id"] == "from-before-a-restart" and lost["answer"]
    assert lost["meta"]["context_lost"] is True
    again = client.post("/api/chat", json={"message": QUESTION, "session_id": "from-before-a-restart"}).json()
    assert "context_lost" not in again["meta"]  # said once


def test_stream_says_when_the_conversation_was_lost(client):
    session, new = stream(client, {"message": QUESTION})
    assert "context_lost" not in new["meta"]
    _, known = stream(client, {"message": QUESTION, "session_id": session["session_id"]})
    assert "context_lost" not in known["meta"]

    session, lost = stream(client, {"message": QUESTION, "session_id": "evicted-long-ago"})
    assert session["session_id"] == "evicted-long-ago" and lost["meta"]["context_lost"] is True
    _, again = stream(client, {"message": QUESTION, "session_id": "evicted-long-ago"})
    assert "context_lost" not in again["meta"]


def test_the_notice_waits_for_a_request_that_succeeds(client):
    model, client.app.state.model = client.app.state.model, None
    failed = client.post("/api/chat", json={"message": QUESTION, "session_id": "after-restart"})
    assert failed.status_code == 503
    client.app.state.model = model
    body = client.post("/api/chat", json={"message": QUESTION, "session_id": "after-restart"}).json()
    assert body["meta"]["context_lost"] is True
