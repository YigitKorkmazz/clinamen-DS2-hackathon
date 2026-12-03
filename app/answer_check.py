"""Checks the model's final answer against the tool results before it is shown.

The model writes free text, so it can still misread correct numbers. The
checks that must hold in every language use only numbers, dates, pollutant
codes and sensor names. The few English word lists only add extra checks when
the conversation is in English; they never block an answer in another language.

1. Every number in the answer must come from a tool result or the question.
   (Catches "average 0" when there is no data, and invented numbers.)
2. Every pollutant the user asked about must have been passed to a tool.
   (Catches answering a PM1 question with PM10 data.)
3. If a comparison was incomplete, the answer must say so.
4. The PM2.5 daily limit of 25 must be presented as a 2030 limit.

A failed check makes the model rewrite its answer (see agent.py).
"""

import json
import re
import unicodedata
from typing import Any

from pydantic_ai.messages import ModelMessage, ModelRequest, ToolReturnPart, UserPromptPart

from app.repository import normalize_pollutant

POLLUTANT_PATTERNS = {
    "pm10": r"\bpm\s*10\b",
    "pm25": r"\bpm\s*2\s*[.,]?\s*5\b|\bpm\s*₂[.,]₅",
    "pm1": r"\bpm\s*1(?![0-9.,]|\s*[.,]\s*\d)",
    "no2": r"\bno\s*2\b|\bno₂|nitrogen dioxide",
    "o3": r"\bo\s*3\b|\bo₃|\bozone\b",
}
# Pollutant names, units and the like contain digits that are not data.
NOISE = re.compile(
    r"\bpm\s*(?:10|2\s*[.,]\s*5|25|1)\b|pm\s*₂[.,]₅|\bno\s*2\b|\bno₂|\bo\s*3\b|\bo₃|µg\s*/\s*m\s*[³3]|\bm\s*[³3]\b|\bco2\b",
    re.IGNORECASE,
)
DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
TIME = re.compile(r"\b\d{1,2}:\d{2}\b")
NUMBER = re.compile(r"(?<![\w])\d+(?:[.,]\d+)*")
LIST_MARKER = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)

# A sensor comparison = a comparing/superlative word + a sensor or place scope.
COMPARE_WORDS = ("compar", "highest", "lowest", "worst", "best", "rank")
SCOPE_WORDS = ("sensor", "where")
BACK_REFERENCE = r"(this|that|which|it)\b"
# Strong claims of incompleteness (used to catch the opposite mistake).
CLAIMS_INCOMPLETE = ("not complete", "incomplete", "fewer than 75")
INCOMPLETE_WORDS = ("incomplete", "not complete", "missing", "gap", "partial", "too few", "fewer")


def fold(text: str) -> str:
    """Lowercase and strip accents ('Rakičan' -> 'rakican')."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


# ---- collecting what the answer may refer to ------------------------------------------


def _strings_and_numbers(value: Any, strings: list[str], numbers: list[float]) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        numbers.append(float(value))
    elif isinstance(value, str):
        strings.append(value)
    elif isinstance(value, dict):
        for v in value.values():  # values only: keys like "pm10" are not data
            _strings_and_numbers(v, strings, numbers)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _strings_and_numbers(v, strings, numbers)


def _numbers_in_text(text: str, numbers: list[float], dates: set[str]) -> None:
    for m in DATE.finditer(text):
        dates.add(m.group(0))
        numbers.extend(float(g) for g in m.groups())
    text = DATE.sub(" ", text)
    for m in TIME.finditer(text):
        hour = int(m.group(0).split(":")[0])
        if hour:
            numbers.append(float(hour))
    text = NOISE.sub(" ", TIME.sub(" ", text))
    for m in NUMBER.finditer(text):
        numbers.extend(_readings(m.group(0)))


def _readings(token: str) -> list[float]:
    """'27,4' -> 27.4; '2.472' -> 2.472 or 2472 (thousands separator)."""
    out = []
    try:
        out.append(float(token.replace(",", ".")) if token.count(",") + token.count(".") <= 1 else float("nan"))
    except ValueError:
        pass
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", token):
        out.append(float(re.sub(r"[.,]", "", token)))
    return [x for x in out if x == x]


# Pydantic AI sends "rewrite your answer" feedback as a user prompt part. It is not a new
# question: the current tool results stay current, and numbers quoted in the feedback
# (for example an invented one) must not count as grounded.
RETRY_FEEDBACK = "<pyai:retry_feedback>"


def _is_feedback(part: UserPromptPart) -> bool:
    return isinstance(part.content, str) and RETRY_FEEDBACK in part.content


def _is_user_turn(message: ModelMessage) -> bool:
    return isinstance(message, ModelRequest) and any(
        isinstance(p, UserPromptPart) and not _is_feedback(p) for p in message.parts
    )


class Grounding:
    def __init__(self, messages: list[ModelMessage], extra_text: str = ""):
        self.numbers: list[float] = []
        self.dates: set[str] = set()
        self.current_results: list[Any] = []
        strings: list[str] = [extra_text]

        last_prompt = max(
            (i for i, m in enumerate(messages) if _is_user_turn(m)),
            default=-1,
        )
        for i, message in enumerate(messages):
            for part in getattr(message, "parts", []):
                if isinstance(part, ToolReturnPart):
                    content = part.content
                    if isinstance(content, str):
                        try:
                            content = json.loads(content)
                        except ValueError:
                            pass
                    _strings_and_numbers(content, strings, self.numbers)
                    if i > last_prompt:
                        self.current_results.append(content)
                elif isinstance(part, UserPromptPart) and isinstance(part.content, str) and not _is_feedback(part):
                    strings.append(part.content)  # the user's words; never the checks' own feedback
        for s in strings:
            _numbers_in_text(s, self.numbers, self.dates)

    def grounded(self, value: float) -> bool:
        for a in self.numbers:
            if abs(value - a) <= 0.051:
                return True
            if value.is_integer() and (round(a) == value or int(a) == value):
                return True
        return False


# ---- the checks ------------------------------------------------------------------------------


def _earlier_calls(messages: list[ModelMessage]) -> list[dict[str, Any]]:
    """compare_sensors calls from earlier turns (a follow-up may refer to them)."""
    from pydantic_ai.messages import ModelResponse, ToolCallPart

    last_prompt = max(
        (i for i, m in enumerate(messages) if _is_user_turn(m)),
        default=-1,
    )
    return [
        {"tool": part.tool_name}
        for m in messages[:last_prompt]
        if isinstance(m, ModelResponse)
        for part in m.parts
        if isinstance(part, ToolCallPart)
    ]


def _ranking_rows(result: dict[str, Any]) -> list[Any]:
    for key in ("ranking_by_period_average", "ranking_by_highest_hourly"):
        if isinstance(result.get(key), list):
            return result[key]
    return []


def _summaries(results: list[Any]) -> list[tuple[float, set[float], set[float]]]:
    """(period average, daily limit values, day counts of those checks) per summary or ranking row."""
    out = []
    for r in results:
        if not isinstance(r, dict):
            continue
        rows = [r["summary"]] if isinstance(r.get("summary"), dict) else []
        rows += _ranking_rows(r)
        for row in rows:
            if isinstance(row, dict) and row.get("period_average") is not None:
                daily = [c for c in row.get("limit_checks", []) if "days_above" in c and "highest_8h_average" not in c]
                if daily:
                    limits = {float(c["limit"]) for c in daily}
                    counts = {float(c[k]) for c in daily for k in ("days_above", "days_evaluated")}
                    out.append((float(row["period_average"]), limits, counts))
    return out


def _exceedances_now(results: list[Any]) -> set[int]:
    counts = set()
    for r in results:
        if not isinstance(r, dict):
            continue
        rows = [r["summary"]] if isinstance(r.get("summary"), dict) else []
        rows += _ranking_rows(r)
        for row in rows:
            for c in row.get("limit_checks", []) if isinstance(row, dict) else []:
                n = c.get("days_above", c.get("hours_above", 0))
                if c.get("in_force") == "now" and n:
                    counts.add(int(n))
    return counts


# ---- traffic: an answer may not claim a cause that the verdict does not support --------------------
# Second layer only: the verdict label decides, these small word lists (English, Slovenian, Greek,
# Romanian; accent-folded) only recognise a sentence that links traffic to a cause without a negation.
TRAFFIC_WORDS = ("traffic", "vehicle", "promet", "vozil", "trafic", "traffik", "κυκλοφορ", "οχημ", "autoturism")
CAUSE_WORDS = ("caus", "explain", "due to", "because", "responsib", "blame", "result of", "behind", "reason",
               "vzrok", "zaradi", "razlog", "kriv", "cauz", "din cauza", "explic", "vinovat", "λογω", "αιτι", "ευθυν", "εξηγ")
NEGATIONS = (" not ", "n't", " no ", "never", "neither", "rather than", "cannot", " ne ", " ni ", "nikakor", " nu ",
             "δεν", "οχι", "ουτε", "nici", "fara")


def _traffic_verdicts(results: list[Any]) -> set[str]:
    return {r["verdict"]["overall"] for r in results
            if isinstance(r, dict) and isinstance(r.get("verdict"), dict) and "overall" in r["verdict"]}


def unsupported_cause_claims(answer: str, verdicts: set[str]) -> list[str]:
    """Sentences that blame traffic although the verdict does not say traffic explains it."""
    if not verdicts or verdicts == {"traffic_may_have_contributed"}:
        return []
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", answer):
        f = " " + fold(sentence) + " "
        if any(w in f for w in TRAFFIC_WORDS) and any(w in f for w in CAUSE_WORDS) and not any(n in f for n in NEGATIONS):
            out.append(sentence.strip())
    return out



def requested_pollutants(question: str) -> set[str]:
    q = fold(question)
    return {key for key, pattern in POLLUTANT_PATTERNS.items() if re.search(pattern, q)}


def used_pollutants(tool_calls: list[dict[str, Any]]) -> set[str]:
    used = set()
    for call in tool_calls:
        p = call.get("args", {}).get("pollutant")
        if p and normalize_pollutant(str(p)):
            used.add(normalize_pollutant(str(p)))
    return used


def asks_sensor_comparison(question: str) -> bool:
    """'Which sensor had the highest...', 'Where was the air worst...': a ranking across sensors."""
    q = fold(question)
    return any(w in q for w in COMPARE_WORDS) and any(w in q for w in SCOPE_WORDS)


def asks_sensor_ranking(question: str) -> bool:
    """A comparison with a superlative ('highest', 'worst'): it needs a ranking measure. Plain 'compare' does not."""
    q = fold(question)
    return asks_sensor_comparison(question) and any(w in q for w in COMPARE_WORDS if w != "compar")


def check_answer(
    answer: str,
    question: str,
    messages: list[ModelMessage],
    tool_calls: list[dict[str, Any]],
    extra_text: str = "",
    wants_comparison: bool | None = None,
) -> list[str]:
    """wants_comparison: the backend's settled intent. When given it replaces the keyword check, so
    this check can never demand a tool that the tool gate refuses for the same request."""
    problems: list[str] = []
    g = Grounding(messages, extra_text)
    folded = fold(answer)

    # 0. a tool call written as text instead of made
    if re.search(r'"(name|parameters|arguments)"\s*:', answer) or re.search(r"\b(compare_sensors|summarize_air_quality|find_sensors|check_traffic|compare_districts)\b", answer):
        problems.append("You wrote a tool call as text. Call the tool instead, then answer in plain words.")

    # 1. numbers must come from the data or the question
    text = LIST_MARKER.sub(" ", answer)
    for m in DATE.finditer(text):
        if m.group(0) not in g.dates:
            problems.append(f"The date {m.group(0)} does not appear in the tool results or the question.")
    text = NOISE.sub(" ", TIME.sub(" ", DATE.sub(" ", text)))
    ungrounded = []
    for m in NUMBER.finditer(text):
        if not any(g.grounded(v) for v in _readings(m.group(0))):
            ungrounded.append(m.group(0))
    if ungrounded:
        problems.append(
            "These numbers do not appear in the tool results: " + ", ".join(dict.fromkeys(ungrounded))
            + ". Use only numbers from the tool results. If there are no readings, say that there is no data;"
            " never report 0 as an average."
        )

    # 2. answer the pollutant that was asked about
    asked = requested_pollutants(question)
    missing = asked - used_pollutants(tool_calls)
    if missing:
        problems.append(
            "The user asked about " + ", ".join(sorted(missing)).upper().replace("PM25", "PM2.5")
            + " but no tool was called for it. Call the tool with that pollutant. If it is not measured or has"
            " no data, say so; do not answer with a different pollutant."
        )

    # 2a. a request to compare sensors needs the comparison tool
    if wants_comparison is None:
        wants_comparison = asks_sensor_comparison(question)
    # check_traffic reads several sensors itself, so a traffic follow-up to a comparison needs no extra comparison
    comparing = ("compare_sensors", "compare_districts", "check_traffic")
    if wants_comparison and not any(c.get("tool") in comparing for c in tool_calls):
        if not any(c.get("tool") in comparing for c in _earlier_calls(messages)):
            problems.append(
                "The user wants sensors compared. Call compare_sensors (it compares all sensors when sensor_ids is"
                " omitted); do not answer from a single sensor."
            )

    # 2b. dates the user gave must be the dates the tools used
    asked_dates = sorted(set(DATE.findall(question)))
    if asked_dates:
        first, last = "-".join(asked_dates[0]), "-".join(asked_dates[-1])
        used_dates = {str(call.get("args", {}).get(k, ""))[:10] for call in tool_calls for k in ("start_date", "end_date")}
        if first not in used_dates or last not in used_dates:
            problems.append(
                f"The user asked about {first}" + (f" to {last}" if last != first else "")
                + f". Call the tool again with start_date={first} and end_date={last}; do not use the default period."
            )

    # 3. incomplete comparisons must be mentioned
    #    Language-independent: the answer must name a sensor with too few readings
    #    (or give its percentage), which any wording of "incomplete" will do.
    for r in g.current_results:
        if not isinstance(r, dict) or r.get("comparison_is_complete") is not False:
            continue
        rows = {row.get("sensor_id"): row for row in _ranking_rows(r)}
        weak = r.get("sensors_with_low_completeness", []) + r.get("sensors_without_data", [])
        names = [rows[sid].get("sensor_name") for sid in weak if sid in rows and rows[sid].get("sensor_name")]
        names += [str(sid) for sid in weak]
        percents = [rows[sid]["completeness_percent"] for sid in weak if sid in rows]
        answer_numbers = {v for m in NUMBER.finditer(text) for v in _readings(m.group(0))}
        named = any(n and fold(n) in folded for n in names) or any(float(p) in answer_numbers for p in percents)
        if not named:
            problems.append(
                "The comparison is not complete: " + ", ".join(dict.fromkeys(n for n in names if n))
                + " has too few readings. Say that the comparison is incomplete and name that sensor."
            )

    # 3a. a read that stopped early must be admitted (any wording of "incomplete", or the record counts)
    if any(isinstance(r, dict) and r.get("data_read_incomplete") for r in g.current_results):
        counts = {v for r in g.current_results if isinstance(r, dict) and r.get("data_read_incomplete")
                  for f in (r.get("facts") or []) if f.startswith("WARNING:")
                  for m in NUMBER.finditer(f) for v in _readings(m.group(0))}
        answer_numbers = {v for m in NUMBER.finditer(text) for v in _readings(m.group(0))}
        if not (any(w in folded for w in INCOMPLETE_WORDS) or counts & answer_numbers):
            problems.append(
                "Only part of the measurement data could be read (see the WARNING fact). Say so before anything "
                "else and do not present counts of days over a limit as certain."
            )

    # 3b. a listed ranking must keep the computed order
    for r in g.current_results:
        if not isinstance(r, dict) or not _ranking_rows(r):
            continue
        order = [row.get("sensor_name") or row.get("sensor_id") for row in _ranking_rows(r)]
        found = sorted((answer.find(n), n) for n in order if n and answer.find(n) >= 0)
        mentioned = [n for _, n in found]
        if len(mentioned) >= 3 and mentioned != [n for n in order if n in mentioned]:
            problems.append(
                "The sensors are listed in the wrong order. The ranking "
                + ("by the single highest hourly value" if r.get("ranked_by") == "highest_hourly" else "by period average")
                + " is: "
                + "; ".join(f"{i}. {n}" for i, n in enumerate(order, 1)) + ". Keep this order."
            )

    # 3c. ...and a complete comparison must not be called incomplete
    rankings = [r for r in g.current_results if isinstance(r, dict) and "comparison_is_complete" in r]
    if rankings and all(r["comparison_is_complete"] for r in rankings) and any(w in folded for w in CLAIMS_INCOMPLETE):
        problems.append("This comparison IS complete: every sensor has enough readings. Do not say it is incomplete.")

    summaries = _summaries(g.current_results)

    # 3d. a period average is never compared with a daily limit
    sentences = [x.strip() for x in re.split(r"(?<!\d)[.!?](?!\d)|\n", answer) if x.strip()]
    nums = [{v for m in NUMBER.finditer(NOISE.sub(" ", x)) for v in _readings(m.group(0))} for x in sentences]
    for avg, day_limits, day_counts in summaries:
        for i, numbers in enumerate(nums):
            if not any(abs(n - avg) <= 0.051 for n in numbers):
                continue
            # same sentence, or the next one refers back to it ("This is above the 50 daily limit")
            nxt = nums[i + 1] if i + 1 < len(nums) and re.match(BACK_REFERENCE, fold(sentences[i + 1])) else set()
            hit = (numbers | nxt) & day_limits
            # "average 27.5; above 50 on 0 of 5 days" reports the daily check: fine
            if hit and not (numbers | nxt) & day_counts:
                problems.append(
                    f"You put the period average ({avg}) next to a daily limit ({', '.join(f'{x:g}' for x in sorted(hit))})."
                    " A period average is not compared with a daily limit; only the daily checks say whether the"
                    " limit was exceeded. Use separate sentences and follow the facts."
                )
                break

    # 3e. exceedances of a limit in force now must be reported
    counts = _exceedances_now(g.current_results)
    if counts and not any(re.search(rf"(?<![\d.,]){c}(?![\d.,]*\d)", text) for c in counts):
        problems.append(
            "The facts say the limit in force now was exceeded ("
            + ", ".join(str(c) for c in sorted(counts)) + " days/hours). Say how many, and do not call the air quality good."
        )

    # 3f. traffic: no cause may be claimed unless the verdict says traffic may have contributed
    verdicts = _traffic_verdicts(g.current_results)
    for claim in unsupported_cause_claims(answer, verdicts)[:1]:
        problems.append(
            f"The traffic check does not show that traffic caused the pollution (verdict: {', '.join(sorted(verdicts))}). "
            f"Do not say or imply it did ('{claim[:80]}'). Report the verdict and the numbers."
        )

    # 4. the PM2.5 daily limit of 25 is a 2030 limit
    daily = any(w in folded for w in ("daily", "24"))
    if "pm25" in used_pollutants(tool_calls) and daily and re.search(r"(?<![\d.,])25(?![\d.,]*\d)", text) and "2030" not in answer:
        problems.append(
            "For PM2.5 the 25 µg/m³ daily limit only applies from 2030; no daily PM2.5 limit is in force now."
            " Say that explicitly."
        )
    return problems
