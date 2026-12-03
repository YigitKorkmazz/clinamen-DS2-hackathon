"""Checks the model's final answer against the tool results before it is shown.

The model writes free text, so it can still misread correct numbers. Most
checks use only numbers, dates, pollutant codes and sensor names. The few that
need words (incompleteness, a traffic cause, "daily") have a list for every
supported language, chosen by the answer's language.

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

# NO2 and O3 written with a space count only in capitals: "2 o 3 giorni", "o 3 senzorjih" and "no 2" are words.
POLLUTANT_PATTERNS = {
    "pm10": r"\bpm\s*10\b",
    "pm25": r"\bpm\s*2\s*[.,]?\s*5\b|\bpm\s*₂[.,]₅",
    "pm1": r"\bpm\s*1(?![0-9.,]|\s*[.,]\s*\d)",
    "no2": r"\bno2\b|\bno₂|(?-i:\bNO\s+2\b)|nitrogen dioxide",
    "o3": r"\bo3\b|\bo₃|(?-i:\bO\s+3\b)|\bozone\b",
}
# Pollutant names, units and the like contain digits that are not data.
NOISE = re.compile(
    r"\bpm\s*(?:10|2\s*[.,]\s*5|25|1)\b|pm\s*₂[.,]₅|\bno2\b|\bno₂|(?-i:\bNO\s+2\b)|\bo3\b|\bo₃|(?-i:\bO\s+3\b)"
    r"|µg\s*/\s*m\s*[³3]|\bm\s*[³3]\b|\bco2\b",
    re.IGNORECASE,
)
DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
# "14.11.2026" or "14. 11. 2026", the usual way to write a date in most supported languages.
LOCAL_DATE = re.compile(r"(?<![\d.,])(3[01]|[12]\d|0?[1-9])\.\s?(1[0-2]|0?[1-9])\.\s?((?:19|20)\d{2})(?!\d)")
LOCAL_DAY_MONTH = re.compile(r"(?<![\d.,])(3[01]|[12]\d|0?[1-9])\.\s?(1[0-2]|0?[1-9])\.(?!\d)")
TIME = re.compile(r"\b\d{1,2}:\d{2}\b")
NUMBER = re.compile(r"(?<![\w])\d+(?:[.,]\d+)*")
LIST_MARKER = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)
# "1 732" (French, Hungarian ...): digit groups separated by a space or a narrow/no-break space.
SPACED_THOUSANDS = re.compile("(?<![\\d.,])\\d{1,3}(?:[ \u00a0\u202f\u2009]\\d{3})+(?!\\d)")

# A sensor comparison = a comparing/superlative word + a sensor or place scope.
COMPARE_WORDS = ("compar", "highest", "lowest", "worst", "best", "rank", "dirtiest", "cleanest", "polluted")
SCOPE_WORDS = ("sensor", "where")
# Word lists per language, accent-folded. A leading or trailing space marks a word boundary
# (punctuation is turned into spaces before matching, see _spaced).
# How a sentence starts when it refers back to the one before it.
BACK_REFERENCE = {
    "en": r"this|that|which|it", "sl": r"to|kar|ta", "hu": r"ez|ami", "de": r"dies\w*|das|was",
    "it": r"questo|questa|cio|che", "fr": r"cela|ceci|cette|ce|c'est|qui", "tr": r"bu",
    "el": r"αυτ\w+|το οποιο", "ro": r"aceasta|acesta|acest|ceea ce|care",
}
# Strong claims of incompleteness (used to catch the opposite mistake).
CLAIMS_INCOMPLETE = {
    "en": ("not complete", "incomplete", "fewer than 75"),
    "sl": ("nepopoln", " ni popoln ", " ni popolna ", " niso popolni "),
    "hu": (" nem teljes ", "hianyos"),
    "de": ("unvollstandig", " nicht vollstandig "),
    "it": ("incomplet", " non e completo ", " non e completa "),
    "fr": ("incomplet", " pas complet ", " pas complete "),
    "tr": (" tam degil ", "tamamlanmamıs"),
    "el": ("ελλιπ", " δεν ειναι πληρ"),
    "ro": ("incomplet", " nu este completa ", " nu e completa "),
}
# Any wording that admits data is incomplete.
INCOMPLETE_WORDS = {
    "en": ("incomplete", "not complete", "missing", "gap", "partial", "too few", "fewer"),
    "sl": ("nepopoln", " ni popoln", "manjka", "vrzel", " delno", " le del", " samo del", "premalo"),
    "hu": ("hianyos", " nem teljes", "hiany", "reszben", "egy resze", "keves"),
    "de": ("unvollstandig", " nicht vollstandig", "fehl", " nur ein teil", "teilweise", "lucke", "zu wenig"),
    "it": ("incomplet", "mancan", " manca", "parzial", "solo una parte", "lacun", "troppo poch"),
    "fr": ("incomplet", "manqu", "partiel", "une partie", "lacune", "trop peu"),
    "tr": ("eksik", "kısm", " bir bolum", "tamamlanmamıs", "yetersiz", "bosluk"),
    "el": ("ελλιπ", " δεν ειναι πληρ", "λειπ", "μερος", "μερικ", " κενα"),
    "ro": ("incomplet", " nu este complet", "lips", "doar o parte", "partial", "prea putin"),
}
# "daily" or "24-hour" in any supported language.
DAILY_WORDS = ("daily", "24", "dnevn", " napi", "taglich", "tages", "giornalier", "journali", "gunluk", "ημερησ", "zilnic")


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def fold(text: str) -> str:
    """Lowercase and strip accents ('Rakičan' -> 'rakican')."""
    return _plain(text.lower())


def _spaced(text: str) -> str:
    """Folded text with punctuation as single spaces and a space at both ends ('Ne, ...' -> ' ne ... ')."""
    return " " + re.sub(r"[^\w']+", " ", fold(text).replace("’", "'")).strip() + " "


def _words(table: dict[str, tuple[str, ...]], language: str | None) -> tuple[str, ...]:
    """The words for the answer's language plus English; every language when it is unknown."""
    codes = ("en", language) if language in table else tuple(table)
    return tuple(w for code in dict.fromkeys(codes) for w in table[code])


class Problem(str):
    """One failed check: the English instruction for the model, plus a code the page text is chosen by."""

    def __new__(cls, code: str, text: str, detail: str = ""):
        self = super().__new__(cls, text)
        self.code, self.detail = code, detail
        return self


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


def _iso_dates(text: str) -> str:
    """Local full dates rewritten as YYYY-MM-DD, so they are checked as dates, not as numbers."""
    return LOCAL_DATE.sub(lambda m: f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}", text)


def _numbers_in_text(text: str, numbers: list[float], dates: set[str]) -> None:
    text = _iso_dates(text)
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
# Second layer only: the verdict label decides, these small word lists only recognise a sentence that
# links traffic to a cause without a negation.
TRAFFIC_WORDS = {
    "en": ("traffic", "vehicle"),
    "sl": ("promet", "vozil", "avtomobil", "traffik"),
    "hu": ("forgalom", "forgalm", "jarmu", "kozlekedes", " autok"),
    "de": ("verkehr", "fahrzeug", " autos "),
    "it": ("traffico", "veicol", "automobil"),
    "fr": ("trafic", "circulation", "vehicul", "voiture"),
    "tr": ("trafi", " arac"),
    "el": ("κυκλοφορ", "οχημ", "αυτοκινητ"),
    "ro": ("trafic", "autoturism", "vehicul", "masin"),
}
CAUSE_WORDS = {
    "en": ("caus", "explain", "due to", "because", "responsib", "blame", "result of", "behind", "reason"),
    "sl": ("vzrok", "zaradi", "razlog", "kriv", "povzro", "posledic", "odgovorn", "pojasni", "razloz"),
    "hu": ("okoz", " oka ", " okai", "miatt", "magyaraz", "felelos", "kovetkezt", " hibas"),
    "de": ("ursach", "wegen", "aufgrund", "erklar", "schuld", "zuruckzufuhren", "verantwort", " grund fur", "bedingt durch", " liegt am"),
    "it": ("caus", "dovut", "colpa", "responsabil", "spieg", "motivo", "per via", "provoc"),
    "fr": ("caus", " du a", " du au", " due a", " dus a", " dues a", "en raison", "expliqu", "responsab", "provoqu", "imputable"),
    "tr": ("neden", "sebep", "sebeb", "yuzunden", "kaynaklan", "acıkl", "sorumlu", "dolayı", "etkisiyle"),
    "el": ("λογω", "αιτι", "ευθυν", "εξηγ", "προκαλ", "προκληθ", "προκλησ", "οφειλ", "φται"),
    "ro": ("cauz", "explic", "vinovat", "provoc", "datorit", "responsabil", " de vina", "motiv"),
}
NEGATIONS = {
    "en": (" not ", "n't", " no ", "never", "neither", "rather than", "cannot"),
    "sl": (" ne ", " ni ", " niti ", " nista ", " niso ", " nic ", "nikakor", " brez "),
    "hu": (" nem ", " sem ", " nincs", " ne "),
    "de": (" nicht ", " kein", " weder ", " nie ", " ohne "),
    "it": (" non ", " ne ", " nessun", " senza "),
    "fr": (" pas ", " ne ", " n'", " aucun", " sans ", " ni ", " non "),
    "tr": ("degil", "mıyor", "miyor", "muyor", "madı", "medi", "mamıs", "memis", " yok", "maz ", "mez "),
    "el": ("δεν", " δε ", "οχι", "ουτε", " μη ", " μην ", " χωρις "),
    "ro": (" nu ", " n a ", " n au ", "nici", "fara"),
}


def _traffic_verdicts(results: list[Any]) -> set[str]:
    return {r["verdict"]["overall"] for r in results
            if isinstance(r, dict) and isinstance(r.get("verdict"), dict) and "overall" in r["verdict"]}


def unsupported_cause_claims(answer: str, verdicts: set[str], language: str | None = None) -> list[str]:
    """Sentences that blame traffic although the verdict does not say traffic explains it."""
    if not verdicts or verdicts == {"traffic_may_have_contributed"}:
        return []
    traffic, cause, negation = (_words(t, language) for t in (TRAFFIC_WORDS, CAUSE_WORDS, NEGATIONS))
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", answer):
        f = _spaced(sentence)
        if any(w in f for w in traffic) and any(w in f for w in cause) and not any(n in f for n in negation):
            out.append(sentence.strip())
    return out


def requested_pollutants(question: str) -> set[str]:
    q = _plain(question)  # case is kept: see POLLUTANT_PATTERNS
    return {key for key, pattern in POLLUTANT_PATTERNS.items() if re.search(pattern, q, re.IGNORECASE)}


def used_pollutants(tool_calls: list[dict[str, Any]]) -> set[str]:
    used = set()
    for call in tool_calls:
        p = call.get("args", {}).get("pollutant")
        if p and normalize_pollutant(str(p)):
            used.add(normalize_pollutant(str(p)))
    return used


def asks_sensor_comparison(question: str) -> bool:
    """'Which sensor had the highest...', 'Where was the air worst...': a ranking across sensors."""
    # Both words in the same sentence: "You're the best! Where are you from?" compares nothing.
    return any(any(w in q for w in COMPARE_WORDS) and any(w in q for w in SCOPE_WORDS)
               for q in re.split(r"(?<=[.!?])\s+", fold(question)))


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
    asked_pollutants: set[str] | None = None,
    language: str | None = None,
) -> list[str]:
    """wants_comparison and asked_pollutants: what the backend settled. When given they replace the
    keyword checks on the question, so a check can never demand a tool that the tool gate refuses for
    the same request. language: the answer's language, which picks the word lists."""
    problems: list[str] = []
    g = Grounding(messages, extra_text)
    folded = fold(answer)
    spaced = _spaced(answer)

    def join_thousands(value: str) -> str:
        """'1 732' is one number when the data holds 1732; otherwise the groups stay separate."""
        def join(m: re.Match) -> str:
            digits = re.sub(r"\D", "", m[0])
            return digits if g.grounded(float(digits)) else m[0]
        return SPACED_THOUSANDS.sub(join, value)

    # 0. a tool call written as text instead of made
    if re.search(r'"(name|parameters|arguments)"\s*:', answer) or re.search(r"\b(compare_sensors|summarize_air_quality|find_sensors|check_traffic|compare_districts)\b", answer):
        problems.append(Problem("tool_as_text", "You wrote a tool call as text. Call the tool instead, then answer in plain words."))

    # 1. numbers must come from the data or the question
    text = _iso_dates(LIST_MARKER.sub(" ", answer))
    for m in DATE.finditer(text):
        if m.group(0) not in g.dates:
            problems.append(Problem("date", f"The date {m.group(0)} does not appear in the tool results or the question.",
                                    m.group(0)))
    text = join_thousands(NOISE.sub(" ", TIME.sub(" ", DATE.sub(" ", text))))
    known_days = {(int(d[8:10]), int(d[5:7])) for d in g.dates}
    # "8.11." without a year: a date if the data holds that day, otherwise still a number to check.
    text = LOCAL_DAY_MONTH.sub(lambda m: " " if (int(m[1]), int(m[2])) in known_days else m[0], text)
    ungrounded = []
    for m in NUMBER.finditer(text):
        if not any(g.grounded(v) for v in _readings(m.group(0))):
            ungrounded.append(m.group(0))
    if ungrounded:
        listed = ", ".join(dict.fromkeys(ungrounded))
        problems.append(Problem("numbers",
            "These numbers do not appear in the tool results: " + listed
            + ". Use only numbers from the tool results. If there are no readings, say that there is no data;"
            " never report 0 as an average.", listed))

    # 2. answer the pollutant that was asked about
    asked = requested_pollutants(question) if asked_pollutants is None else asked_pollutants
    missing = asked - used_pollutants(tool_calls)
    if missing:
        listed = ", ".join(sorted(missing)).upper().replace("PM25", "PM2.5")
        problems.append(Problem("pollutant",
            "The user asked about " + listed
            + " but no tool was called for it. Call the tool with that pollutant. If it is not measured or has"
            " no data, say so; do not answer with a different pollutant.", listed))

    # 2a. a request to compare sensors needs the comparison tool
    if wants_comparison is None:
        wants_comparison = asks_sensor_comparison(question)
    # check_traffic reads several sensors itself, so a traffic follow-up to a comparison needs no extra comparison
    comparing = ("compare_sensors", "compare_districts", "check_traffic")
    if wants_comparison and not any(c.get("tool") in comparing for c in tool_calls):
        if not any(c.get("tool") in comparing for c in _earlier_calls(messages)):
            problems.append(Problem("compare",
                "The user wants sensors compared. Call compare_sensors (it compares all sensors when sensor_ids is"
                " omitted); do not answer from a single sensor."))

    # 2b. dates the user gave must be the dates the tools used
    asked_dates = sorted(set(DATE.findall(question)))
    if asked_dates:
        first, last = "-".join(asked_dates[0]), "-".join(asked_dates[-1])
        used_dates = {str(call.get("args", {}).get(k, ""))[:10] for call in tool_calls for k in ("start_date", "end_date")}
        if first not in used_dates or last not in used_dates:
            problems.append(Problem("asked_dates",
                f"The user asked about {first}" + (f" to {last}" if last != first else "")
                + f". Call the tool again with start_date={first} and end_date={last}; do not use the default period.",
                f"{first} – {last}"))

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
            listed = ", ".join(dict.fromkeys(n for n in names if n))
            problems.append(Problem("incomplete",
                "The comparison is not complete: " + listed
                + " has too few readings. Say that the comparison is incomplete and name that sensor.", listed))

    # 3a. a read that stopped early must be admitted (any wording of "incomplete", or the record counts)
    if any(isinstance(r, dict) and r.get("data_read_incomplete") for r in g.current_results):
        counts = {v for r in g.current_results if isinstance(r, dict) and r.get("data_read_incomplete")
                  for f in (r.get("facts") or []) if f.startswith("WARNING:")
                  for m in NUMBER.finditer(f) for v in _readings(m.group(0))}
        answer_numbers = {v for m in NUMBER.finditer(text) for v in _readings(m.group(0))}
        if not (any(w in spaced for w in _words(INCOMPLETE_WORDS, language)) or counts & answer_numbers):
            problems.append(Problem("partial_read",
                "Only part of the measurement data could be read (see the WARNING fact). Say so before anything "
                "else and do not present counts of days over a limit as certain."))

    # 3b. a listed ranking must keep the computed order
    for r in g.current_results:
        if not isinstance(r, dict) or not _ranking_rows(r):
            continue
        order = [row.get("sensor_name") or row.get("sensor_id") for row in _ranking_rows(r)]
        found = sorted((answer.find(n), n) for n in order if n and answer.find(n) >= 0)
        mentioned = [n for _, n in found]
        if len(mentioned) >= 3 and mentioned != [n for n in order if n in mentioned]:
            listed = "; ".join(f"{i}. {n}" for i, n in enumerate(order, 1))
            problems.append(Problem("order",
                "The sensors are listed in the wrong order. The ranking "
                + ("by the single highest hourly value" if r.get("ranked_by") == "highest_hourly" else "by period average")
                + " is: " + listed + ". Keep this order.", listed))

    # 3c. ...and a complete comparison must not be called incomplete
    rankings = [r for r in g.current_results if isinstance(r, dict) and "comparison_is_complete" in r]
    claims = _words(CLAIMS_INCOMPLETE, language or "en")
    if rankings and all(r["comparison_is_complete"] for r in rankings) and any(w in spaced for w in claims):
        problems.append(Problem("complete", "This comparison IS complete: every sensor has enough readings. Do not say it is incomplete."))

    summaries = _summaries(g.current_results)

    # 3d. a period average is never compared with a daily limit
    sentences = [x.strip() for x in re.split(r"(?<!\d)[.!?](?!\d)|\n", answer) if x.strip()]
    nums = [{v for m in NUMBER.finditer(join_thousands(NOISE.sub(" ", x))) for v in _readings(m.group(0))} for x in sentences]
    refers_back = "(?:" + "|".join(BACK_REFERENCE[c] for c in dict.fromkeys(("en", language or "en")) if c in BACK_REFERENCE) + r")\b"
    for avg, day_limits, day_counts in summaries:
        for i, numbers in enumerate(nums):
            if not any(abs(n - avg) <= 0.051 for n in numbers):
                continue
            # same sentence, or the next one refers back to it ("This is above the 50 daily limit")
            nxt = nums[i + 1] if i + 1 < len(nums) and re.match(refers_back, fold(sentences[i + 1])) else set()
            hit = (numbers | nxt) & day_limits
            # "average 27.5; above 50 on 0 of 5 days" reports the daily check: fine
            if hit and not (numbers | nxt) & day_counts:
                listed = ", ".join(f"{x:g}" for x in sorted(hit))
                problems.append(Problem("average_limit",
                    f"You put the period average ({avg}) next to a daily limit ({listed})."
                    " A period average is not compared with a daily limit; only the daily checks say whether the"
                    " limit was exceeded. Use separate sentences and follow the facts.", f"{avg:g} / {listed}"))
                break

    # 3e. exceedances of a limit in force now must be reported
    counts = _exceedances_now(g.current_results)
    if counts and not any(re.search(rf"(?<![\d.,]){c}(?![\d.,]*\d)", text) for c in counts):
        listed = ", ".join(str(c) for c in sorted(counts))
        problems.append(Problem("exceedance",
            "The facts say the limit in force now was exceeded ("
            + listed + " days/hours). Say how many, and do not call the air quality good.", listed))

    # 3f. traffic: no cause may be claimed unless the verdict says traffic may have contributed
    verdicts = _traffic_verdicts(g.current_results)
    for claim in unsupported_cause_claims(answer, verdicts, language)[:1]:
        problems.append(Problem("traffic_cause",
            f"The traffic check does not show that traffic caused the pollution (verdict: {', '.join(sorted(verdicts))}). "
            f"Do not say or imply it did ('{claim[:80]}'). Report the verdict and the numbers.", claim[:80]))

    # 4. the PM2.5 daily limit of 25 is a 2030 limit
    daily = any(w in spaced for w in DAILY_WORDS)
    if "pm25" in used_pollutants(tool_calls) and daily and re.search(r"(?<![\d.,])25(?![\d.,]*\d)", text) and "2030" not in answer:
        problems.append(Problem("pm25_2030",
            "For PM2.5 the 25 µg/m³ daily limit only applies from 2030; no daily PM2.5 limit is in force now."
            " Say that explicitly."))
    return problems
