"""End-to-end through FastAPI with a scripted model (no LLM, no network)."""

import json

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from app import main


def current_returns(messages):
    """Tool results since the latest user message (earlier turns are only context)."""
    last = max(i for i, m in enumerate(messages) if any(isinstance(p, UserPromptPart) and "<pyai:retry_feedback>" not in str(p.content) for p in getattr(m, "parts", [])))
    return [p for m in messages[last:] for p in getattr(m, "parts", []) if isinstance(p, ToolReturnPart)]


def scripted(messages, info):
    returns = current_returns(messages)
    if not returns:
        return ModelResponse(parts=[ToolCallPart("compare_sensors", {"pollutant": "pm10"})])
    result = returns[-1].content
    ranking = result["ranking_by_period_average"]
    weak = [r["sensor_name"] for r in ranking if r["sensor_id"] in result["sensors_with_low_completeness"]]
    return ModelResponse(parts=[TextPart(
        f"Highest average: {ranking[0]['sensor_name']} ({ranking[0]['period_average']}); "
        f"the comparison is incomplete because of {', '.join(weak)}."
    )])


def inventing(messages, info):
    returns = [p for m in messages for p in getattr(m, "parts", []) if isinstance(p, ToolReturnPart)]
    if not returns:
        return ModelResponse(parts=[ToolCallPart("compare_sensors", {"pollutant": "pm10"})])
    return ModelResponse(parts=[TextPart("The average was 999 µg/m³, the comparison is incomplete.")])


@pytest.fixture
def client(monkeypatch, tmp_path, scripted_interpretation):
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
    res = client.post("/api/chat", json={"message": "Which sensor had the highest PM10 average in the most recent week?"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["answer"].startswith("Highest average: Sample sensor 1")
    ev = body["evidence"]
    assert [c["tool"] for c in ev["tool_calls"]] == ["compare_sensors"]
    assert {s["origin"] for s in ev["sources"]} == {"sample"}
    assert ev["charts"] and ev["periods"]
    assert "token" not in json.dumps(ev).lower()

    follow = client.post("/api/chat", json={"message": "And the week before?", "session_id": body["session_id"]})
    assert follow.status_code == 200, follow.text
    args = follow.json()["evidence"]["tool_calls"][0]["args"]
    assert args == {"pollutant": "pm10", "weeks_before_latest": 1, "rank_by": "period_average"}


def test_index_page(client):
    assert "Data behind the answer" in client.get("/").text


def test_invented_numbers_are_rejected_and_code_facts_shown(client):
    client.app.state.model = FunctionModel(inventing)
    body = client.post("/api/chat", json={"message": "Which sensor had the highest PM10 average in the most recent week?"}).json()
    assert body["meta"]["fallback"] is True
    assert "999" not in body["answer"] and "Ranking by period average" in body["answer"]
    assert any("999" in c for c in body["evidence"]["answer_checks"])
