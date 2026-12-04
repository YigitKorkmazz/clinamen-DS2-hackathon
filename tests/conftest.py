"""Legacy English-flow fixtures mock language understanding, not the analysis gate.

Multilingual tests use actual structured interpreter runs with scripted model
responses; live evaluation exercises the installed model separately.
"""

import pytest

from app import main
from app.clarify import Frame, Period, answer_with_text, is_follow_up, text_answers_pending
from app.datasets import DATASETS


@pytest.fixture(autouse=True)
def isolate_dataset_credentials(monkeypatch):
    """Unit tests configure their own endpoints; private .env additions must not affect them."""
    for key in DATASETS:
        for suffix in ("URL", "TOKEN"):
            monkeypatch.setenv(f"DS2_{key.upper()}_{suffix}", "")
    monkeypatch.setenv("TAVILY_API_KEY", "")  # offline tests must never spend a private API key's credits


@pytest.fixture(autouse=True)
def ask_for_the_period(monkeypatch):
    """The clarification tests are about the gate that asks for a missing period. The app's default
    (ASSUME_LATEST_WEEK=true) is tested in test_robustness.py."""
    monkeypatch.setenv("ASSUME_LATEST_WEEK", "false")
    main.get_settings.cache_clear()


@pytest.fixture
def scripted_interpretation(monkeypatch):
    async def understand(text, scope, model, settings, previous=None, pending=None, force_reply=False, multilingual=False, ui_language=None):
        if pending and (force_reply or text_answers_pending(pending, text)):
            frame = answer_with_text(pending, text, scope)
            if text == "whatever is newest":
                frame.period = Period(weeks_back=0)
                frame.free_text = {}
            return frame, "reply"
        follow = previous if is_follow_up(text) else None
        return Frame.from_text(text, scope, follow), "follow_up" if follow else "new"
    monkeypatch.setattr(main, "interpret_request", understand)
