"""FastAPI app: chat endpoint + a single HTML page. One process, one container.

    uv run uvicorn app.main:app --reload --port 8080
"""

import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pydantic_ai.exceptions import AgentRunError, ModelAPIError, UnexpectedModelBehavior, UsageLimitExceeded
from pydantic_ai.messages import ModelMessage, ModelRequest, UserPromptPart
from pydantic_ai.usage import UsageLimits

from app.agent import AgentDeps, agent, build_model
from app.config import get_settings
from app.connector import ConnectorClient
from app.datasets import configured_keys
from app.provenance import Evidence
from app.repository import AirQualityRepository
from app.sample_transport import SampleTransport
from app.tools import AirQualityTools

log = logging.getLogger("ds2agent")
STATIC = Path(__file__).parent / "static"
MAX_SESSIONS = 200
KEEP_TURNS = 6


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None


class ResetRequest(BaseModel):
    session_id: str


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if settings.data_mode == "sample":
        client = ConnectorClient(settings, transport=SampleTransport(settings.sample_dir), origin_label="sample", use_cache=False)
    else:
        client = ConnectorClient(settings)
    app.state.settings = settings
    app.state.repo = AirQualityRepository(client, settings)
    app.state.model, app.state.model_settings = build_model(settings)
    app.state.sessions: dict[str, list[ModelMessage]] = {}
    yield
    client.close()


app = FastAPI(title="clinamen - DS2 Murska Sobota air quality agent", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def trim_history(messages: list[ModelMessage]) -> list[ModelMessage]:
    """Keep the last KEEP_TURNS user turns, cutting only at a user prompt."""
    starts = [
        i
        for i, m in enumerate(messages)
        if isinstance(m, ModelRequest) and any(isinstance(p, UserPromptPart) for p in m.parts)
    ]
    return messages[starts[-KEEP_TURNS]:] if len(starts) > KEEP_TURNS else messages


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health() -> dict:
    s = app.state.settings
    return {
        "status": "ok",
        "data_mode": s.data_mode,
        "llm_provider": s.llm_provider,
        "llm_model": s.llm_model if s.llm_provider != "test" else "test",
        "configured_datasets": configured_keys(s),
    }


@app.post("/api/chat")
async def chat(req: ChatRequest) -> dict:
    s = app.state.settings
    sessions: dict[str, list[ModelMessage]] = app.state.sessions
    session_id = req.session_id or uuid.uuid4().hex
    evidence = Evidence()
    deps = AgentDeps(tools=AirQualityTools(app.state.repo, s, evidence, question=req.message))
    try:
        result = await agent.run(
            req.message,
            deps=deps,
            model=app.state.model,
            model_settings=app.state.model_settings,
            message_history=sessions.get(session_id),
            usage_limits=UsageLimits(request_limit=10),
        )
    except (UsageLimitExceeded, UnexpectedModelBehavior) as exc:
        # The model could not produce an answer that passes the checks. If the
        # tools computed something, show those code-written facts instead.
        log.warning("agent gave up: %s", exc)
        if not evidence.key_facts:
            raise HTTPException(502, detail="The agent could not answer this reliably. Try a more specific question.")
        return {
            "session_id": session_id,
            "answer": "I could not phrase a reliable answer, so here are the results computed from the data:\n"
            + "\n".join(f"- {f}" for f in evidence.key_facts),
            "evidence": evidence.model_dump(mode="json"),
            "meta": {"data_mode": s.data_mode, "llm_provider": s.llm_provider, "llm_model": s.llm_model, "fallback": True},
        }
    except ModelAPIError as exc:
        log.exception("model error")
        raise HTTPException(502, detail=f"The language model could not be reached ({type(exc).__name__}).")
    except AgentRunError as exc:
        log.exception("agent error")
        raise HTTPException(502, detail=f"The agent failed: {type(exc).__name__}.")

    if len(sessions) >= MAX_SESSIONS and session_id not in sessions:
        sessions.pop(next(iter(sessions)))
    sessions[session_id] = trim_history(result.all_messages())
    return {
        "session_id": session_id,
        "answer": result.output,
        "evidence": evidence.model_dump(mode="json"),
        "meta": {"data_mode": s.data_mode, "llm_provider": s.llm_provider, "llm_model": s.llm_model},
    }


@app.post("/api/reset")
def reset(req: ResetRequest) -> dict:
    app.state.sessions.pop(req.session_id, None)
    return {"ok": True}
