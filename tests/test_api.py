"""End-to-end through FastAPI with a scripted model (no LLM, no network)."""

import json
import asyncio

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
    page = client.get("/").text
    assert 'id="messages"' in page
    assert 'id="evidencePanel"' not in page


def test_refreshed_page_requests_new_assets_after_a_change(client, tmp_path, monkeypatch):
    static = main.STATIC
    for name in ("index.html", "vendor/leaflet/leaflet.css", "vendor/leaflet/leaflet.js", "app.css", "sensor-map.css", "sensor-map.js", "app.js"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes((static / name).read_bytes())
    monkeypatch.setattr(main, "STATIC", tmp_path)
    before = client.get("/")
    (tmp_path / "app.js").write_text("// A new deployment\n")
    after = client.get("/")
    assert before.text != after.text
    assert before.headers["cache-control"] == "no-cache"
    assert 'src="static/sensor-map.js?v=' in after.text
    assert 'href="static/sensor-map.css?v=' in after.text


def test_invented_numbers_are_rejected_and_code_facts_shown(client):
    client.app.state.model = FunctionModel(inventing)
    body = client.post("/api/chat", json={"message": "Which sensor had the highest PM10 average in the most recent week?"}).json()
    assert body["meta"]["fallback"] is True
    assert "999" not in body["answer"] and "Ranking by period average" in body["answer"]
    assert any("999" in c for c in body["evidence"]["answer_checks"])


def test_suggested_question_runs_through_the_same_validation_and_tools(client):
    def facts(messages, info):
        returns = current_returns(messages)
        if not returns:
            return ModelResponse(parts=[ToolCallPart("compare_sensors", {"pollutant": "pm10"})])
        return ModelResponse(parts=[TextPart("\n".join(returns[-1].content["facts"]))])

    client.app.state.model = FunctionModel(facts)
    body = client.post("/api/chat", json={"message": "Compare PM10 averages across all sensors in the most recent week."}).json()
    question = next(q for q in body["follow_ups"] if q["label"] == "Compare hourly peaks")
    result = client.post("/api/chat", json={"session_id": body["session_id"], "message": question["message"]}).json()
    args = result["evidence"]["tool_calls"][0]["args"]
    assert result["type"] == "answer"
    assert args["rank_by"] == "highest_hourly"
    assert args["start_date"] == "2026-11-15" and args["end_date"] == "2026-11-21"
    assert args["pollutant"] == "pm10"
    assert "Krog" in result["answer"]


def stream_events(client, payload):
    response = client.post("/api/chat/stream", json=payload)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in response.text.splitlines()]


def test_stream_reports_actual_tool_lifecycle_and_same_evidence(client):
    events = stream_events(client, {"message": "Which sensor had the highest PM10 average in the most recent week?"})
    assert events[0]["type"] == "session"
    calls = [e for e in events if e.get("tool")]
    assert [(e["tool"], e["state"]) for e in calls] == [
        ("compare_sensors", "running"), ("compare_sensors", "completed")]
    assert calls[0]["id"] == calls[1]["id"]
    assert events.index(calls[0]) < events.index(calls[1]) < len(events) - 1
    result = events[-1]
    assert result["type"] == "result"
    assert result["data"]["session_id"] == events[0]["session_id"]
    assert result["data"]["evidence"]["charts"]
    assert {s["origin"] for s in result["data"]["evidence"]["sources"]} == {"sample"}
    assert "token" not in json.dumps(events).lower()


def test_stream_clarification_does_not_claim_analysis_and_rejects_stale_reply(client):
    events = stream_events(client, {"message": "Which sensor had the highest PM10?"})
    assert not any(e.get("tool") for e in events)
    body = events[-1]["data"]
    assert body["type"] == "clarification" and body["evidence"] is None
    stale = stream_events(client, {"session_id": body["session_id"], "reply": {
        "clarification_id": "stale", "option_id": "latest_week"}})
    assert stale[-1]["type"] == "error" and stale[-1]["status"] == 409
    assert not any(e.get("tool") for e in stale)
    assert client.app.state.sessions[body["session_id"]].pending.clarification.id == body["clarification"]["id"]


def test_stream_exposes_tool_refusals_as_errors(client):
    def refused(messages, info):
        if not current_returns(messages):
            return ModelResponse(parts=[ToolCallPart("summarize_air_quality", {"pollutant": "pm10", "sensor_id": "5401"})])
        return ModelResponse(parts=[TextPart("No analysis was possible.")])

    client.app.state.model = FunctionModel(refused)
    events = stream_events(client, {"message": "Which sensor had the highest PM10 average in the most recent week?"})
    calls = [e for e in events if e.get("tool")]
    assert calls[0]["state"] == "running"
    assert calls[1]["state"] == "error"


@pytest.mark.asyncio
async def test_progress_arrives_before_the_answer_is_ready(monkeypatch):
    gate = asyncio.Event()

    async def blocked(req, progress):
        progress({"type": "step", "id": "working", "label": "Thinking", "state": "running"})
        await gate.wait()
        return {"answer": "Done"}

    monkeypatch.setattr(main, "_chat", blocked)
    main.app.state.sessions = {}
    response = await main.chat_stream(main.ChatRequest(message="Test"))
    iterator = response.body_iterator
    try:
        assert json.loads(await anext(iterator))["type"] == "session"
        event = json.loads(await asyncio.wait_for(anext(iterator), timeout=1))
        assert event["type"] == "step" and not gate.is_set()
        gate.set()
        assert json.loads(await anext(iterator))["type"] == "result"
    finally:
        await iterator.aclose()
