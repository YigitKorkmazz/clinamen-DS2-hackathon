"""End-to-end through FastAPI with a scripted model (no LLM, no network)."""

import json

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel

from app import main


def scripted(messages, info):
    returns = [p for m in messages for p in getattr(m, "parts", []) if isinstance(p, ToolReturnPart)]
    if not returns:
        return ModelResponse(parts=[ToolCallPart("compare_sensors", {"pollutant": "pm10"})])
    ranking = returns[-1].content["ranking_by_average"]
    return ModelResponse(parts=[TextPart(f"Highest average: {ranking[0]['sensor_name']} ({ranking[0]['average']}).")])


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_MODE", "sample")
    monkeypatch.setenv("LLM_PROVIDER", "test")
    monkeypatch.setenv("CACHE_DIR", str(tmp_path))
    main.get_settings.cache_clear()
    with TestClient(main.app) as c:
        c.app.state.model = FunctionModel(scripted)
        yield c
    main.get_settings.cache_clear()


def test_health(client):
    body = client.get("/api/health").json()
    assert body["data_mode"] == "sample" and "air_measurements" in body["configured_datasets"]


def test_chat_returns_answer_with_code_recorded_evidence(client):
    res = client.post("/api/chat", json={"message": "Which sensor had the highest PM10?"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["answer"].startswith("Highest average: Sample sensor 1")
    ev = body["evidence"]
    assert [c["tool"] for c in ev["tool_calls"]] == ["compare_sensors"]
    assert {s["origin"] for s in ev["sources"]} == {"sample"}
    assert ev["charts"] and ev["periods"]
    assert "token" not in json.dumps(ev).lower()

    follow = client.post("/api/chat", json={"message": "And the week before?", "session_id": body["session_id"]})
    assert follow.status_code == 200


def test_index_page(client):
    assert "Data behind the answer" in client.get("/").text
