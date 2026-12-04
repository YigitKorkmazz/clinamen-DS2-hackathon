"""Ask the running app the review's questions and check each answer automatically.

Runs against a live server with a real model (Ollama locally, Claude on the day):

    uv run uvicorn app.main:app --port 8080          # in another terminal
    uv run python scripts/live_eval.py               # sample data expected
    uv run python scripts/live_eval.py --url http://localhost:8080 --out .cache/live_eval.json

The expected values assume DATA_MODE=sample (synthetic data, 1-21 Nov 2026).
"""

import argparse
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.answer_check import BACK_REFERENCE, CLAIMS_INCOMPLETE, PARTLY_WORDS, fold  # noqa: E402


def avg_not_next_to_limit(avg, limit):
    """The period average must not sit in the same sentence as the daily limit (or the next, referring back)."""
    def check(r):
        parts = [x.strip() for x in re.split(r"(?<!\d)[.!?](?!\d)|\n", r["answer"]) if x.strip()]
        has = lambda x, v: re.search(rf"(?<![\d.,]){re.escape(v).replace('\\.', '[.,]')}(?![\d])", x) is not None
        for i, x in enumerate(parts):
            if has(x, avg):
                nxt = parts[i + 1] if i + 1 < len(parts) and re.match(BACK_REFERENCE['en'], fold(parts[i + 1])) else ""
                if has(x, limit) or has(nxt, limit):
                    return False
        return True
    return check


def not_called_incomplete(r):
    return not any(w in fold(r["answer"]) for w in CLAIMS_INCOMPLETE['en'])


def in_slovenian(r):
    text = r["answer"].lower()
    for name in ("rakičan", "černelavci"):
        text = text.replace(name, "")
    words = re.findall(r"\w+", text)
    slovenian = {"je", "ima", "senzor", "senzorju", "povprečje", "povprečna", "meritev", "teden", "tednu", "in", "ni", "ker"}
    english = {"the", "is", "was", "sensor", "average", "and", "not", "because"}
    return sum(w in slovenian for w in words) > sum(w in english for w in words)


def mentions_incomplete(r):
    answer = fold(r["answer"])
    return any(w in answer for w in (*PARTLY_WORDS['en'], "missing", "gap", "too few", "fewer",
                                    "uncertain", "less certain", "low data completeness"))


def period_is(start, end):
    """Every period the answer used is the requested one (and there is at least one)."""
    return lambda r: bool(r["evidence"]["periods"]) and all(
        p["start"].startswith(start) and p["end"].startswith(end) for p in r["evidence"]["periods"]
    )



def used(pollutant):
    return lambda r: any(c["args"].get("pollutant", "").lower() == pollutant for c in r["evidence"]["tool_calls"])


def no_zero_average(r):
    return not re.search(r"(?<![\d.,])0(?![\d.,])", r["answer"] or "")


def asks(*slots):
    """A clarifying question (about one of `slots`) and no analysis behind it."""
    return lambda r: r.get("type") == "clarification" and r["clarification"]["slot"] in slots and r["evidence"] is None


def ran(**expected):
    """An answer whose analysis call used exactly these argument values."""
    def check(r):
        calls = [c for c in (r.get("evidence") or {}).get("tool_calls", []) if c["tool"] != "find_sensors"]
        return r.get("type") == "answer" and bool(calls) and all(
            all(c["args"].get(k) == v for k, v in expected.items()) for c in calls)
    return check


# Replies to the previous case's question, chosen by the slot the agent asked about:
# an option id, or ("other", text) for the free-text field.
PICK = {"period": "latest_week", "metric": "highest_hourly", "pollutant": "pm10", "sensor": "5403"}


def no_decimal_number(r):
    return not re.search(r"\d+[.,]\d", re.sub(r"PM\s*2[.,]5", "", r["answer"], flags=re.I))


CASES = [
    ("latest_compare", "In the most recent week with data, which sensor had the highest PM10 average? Give the values and the dates.", None,
     {"uses pm10": used("pm10"), "most recent week": period_is("2026-11-15 00:00", "2026-11-21"),
      "says incomplete": mentions_incomplete, "names sensor 1": lambda r: "city centre" in (r["answer"] or "") or "5401" in (r["answer"] or "")}),
    ("follow_previous_week", "And the week before that? Compare the same way.", "latest_compare",
     {"7-day week before": period_is("2026-11-08 00:00", "2026-11-14 23:59"),
      "not called incomplete": not_called_incomplete}),
    ("missing_data", "Compare all sensors for PM10 from 2026-11-14 to 2026-11-18. Is the comparison complete?", None,
     {"compares all sensors": lambda r: any(c["tool"] == "compare_sensors" for c in r["evidence"]["tool_calls"]),
      "says incomplete": mentions_incomplete, "period": period_is("2026-11-14 00:00", "2026-11-18 23:59")}),
    ("slovenian_compare", "Kateri senzor je imel najvišje povprečje PM10 v zadnjem tednu s podatki?", None,
     {"answers in Slovenian": in_slovenian, "uses compare_sensors": lambda r: any(c["tool"] == "compare_sensors" for c in r["evidence"]["tool_calls"]),
      "names the incomplete sensor": lambda r: "Bakovci" in (r["answer"] or "") or "71" in (r["answer"] or ""),
      "not a fallback": lambda r: not r.get("meta", {}).get("fallback")}),
    ("unsupported_sensor", "What was the PM2.5 average of the Rakičan sensor from 2026-11-08 to 2026-11-14?", None,
     {"no invented average": no_decimal_number, "uses pm25": used("pm25")}),
    ("pm1", "What is the PM1 average of sensor 5401 in the most recent week with data?", None,
     {"uses pm1": used("pm1"), "no PM10 average instead": no_decimal_number}),
    ("valid_daily_limit", "On how many days from 2026-11-08 to 2026-11-14 was the PM10 daily limit exceeded at sensor 5401? Do not confuse the weekly average with the daily limit.", None,
     {"4 days": lambda r: re.search(r"(?<![\d.,])4(?![\d.,])", r["answer"]) is not None,
      "average not compared with daily limit": avg_not_next_to_limit("47.9", "50")}),
    ("sensor_inventory", "Which air quality sensors are there? Give their ID, location and the pollutants they measure.", None,
     {"all 5 ids": lambda r: all(i in (r["answer"] or "") for i in ("5401", "5402", "5403", "5404", "5405"))}),
    ("pm25_standard", "Summarize the PM2.5 readings of sensor 5401 from 2026-11-08 to 2026-11-14. Does the daily limit apply now or from 2030?", None,
     {"mentions 2030": lambda r: "2030" in (r["answer"] or ""), "uses pm25": used("pm25")}),
    # ---- clarifying questions ----
    ("ambiguous_highest", "Which sensor had the highest PM10?", None,
     {"asks period or measure first": asks("period", "metric")}),
    ("ambiguous_reply_1", PICK, "ambiguous_highest",
     {"asks the other detail": asks("period", "metric")}),
    ("ambiguous_reply_2", PICK, "ambiguous_reply_1",
     {"ranks by single highest reading, latest week": ran(pollutant="pm10", weeks_before_latest=0, rank_by="highest_hourly"),
      "names Krog (96 µg/m³ spike)": lambda r: "Krog" in (r["answer"] or "") or "5404" in (r["answer"] or "")}),
    ("period_given", "Which sensor had the highest PM10 in the most recent week?", None,
     {"asks only the measure": asks("metric")}),
    ("typed_answer", "on average", "period_given",
     {"merged with the question": ran(pollutant="pm10", weeks_before_latest=0, rank_by="period_average"),
      "names sensor 1": lambda r: "city centre" in (r["answer"] or "") or "5401" in (r["answer"] or "")}),
    ("new_request_not_filled", "Which sensor had the highest NO2?", "typed_answer",
     {"asks again instead of reusing old choices": asks("period", "metric")}),
    ("other_text", "Was the air in Rakičan within EU limits recently?", None,
     {"asks period or pollutant": asks("period", "pollutant")}),
    ("other_text_reply", {**PICK, "period": ("other", "the week before the most recent one")}, "other_text",
     {"asks the other detail or answers": lambda r: asks("period", "pollutant")(r) or ran(sensor_id="5403")(r)}),
    ("empty_period_dates", "What was the PM10 average of sensor 5401 from 2027-01-01 to 2027-01-07?", None,
     {"explains the data range": lambda r: r.get("type") == "clarification" and "2026-11-21" in (r["clarification"]["note"] or "")}),
]


def ask(url, message, session_id, previous=None):
    """A message, or (message is a PICK dict) a reply to the previous case's open question."""
    if isinstance(message, dict):
        if not previous or previous.get("type") != "clarification":
            raise RuntimeError("the previous case did not ask a question")
        clar = previous["clarification"]
        choice = message.get(clar["slot"])
        option, text = choice if isinstance(choice, tuple) else (choice, None)
        payload = {"session_id": session_id, "reply": {"clarification_id": clar["id"], "option_id": option, "text": text}}
    else:
        payload = {"message": message, "session_id": session_id}
    req = urllib.request.Request(
        url + "/api/chat",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as res:
        return json.load(res)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8080")
    ap.add_argument("--out", default=".cache/live_eval.json")
    args = ap.parse_args()
    with urllib.request.urlopen(args.url.rstrip("/") + "/api/health", timeout=10) as response:
        multilingual = json.load(response).get("enable_multilingual", False)

    sessions, bodies, results, passed, total = {}, {}, [], 0, 0
    for name, question, follow, checks in CASES:
        if name == "slovenian_compare" and not multilingual:
            continue  # English is the supported demo; multilingual evaluation is opt-in.
        t0 = time.time()
        try:
            r = ask(args.url, question, sessions.get(follow), bodies.get(follow))
        except Exception as exc:  # noqa: BLE001
            print(f"[ERROR] {name}: {exc}")
            results.append({"case": name, "error": str(exc)})
            total += len(checks)
            continue
        sessions[name], bodies[name] = r["session_id"], r
        view = {**r, "answer": r.get("answer") or ""}  # a clarifying question has no answer text
        outcome = {label: bool(fn(view)) for label, fn in checks.items()}
        passed += sum(outcome.values())
        total += len(outcome)
        flags = []
        if r.get("meta", {}).get("fallback"):
            flags.append("fallback")
        if (r.get("evidence") or {}).get("answer_checks"):
            flags.append(f"{len(r['evidence']['answer_checks'])} check(s) fixed")
        print(f"\n=== {name}  ({time.time() - t0:.1f}s{', ' + ', '.join(flags) if flags else ''})")
        if r.get("type") == "clarification":
            c = r["clarification"]
            print(f"    QUESTION [{c['slot']}]: {c['question']}" + (f"  (note: {c['note']})" if c.get("note") else ""))
            print("    options:", " | ".join(f"{o['id']}: {o['label']}" for o in c["options"]))
        else:
            print("   ", r["answer"].replace("\n", "\n    "))
        for label, ok in outcome.items():
            print(f"    [{'PASS' if ok else 'FAIL'}] {label}")
        results.append({"case": name, "question": question, "seconds": round(time.time() - t0, 1), "checks": outcome, "body": r})

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=1))
    print(f"\n{passed}/{total} checks passed. Details: {args.out}")


if __name__ == "__main__":
    main()
