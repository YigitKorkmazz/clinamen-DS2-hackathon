"""Starting without a model, saying what is wrong, the deep health check, the rate limit."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelAuthenticationError,
    ModelConnectionError,
    ModelHTTPError,
    ModelNotFoundError,
    ModelQuotaExceededError,
    ModelRateLimitError,
    ModelTimeoutError,
)
from pydantic_ai.models.function import FunctionModel

from app import health, main
from app.config import Settings
from app.errors import describe_model_failure
from pydantic_ai.messages import ModelResponse, TextPart
from tests.test_api import scripted


def chatty(messages, info):
    return ModelResponse(parts=[TextPart("There are five sensors.")])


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


# ---- the app starts without a usable model -------------------------------------------------------


def test_missing_api_key_does_not_stop_the_app(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    with start(monkeypatch, tmp_path, LLM_PROVIDER="anthropic", LLM_MODEL="some-model") as c:
        assert c.get("/").status_code == 200
        body = c.get("/api/health").json()
        assert body["status"] == "degraded" and body["model_ready"] is False
        assert "ANTHROPIC_API_KEY" in body["model_error"]
        res = c.post("/api/chat", json={"message": "Which sensors are there?"})
        assert res.status_code == 503 and "ANTHROPIC_API_KEY" in res.json()["detail"]
        res = c.post("/api/chat/stream", json={"message": "Which sensors are there?"})
        events = [json.loads(line) for line in res.text.splitlines() if line]
        assert events[-1]["type"] == "error" and events[-1]["status"] == 503 and "ANTHROPIC_API_KEY" in events[-1]["detail"]


def test_local_provider_starts_without_a_running_server(monkeypatch, tmp_path):
    with start(monkeypatch, tmp_path, LLM_PROVIDER="ollama", OLLAMA_BASE_URL="http://127.0.0.1:9/v1") as c:
        body = c.get("/api/health").json()
        assert body["model_ready"] is True and body["status"] == "ok"  # nothing is contacted until a question


# ---- plain reasons --------------------------------------------------------------------------------

OLLAMA = Settings(llm_provider="ollama", llm_model="llama3.1:8b", ollama_base_url="http://localhost:11434/v1")
CLAUDE = Settings(llm_provider="anthropic", llm_model="some-model")


@pytest.mark.parametrize(
    "exc, settings, expected",
    [
        (ModelConnectionError("m", "refused"), OLLAMA, ["Cannot reach the local model server", "ollama serve", "OLLAMA_BASE_URL"]),
        (ModelNotFoundError("m", "no such model"), OLLAMA, ["llama3.1:8b", "ollama pull"]),
        (ModelTimeoutError("m", "slow"), OLLAMA, ["did not answer in time"]),
        (ModelAuthenticationError("m", "bad key"), CLAUDE, ["ANTHROPIC_API_KEY", "authentication failed"]),
        (ModelHTTPError(401, "m"), CLAUDE, ["ANTHROPIC_API_KEY"]),
        (ModelQuotaExceededError("m", "no credit"), CLAUDE, ["quota or billing"]),
        (ModelRateLimitError("m", "429"), CLAUDE, ["rate-limiting"]),
        (ModelHTTPError(503, "m"), OLLAMA, ["error or is overloaded"]),
        (ModelAPIError("m", "odd"), OLLAMA, ["ModelAPIError"]),
    ],
)
def test_model_failures_are_described_for_the_configured_provider(exc, settings, expected):
    text = describe_model_failure(exc, settings)
    assert all(part in text for part in expected), text
    assert "rephrase" not in text.lower()


def failing(exc):
    def model(messages, info):
        raise exc

    return FunctionModel(model)


def test_agent_run_failure_names_the_model_server(monkeypatch, tmp_path):
    with start(monkeypatch, tmp_path) as c:
        c.app.state.settings = c.app.state.settings.model_copy(update={"llm_provider": "ollama"})
        c.app.state.model = failing(ModelConnectionError("m", "refused"))
        c.app.state.extraction_model = None
        res = c.post("/api/chat", json={"message": "Which sensor had the highest PM10 average in the most recent week?"})
        assert res.status_code == 503 and "Cannot reach the local model server" in res.json()["detail"]


def test_understanding_step_failure_is_not_reported_as_unclear_wording(monkeypatch, tmp_path):
    async def broken(*args, **kwargs):
        raise ModelAuthenticationError("m", "bad key")

    with start(monkeypatch, tmp_path) as c:
        c.app.state.model = FunctionModel(scripted)
        monkeypatch.setattr(main, "interpret_request", broken)
        res = c.post("/api/chat", json={"message": "How is the air?"})
        assert res.status_code == 503 and "rephrase" not in res.json()["detail"].lower()


# ---- the deep health check ------------------------------------------------------------------------


def test_probe_checks_the_datasets_and_the_model(monkeypatch, tmp_path):
    with start(monkeypatch, tmp_path) as c:
        body = c.get("/api/health", params={"probe": "true"}).json()
        assert body["status"] == "ok"
        assert body["data"]["air_sensors"]["ok"] and body["data"]["air_measurements"]["ok"]
        assert body["model"]["ok"]


def test_probe_reports_an_unconfigured_dataset(monkeypatch, tmp_path):
    monkeypatch.setenv("DS2_AIR_MEASUREMENTS_URL", "")
    with start(monkeypatch, tmp_path, DATA_MODE="connector") as c:
        body = c.get("/api/health", params={"probe": "true"}).json()
        assert body["status"] == "degraded" and not body["data"]["air_measurements"]["ok"]
        assert "DS2_AIR_MEASUREMENTS_URL" in body["data"]["air_measurements"]["error"]
        assert "air_sensors" not in body["data"]  # optional: without it the sensor list is derived


def fake_get(responses):
    def get(url, **kwargs):
        outcome = responses[url.rsplit("/", 2)[-2] + "/" + url.rsplit("/", 1)[-1]] if False else responses.get(url)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return get


def test_ollama_probe_distinguishes_down_server_and_missing_model(monkeypatch):
    tags = "http://localhost:11434/api/tags"
    request = httpx.Request("GET", tags)

    monkeypatch.setattr(health.httpx, "get", fake_get({tags: httpx.ConnectError("refused")}))
    down = health.probe_model(OLLAMA, None)
    assert not down["ok"] and "Cannot reach http://localhost:11434/v1" in down["error"] and "ollama serve" in down["error"]

    other = httpx.Response(200, json={"models": [{"name": "mistral:latest"}]}, request=request)
    monkeypatch.setattr(health.httpx, "get", fake_get({tags: other}))
    missing = health.probe_model(OLLAMA, None)
    assert not missing["ok"] and "ollama pull llama3.1:8b" in missing["error"]

    present = httpx.Response(200, json={"models": [{"name": "llama3.1:8b"}]}, request=request)
    monkeypatch.setattr(health.httpx, "get", fake_get({tags: present}))
    assert health.probe_model(OLLAMA, None)["ok"]


def test_anthropic_probe_reports_a_rejected_key(monkeypatch):
    url = "https://api.anthropic.com/v1/models"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setattr(health.httpx, "get", fake_get({url: httpx.Response(401, request=httpx.Request("GET", url))}))
    result = health.probe_model(CLAUDE, None)
    assert not result["ok"] and "ANTHROPIC_API_KEY" in result["error"] and "not-a-real-key" not in str(result)


# ---- rate limit -----------------------------------------------------------------------------------


def test_one_client_is_limited_but_another_is_not(monkeypatch, tmp_path, scripted_interpretation):
    with start(monkeypatch, tmp_path, RATE_LIMIT_PER_MINUTE="2", TRUSTED_PROXY_HOPS="1") as c:
        c.app.state.model = FunctionModel(chatty)
        ask = lambda ip: c.post("/api/chat", json={"message": "Which sensors are there?"}, headers={"x-forwarded-for": ip})
        assert ask("10.0.0.1").status_code != 429 and ask("10.0.0.1").status_code != 429
        blocked = ask("10.0.0.1")
        assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) >= 1
        assert ask("10.0.0.2").status_code != 429


def test_a_forged_forwarded_header_does_not_get_round_the_limit(monkeypatch, tmp_path, scripted_interpretation):
    """Without a trusted proxy the header is the client's own words: three addresses are still one client."""
    with start(monkeypatch, tmp_path, RATE_LIMIT_PER_MINUTE="1") as c:
        c.app.state.model = FunctionModel(chatty)
        ask = lambda ip: c.post("/api/chat", json={"message": "Which sensors are there?"}, headers={"x-forwarded-for": ip})
        assert ask("10.0.0.1").status_code != 429
        assert ask("10.0.0.2").status_code == 429 and ask("10.0.0.3").status_code == 429


def test_behind_a_proxy_only_the_address_it_added_counts(monkeypatch, tmp_path, scripted_interpretation):
    """The proxy appends the real address; whatever the client wrote before it is ignored."""
    with start(monkeypatch, tmp_path, RATE_LIMIT_PER_MINUTE="1", TRUSTED_PROXY_HOPS="1") as c:
        c.app.state.model = FunctionModel(chatty)
        ask = lambda forged: c.post("/api/chat", json={"message": "Which sensors are there?"},
                                    headers={"x-forwarded-for": f"{forged}, 203.0.113.9"})
        assert ask("10.0.0.1").status_code != 429
        assert ask("10.0.0.2").status_code == 429


def test_rate_limit_can_be_switched_off(monkeypatch, tmp_path, scripted_interpretation):
    with start(monkeypatch, tmp_path, RATE_LIMIT_PER_MINUTE="0") as c:
        c.app.state.model = FunctionModel(chatty)
        assert all(c.post("/api/chat", json={"message": "Which sensors are there?"}).status_code != 429 for _ in range(5))


# ---- optional extraction model ----------------------------------------------------------------------


def test_extraction_uses_a_separate_model_only_when_configured(monkeypatch, tmp_path):
    seen = []

    async def spy(text, scope, model, settings, *args, **kwargs):
        seen.append(model)
        raise ModelAuthenticationError("m", "stop here")  # enough: we only look at which model was passed

    with start(monkeypatch, tmp_path, LLM_PROVIDER="ollama", LLM_MODEL="big", LLM_EXTRACTION_MODEL="small") as c:
        monkeypatch.setattr(main, "interpret_request", spy)
        assert c.app.state.extraction_model.model_name == "small"
        c.post("/api/chat", json={"message": "How is the air?"})
        assert seen[-1].model_name == "small"

    monkeypatch.delenv("LLM_EXTRACTION_MODEL")
    with start(monkeypatch, tmp_path, LLM_PROVIDER="ollama", LLM_MODEL="big") as c:
        monkeypatch.setattr(main, "interpret_request", spy)
        assert c.app.state.extraction_model is None
        c.post("/api/chat", json={"message": "How is the air?"})
        assert seen[-1].model_name == "big"


# ---- a missing period is assumed (and said), not asked -------------------------------------------------


def test_missing_period_is_assumed_and_the_answer_says_so(monkeypatch, tmp_path, scripted_interpretation):
    prompts = []

    def model(messages, info):
        prompts.append(str(messages))
        return scripted(messages, info)

    with start(monkeypatch, tmp_path, ASSUME_LATEST_WEEK="true") as c:
        c.app.state.model = FunctionModel(model)
        res = c.post("/api/chat", json={"message": "Which sensor had the highest PM10 average?"})
        body = res.json()
        assert res.status_code == 200 and body["type"] == "answer", body
        assert body["settled"]["period"].endswith("(assumed)")
        assert "ASSUMED" in prompts[0]
        session = next(iter(c.app.state.sessions.values()))
        # a follow-up stays on the period the user was just shown, but is not told again that it was assumed
        assert session.last_frame.period is not None and session.last_frame.assumed == []


def test_assuming_the_period_is_switchable_and_other_details_are_still_asked(monkeypatch, tmp_path, scripted_interpretation):
    with start(monkeypatch, tmp_path, ASSUME_LATEST_WEEK="false") as c:
        c.app.state.model = FunctionModel(scripted)
        body = c.post("/api/chat", json={"message": "Which sensor had the highest PM10 average?"}).json()
        assert body["type"] == "clarification" and body["clarification"]["slot"] == "period"
    with start(monkeypatch, tmp_path, ASSUME_LATEST_WEEK="true") as c:
        c.app.state.model = FunctionModel(scripted)
        body = c.post("/api/chat", json={"message": "Which sensor had the highest PM10?"}).json()
        assert body["type"] == "clarification" and body["clarification"]["slot"] == "metric"  # not guessed
        body = c.post("/api/chat", json={"message": "How is the air?"}).json()
        assert body["type"] == "clarification" and body["clarification"]["slot"] in {"pollutant", "sensor"}
