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
5. A number must keep its meaning: an average is not given as a maximum (or the other way round), a
   sensor's value is not given to another sensor, and when this turn's data request failed, numbers
   from earlier answers are not passed off as new ones.

A failed check makes the model rewrite its answer (see agent.py).
"""

import json
import re
import unicodedata
from typing import Any

from pydantic_ai.messages import ModelMessage, ModelRequest, ToolReturnPart, UserPromptPart

from app.analysis import IN_RECORDS_READ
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
# "2026.11.14." (Hungarian): year, month, day.
LOCAL_YMD = re.compile(r"(?<![\d.,])((?:19|20)\d{2})\. ?(1[0-2]|0?[1-9])\. ?(3[01]|[12]\d|0?[1-9])(?!\d)")
# "8.11." without a year (month first in Hungarian). Romanian often drops the last dot: "08.11 - 14.11".
DAY_MONTH = re.compile(r"(?<![\d.,])(\d{1,2})\.\s?(\d{1,2})\.(?!\d)")
SHORT_DAY_MONTH = re.compile(r"(?<![\d.,])(\d{2})\.(\d{2})(?![.,]?\d)")
# Such a token is a date only where it reads as one: after one of these words, at the start of a sentence,
# line, bracket or table cell, or next to another date or a clock time. Otherwise "the average was 8.11."
# would hide an invented value. English does not write dates this way, so there it is always a number.
DATE_LEADS = {
    "sl": r"od|do|dne|dan|dnevu|dnevih|dnevi|datum\w*|med",
    "hu": r"datum\w*|ezen",
    "de": r"am|vom|bis|den|ab|seit|zum|tag|tage|tagen|datum|zwischen",
    "it": r"il|dal|al|giorno|giorni|data|date|tra",
    "fr": r"le|du|au|entre|date|dates|jour|jours",
    "tr": r"tarih\w*",
    "el": r"στις|απο|εως|μεχρι|την|τη|τις|ημερα|ημερες",
    "ro": r"pe|din|data|data de|datele|ziua|zilele|intre|de la|pana la|perioada",
}
WEEKDAYS = (r"ponedeljek|torek|sred[ao]|cetrtek|petek|sobot[ao]|nedelj[ao]|montag|dienstag|mittwoch|donnerstag|freitag"
            r"|samstag|sonntag|δευτερα|τριτη|τεταρτη|πεμπτη|παρασκευη|σαββατο|κυριακη|luni|marti|miercuri|joi|vineri"
            r"|sambata|duminica")
AND = r"in|und|e|ed|et|es|ve|και|si|la|do|bis|al|au|to"
OTHER_DATE = r"(?:\d{1,2}\.\s?\d{1,2}\.|\d{2}\.\d{2})"
TIME = re.compile(r"\b\d{1,2}:\d{2}\b")
NUMBER = re.compile(r"(?<![\w])\d+(?:[.,]\d+)*")
LIST_MARKER = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)
# "1 732" (French, Hungarian ...): digit groups separated by a space or a narrow/no-break space.
SPACED_THOUSANDS = re.compile("(?<![\\d.,])\\d{1,3}(?:[ \u00a0\u202f\u2009]\\d{3})+(?!\\d)")

# A sensor comparison = a comparing/superlative word + a sensor or place scope.
COMPARE_WORDS = ("compar", "highest", "lowest", "worst", "best", "rank", "dirtiest", "cleanest", "most polluted",
                 "least polluted")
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
# A read that stopped early is admitted only by a sentence that says the data could be read just in part: one
# word from each table ("only part of the data could be read"). Few readings, gaps or missing values say what a
# sensor sent, not what the read got, so they do not count. Reading words are whole forms where a stem would
# also catch "readings" (letture, citiri, okumalar).
PARTLY_WORDS = {
    "en": ("only part", "only some", "partly", "partial", "not all", "not every", "not fully", "not completely",
           "incomplete", "only a portion", "stopped early"),
    "sl": (" le del", " samo del", " delno", " deloma", "nepopoln", " ne vseh", " ne vsi "),
    "hu": ("csak egy resz", "csak resz", "egy reszet", "egy resze", "reszben", "reszleges", " nem teljes", "hianyos",
           " nem minden", " nem az osszes"),
    "de": (" nur ein teil", " nur teil", "teilweise", "unvollstandig", " nicht vollstandig", " nicht alle",
           " nicht komplett"),
    "it": ("solo una parte", "solo parte", "soltanto una parte", " in parte", "parzial", "incomplet", " non tutti",
           " non tutte", " non completamente", " non del tutto"),
    "fr": ("une partie", " en partie", "partiel", "incomplet", " pas toutes", " pas tous", " pas entierement",
           " pas completement"),
    "tr": ("kısm", " bir bolum", "eksik", "tamamlanmamıs", "tamamı degil", "hepsi degil", "yalnızca bir",
           "sadece bir"),
    "el": (" μερος", " μερικ", "εν μερει", "ελλιπ", " οχι ολα", " οχι ολες", " οχι ολοι", " οχι πληρως"),
    "ro": (" o parte", "partial", " in parte", "incomplet", " nu toate", " nu tot"),
}
READ_WORDS = {
    "en": (" read ", " retriev", " loaded", " fetched", " download"),
    "sl": ("prebra", "nalozen", "nalozil", "pridoblj", "pridobi", "prenesen", "prenesl", " branje", " branja"),
    "hu": ("olvas", "letolt", "lekerd", "lekert", "betolt"),
    "de": ("gelesen", " lesen", "abgerufen", " abrufen", "geladen", " laden"),
    "it": (" letta ", " letto ", " letti ", " lette ", " leggere", "lettura dei dati", "recuperat", "caricat",
           "scaricat"),
    "fr": (" lue ", " lues ", " lu ", " lus ", " lire ", "lecture des donnees", "recuper", " charge", "telecharg"),
    "tr": ("okun", "okuyab", "okuyama", "yuklen", "indiril", "alınab", "alınama"),
    "el": ("διαβαστ", "διαβασ", "αναγνωσ", "ανακτ", "φορτωθ", "φορτωσ", "ληφθ"),
    "ro": (" citit", " citi ", "citirea datelor", "preluat", "incarcat", "descarcat"),
}
# "daily" or "24-hour" in any supported language.
DAILY_WORDS = ("daily", "24", "dnevn", " napi", "taglich", "tages", "giornalier", "journali", "gunluk", "ημερησ", "zilnic")
# Month names in the supported languages (accent-free stems). "May"/"Mai" only capitalised: "may" and the
# Romanian "mai" are ordinary words.
MONTH = (r"(?:(?-i:May|Mai)(?!\w)|(?:januar|january|februar|febbraio|march|marz|marec|marca|marciu|april|aprile|aprilie"
         r"|aprilis|maj(?:a|u|us)?(?!\w)|maggio|majus|june|juni|junij|junius|juin|july|juli|julij|julius|juillet|augu|avgust"
         r"|agosto|septem|setem|settemb|szeptem|octo|okto|ottob|novem|noiem|decem|dezem|dicem|gennaio|giugno|luglio|janvier"
         r"|fevrier|mars(?!\w)|avril|aout|ianuarie|februarie|martie|iunie|iulie|ocak|subat|mart(?!\w)|nisan|mayıs|haziran"
         r"|temmuz|agustos|eylul|ekim|kasım|aralık|ιανουαρ|φεβρουαρ|μαρτι|απριλ|μαιο|ιουν|ιουλ|αυγουστ|σεπτεμβρ|οκτωβρ"
         r"|νοεμβρ|δεκεμβρ)\w*)")
DAY_OF_MONTH = re.compile(
    rf"(?<![\d.,])\d{{1,2}}(?:\.|(?:st|nd|rd|th)\b|-\w+)?\s*(?:of\s+)?{MONTH}"
    rf"|\b{MONTH}\s+\d{{1,2}}(?![\d.,]*\d)(?:\.|(?:st|nd|rd|th)\b|-\w+)?", re.IGNORECASE)
LIMIT_25 = re.compile(r"(?<![\d.,])25\s*(?:µg|μg|ug/)")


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
    text = LOCAL_YMD.sub(lambda m: f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}", text)
    return LOCAL_DATE.sub(lambda m: f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}", text)


def _reads_as_date(m: re.Match, language: str) -> bool:
    before, after = fold(m.string[:m.start()]), fold(m.string[m.end():])
    lead = (rf"(?:\b(?:{DATE_LEADS[language]}|{WEEKDAYS})[:,]?|^|[.!?]|\n[ \t]*[-•|]?|[(|]"
            rf"|{OTHER_DATE}\s*(?:[,–—-]|\b(?:{AND})\b))\s*[*_]*\s*$")
    follow = (rf"[*_]*\s*(?:(?:[,–—-]|\b(?:{AND})\b)\s*{OTHER_DATE}"
              rf"|(?:(?:ob|um|ora|saat|στις|a)\s+)?\d{{1,2}}:\d{{2}}|tarih|napon)")
    return bool(re.search(lead, before) or re.match(follow, after))


def _drop_day_months(text: str, dates: set[str], language: str | None) -> str:
    """Removes "8.11." where it reads as a date and the data holds that day; otherwise it stays a number."""
    if language not in DATE_LEADS:
        return text
    known = {(int(d[5:7]), int(d[8:10])) for d in dates}

    def drop(m: re.Match) -> str:
        first, second = int(m[1]), int(m[2])
        month_day = (first, second) if language == "hu" else (second, first)
        return " " if month_day in known and _reads_as_date(m, language) else m[0]

    text = DAY_MONTH.sub(drop, text)
    return SHORT_DAY_MONTH.sub(drop, text) if language == "ro" else text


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


# What a number under a result key measures. Only these keys count; any other number (counts, limits,
# percentages, ids) is "other", which no check here ever treats as a mix-up.
MEASURE_KINDS = {
    "period_average": {"avg"}, "average": {"avg"}, "mean": {"avg"}, "daily_average": {"avg"},
    "typical_daily_average": {"avg"}, "average_across_sensors": {"avg"},
    "highest_hourly": {"max"}, "highest": {"max"}, "max": {"max"}, "maximum": {"max"}, "peak": {"max"},
    "peak_hour": {"max"}, "highest_single": {"max"},
    "highest_daily_average": {"avg", "max"}, "highest_8h_average": {"avg", "max"},
    "lowest_hourly": {"min"}, "lowest": {"min"}, "latest_hourly": {"latest"},
}


def _kinds(key: str, parent: str) -> frozenset[str]:
    """'avg', 'max', 'min', 'latest' or 'other'. {'highest_hourly': {'value': ...}} is a maximum."""
    return frozenset(MEASURE_KINDS.get(parent if key == "value" else key, {"other"}))


def _owner(value: dict[str, Any], owner: str | None) -> str | None:
    if isinstance(value.get("sensor_name"), str):
        return value["sensor_name"]
    if isinstance(value.get("sensor"), dict) and isinstance(value["sensor"].get("name"), str):
        return value["sensor"]["name"]
    return owner


def _typed_values(value: Any, out: list[tuple[float, frozenset[str], str | None]], key: str = "", parent: str = "",
                  owner: str | None = None) -> None:
    """Every number of a tool result with what it measures and the sensor it belongs to (None: no sensor)."""
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        out.append((float(value), _kinds(key, parent), owner))
    elif isinstance(value, dict):
        owner = _owner(value, owner)
        for k, v in value.items():
            _typed_values(v, out, str(k), key, owner)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _typed_values(v, out, key, parent, owner)


def _same(value: float, a: float) -> bool:
    return abs(value - a) <= 0.051 or (value.is_integer() and (round(a) == value or int(a) == value))


class Grounding:
    def __init__(self, messages: list[ModelMessage], extra_text: str = ""):
        self.numbers: list[float] = []
        self.dates: set[str] = set()
        self.current_results: list[Any] = []
        self.typed: list[tuple[float, frozenset[str], str | None]] = []  # numbers of tool results, by meaning
        self.fresh: list[float] = []  # numbers of this turn's tool results and of the user's words
        strings: list[str] = [extra_text]
        current_strings: list[str] = []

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
                    found: list[str] = []
                    _strings_and_numbers(content, found, self.numbers)
                    strings += found
                    _typed_values(content, self.typed)
                    if i > last_prompt:
                        self.current_results.append(content)
                        _strings_and_numbers(content, current_strings, self.fresh)
                elif isinstance(part, UserPromptPart) and isinstance(part.content, str) and not _is_feedback(part):
                    strings.append(part.content)  # the user's words; never the checks' own feedback
                    current_strings.append(part.content)
                    self.typed += [(n, frozenset({"other"}), None) for n in _text_numbers(part.content)]
        for s in strings:
            _numbers_in_text(s, self.numbers, self.dates)
        for s in current_strings + [extra_text]:
            _numbers_in_text(s, self.fresh, set())
        self.typed += [(n, frozenset({"other"}), None) for n in _text_numbers(extra_text)]
        # A failed data request in this turn: an earlier answer's numbers must not stand in for the new ones.
        self.request_failed = any(isinstance(r, dict) and "error" in r for r in self.current_results)

    def is_fresh(self, value: float) -> bool:
        return any(_same(value, a) for a in self.fresh)

    def is_earlier_measurement(self, value: float, stated: bool = False) -> bool:
        """A measured value of the data read so far, and nothing else there: the limit 50 is not a measurement.
        A whole number below 10 counts only when the answer states it as a measurement (stated): such numbers
        mostly count days or sensors, and through rounding '7 days' would otherwise match an earlier 7.4."""
        if value.is_integer() and value < 10 and not stated:
            return False
        kinds = self.kinds_of(value)
        return bool(kinds) and "other" not in kinds

    def kinds_of(self, value: float) -> set[str]:
        return {k for n, kinds, _ in self.typed if _same(value, n) for k in kinds}

    def owners_of(self, value: float) -> set[str | None]:
        """The sensors a measured value belongs to; None for a value that is not a sensor's measurement."""
        return {owner if kinds & {"avg", "max", "min", "latest"} else None
                for n, kinds, owner in self.typed if _same(value, n)}

    def grounded(self, value: float) -> bool:
        return any(_same(value, a) for a in self.numbers)


def _text_numbers(text: str) -> list[float]:
    numbers: list[float] = []
    _numbers_in_text(text, numbers, set())
    return numbers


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


def _limit_checks(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The limit checks of a summary or ranking row; after a partial read they arrive as limit_verdicts."""
    verdicts = [{k.removesuffix(IN_RECORDS_READ): v for k, v in c.items()} for c in row.get("limit_verdicts", [])]
    return row.get("limit_checks", []) + verdicts


def _unconfirmed_limits(results: list[Any]) -> set[float]:
    """Limit values whose result rests on a read that stopped early."""
    found: set[float] = set()

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            found.update(float(c["limit"]) for c in value.get("limit_verdicts", []) if "limit" in c)
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)

    walk(results)
    return found


# Words that make a sentence a limit result, and words that keep such a result from sounding settled.
LIMIT_WORDS = {
    "en": ("limit", "threshold"), "sl": (" mej", " prag"), "hu": ("hatar", "kuszob"), "de": ("grenz", "schwelle"),
    "it": ("limit", "soglia"), "fr": ("limit", "seuil"), "tr": ("sınır", "limit", " esig", " esik"),
    "el": (" ορι",), "ro": ("limit", " prag"),
}
RESULT_WORDS = {
    "en": (" above ", " over ", "exceed", " below ", " under ", " within ", "breach", "violat", "reach"),
    "sl": (" nad ", "preseg", "presez", " pod ", "znotraj", "prekora", " dosez", "krsit"),
    "hu": (" felett", " folott", "tullep", "atlep", "meghalad", "haladta", " halad", " alatt", "lepte", " lepi ", " elert"),
    "de": (" uber", "uberschr", " unter", "eingehalten", "oberhalb", "unterhalb", "erreicht"),
    "it": (" sopra ", "super", " oltre ", " sotto ", " entro ", "rispettat", "raggiunt"),
    "fr": ("dessus", "depass", "dessous", " sous ", "respect", "au dela", "superieur", "inferieur", "atteint"),
    "tr": ("ustun", "uzerin", " astı", " asıl", " asma", " asan", " asmı", "altın", "gecme", "gecil", "gecti"),
    "el": ("πανω", "υπερβ", "υπερεβ", "ξεπερ", "κατω", "εντος"),
    "ro": (" peste ", "depas", " sub ", "incadr", "respect", "atins"),
}
UNCERTAIN_WORDS = {
    "en": ("uncertain", "not certain", "not be certain", "cannot be confirmed", "can't be confirmed", "cannot confirm",
           "can't confirm", "not confirmed", "unconfirmed", "cannot be sure", "can't be sure", "partial", "incomplete",
           "missing", " available ", " at least ", "so far", "was read", "were read", "records read", "data read",
           "could be read", "records that", "data that", "based on"),
    "sl": ("negotov", "ni gotovo", "ni zanesljiv", "ni mogoce potrditi", "ne moremo potrditi", "ni potrjen",
           "nepotrjen", " delno", " delni", "nepopol", "manjka", "vsaj", "razpolozljiv", "na voljo", "prebran",
           "ni dokoncn"),
    "hu": ("bizonytalan", "nem biztos", "nem erositheto", "nem igazolhato", "nem vegleges", "hianyos", "reszleges",
           "reszben", "legalabb", "rendelkezesre allo", "elerheto", "olvas"),
    "de": ("unsicher", "nicht sicher", "nicht gesichert", "nicht bestatig", "unbestatigt", "unvollstandig",
           "teilweise", " teil der", "mindestens", "verfugbar", "vorliegend", "gelesen", "soweit", "nicht abschlie"),
    "it": ("incert", "non e certo", "non certo", "non confermat", "non si puo confermare", "possibile confermare",
           "parzial", "incomplet", "almeno", "disponibil", " lett", "non definitiv"),
    "fr": ("incertain", "pas certain", "pas confirm", "de confirmer", "etre confirm", "partiel", "incomplet",
           "au moins", "disponible", " lues ", " lus ", " lue ", " lu ", "pas definit"),
    "tr": ("belirsiz", "kesin degil", "dogrulanam", "dogrulanmam", "teyit", "soylenem", "eksik", "kısmi", " en az ",
           "okunan", "okunabilen", "eldeki", "mevcut veri", "mevcut kayıt", "verilere gore", "kayıtlara gore"),
    "el": ("αβεβαι", "δεν ειναι βεβαι", "επιβεβαιω", "ελλιπ", "μερικ", " μερος", "τουλαχιστον", "διαθεσιμ",
           "διαβαστ", "διαβασ", "αναγνωσ"),
    "ro": ("nesigur", "nu este sigur", "nu e sigur", "nu se poate confirma", "nu poate fi confirmat", "neconfirmat",
           "incomplet", "partial", "cel putin", "disponibil", " citit", "nu este definitiv"),
}


def settled_limit_claims(answer: str, limits: set[float], language: str | None = None) -> list[str]:
    """Sentences that give a limit result as settled. A sentence is a limit result when it compares
    (above, below, exceeded ...) and names a limit, itself or in the sentence that introduced it."""
    named_words, result_words = _words(LIMIT_WORDS, language), _words(RESULT_WORDS, language)
    unsure_words = _words(UNCERTAIN_WORDS, language)
    found: list[str] = []
    introduced = False  # the sentence before named a limit without giving a result
    for sentence in _sentences(answer):
        if not sentence.strip():
            continue
        spaced = _spaced(sentence)
        bare = DAY_OF_MONTH.sub(" ", _plain(TIME.sub(" ", DATE.sub(" ", _iso_dates(sentence)))))
        named = any(w in spaced for w in named_words) or any(
            v in limits for m in NUMBER.finditer(bare) for v in _readings(m.group(0)))
        result = any(w in spaced for w in result_words)
        question = sentence.rstrip(" *_)»\"").endswith(("?", "\u037e") if language != "el" else ("?", "\u037e", ";"))
        if result and (named or introduced) and not question and not any(w in spaced for w in unsure_words):
            found.append(sentence.strip())
        introduced = named and not result
    return found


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
                daily = [c for c in _limit_checks(row) if "days_above" in c and "highest_8h_average" not in c]
                if daily:
                    limits = {float(c["limit"]) for c in daily}
                    counts = {float(c[k]) for c in daily for k in ("days_above", "days_evaluated")}
                    out.append((float(row["period_average"]), limits, counts))
    return out


def _exceedances_now(results: list[Any]) -> set[int]:
    """Day or hour counts above a limit in force now, also those seen only in the records that were read."""
    counts = set()
    for r in results:
        if not isinstance(r, dict):
            continue
        rows = [r["summary"]] if isinstance(r.get("summary"), dict) else []
        rows += _ranking_rows(r)
        rows += r.get("limit_checks_by_sensor", [])
        rows += r.get("sensors_with_too_few_readings", [])
        for row in rows:
            for c in _limit_checks(row) if isinstance(row, dict) else []:
                n = c.get("days_above", c.get("hours_above", 0))
                if c.get("in_force") == "now" and n:
                    counts.add(int(n))
        # too few to rank: past the rows shown, every sensor above a limit is listed here
        for entry in r.get("limit_results_of_all_sensors", []):
            for sensor in entry.get("sensors_above", []) if entry.get("in_force") == "now" else []:
                plain = {k.removesuffix(IN_RECORDS_READ): v for k, v in sensor.items()}
                if n := plain.get("days_above", plain.get("hours_above", 0)):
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
    "hu": (" okoz", " oka ", " okai", " fo ok ", "miatt", "magyaraz", "felelos", "kovetkezt", " hibas"),
    "de": ("ursach", "wegen", "aufgrund", "erklar", "schuld", "zuruckzufuhren", "verantwort", " grund ", " grund fur",
           "hauptgrund", " die grunde ", "bedingt durch", " liegt am"),
    "it": ("caus", "dovut", "colpa", "responsabil", "spieg", "motivo", "per via", "provoc"),
    "fr": ("caus", " du a", " du au", " due a", " dus a", " dues a", "en raison", "expliqu", "responsab", "provoqu", "imputable"),
    "tr": ("neden", "sebep", "sebeb", "yuzunden", "kaynaklan", "acıkl", "sorumlu", "dolayı", "etkisiyle"),
    "el": ("λογω", "αιτι", "ευθυν", "εξηγ", "προκαλ", "προκληθ", "προκλησ", "οφειλ", "φται"),
    "ro": ("cauz", "explic", "vinovat", "provoc", "datorit", "datorat", "datore", "responsabil", " de vina", "motiv"),
}
NEGATIONS = {
    "en": (" not ", "n't", " no ", "never", "neither", "rather than", "cannot", " hardly ", " nothing ", " none "),
    "sl": (" ne ", " ni ", " niti ", " nista ", " niso ", " nic ", "nikakor", " brez ", " noben", " komaj "),
    "hu": (" nem ", " sem ", " nincs", " ne ", " semmi", " alig "),
    "de": (" nicht ", " nichts ", " kein", " weder ", " nie ", " niemals ", " ohne ", " kaum "),
    "it": (" non ", " nessun", " senza "),  # "ne" is a pronoun; "né" is handled in unsupported_cause_claims
    "fr": (" pas ", " ne ", " n'", " aucun", " sans ", " ni ", " non ", " jamais ", " guere "),
    "tr": ("degil", "mıyor", "miyor", "muyor", "madı", "medi", "mamıs", "memis", " yok", "maz ", "mez ", " hic",
           "mamakta", "memekte"),
    "el": ("δεν", " δε ", "οχι", "ουτε", " μη ", " μην ", " χωρις ", " καμια ", " καμιας ", " κανενα", " κανεις "),
    "ro": (" nu ", " n a ", " n au ", " nici", " fara "),
}
# Words that only look like traffic or a cause: air circulating, a curve, "for this reason".
NOT_ABOUT_CAUSE = re.compile(
    r"circulation (?:de l'air|d'air|atmospherique|des masses d'air)"
    r"|κυκλοφορι\w* (?:του |των )?(?:αερα(?!\w)|αερος(?!\w)|αεριων μαζων)"
    r"|krivulj\w*|aus diesem grund")
# A dot after a number does not end the sentence when what follows carries on with a date:
# "14. November", "14. 11. vrednosti", "2026. november 14-én".
GERMAN_MONTH = (r"(?:Januar|Jänner|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember"
                r"|(?:Jan|Feb|Mär|Apr|Aug|Sep|Sept|Okt|Nov|Dez)\.)(?!\w)")


def _sentences(text: str) -> list[str]:
    out: list[str] = []
    for line in text.split("\n"):
        parts: list[str] = []
        for part in re.split(r"(?<=[.!?])\s+", line):
            if parts and _inside_a_date(parts[-1], part):
                parts[-1] += " " + part
            else:
                parts.append(part)
        out += parts
    return out


def _inside_a_date(before: str, after: str) -> bool:
    if not re.search(rf"\d\.(?:\s?(?:Jan|Feb|Mär|Apr|Aug|Sep|Sept|Okt|Nov|Dez)\.)?[*_)]*$", before):
        return False
    start = after.lstrip("*_\"'„“«(")
    return bool(start) and (start[0].islower() or bool(re.match(rf"\d{{1,2}}(?:\.|-\w)|{GERMAN_MONTH}", start)))


def has_negation(text: str, language: str) -> bool:
    f = _spaced(text)
    return any(n in f for n in NEGATIONS.get(language, ()))


# Accent-free month stems of the supported languages, January first.
MONTH_STEMS = (
    r"jan|ocak|ianuar|genn|ιανουαρ", r"feb|fev|subat|φεβρουαρ", r"march|marz|marec|marc|mars|mart|μαρτι",
    r"apr|avr|nisan|απριλ", r"may|mai|maj|mayıs|magg|μαιο", r"jun|juin|giugn|iunie|haziran|ιουν",
    r"jul|juil|lugli|iulie|temmuz|ιουλ", r"aug|avg|aout|agos|αυγουστ", r"sep|szep|sett|eylul|σεπτεμβρ",
    r"oct|okt|ott|ekim|οκτωβρ", r"nov|noiem|kasım|νοεμβρ", r"dec|dez|dic|aralık|δεκεμβρ",
)


def _traffic_ends(results: list[Any]) -> set[str]:
    return {r["traffic_coverage"]["data_ends"] for r in results
            if isinstance(r, dict) and isinstance(r.get("traffic_coverage"), dict)
            and r["traffic_coverage"].get("stops_before_air_data")}


def mentions_date(answer: str, iso: str) -> bool:
    """The date in any usual written form: 2026-11-02, 2.11., 11. 2. (Hungarian) or with a month name."""
    year, month, day = (int(x) for x in iso.split("-"))
    if iso in _iso_dates(answer):
        return True
    if re.search(rf"(?<![\d.,])(?:0?{day}\.\s?0?{month}|0?{month}\.\s?0?{day})(?!\d)", answer):
        return True
    for m in DAY_OF_MONTH.finditer(_plain(answer)):
        found = m.group(0)
        number = re.search(r"\d{1,2}", found)
        if number and int(number[0]) == day and re.search(rf"(?<!\w)(?:{MONTH_STEMS[month - 1]})", found, re.IGNORECASE):
            return True
    return False


def _traffic_verdicts(results: list[Any]) -> set[str]:
    return {r["verdict"]["overall"] for r in results
            if isinstance(r, dict) and isinstance(r.get("verdict"), dict) and "overall" in r["verdict"]}


def unsupported_cause_claims(answer: str, verdicts: set[str], language: str | None = None) -> list[str]:
    """Sentences that blame traffic although the verdict does not say traffic explains it."""
    if not verdicts or verdicts == {"traffic_may_have_contributed"}:
        return []
    traffic, cause, negation = (_words(t, language) for t in (TRAFFIC_WORDS, CAUSE_WORDS, NEGATIONS))
    out = []
    for sentence in _sentences(answer):
        if language in ("it", None):  # Italian "né" (nor), as opposed to the pronoun "ne"
            sentence = re.sub(r"\b[Nn]é\b", "neither", unicodedata.normalize("NFC", sentence))
        f = NOT_ABOUT_CAUSE.sub(" ", _spaced(sentence))
        if any(w in f for w in traffic) and any(w in f for w in cause) and not any(n in f for n in negation):
            out.append(sentence.strip())
    return out


# ---- a number keeps its meaning ---------------------------------------------------------------------
# Words that say what the number next to them is (accent-free, lowercase; regex parts). "Highest" alone is
# not one: "the highest average" is an average.
AVERAGE_WORDS = {
    "en": (r"average\w*", r"mean"), "sl": (r"povprec\w*",), "hu": (r"atlag\w*",),
    "de": (r"durchschnitt\w*", r"mittelwert\w*"), "it": (r"medi[aoe]",), "fr": (r"moyenne\w*",),
    "tr": (r"ortalama\w*",), "el": (r"μεσ(?:ος|ου|ο|η|ης) (?:ορ|τιμ)\w*", r"μεσ(?:ος|ου|ο|η|ης)"),
    "ro": (r"medi(?:a|e|ei|i|ile|ilor)",),
}
MAXIMUM_WORDS = {
    "en": (r"max\w*", r"peak\w*", r"highest (?:hourly|single|reading|value|hour)\w*"),
    "sl": (r"maks\w*", r"konic\w*", r"najvisj\w* (?:urn|posamezn|vrednost|meritev)\w*"),
    "hu": (r"maxim\w*", r"csucsertek\w*", r"legmagasabb (?:orai|egyedi|ertek|meres)\w*"),
    "de": (r"maxim\w*", r"hochstwert\w*", r"spitzenwert\w*"),
    "it": (r"massim\w*", r"picco", r"picchi"), "fr": (r"maxim\w*", r"pic", r"pics", r"pointe"),
    "tr": (r"maksimum\w*", r"zirve degeri\w*", r"en yuksek (?:saatlik|tekil|deger|olcum)\w*"),
    "el": (r"μεγιστ\w*", r"τιμη αιχμης"), "ro": (r"maxim\w*", r"valoare\w* de varf"),
}
LABEL_REACH = 60  # characters: a label further from the number than this does not describe it


def _label_pattern(table: dict[str, tuple[str, ...]], language: str | None) -> re.Pattern:
    return re.compile(r"(?<!\w)(?:" + "|".join(_words(table, language)) + r")(?!\w)")


def _masked(sentence: str) -> str:
    """The sentence, accent-free, with dates, times and pollutant names blanked out (same length)."""
    text = _plain(sentence)
    for pattern in (LOCAL_YMD, LOCAL_DATE, DATE, TIME, NOISE, DAY_OF_MONTH):
        text = pattern.sub(lambda m: " " * len(m.group(0)), text)
    return text


def _labels(low: str, language: str | None) -> list[tuple[re.Match, str]]:
    average, maximum = _label_pattern(AVERAGE_WORDS, language), _label_pattern(MAXIMUM_WORDS, language)
    return [(m, "avg") for m in average.finditer(low)] + [(m, "max") for m in maximum.finditer(low)]


def _label_of(n: re.Match, numbers: list[re.Match], labels: list[tuple[re.Match, str]]) -> str | None:
    """'avg' or 'max': the nearest measure label that describes number n; None when no label does."""
    best = None
    for m, kind in labels:
        gap = n.start() - m.end() if m.end() <= n.start() else m.start() - n.end() if m.start() >= n.end() else -1
        lo, hi = (m.end(), n.start()) if m.end() <= n.start() else (n.end(), m.start())
        if gap < 0 or gap > LABEL_REACH or any(lo <= o.start() < hi for o in numbers if o is not n):
            continue  # overlapping, too far, or another number is closer to the label
        if best is None or gap < best[0]:
            best = (gap, kind)
    return best[1] if best else None


def mixed_up_numbers(answer: str, g: "Grounding", language: str | None) -> list[str]:
    """Numbers given as an average that the data has only as a maximum (or the other way round)."""
    out = []
    for sentence in _sentences(answer):
        text = _masked(sentence)
        low = text.lower()
        if len(low) != len(text):
            continue
        numbers = list(NUMBER.finditer(text))
        labels = _labels(low, language)
        for n in numbers:
            label = _label_of(n, numbers, labels)
            if label is None:
                continue
            for value in _readings(n.group(0)):
                kinds = g.kinds_of(value)
                if not kinds or "other" in kinds:
                    continue
                if label == "avg" and "avg" not in kinds or label == "max" and "max" not in kinds:
                    out.append(n.group(0))
                    break
    return list(dict.fromkeys(out))


# Right after a number: a concentration unit makes it a measurement; a word for what is counted makes it a
# count ("7 days", "7-day", "1 sensor", "7 gün", "8 Stunden"). Accent-free stems, every supported language.
UNIT_AFTER = re.compile(r"\s*(?:µg|μg|ug)\s*/", re.IGNORECASE)
COUNT_AFTER = re.compile(
    r"[\s-]*(?:day|hour|week|month|sensor|reading|station|time|counter|record"
    r"|dan|dni|dnev|ur[aei]?(?!\w)|ur |tedn|senzor|meritev|mesec|postaj"
    r"|nap|ora|het|szenzor|meres|honap|allomas"
    r"|tag|stund|woche|monat|messung|messstation"
    r"|giorn|or[ae](?!\w)|settiman|mes[ei](?!\w)|sensor|misur|stazion"
    r"|jour|heure|semaine|mois|capteur|mesure"
    r"|gun|saat|hafta|ay(?!\w)|olcum|istasyon"
    r"|ημερ|ωρ|εβδομ|μην|αισθητ|μετρησ|σταθμ"
    r"|zi(?:le)?(?!\w)|or[ae](?!\w)|saptaman|lun[ai]|senzor|masurat|statii)", re.IGNORECASE)


def stated_measurements(answer: str, language: str | None) -> set[float]:
    """Values the answer states as a measurement: followed by a concentration unit ('8 µg/m³'), or described
    by a measure label ('the average was 8') and not counting something ('the average over 7 days')."""
    out: set[float] = set()
    for sentence in _sentences(answer):
        plain, text = _plain(sentence), _masked(sentence)  # same length: the unit is read where NOISE blanked it
        low = text.lower()
        if len(low) != len(text):
            continue
        numbers = list(NUMBER.finditer(text))
        labels = _labels(low, language)
        for n in numbers:
            rest = plain[n.end():]
            if UNIT_AFTER.match(rest) or not COUNT_AFTER.match(rest) and _label_of(n, numbers, labels):
                out.update(_readings(n.group(0)))
    return out


def misattributed_numbers(answer: str, g: "Grounding", sensor_names: list[str]) -> list[tuple[str, str]]:
    """(sensor, value) for a value given to the wrong sensor.

    A value that belongs to a sensor named in the same sentence must stand next to that name: the nearest name
    before it or the nearest after it ("Rakičan averaged 31.4", "the 31.4 at Rakičan"). The first value after a
    name is that name's own, since the subject usually comes first ("Rakičan averaged 18.6, Center 18.6" gives
    Center's value to Rakičan); not when the name already has its own value just before it ("the 31.4 at
    Rakičan, against 18.6 at Center"). A sentence that names one sensor and gives it only other sensors' values
    is wrong too ("Center averaged 31.4")."""
    names = [n for n in dict.fromkeys(sensor_names) if n and len(fold(n)) >= 3]
    out = []
    for sentence in _sentences(answer):
        text = _masked(sentence)
        low = text.lower()
        if len(low) != len(text):
            continue
        spans: list[tuple[int, int, str]] = []
        for n in sorted(names, key=lambda n: -len(fold(n))):  # longest first: "MS Center" before "Center"
            for m in re.finditer(rf"(?<!\w){re.escape(fold(n))}(?!\w)", low):
                if not any(a < m.end() and m.start() < b for a, b, _ in spans):
                    spans.append((m.start(), m.end(), n))
        if not spans:
            continue
        spans.sort()
        for a, b, _ in spans:  # digits inside a sensor name are not values
            text = text[:a] + " " * (b - a) + text[b:]
        named = {n for _, _, n in spans}
        values = [(m, g.owners_of(v)) for m in NUMBER.finditer(text) for v in _readings(m.group(0))[:1]]
        measured = [(m, o) for m, o in values if o and None not in o]
        # Values of a sensor this sentence does not name have nothing to be compared with.
        relevant = [(m, o) for m, o in measured if o & named]
        preceding, following = [], []  # per name: the values between it and the name before / after it
        for i, (a, b, _) in enumerate(spans):
            start, end = spans[i - 1][1] if i else 0, spans[i + 1][0] if i + 1 < len(spans) else len(text)
            preceding.append([(m, o) for m, o in relevant if start <= m.start() and m.end() <= a])
            following.append([m for m, o in relevant if b <= m.start() and m.end() <= end])
        claimed: dict[int, str] = {}  # start of a value -> the name it must belong to
        for i, (_, _, name) in enumerate(spans):
            if not following[i] or preceding[i] and name in preceding[i][-1][1]:
                continue
            # When the next name has no value after it, "above the 18.6 at Center" reads just as well.
            if i + 1 == len(spans) or following[i + 1]:
                claimed[following[i][0].start()] = name
        for m, owners in relevant:
            before = [n for a, b, n in spans if b <= m.start()]
            after = [n for a, b, n in spans if a >= m.end()]
            beside = {x for x in (before[-1] if before else None, after[0] if after else None) if x}
            if m.start() in claimed:
                beside = {claimed[m.start()]}
            if not owners & beside:
                out.append((next(iter(beside)) if beside else spans[0][2], m.group(0)))
                break
        else:
            if len(named) == 1 and measured and all(not o & named for _, o in measured):
                out.append((spans[0][2], measured[0][0].group(0)))
    return out


def requested_pollutants(question: str) -> set[str]:
    q = _plain(question)  # case is kept: see POLLUTANT_PATTERNS
    return {key for key, pattern in POLLUTANT_PATTERNS.items() if re.search(pattern, q, re.IGNORECASE)}


def used_pollutants(tool_calls: list[dict[str, Any]]) -> set[str]:
    used = set()
    for call in tool_calls:
        if call.get("tool") == "get_air_quality_standards":
            continue  # a reference lookup does not satisfy a request to analyse measurements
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
    if re.search(r'"(name|parameters|arguments)"\s*:', answer) or re.search(r"\b(compare_sensors|summarize_air_quality|find_sensors|check_traffic|compare_districts"
                                                                           r"|check_data_quality|summarize_traffic|describe_places|air_overview|describe_data|get_air_quality_standards|ask_user)\b", answer):
        problems.append(Problem("tool_as_text", "You wrote a tool call as text. Call the tool instead, then answer in plain words."))

    # 1. numbers must come from the data or the question
    text = _iso_dates(LIST_MARKER.sub(" ", answer))
    for m in DATE.finditer(text):
        if m.group(0) not in g.dates:
            problems.append(Problem("date", f"The date {m.group(0)} does not appear in the tool results or the question.",
                                    m.group(0)))
    text = _drop_day_months(text, g.dates, language)
    text = join_thousands(NOISE.sub(" ", TIME.sub(" ", DATE.sub(" ", text))))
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

    # 1a. a failed data request: numbers that only an earlier turn's data holds are not this answer's
    if g.request_failed:
        stated = stated_measurements(answer, language)
        stale = [m.group(0) for m in NUMBER.finditer(text)
                 if not any(g.is_fresh(v) for v in _readings(m.group(0)))
                 and any(g.is_earlier_measurement(v, v in stated) for v in _readings(m.group(0)))]
        if stale:
            listed = ", ".join(dict.fromkeys(stale))
            problems.append(Problem("stale_numbers",
                "The data request for this question failed, so there are no new figures. These numbers come from an"
                " earlier answer, not from this question's data: " + listed + ". Do not give them as the answer;"
                " say that the data could not be read.", listed))

    # 1b. an average must not be given as a maximum, nor the other way round
    if mixed := mixed_up_numbers(answer, g, language):
        listed = ", ".join(mixed)
        problems.append(Problem("measure",
            "These numbers are given as the wrong measure: " + listed + ". In the tool results each is a period"
            " average or a highest (maximum) value, not the other. Use period_average for the average and"
            " highest_hourly for the maximum.", listed))

    # 1c. a value must belong to the sensor it is given for
    sensor_names = [row.get("sensor_name") for r in g.current_results if isinstance(r, dict)
                    for row in _ranking_rows(r) if isinstance(row, dict)]
    sensor_names += [r["sensor"].get("name") for r in g.current_results
                     if isinstance(r, dict) and isinstance(r.get("sensor"), dict)]
    for name, value in misattributed_numbers(answer, g, [n for n in sensor_names if isinstance(n, str)])[:1]:
        problems.append(Problem("sensor_value",
            f"The value {value} is given for {name}, but in the tool results it belongs to another sensor."
            f" Give {name} its own values.", f"{name}: {value}"))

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

    # 3a. a read that stopped early must be admitted: a sentence saying only part of the data could be read,
    #     or the record counts. "Too few readings" is about the sensors, not the read, and does not count.
    if any(isinstance(r, dict) and r.get("data_read_incomplete") for r in g.current_results):
        counts = {v for r in g.current_results if isinstance(r, dict) and r.get("data_read_incomplete")
                  for f in (r.get("facts") or []) if f.startswith("WARNING:")
                  for m in NUMBER.finditer(f) for v in _readings(m.group(0))}
        answer_numbers = {v for m in NUMBER.finditer(text) for v in _readings(m.group(0))}
        partly, read = _words(PARTLY_WORDS, language), _words(READ_WORDS, language)
        admitted = any(any(w in s for w in partly) and any(w in s for w in read)
                       for s in map(_spaced, _sentences(answer)))
        if not (admitted or counts & answer_numbers):
            problems.append(Problem("partial_read",
                "Only part of the measurement data could be read (see the WARNING fact). Say so before anything "
                "else, in those words: that a sensor has few readings is not the same thing. Do not present counts "
                "of days over a limit as certain."))

    # 3b. a listed ranking must keep the computed order
    for r in g.current_results:
        if not isinstance(r, dict) or not _ranking_rows(r):
            continue
        order = [row.get("sensor_name") or row.get("sensor_id") for row in _ranking_rows(r)]
        if r.get("rows_shown"):  # a shortened ranking ends with the lowest sensor, which answers often name early
            order = order[:-1]
        found = sorted((answer.find(n), n) for n in order if n and answer.find(n) >= 0)
        mentioned = [n for _, n in found]
        if len(mentioned) >= 3 and mentioned != [n for n in order if n in mentioned]:
            listed = "; ".join(f"{i}. {n}" for i, n in enumerate(order, 1))
            problems.append(Problem("order",
                "The sensors are listed in the wrong order. The ranking "
                + ("by the single highest hourly value" if r.get("ranked_by") == "highest_hourly" else "by period average")
                + " is: " + listed + ". Keep this order.", listed))

    # 3c. ...and a complete comparison must not be called incomplete. Not after a partial read: then
    #     "incomplete" is true of the data, and 3a asks for it.
    rankings = [r for r in g.current_results if isinstance(r, dict) and "comparison_is_complete" in r]
    partial = any(isinstance(r, dict) and r.get("data_read_incomplete") for r in g.current_results)
    claims = _words(CLAIMS_INCOMPLETE, language or "en")
    if rankings and not partial and all(r["comparison_is_complete"] for r in rankings) and any(w in spaced for w in claims):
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

    # District rankings have no district-wide daily checks: each limit result belongs to a sensor.
    district_checks = [row for r in g.current_results if isinstance(r, dict)
                       for row in r.get("limit_checks_by_sensor", [])]
    if district_checks:
        names = [fold(row["sensor_name"]) for row in district_checks]
        for sentence in _sentences(answer):
            spaced_sentence = _spaced(sentence)
            if (any(w in spaced_sentence for w in _words(LIMIT_WORDS, language))
                    and any(w in spaced_sentence for w in _words(RESULT_WORDS, language))
                    and not any(name in fold(sentence) for name in names)):
                problems.append(Problem("district_limit_sensor",
                    "District limit results are computed per sensor, not for a whole district. "
                    "Name the sensor in the same sentence and use its limit_checks_by_sensor result."))
                break

    # 3h. traffic data that ends before the air data: the answer must say until when it goes
    for ends in sorted(_traffic_ends(g.current_results)):
        if not mentions_date(answer, ends):
            problems.append(Problem("traffic_ends",
                f"Traffic counts exist only up to {ends}. Say that in the answer, with that date.", ends))

    # 3g. after a partial read no limit result is settled, in either direction
    if unconfirmed := _unconfirmed_limits(g.current_results):
        for claim in settled_limit_claims(answer, unconfirmed, language)[:1]:
            problems.append(Problem("settled_limit",
                "Only part of the data was read, so no limit result is certain (limit_verdicts, certain=false). "
                f"This sentence states one as settled: '{claim[:160]}'. In every sentence that gives a limit result, "
                "say that it holds only for the records that were read.", claim[:80]))

    # 3f. traffic: no cause may be claimed unless the verdict says traffic may have contributed
    verdicts = _traffic_verdicts(g.current_results)
    for claim in unsupported_cause_claims(answer, verdicts, language)[:1]:
        problems.append(Problem("traffic_cause",
            f"The traffic check does not show that traffic caused the pollution (verdict: {', '.join(sorted(verdicts))}). "
            f"Do not say or imply it did ('{claim[:80]}'). Report the verdict and the numbers.", claim[:80]))

    # 4. the PM2.5 daily limit of 25 is a 2030 limit
    daily = any(w in spaced for w in DAILY_WORDS)
    # "25 November" is a day, not the limit; "25 µg" is always the limit
    limit = LIMIT_25.search(answer) or re.search(r"(?<![\d.,])25(?![\d.,]*\d)", DAY_OF_MONTH.sub(" ", _plain(text)))
    reference_pollutants = {p for call in tool_calls if call.get("tool") == "get_air_quality_standards"
                            for p in call.get("args", {}).get("pollutants", [])}
    if "pm25" in (used_pollutants(tool_calls) | reference_pollutants) and daily and limit and "2030" not in answer:
        problems.append(Problem("pm25_2030",
            "For PM2.5 the 25 µg/m³ daily limit only applies from 2030; no daily PM2.5 limit is in force now."
            " Say that explicitly."))
    return problems
