"""Ask the real model (whatever LLM_PROVIDER / .env says) a few questions on the sample data.

    uv run python scripts/live_check.py            # sample data, the provider from .env
    uv run python scripts/live_check.py "Was it the traffic?"   # your own first question

It prints the provider and model (never a key), each answer, the tools the agent called and the
traffic verdict, so you can see whether the model words the verdict correctly. Needs network access to
the model, so it is not part of the test suite.
"""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("DATA_MODE", "sample")

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402

FLOW = [
    ("Which sensor had the highest average PM10 in the previous week?", None),
    ("Was it the traffic?", "follow-up: must say traffic does NOT explain the high days"),
    ("Which district had the highest PM10 last week?", "districts"),
    ("Is traffic to blame for the NO2 in the city centre this week?", "new question, rush-hour NO2"),
]


def main_() -> None:
    questions = [(q, None) for q in sys.argv[1:]] or FLOW
    with TestClient(main.app) as client:
        health = client.get("/api/health", params={"probe": "true"}).json()
        print("health:", {k: health.get(k) for k in ("status", "llm_provider", "llm_model", "model_ready")}, "probe:", health.get("model"))
        session = None
        for question, note in questions:
            started = time.time()
            body = {"message": question, **({"session_id": session} if session and note and "follow-up" in note else {})}
            reply = client.post("/api/chat", json=body).json()
            session = reply.get("session_id", session)
            print("\n" + "=" * 78)
            print(f"Q: {question}" + (f"   [{note}]" if note else ""))
            print(f"type={reply.get('type')}  {time.time() - started:.1f}s")
            print("A:", reply.get("answer") or reply.get("question") or reply)
            evidence = reply.get("evidence") or {}
            print("tools:", [c["tool"] for c in evidence.get("tool_calls", [])])
            for warning in evidence.get("warnings", []):
                print("warning:", warning)


if __name__ == "__main__":
    main_()
