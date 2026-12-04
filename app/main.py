"""FastAPI app: chat endpoint + a single HTML page. One process, one container.

    uv run uvicorn app.main:app --reload --port 8080
"""

import logging
import threading
import uuid
import asyncio
import json
import hashlib
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, model_validator
from pydantic_ai.exceptions import (AgentRunError, ContentFilterError, ModelAPIError, UnexpectedModelBehavior,
                                    UsageLimitExceeded)
from pydantic_ai.messages import ModelMessage, ModelRequest, UserPromptPart
from pydantic_ai.usage import UsageLimits

from app.agent import AgentDeps, agent, build_model
from app.clarify import (
    Clarification,
    DataScope,
    Frame,
    Pending,
    Period,
    ReplyProblem,
    apply_option,
    NO_DETAILS,
    backend_question,
    settle_unanswered,
    period_problem,
    for_follow_up,
    resolved_values,
)
from app.config import get_settings
from app.errors import describe_model_failure, describe_startup_failure
from app.health import not_ready, probe_data, probe_model
from app.ratelimit import RateLimiter
from app.connector import ConnectorClient, DataSourceError
from app.datasets import DatasetNotConfigured, configured_keys
from app.provenance import Evidence
from app.repository import AirQualityRepository
from app.sample_transport import SampleTransport
from app.timeutil import cet_date
from app.tools import AirQualityTools
from app.interpretation import UnsupportedLanguage, interpret_request
from app.localization import LANGUAGES, Language, ReplyText, language_or_default, period_note, reply_note, ui_text
from app.followups import follow_ups
from app.smalltalk import small_talk, suggestions
from app.translate import translate_lines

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
    # The page sent an id this server does not know (a restart, or evicted as the oldest): the next answer says
    # that the earlier conversation is gone. Cleared once an answer has said so.
    context_lost: bool = False
    # One request at a time per conversation: two at once would each start from the same history, and the
    # one that finished last would overwrite the other's turn.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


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


def warm_up(repo: AirQualityRepository) -> None:
    """Read the sensor list and the data's time range once at start-up. On the live data this takes
    several requests, which the first question would otherwise wait for."""
    try:
        DataScope.load(repo)
    except Exception as exc:  # noqa: BLE001 - the first question tries again and reports the problem
        log.warning("data not loaded at start-up: %s", type(exc).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if settings.data_mode == "sample":
        client = ConnectorClient(settings, transport=SampleTransport(settings.sample_dir), origin_label="sample", use_cache=False)
    else:
        client = ConnectorClient(settings)
    app.state.settings = settings
    app.state.repo = AirQualityRepository(client, settings)
    # A missing key or a bad provider must not stop the app from starting: the page, /api/health and
    # a plain explanation of what to fix stay available (the deployed agent is judged after the event).
    app.state.model, app.state.model_settings, app.state.model_error = None, None, None
    app.state.extraction_model = None  # None = use the main model
    try:
        app.state.model, app.state.model_settings = build_model(settings)
        if settings.llm_extraction_model and settings.llm_extraction_model != settings.llm_model:
            app.state.extraction_model, _ = build_model(settings, settings.llm_extraction_model)
    except Exception as exc:  # noqa: BLE001 - reported through /api/health and as a clear 503 on chat
        app.state.model_error = describe_startup_failure(exc, settings)
        log.error("language model not available: %s", app.state.model_error)
    app.state.limiter = RateLimiter(settings.rate_limit_per_minute)
    app.state.sessions: dict[str, Session] = {}
    if settings.data_mode == "connector":
        threading.Thread(target=warm_up, args=(app.state.repo,), daemon=True).start()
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


@app.get("/api/live")
def live() -> dict:
    """Liveness: the process serves requests. Reads no state and asks nothing outside, so a model or Connector
    outage never makes Kubernetes restart the pod."""
    return {"status": "alive"}


@app.get("/api/ready")
def ready() -> JSONResponse:
    """Readiness: 503 with the reasons while questions cannot be answered. Instant and offline, safe to poll."""
    problems = not_ready(app.state.settings, app.state.model is not None, app.state.model_error)
    if problems:
        return JSONResponse({"status": "not_ready", "problems": problems}, status_code=503)
    return JSONResponse({"status": "ready", "data_mode": app.state.settings.data_mode})


@app.get("/api/health")
def health(probe: bool = False) -> dict:
    """Status for people and scripts; always 200, also when degraded. Probes use /api/live and /api/ready.
    ?probe=true asks the Connector and the model server for real and says what is wrong, if anything."""
    s = app.state.settings
    body = {
        "status": "ok" if app.state.model is not None else "degraded",
        "data_mode": s.data_mode,
        "llm_provider": s.llm_provider,
        "llm_model": s.model_name if s.llm_provider != "test" else "test",
        "model_ready": app.state.model is not None,
        "configured_datasets": configured_keys(s),
        "enable_multilingual": s.enable_multilingual,
        "languages": list(LANGUAGES) if s.enable_multilingual else ["en"],
    }
    if app.state.model_error:
        body["model_error"] = app.state.model_error
    if probe:
        body["data"] = probe_data(app.state.repo)
        body["model"] = probe_model(s, app.state.model_error)
        if not body["model"]["ok"] or not all(d["ok"] or d.get("optional") for d in body["data"].values()):
            body["status"] = "degraded"
    return body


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


def _resume(session_id: str | None) -> str:
    """The conversation's id; a new one for a new chat. An id the server does not know starts a fresh session
    marked as having lost its context: sessions live in this process's memory only."""
    if session_id is None:
        session_id = uuid.uuid4().hex
        _session(session_id)  # known from here on: the streamed route resumes it a second time
    elif session_id not in app.state.sessions:
        _session(session_id).context_lost = True
    return session_id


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


def _declined(session_id: str, language: str) -> dict:
    """The provider's safety filter blocked the request: a polite refusal instead of an error. The message is not
    retried, reworded or kept in the chat history, and the refusal is a fixed notice because no model can be asked
    to word it from the blocked text."""
    return {
        "session_id": session_id,
        "type": "answer",
        "answer": ui_text(language, "declined"),
        "evidence": None,
        "settled": None,
        "follow_ups": [{"label": q, "message": q} for q in suggestions(language)],
        "language": language,
        "meta": _meta(declined=True),
    }


def _scope() -> DataScope | None:
    try:
        return DataScope.load(app.state.repo)
    except (DataSourceError, DatasetNotConfigured) as exc:  # the tools will report it in the answer
        log.warning("data scope unavailable: %s", exc)
        return None


def _traffic_period(period: Period) -> Period:
    """'The latest week' of a traffic question counts back from the newest traffic count, which can be
    much older than the newest air reading."""
    try:
        start, end, _ = app.state.repo.default_window("traffic_counts")
    except (DataSourceError, DatasetNotConfigured) as exc:  # the tool will report it in the answer
        log.warning("traffic coverage unavailable: %s", exc)
        return period
    shift = timedelta(days=7 * period.weeks_back)
    return Period(start=cet_date(start) - shift, end=cet_date(end) - shift)


def _model_problem(language: str, detail: str) -> str:
    """Why the language model cannot be used. The diagnosis names settings (ANTHROPIC_API_KEY, OLLAMA_BASE_URL, ...)
    and stays as written; other languages get a localized sentence in front of it."""
    return ui_text(language, "model_problem", detail=detail)


def _client_address(request: Request) -> str:
    """Who is asking, for the rate limit. X-Forwarded-For is written by the client unless a proxy rewrites it,
    so it counts only with TRUSTED_PROXY_HOPS set: the entry that many places from the right was added by
    the nearest trusted proxy; anything further left may be forged."""
    peer = request.client.host if request.client else "unknown"
    hops = app.state.settings.trusted_proxy_hops
    if hops <= 0:
        return peer
    chain = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
    return chain[-hops] if len(chain) >= hops else peer


def _throttle(request: Request | None, language: str | None = None) -> None:
    """429 when one client asks too fast (RATE_LIMIT_PER_MINUTE; 0 = off)."""
    limiter = getattr(app.state, "limiter", None)
    if request is None or limiter is None:
        return
    client = _client_address(request)
    wait = limiter.check(client)
    if wait:
        language = language_or_default(language if app.state.settings.enable_multilingual else "en")
        raise HTTPException(429, detail=ui_text(language, "rate_limited", seconds=str(int(wait))),
                            headers={"Retry-After": str(int(wait))})


@app.post("/api/chat")
async def chat(req: ChatRequest, request: Request = None) -> dict:
    _throttle(request, req.language)
    return await _chat_in_time(req)


@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest, request: Request = None) -> StreamingResponse:
    """NDJSON: real progress events followed by exactly one result or error.

    Keep /api/chat's JSON contract for scripts. This route runs the same logic;
    tool callbacks can originate in worker threads, so marshal them onto the loop.
    """
    _throttle(request, req.language)
    req = req.model_copy(update={"session_id": _resume(req.session_id)})
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict] = asyncio.Queue()

    def emit(event: dict) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, event)

    page = language_or_default(req.language if app.state.settings.enable_multilingual else "en")

    async def run() -> None:
        try:
            result = await _chat_in_time(req, emit)
            emit({"type": "result", "data": result})
        except HTTPException as exc:
            emit({"type": "error", "status": exc.status_code, "detail": exc.detail})
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("streamed chat failed")
            emit({"type": "error", "status": 500, "detail": ui_text(page, "failed")})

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


async def _chat_in_time(req: ChatRequest, progress: Callable[[dict], None] | None = None) -> dict:
    """_chat under a deadline for the whole question, whatever it is waiting for (an earlier question of the
    same conversation, the model or the data). Questions of one conversation run one at a time: two at once
    would start from the same history, and the one that finished last would overwrite the other's turn."""
    seconds = app.state.settings.request_deadline_seconds
    req = req.model_copy(update={"session_id": _resume(req.session_id)})
    session = _session(req.session_id)
    turn: dict[str, Pending | None] = {}  # the question open when this request got its turn

    async def in_turn() -> dict:
        async with session.lock:
            turn["open"] = session.pending
            try:
                result = await _chat(req, progress)
            except HTTPException:
                raise  # _chat has already put back what it took
            except BaseException:  # cancelled or failed: the user can still answer the open question
                session.pending = session.pending or turn["open"]
                raise
            if session.context_lost:  # said once, with the first reply that arrives
                result.setdefault("meta", {})["context_lost"] = True
                session.context_lost = False
            return result

    if not seconds:
        return await in_turn()
    task = asyncio.create_task(in_turn())
    try:
        done, _ = await asyncio.wait({task}, timeout=seconds)
    except asyncio.CancelledError:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        raise
    if done:
        return task.result()
    # Not awaited: a data request running in a worker thread cannot be interrupted, only left behind.
    task.cancel()
    task.add_done_callback(lambda t: t.cancelled() or t.exception())
    open_question = turn.get("open")  # None also when the request was still waiting for its turn
    session.pending = session.pending or open_question
    log.warning("request stopped after %s seconds", seconds)
    page = language_or_default(req.language if app.state.settings.enable_multilingual else "en")
    expected = open_question.frame.language if open_question else page
    raise HTTPException(504, detail=ui_text(expected, "timed_out"))


async def _chat(req: ChatRequest, progress: Callable[[dict], None] | None = None) -> dict:
    def step(id: str, label: str, state: str = "running") -> None:
        if progress:
            progress({"type": "step", "id": id, "label": label, "state": state})

    page = language_or_default(req.language if app.state.settings.enable_multilingual else "en")
    if app.state.model is None:
        detail = _model_problem(page, app.state.model_error) if app.state.model_error else ui_text(page, "model_not_set_up")
        raise HTTPException(503, detail=detail)
    session_id = req.session_id or uuid.uuid4().hex
    session = _session(session_id)
    consumed: Pending | None = None  # restored if the run fails, so the user can answer again

    # Consume an open question before any await: stale/double option replies cannot run twice.
    pending = session.pending
    if req.reply:
        if pending is None or pending.clarification.id != req.reply.clarification_id:
            raise HTTPException(409, detail=ui_text(page, "stale_reply"))
    session.pending, consumed = None, pending
    known = pending.frame if pending else session.last_frame
    expected = known.language if known and app.state.settings.enable_multilingual else page
    step("scope", ui_text(expected, "scope"))
    scope = await run_in_threadpool(_scope)
    step("scope", ui_text(expected, "scope"), "completed")
    step("understanding", ui_text(expected, "understanding"))
    relation = None
    try:
        if req.reply and req.reply.option_id != "other":
            frame, _ = apply_option(pending, req.reply.option_id, scope, req.reply.text,
                                    req.reply.start_date, req.reply.end_date)
        else:
            text = ((req.reply.text if req.reply else req.message) or "").strip()
            if not text and pending:
                raise ReplyProblem(ReplyText("missing_answer", "Please type your answer."))
            frame, relation = await interpret_request(text, scope, app.state.extraction_model or app.state.model,
                                                      app.state.model_settings,
                                                      session.last_frame, pending, force_reply=bool(req.reply),
                                               multilingual=app.state.settings.enable_multilingual,
                                               ui_language=page)
    except ReplyProblem as exc:
        return _ask_again(session_id, session, pending, reply_note(pending.frame.language, exc))
    except UnsupportedLanguage as exc:
        session.pending = consumed
        raise HTTPException(422, detail=str(exc)) from None
    except ContentFilterError:  # before UnexpectedModelBehavior, its base class
        session.pending = consumed
        log.warning("request blocked by the model provider's content filter during interpretation")
        return _declined(session_id, expected)
    except ModelAPIError as exc:
        session.pending = consumed
        log.warning("model unavailable during request interpretation: %s", type(exc).__name__)
        raise HTTPException(503, detail=_model_problem(page, describe_model_failure(exc, app.state.settings))) from None
    except (UnexpectedModelBehavior, UsageLimitExceeded, ValueError) as exc:
        session.pending = consumed
        log.warning("request interpretation failed: %s", type(exc).__name__)
        raise HTTPException(502, detail=ui_text(page, "not_understood")) from None

    language = frame.language
    step("scope", ui_text(language, "scope"), "completed")
    step("understanding", ui_text(language, "understanding"), "completed")
    if relation in ("chat", "off_topic"):
        # Like any new message, small talk replaces an open question (the page closes it too).
        step("chat", ui_text(language, "replying"))
        reply = await small_talk(frame.question, session.small_talk, app.state.model, app.state.model_settings, language,
                                 off_topic=relation == "off_topic")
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
    # A reply that did not answer the open question must not bring the same question back. A note that
    # explains why a reply cannot be used is shown once.
    if (pending and relation == "reply" and pending.clarification.slot in frame.missing()
            and not (frame.clarification_note and not pending.clarification.note)):
        settle_unanswered(frame, pending.clarification.slot)
    # All languages reach this same gate. Missing extraction is never an analysis default.
    if frame.period and (problem := period_problem(frame.period, scope)):
        frame.period = None
        return _ask(session_id, session, backend_question(frame, scope, {"period"},
                    period_note(frame.language, problem, scope), "period"), frame)
    if (app.state.settings.assume_latest_week and not frame.period and frame.intent not in NO_DETAILS):
        frame.period = Period(weeks_back=0)
        frame.assumed = [*frame.assumed, "period"]
    if frame.intent == "traffic" and frame.period and frame.period.weeks_back is not None:
        frame.period = await run_in_threadpool(_traffic_period, frame.period)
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
        blocked = isinstance(exc, ContentFilterError)
        log.warning("agent gave up: %s", "blocked by the content filter" if blocked else exc)
        if blocked and not evidence.key_facts:  # with computed facts, those are shown below instead
            session.pending = session.pending or consumed
            return _declined(session_id, language)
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
        done = resolved_values(frame, evidence.tool_calls)
        session.last_frame = for_follow_up(done, evidence.leading_sensor)
        names = [str(sensor.get("name") or "") for sensor in evidence.sensors]
        names += [series.name for chart in evidence.charts for series in chart.series]  # traffic counters too
        lines = await translate_lines(evidence.key_facts, language, app.state.extraction_model or app.state.model,
                                      app.state.model_settings, names)
        return {
            "session_id": session_id,
            "type": "answer",
            "answer": ui_text(language, "fallback_intro") + "\n"
            + "\n".join(f"- {f}" for f in lines),
            "evidence": evidence.model_dump(mode="json"),
            "settled": frame.settled_summary(scope),
            "follow_ups": follow_ups(session.last_frame, scope, evidence),
            "language": language,
            "meta": _meta(fallback=True),
        }
    except ModelAPIError as exc:
        log.exception("model error")
        session.pending = session.pending or consumed
        raise HTTPException(503, detail=_model_problem(language, describe_model_failure(exc, app.state.settings)))
    except AgentRunError as exc:
        log.exception("agent error")
        session.pending = session.pending or consumed
        raise HTTPException(502, detail=ui_text(language, "agent_failed", error=type(exc).__name__))

    if isinstance(result.output, Clarification):
        # Questions stay out of the model history; the frame carries what was settled.
        return _ask(session_id, session, result.output, frame)
    session.messages = trim_history(result.all_messages())
    done = resolved_values(frame, evidence.tool_calls)
    session.last_frame = for_follow_up(done, evidence.leading_sensor)
    return {
        "session_id": session_id,
        "type": "answer",
        "answer": result.output,
        "evidence": evidence.model_dump(mode="json"),
        "settled": done.settled_summary(scope),
        "follow_ups": follow_ups(session.last_frame, scope, evidence),
        "language": language,
        "meta": _meta(),
    }


@app.post("/api/reset")
def reset(req: ResetRequest) -> dict:
    app.state.sessions.pop(req.session_id, None)
    return {"ok": True}
