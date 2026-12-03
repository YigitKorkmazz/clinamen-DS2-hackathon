"""FastAPI app: chat endpoint + a single HTML page. One process, one container.

    uv run uvicorn app.main:app --reload --port 8080
"""

import logging
import uuid
import asyncio
import json
import hashlib
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, model_validator
from pydantic_ai.exceptions import AgentRunError, ModelAPIError, UnexpectedModelBehavior, UsageLimitExceeded
from pydantic_ai.messages import ModelMessage, ModelRequest, UserPromptPart
from pydantic_ai.usage import UsageLimits

from app.agent import AgentDeps, agent, build_model
from app.clarify import (
    Clarification,
    DataScope,
    Frame,
    Pending,
    ReplyProblem,
    apply_option,
    backend_question,
    period_problem,
    resolved_values,
)
from app.config import get_settings
from app.connector import ConnectorClient, DataSourceError
from app.datasets import DatasetNotConfigured, configured_keys
from app.provenance import Evidence
from app.repository import AirQualityRepository
from app.sample_transport import SampleTransport
from app.tools import AirQualityTools
from app.interpretation import UnsupportedLanguage, interpret_request
from app.localization import LANGUAGES, Language, labels, language_or_default, period_note, ui_text
from app.followups import follow_ups
from app.smalltalk import small_talk, suggestions

log = logging.getLogger("ds2agent")
STATIC = Path(__file__).parent / "static"
MAX_SESSIONS = 200
KEEP_TURNS = 6


@dataclass
class Session:
    """Server-side state of one conversation."""

    messages: list[ModelMessage] = field(default_factory=list)  # model context of answered requests only
    pending: Pending | None = None  # the open clarifying question and the request it belongs to
    last_frame: Frame | None = None  # the user's explicit choices in the last answered request
    small_talk: list[tuple[str, str]] = field(default_factory=list)  # recent greetings and replies, no data


class Reply(BaseModel):
    """An answer to a clarifying question: a clicked option, a date range, or text for "Other"."""

    clarification_id: str = Field(min_length=1, max_length=64)
    option_id: str = Field(min_length=1, max_length=64)
    text: str | None = Field(None, max_length=500)
    start_date: str | None = Field(None, max_length=10)
    end_date: str | None = Field(None, max_length=10)


class ChatRequest(BaseModel):
    message: str | None = Field(None, max_length=2000)
    session_id: str | None = Field(None, max_length=64)
    reply: Reply | None = None
    language: Language | None = None  # the page's language: progress labels, errors, hint for neutral messages

    @model_validator(mode="after")
    def message_or_reply(self):
        if self.reply is None and not (self.message or "").strip():
            raise ValueError("Send a message or a reply to a question.")
        return self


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
    app.state.sessions: dict[str, Session] = {}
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
def index() -> HTMLResponse:
    # Content fingerprints prevent a refreshed page mixing new markup with old
    # cached scripts or styles after a deployment (or a local development edit).
    html = (STATIC / "index.html").read_text()
    for name in ("vendor/leaflet/leaflet.css", "vendor/leaflet/leaflet.js", "app.css", "sensor-map.css", "sensor-map.js", "app.js"):
        version = hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:12]
        html = html.replace(f'"static/{name}"', f'"static/{name}?v={version}"')
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


@app.get("/api/health")
def health() -> dict:
    s = app.state.settings
    return {
        "status": "ok",
        "data_mode": s.data_mode,
        "llm_provider": s.llm_provider,
        "llm_model": s.model_name,
        "configured_datasets": configured_keys(s),
        "enable_multilingual": s.enable_multilingual,
        "languages": list(LANGUAGES) if s.enable_multilingual else ["en"],
    }


def _meta(**extra) -> dict:
    s = app.state.settings
    return {"data_mode": s.data_mode, "llm_provider": s.llm_provider, "llm_model": s.model_name, **extra}


def _session(session_id: str) -> Session:
    sessions: dict[str, Session] = app.state.sessions
    if session_id not in sessions:
        if len(sessions) >= MAX_SESSIONS:
            sessions.pop(next(iter(sessions)))
        sessions[session_id] = Session()
    return sessions[session_id]


def _ask(session_id: str, session: Session, clarification: Clarification, frame: Frame, **meta) -> dict:
    """Open a clarifying question. It carries no evidence: nothing has been analysed yet."""
    session.pending = Pending(clarification, frame)
    return {
        "session_id": session_id,
        "type": "clarification",
        "clarification": clarification.model_dump(mode="json"),
        "answer": None,
        "evidence": None,
        "language": clarification.language,
        "meta": _meta(**meta),
    }


def _ask_again(session_id: str, session: Session, pending: Pending, note: str) -> dict:
    """The same question with a note on why the reply could not be used; a new id retires the old buttons."""
    clarification = pending.clarification.model_copy(update={"id": uuid.uuid4().hex, "note": note})
    return _ask(session_id, session, clarification, pending.frame)


def _scope() -> DataScope | None:
    try:
        return DataScope.load(app.state.repo)
    except (DataSourceError, DatasetNotConfigured) as exc:  # the tools will report it in the answer
        log.warning("data scope unavailable: %s", exc)
        return None


@app.post("/api/chat")
async def chat(req: ChatRequest) -> dict:
    return await _chat(req)


@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest) -> StreamingResponse:
    """NDJSON: real progress events followed by exactly one result or error.

    Keep /api/chat's JSON contract for scripts. This route runs the same logic;
    tool callbacks can originate in worker threads, so marshal them onto the loop.
    """
    req = req.model_copy(update={"session_id": req.session_id or uuid.uuid4().hex})
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict] = asyncio.Queue()

    def emit(event: dict) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, event)

    async def run() -> None:
        session = _session(req.session_id)
        previous_pending = session.pending
        try:
            result = await _chat(req, emit)
            emit({"type": "result", "data": result})
        except asyncio.CancelledError:
            session.pending = session.pending or previous_pending
            raise
        except HTTPException as exc:
            emit({"type": "error", "status": exc.status_code, "detail": exc.detail})
        except Exception:
            session.pending = session.pending or previous_pending
            log.exception("streamed chat failed")
            emit({"type": "error", "status": 500, "detail": ui_text(req.language, "failed")})

    async def events():
        task = asyncio.create_task(run())
        try:
            yield json.dumps({"type": "session", "session_id": req.session_id}) + "\n"
            while True:
                event = await queue.get()
                yield json.dumps(event, ensure_ascii=False) + "\n"
                if event["type"] in {"result", "error"}:
                    break
        finally:
            if not task.done():
                task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    return StreamingResponse(events(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


async def _chat(req: ChatRequest, progress: Callable[[dict], None] | None = None) -> dict:
    def step(id: str, label: str, state: str = "running") -> None:
        if progress:
            progress({"type": "step", "id": id, "label": label, "state": state})

    session_id = req.session_id or uuid.uuid4().hex
    session = _session(session_id)
    page = language_or_default(req.language if app.state.settings.enable_multilingual else "en")
    consumed: Pending | None = None  # restored if the run fails, so the user can answer again

    # Consume an open question before any await: stale/double option replies cannot run twice.
    pending = session.pending
    if req.reply:
        if pending is None or pending.clarification.id != req.reply.clarification_id:
            raise HTTPException(409, detail=ui_text(page, "stale_reply"))
    session.pending, consumed = None, pending
    step("scope", ui_text(page, "scope"))
    scope = await run_in_threadpool(_scope)
    step("scope", ui_text(page, "scope"), "completed")
    step("understanding", ui_text(page, "understanding"))
    relation = None
    try:
        if req.reply and req.reply.option_id != "other":
            frame, _ = apply_option(pending, req.reply.option_id, scope, req.reply.text,
                                    req.reply.start_date, req.reply.end_date)
        else:
            text = ((req.reply.text if req.reply else req.message) or "").strip()
            if not text and pending:
                raise ReplyProblem(labels(pending.frame.language)["missing_answer"])
            frame, relation = await interpret_request(text, scope, app.state.model, app.state.model_settings,
                                               session.last_frame, pending, force_reply=bool(req.reply),
                                               multilingual=app.state.settings.enable_multilingual,
                                               ui_language=page)
    except ReplyProblem as exc:
        note = str(exc)
        if pending.clarification.slot == "period" and any(w in note for w in ("date", "range", "readings")):
            note = period_note(pending.frame.language, note, scope)
        return _ask_again(session_id, session, pending, note)
    except UnsupportedLanguage as exc:
        session.pending = consumed
        raise HTTPException(422, detail=str(exc)) from None
    except (ModelAPIError, UnexpectedModelBehavior, UsageLimitExceeded, ValueError) as exc:
        session.pending = consumed
        log.warning("request interpretation failed: %s", type(exc).__name__)
        raise HTTPException(502, detail=ui_text(page, "not_understood")) from None

    step("understanding", ui_text(page, "understanding"), "completed")
    language = frame.language
    if relation == "chat":
        # Like any new message, small talk replaces an open question (the page closes it too).
        step("chat", ui_text(language, "replying"))
        reply = await small_talk(frame.question, session.small_talk, app.state.model, app.state.model_settings, language)
        step("chat", ui_text(language, "replying"), "completed")
        session.small_talk = (session.small_talk + [(frame.question, reply)])[-KEEP_TURNS:]
        return {
            "session_id": session_id,
            "type": "answer",
            "answer": reply,
            "evidence": None,
            "settled": None,
            "follow_ups": [{"label": q, "message": q} for q in suggestions(language)],
            "language": language,
            "meta": _meta(small_talk=True),
        }
    # All languages reach this same gate. Missing extraction is never an analysis default.
    if frame.period and (problem := period_problem(frame.period, scope)):
        frame.period = None
        return _ask(session_id, session, backend_question(frame, scope, {"period"},
                    period_note(frame.language, problem, scope), "period"), frame)
    if frame.missing():
        return _ask(session_id, session, backend_question(frame, scope, note=frame.clarification_note), frame)

    # 2. Run the agent: it answers, or asks about one missing detail.
    evidence = Evidence()
    tools = AirQualityTools(app.state.repo, app.state.settings, evidence, frame=frame, scope=scope)
    deps = AgentDeps(tools=tools, frame=frame, scope=scope, progress=progress)
    step("analysis", ui_text(language, "thinking"))
    try:
        result = await agent.run(
            frame.prompt(scope),
            deps=deps,
            model=app.state.model,
            model_settings=app.state.model_settings,
            message_history=session.messages or None,
            usage_limits=UsageLimits(request_limit=10),
        )
    except (UsageLimitExceeded, UnexpectedModelBehavior) as exc:
        log.warning("agent gave up: %s", exc)
        if not tools.analysis_ran:
            # The model could not phrase a valid question: the backend asks the missing detail itself.
            try:
                question = backend_question(frame, scope, tools.refused)
            except ValueError:
                question = None
            if question:
                return _ask(session_id, session, question, frame, fallback=True)
        if not evidence.key_facts:
            session.pending = session.pending or consumed
            raise HTTPException(502, detail=ui_text(language, "no_answer"))
        # The model could not produce an answer that passes the checks: show the code-written facts.
        session.last_frame = resolved_values(frame, evidence.tool_calls)
        return {
            "session_id": session_id,
            "type": "answer",
            "answer": ui_text(language, "fallback_intro") + "\n"
            + "\n".join(f"- {f}" for f in evidence.key_facts),
            "evidence": evidence.model_dump(mode="json"),
            "settled": frame.settled_summary(scope),
            "follow_ups": follow_ups(session.last_frame, scope, evidence),
            "language": language,
            "meta": _meta(fallback=True),
        }
    except ModelAPIError as exc:
        log.exception("model error")
        session.pending = session.pending or consumed
        raise HTTPException(502, detail=ui_text(language, "model_unreachable", error=type(exc).__name__))
    except AgentRunError as exc:
        log.exception("agent error")
        session.pending = session.pending or consumed
        raise HTTPException(502, detail=ui_text(language, "agent_failed", error=type(exc).__name__))

    if isinstance(result.output, Clarification):
        # Questions stay out of the model history; the frame carries what was settled.
        return _ask(session_id, session, result.output, frame)
    session.messages = trim_history(result.all_messages())
    session.last_frame = resolved_values(frame, evidence.tool_calls)
    return {
        "session_id": session_id,
        "type": "answer",
        "answer": result.output,
        "evidence": evidence.model_dump(mode="json"),
        "settled": session.last_frame.settled_summary(scope),
        "follow_ups": follow_ups(session.last_frame, scope, evidence),
        "language": language,
        "meta": _meta(),
    }


@app.post("/api/reset")
def reset(req: ResetRequest) -> dict:
    app.state.sessions.pop(req.session_id, None)
    return {"ok": True}
