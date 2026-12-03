"""Exercise the running app with a real model: nine languages, choices, Other, follow-ups.

    uv run python scripts/live_multilingual_eval.py --url http://localhost:8080

Use DATA_MODE=sample and ENABLE_MULTILINGUAL=true (experimental). No measurement request should run until the missing
period and ranking measure have been supplied. Returns nonzero on a failure.
"""

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

QUESTIONS = {
    "en": "Which sensor had the highest PM10?",
    "sl": "Kateri senzor je imel najvišji PM10?",
    "hu": "Melyik szenzornál volt a legmagasabb a PM10?",
    "de": "Welcher Sensor hatte den höchsten PM10-Wert?",
    "it": "Quale sensore ha registrato il PM10 più alto?",
    "fr": "Quel capteur a mesuré le PM10 le plus élevé ?",
    "tr": "En yüksek PM10 hangi sensörde?",
    "el": "Ποιος αισθητήρας είχε το υψηλότερο PM10;",
    "ro": "Care senzor a avut cel mai mare PM10?",
}


def asks(slot, language):
    return lambda b: b.get("type") == "clarification" and b.get("evidence") is None and (
        b["clarification"]["slot"], b["clarification"]["language"]) == (slot, language)


def analysed(**expected):
    def check(body):
        calls = [c for c in (body.get("evidence") or {}).get("tool_calls", []) if c["tool"] == "compare_sensors"]
        return body.get("type") == "answer" and bool(calls) and all(
            all(c["args"].get(k) == v for k, v in expected.items()) for c in calls)
    return check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--out", default=".cache/multilingual_live_eval.json")
    args = parser.parse_args()
    try:
        with urllib.request.urlopen(args.url.rstrip("/") + "/api/health", timeout=10) as response:
            health = json.load(response)
        if not health.get("enable_multilingual"):
            print("Multilingual mode is experimental and disabled. Set ENABLE_MULTILINGUAL=true and restart the server.")
            return 2
    except Exception as exc:
        print(f"Could not reach the app: {exc}")
        return 2
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    results = []

    def send(name, payload, check):
        started = time.monotonic()
        body = {}
        try:
            request = urllib.request.Request(args.url.rstrip("/") + "/api/chat",
                data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=150) as response:
                body = json.load(response)
            entry = {"case": name, "passed": bool(check(body)), "body": body}
        except Exception as exc:
            entry = {"case": name, "passed": False, "error": str(exc)}
        entry["seconds"] = round(time.monotonic() - started, 1)
        results.append(entry)
        out.write_text(json.dumps(results, ensure_ascii=False, indent=2))
        detail = body.get("clarification", {}).get("question") or body.get("answer") or entry.get("error", "")
        print(f"[{'PASS' if entry['passed'] else 'FAIL'}] {name} ({entry['seconds']}s): {detail}", flush=True)
        return body

    def pick(name, body, option, check, **extra):
        if body.get("type") != "clarification":
            results.append({"case": name, "passed": False, "error": "No open clarification to answer."})
            return {}
        return send(name, {"session_id": body["session_id"], "reply": {
            "clarification_id": body["clarification"]["id"], "option_id": option, **extra}}, check)

    bodies = {lang: send(f"{lang}_missing_period", {"message": question}, asks("period", lang))
              for lang, question in QUESTIONS.items()}
    body = pick("sl_choose_week", bodies["sl"], "latest_week", asks("metric", "sl"))
    body = pick("sl_choose_peak", body, "highest_hourly",
                analysed(pollutant="pm10", weeks_before_latest=0, rank_by="highest_hourly"))
    if body.get("type") == "answer":
        send("sl_follow_up_no2", {"session_id": body["session_id"], "message": "Kaj pa NO2?"},
             analysed(pollutant="no2", weeks_before_latest=0, rank_by="highest_hourly"))
    else:
        results.append({"case": "sl_follow_up_no2", "passed": False, "error": "Previous analysis failed."})
    body = pick("de_choose_week", bodies["de"], "latest_week", asks("metric", "de"))
    pick("de_other_average", body, "other", analysed(pollutant="pm10", weeks_before_latest=0, rank_by="period_average"),
         text="Durchschnitt")
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    passed = sum(r["passed"] for r in results)
    print(f"\n{passed}/{len(results)} checks passed. Report: {out}", flush=True)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
