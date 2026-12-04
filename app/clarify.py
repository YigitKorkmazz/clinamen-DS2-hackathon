"""Clarifying questions: what a request still needs before any analysis runs.

The agent decides when to ask and may word the question; this module owns
everything that has to be exact:

- the request frame: what the user has explicitly said (period, ranking measure,
  pollutant, sensor), read from their words or from the options they picked;
- which details a request needs, so the analysis tools can refuse to run
  while one is missing (see tools.py);
- the fixed catalogue of what can be asked: slot names, stable option ids,
  default labels, and only options the system can actually serve;
- checking a question the agent wants to ask (it must be needed, not already
  answered, and use known options), separately from the answer checks;
- turning a reply (a clicked option, a date range, or typed text) into frame
  values. All date arithmetic happens here, in Python.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from app.answer_check import requested_pollutants
from app.repository import POLLUTANTS, Sensor, fold
from app.evidence_text import pollutant_name
from app.timeutil import cet_date
from app.localization import Language, PeriodProblem, ReplyText, labels, ui_text

Slot = Literal["period", "metric", "pollutant", "sensor"]
Metric = Literal["period_average", "highest_hourly"]
SLOTS: tuple[str, ...] = ("period", "pollutant", "sensor", "metric")  # also the order used when the backend must ask itself
OTHER = "other"
MAX_PERIOD_DAYS = 62
MAX_SENSOR_OPTIONS = 8

POLLUTANT_LABELS = {"pm10": "PM10", "pm25": "PM2.5", "no2": "NO₂ (nitrogen dioxide)", "o3": "O₃ (ozone)", "pm1": "PM1"}


def pollutant_label(key: str, language: str = "en") -> str:
    """The pollutant as shown to the user: the code, with its name in the user's language."""
    if language == "en" or key not in POLLUTANT_LABELS:
        return POLLUTANT_LABELS.get(key, key)
    return pollutant_name(language, key, POLLUTANT_LABELS[key]).replace("NO2", "NO₂").replace("O3", "O₃")


METRIC_LABELS = {
    "period_average": "Average over the period",
    "highest_hourly": "Single highest hourly reading",
}
METRIC_DESCRIPTIONS = {
    "period_average": "ranked by the average over the whole period",
    "highest_hourly": "ranked by the single highest hourly reading at each sensor",
}
DEFAULT_QUESTIONS = {
    "period": "Which period should I look at?",
    "metric": "Should “highest” mean the average over the period or the single highest reading?",
    "pollutant": "Which pollutant do you mean?",
    "sensor": "Which sensor do you mean?",
}
SLOT_NAMES = {"period": "period", "metric": "ranking measure", "pollutant": "pollutant", "sensor": "sensor"}

# ---- reading the user's words -------------------------------------------------------------

_WEEK = r"(?:week|7\s+days|seven\s+days)"
LATEST_WEEK = re.compile(rf"\b(?:most\s+recent|latest|last|past|this|current)\s+{_WEEK}\b")
WEEK_BEFORE = re.compile(rf"\b{_WEEK}\s+before(?:\s+(?:that|it|last))?\b|\b(?:previous|prior|preceding)\s+{_WEEK}\b")
WEEKS_AGO = re.compile(r"\b(\d|one|two|three|four|five|six)\s+weeks?\s+(?:ago|before|earlier|back)\b")
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(?:,?\s+(\d{4}))?"
DAY_RANGE_MONTH = re.compile(rf"\b{_DAY}\s*(?:-|–|to|until)\s*{_DAY}\s+(?:of\s+)?{_MON}{_YEAR}")
MONTH_DAY_RANGE = re.compile(rf"\b{_MON}\s+{_DAY}\s*(?:-|–|to|until)\s*{_DAY}\b{_YEAR}")
DAY_MONTH = re.compile(rf"\b{_DAY}\s+(?:of\s+)?{_MON}{_YEAR}")
MONTH_DAY = re.compile(rf"\b{_MON}\s+{_DAY}\b{_YEAR}")
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

MEAN_WORDS = re.compile(r"\b(?:average|averages|averaged|mean|avg|overall)\b")
PEAK_WORDS = re.compile(
    r"\b(?:single|peak|peaks|maximum|max|spike|spikes|"
    r"highest\s+(?:single\s+|one\s+|hourly\s+)?(?:reading|readings|value|measurement|hour|hourly))\b"
)
RANK_WORDS = re.compile(
    r"\b(?:highest|lowest|worst|best|most(?!\s+recent)|least|top|rank\w*|cleanest|dirtiest|polluted|higher|lower|maximum|minimum)\b"
)
INVENTORY = re.compile(
    r"\b(?:which|what|list|show)\b[^?]*\bsensors\b[^?]*\b(?:are\s+there|exist|available|do\s+you\s+have|there\s+are)\b"
    r"|^\s*(?:list|show)\s+(?:me\s+)?(?:all\s+)?(?:the\s+)?(?:air\s+quality\s+)?sensors\b"
)
COMPARE = re.compile(
    r"\b(?:compar\w*|rank\w*|which\s+(?:sensor|sensors|place|station|area|location|district|neighbou?rhood)|where|across"
    r"|districts|all\s+(?:the\s+)?sensors"
    r"|each\s+sensor|every\s+sensor)\b"
)
FOLLOW_UP = re.compile(
    r"^\s*(?:and|what\s+about|how\s+about|same|also|then|ok|okay)\b"
    r"|\b(?:same|before\s+that|after\s+that|instead|that\s+week|that\s+period|those)\b"
    r"|\b(?:was|is)\s+(?:it|that)\s+(?:\w+\s+)?(?:the\s+)?traffic\b"
)
NEW_REQUEST_START = re.compile(
    r"^\s*(?:which|what|where|when|how|is|was|are|were|compare|show|list|give|tell|can|could|do|does|did|summari[sz]e)\b"
)


def _number_word(token: str) -> int:
    return int(token) if token.isdigit() else NUMBER_WORDS[token]


def _make_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_dates(text: str, default_year: int) -> list[date]:
    """Dates written in the text, in the order written (ISO, '8 November', 'Nov 8-14' ...)."""
    found: list[tuple[int, date]] = []
    taken: list[tuple[int, int]] = []

    def add(pos: int, end: int, d: date | None) -> None:
        if d and not any(a <= pos < b for a, b in taken):
            found.append((pos, d))

    for m in ISO_DATE.finditer(text):
        add(m.start(), m.end(), _make_date(int(m[1]), int(m[2]), int(m[3])))
        taken.append(m.span())
    for m in DAY_RANGE_MONTH.finditer(text):
        if any(a <= m.start() < b for a, b in taken):
            continue
        year, month = int(m[4]) if m[4] else default_year, MONTHS[m[3][:3]]
        add(m.start(), m.end(), _make_date(year, month, int(m[1])))
        add(m.start() + 1, m.end(), _make_date(year, month, int(m[2])))
        taken.append(m.span())
    for m in MONTH_DAY_RANGE.finditer(text):
        if any(a <= m.start() < b for a, b in taken):
            continue
        year, month = int(m[4]) if m[4] else default_year, MONTHS[m[1][:3]]
        add(m.start(), m.end(), _make_date(year, month, int(m[2])))
        add(m.start() + 1, m.end(), _make_date(year, month, int(m[3])))
        taken.append(m.span())
    for pattern, day_group, month_group in ((DAY_MONTH, 1, 2), (MONTH_DAY, 2, 1)):
        for m in pattern.finditer(text):
            if any(a <= m.start() < b for a, b in taken):
                continue
            year = int(m[3]) if m[3] else default_year
            add(m.start(), m.end(), _make_date(year, MONTHS[m[month_group][:3]], int(m[day_group])))
            taken.append(m.span())
    return [d for _, d in sorted(found, key=lambda p: p[0])]


def parse_metric(text: str) -> Metric | None:
    t = fold(text)
    mean, peak = bool(MEAN_WORDS.search(t)), bool(PEAK_WORDS.search(t))
    if mean == peak:  # neither, or both (unclear)
        return None
    return "period_average" if mean else "highest_hourly"


TOWN = "murska sobota"  # the town itself names no single sensor
STATION_PREFIX = "ms "  # "MS Cankarjeva" is the station on Cankarjeva


def match_sensors(text: str, sensors: list[Sensor]) -> list[str]:
    """Sensors named in the text by id, name, area or the descriptive part of the name."""
    t = fold(text).replace("centre", "center")
    found: list[tuple[str, int, int]] = []  # sensor id, where its id or name stands in the text
    for s in sensors:
        name = fold(s.name)
        names = [name, name.removeprefix(STATION_PREFIX)]
        if s.area:
            names.append(fold(s.area))
        if " - " in s.name:
            names.append(fold(s.name.split(" - ", 1)[1]))
        keys = {fold(s.id)} | ({k for k in names if len(k) >= 4} - {TOWN})
        for k in {k.replace("centre", "center") for k in keys}:
            found += [(s.id, *m.span()) for m in re.finditer(rf"(?<!\w){re.escape(k)}(?!\w)", t)]
    # "MS Rakičan" is one station, not also everything called Rakičan: a longer name wins over one inside it
    kept = {sid for sid, a, b in found
            if not any(other != sid and x <= a and b <= y and y - x > b - a for other, x, y in found)}
    return [s.id for s in sensors if s.id in kept]


def reads_as_new_request(text: str) -> bool:
    """A full question typed while a clarifying question is open (rather than an answer to it)."""
    t = fold(text.strip())
    return len(t.split()) >= 5 and (t.endswith("?") or bool(NEW_REQUEST_START.match(t)))


def is_follow_up(text: str) -> bool:
    t = fold(text.strip())
    return bool(FOLLOW_UP.search(t)) or len(t.split()) <= 3


# ---- the data the questions are about ---------------------------------------------------------


@dataclass
class DataScope:
    """Sensor list and data coverage: the only data read while preparing a question."""

    sensors: list[Sensor]
    first: date | None
    last: date | None  # newest reading (the data can be historical)
    latest_week: tuple[date, date] | None  # the most recent 7 days with data

    @classmethod
    def load(cls, repo) -> "DataScope":
        sensors, _ = repo.sensors()
        first, last, _ = repo.time_range()
        latest_week = None
        if last:
            start, end, _ = repo.default_window()
            latest_week = (cet_date(start), cet_date(end))
        return cls(sensors, cet_date(first) if first else None, cet_date(last) if last else None, latest_week)

    def week(self, weeks_back: int) -> tuple[date, date] | None:
        if not self.latest_week:
            return None
        shift = timedelta(days=7 * weeks_back)
        return self.latest_week[0] - shift, self.latest_week[1] - shift

    def default_year(self) -> int:
        return (self.last or date.today()).year

    def sensor(self, sensor_id: str) -> Sensor | None:
        return next((s for s in self.sensors if s.id == sensor_id), None)

    def measured(self, sensor_ids: list[str] | None = None) -> list[str]:
        """Pollutants measured by the given sensors (or by any sensor), in a fixed order."""
        chosen = [s for s in self.sensors if not sensor_ids or s.id in sensor_ids]
        if any(not s.pollutants for s in chosen):  # unknown: do not hide any option
            return list(POLLUTANTS)
        return [p for p in POLLUTANTS if any(p in s.pollutants for s in chosen)]


# ---- the frame: what the user has explicitly said --------------------------------------------


class Period(BaseModel):
    weeks_back: int | None = None  # 0 = the most recent 7 days with data
    start: date | None = None
    end: date | None = None

    def dates(self, scope: DataScope | None) -> tuple[date, date] | None:
        if self.weeks_back is not None:
            return scope.week(self.weeks_back) if scope else None
        return (self.start, self.end) if self.start and self.end else None

    def describe(self, scope: DataScope | None, language: str = "en") -> str:
        span = self.dates(scope)
        dates = (f" ({span[0]} to {span[1]})" if language == "en" else f" ({span[0]} – {span[1]})") if span else ""
        if language != "en":
            if self.weeks_back in (0, 1):
                return labels(language)["latest_week" if self.weeks_back == 0 else "previous_week"] + dates
            if span:
                return f"{span[0]} → {span[1]}"
            if self.weeks_back is not None:
                return ui_text(language, "weeks_ago", weeks=str(self.weeks_back))
            return f"{self.start} → {self.end}"
        if self.weeks_back == 0:
            return "the most recent 7 days with data" + dates
        if self.weeks_back == 1:
            return "the 7 days before the most recent 7 days with data" + dates
        if self.weeks_back is not None:
            return f"the 7-day week {self.weeks_back} weeks before the most recent 7 days with data" + dates
        return f"{self.start} to {self.end}"

    def preceding(self) -> "Period":
        """The period of the same length directly before this one ('the week before that')."""
        if self.weeks_back is not None:
            return Period(weeks_back=self.weeks_back + 1)
        length = self.end - self.start + timedelta(days=1)
        return Period(start=self.start - length, end=self.end - length)

    def tool_args(self) -> dict:
        if self.weeks_back is not None:
            return {"weeks_before_latest": self.weeks_back}
        return {"start_date": self.start.isoformat(), "end_date": self.end.isoformat()}


def parse_period(text: str, scope: DataScope | None, base: Period | None = None) -> Period | None:
    """A period written in the text. 'The week before (that)' counts back from `base` when there is one."""
    t = fold(text)
    dates = parse_dates(t, scope.default_year() if scope else date.today().year)
    if dates:
        return Period(start=dates[0], end=dates[-1] if len(dates) > 1 else dates[0])
    if m := WEEKS_AGO.search(t):
        return Period(weeks_back=_number_word(m[1]))
    if WEEK_BEFORE.search(t):
        if base and (base.weeks_back is not None or (base.start and base.end)):
            return base.preceding()
        return Period(weeks_back=1)
    if LATEST_WEEK.search(t):
        return Period(weeks_back=0)
    return None


def period_problem(period: Period, scope: DataScope | None) -> PeriodProblem | None:
    """Why a period cannot be analysed, in words for the user (None if it can)."""
    covers = {"first": scope.first, "last": scope.last} if scope else {}
    if period.weeks_back is not None:
        if period.weeks_back < 0 or period.weeks_back > 52:
            return PeriodProblem("week_range", "Please choose a week within the last year of data.")
        span = period.dates(scope)
        if span and scope and scope.first and span[1] < scope.first:
            return PeriodProblem("too_far_back",
                                 f"There are no readings that far back: the data covers {scope.first} to {scope.last}.", **covers)
        return None
    if not period.start or not period.end:
        return PeriodProblem("both_dates", "Please give both a start date and an end date.")
    if period.end < period.start:
        return PeriodProblem("reversed",
                             f"The end date ({period.end}) is before the start date ({period.start}). Please choose the dates again.",
                             start=period.start, end=period.end)
    days = (period.end - period.start).days + 1
    if days > MAX_PERIOD_DAYS:
        return PeriodProblem("too_long",
                             f"That range has {days} days; I can analyse at most {MAX_PERIOD_DAYS} days at a time. "
                             "Please choose a shorter range.", days=days, max=MAX_PERIOD_DAYS)
    if scope and scope.first and scope.last and (period.end < scope.first or period.start > scope.last):
        return PeriodProblem("outside",
                             f"There are no readings in that range: the data covers {scope.first} to {scope.last}.", **covers)
    return None


Intent = Literal["inventory", "compare", "single", "quality", "traffic", "places", "overview", "about_data", "standards"]
NO_DETAILS = ("inventory", "places", "about_data", "standards")  # answered without a period, pollutant or sensor


class Frame(BaseModel):
    """The user's request and the details they have explicitly given."""

    question: str
    intent: Intent = "single"
    ranks_sensors: bool = False  # "highest/lowest/worst..." about sensors: needs a ranking measure
    period: Period | None = None
    metric: Metric | None = None
    pollutants: list[str] = Field(default_factory=list)
    sensors: list[str] = Field(default_factory=list)
    discussed: list[str] = Field(default_factory=list)  # the sensor an answer put first, if none was chosen
    free_text: dict[str, str] = Field(default_factory=dict)  # unresolved legacy replies; never waive a gate
    language: Language = "en"
    clarification_note: str | None = None
    answers: list[str] = Field(default_factory=list)  # how each clarifying question was answered
    assumed: list[str] = Field(default_factory=list)  # details the backend filled in (and the answer must say so)

    @classmethod
    def from_text(cls, text: str, scope: DataScope | None, base: "Frame | None" = None) -> "Frame":
        """Legacy English convenience parser, retained for direct callers and fixtures.
        The live API uses interpretation.interpret_request for every typed message."""
        t = fold(text)
        if INVENTORY.search(t):
            return cls(question=text, intent="inventory")
        if base and base.intent != "inventory":
            frame = base.model_copy(deep=True)
            frame.question, frame.free_text, frame.answers = text, {}, []
        else:
            base, frame = None, cls(question=text)
        if COMPARE.search(t):
            if frame.intent != "compare":
                frame.sensors = []
            frame.intent = "compare"
            frame.ranks_sensors = bool(RANK_WORDS.search(t)) or (base is not None and frame.ranks_sensors)
        elif scope and match_sensors(text, scope.sensors):
            frame.intent = "single"
        # otherwise a follow-up keeps the earlier intent and a new request stays "single"
        frame.read(text, scope)
        return frame

    def left_to_agent(self, slot: str) -> bool:
        # A language or unresolved free-text answer can never bypass a required field.
        return False

    def read(self, text: str, scope: DataScope | None) -> list[str]:
        """Fill (or change) every detail the text states explicitly; return the slots it set."""
        found = []
        if period := parse_period(text, scope, self.period):
            self.period = period
            found.append("period")
        if metric := parse_metric(text):
            self.metric = metric
            found.append("metric")
        if pollutants := sorted(requested_pollutants(text)):
            self.pollutants = pollutants
            found.append("pollutant")
        if scope and (sensors := match_sensors(text, scope.sensors)):
            self.sensors = sensors
            found.append("sensor")
        for slot in found:
            self.free_text.pop(slot, None)
        return found

    def has(self, slot: str) -> bool:
        return bool(
            {"period": self.period, "metric": self.metric, "pollutant": self.pollutants, "sensor": self.sensors}[slot]
        )

    def required(self) -> list[str]:
        if self.intent in NO_DETAILS:
            return []
        if self.intent in ("quality", "traffic", "overview"):  # an overview has defaults for the rest
            return ["period"]
        needed = ["period", "pollutant"]
        if self.intent == "single":
            needed.append("sensor")
        if self.intent == "compare" and self.ranks_sensors:
            needed.append("metric")
        return needed

    def missing(self) -> list[str]:
        """Required details the user has neither given nor answered in their own words."""
        return [s for s in SLOTS if s in self.required() and not self.has(s) and not self.left_to_agent(s)]

    def prompt(self, scope: DataScope | None, for_check: bool = False) -> str:
        """The request as the model sees it: the user's words plus the settled details.
        for_check: the text the answer checks treat as the question, where only dates the
        user chose count as requested dates (a week's dates are computed, not asked for)."""
        lines = [self.question]
        # State it, do not command it: Azure's prompt shield reads an order added to the user's
        # own message as a jailbreak attempt. The rule that goes with it is in the instructions.
        lines.append(f"Response language: {self.language}")
        settled = []
        if self.period:
            assumed = " (ASSUMED: the user gave no period; say in one short sentence that you used this one)" if "period" in self.assumed else ""
            settled.append(f"Period{assumed}: {self.period.describe(None if for_check else scope)}")
        if self.pollutants:
            settled.append("Pollutant: " + ", ".join(POLLUTANT_LABELS[p] for p in self.pollutants))
        if self.sensors:
            names = [f"{sid} ({scope.sensor(sid).name})" if scope and scope.sensor(sid) else sid for sid in self.sensors]
            settled.append("Sensor: " + ", ".join(names))
        if self.metric and self.intent == "compare":  # a ranking measure only matters when sensors are ranked
            settled.append(f"Ranking measure: {METRIC_DESCRIPTIONS[self.metric]}")
        if self.intent in ("overview", "about_data"):
            settled.append("Kind of request: " + ("general overview of the air" if self.intent == "overview"
                                                  else "a question about the data itself"))
        if self.intent == "standards":
            settled.append("Kind of request: official air quality standards and reference sources; no sensor analysis")
        if settled:
            lines += ["", "Details the user has settled (use exactly these, do not ask about them again):"]
            lines += [f"- {s}" for s in settled]
        for slot, text in self.free_text.items():
            lines += ["", f'Unresolved {SLOT_NAMES[slot]} reply: "{text}". Ask again; never choose it yourself.']
        if not for_check and (missing := self.missing()):
            slot = missing[0]
            lines += ["", f"Still missing: {', '.join(SLOT_NAMES[s] for s in missing)}. Do not choose for the user: "
                      f'call ask_user with slot "{slot}" now, before any analysis.']
        return "\n".join(lines)

    def settled_summary(self, scope: DataScope | None) -> dict[str, str]:
        out = {}
        if self.period:
            out["period"] = self.period.describe(scope, self.language) + (
                " " + ui_text(self.language, "assumed") if "period" in self.assumed else "")
        if self.metric and self.intent == "compare":
            out["metric"] = labels(self.language)[self.metric]
        if self.pollutants:
            out["pollutant"] = ", ".join(pollutant_label(p, self.language) for p in self.pollutants)
        if self.sensors:
            out["sensor"] = ", ".join(self.sensors)
        return out


# ---- the questions -------------------------------------------------------------------------------


class ClarificationOption(BaseModel):
    id: str
    label: str
    input: Literal["none", "date_range", "text"] = "none"


class Clarification(BaseModel):
    """A structured question for the user; the UI shows the options as buttons."""

    id: str
    slot: Slot
    question: str
    options: list[ClarificationOption]
    allow_free_text: bool = True
    free_text_option: str = OTHER
    date_min: date | None = None
    date_max: date | None = None
    note: str | None = None  # why the question is asked again (e.g. reversed dates)
    language: Language = "en"
    ui: dict[str, str] = Field(default_factory=dict)


def catalogue(slot: str, frame: Frame, scope: DataScope | None) -> list[ClarificationOption]:
    """Every option the system can serve for a slot, with stable ids. 'Other' always comes last."""
    opts: list[ClarificationOption] = []
    text = labels(frame.language)
    if slot == "period":
        latest, before = (scope.week(0), scope.week(1)) if scope else (None, None)
        joiner = " to " if frame.language == "en" else " – "
        span = lambda w: f" ({w[0]}{joiner}{w[1]})" if w else ""
        opts.append(ClarificationOption(id="latest_week", label=text["latest_week"] + span(latest)))
        if not (scope and scope.first and before and before[1] < scope.first):
            opts.append(ClarificationOption(id="previous_week", label=text["previous_week"] + span(before)))
        opts.append(ClarificationOption(id="date_range", label=text["date_range"], input="date_range"))
    elif slot == "metric":
        opts += [ClarificationOption(id=k, label=text[k]) for k in METRIC_LABELS]
    elif slot == "pollutant":
        measured = scope.measured(frame.sensors or None) if scope else list(POLLUTANTS)
        opts += [ClarificationOption(id=p, label=pollutant_label(p, frame.language)) for p in measured]
    elif slot == "sensor" and scope:
        usable = [s for s in scope.sensors if not frame.pollutants or not s.pollutants
                  or all(p in s.pollutants for p in frame.pollutants)]
        opts += [ClarificationOption(id=s.id, label=s.name) for s in usable[:MAX_SENSOR_OPTIONS]]
    opts.append(ClarificationOption(id=OTHER, label=text["other"], input="text"))
    return opts


def askable(slot: str, frame: Frame, refused: set[str]) -> str | None:
    """Why the agent may NOT ask about this slot (None if it may)."""
    if slot not in SLOTS:
        return f"Unknown slot '{slot}'. Use one of: {', '.join(SLOTS)}."
    if frame.has(slot):
        return f"The user already settled the {SLOT_NAMES[slot]}. Do not ask again; continue with the analysis."
    if frame.intent == "inventory":
        return "Nothing needs clarifying for this request. Answer it (find_sensors lists the sensors)."
    if frame.intent == "places" and slot not in refused:
        return "Nothing needs clarifying for this request. Answer it (describe_places lists the places)."
    if frame.intent == "about_data" and slot not in refused:
        return "Nothing needs clarifying for this request. Answer it with describe_data."
    if frame.left_to_agent(slot):
        return None  # follow-up on an unclear free-text answer, or a request only the agent can read
    if slot not in frame.required() and slot not in refused:
        if frame.intent == "inventory":
            return "Nothing needs clarifying for this request. Answer it (find_sensors lists the sensors)."
        return f"The {SLOT_NAMES[slot]} is not needed for this request. Ask only about: " + (
            ", ".join(frame.missing()) or "nothing - continue with the analysis") + "."
    return None


DIGITS = re.compile(r"\d+")


def build_clarification(
    slot: str,
    frame: Frame,
    scope: DataScope | None,
    refused: set[str] | None = None,
    question: str | None = None,
    option_ids: list[str] | None = None,
    option_labels: dict[str, str] | None = None,
    note: str | None = None,
) -> Clarification:
    """Validate the agent's question and turn it into a Clarification. Raises ValueError with
    every problem, written for the model, so it can try again."""
    problems = []
    if reason := askable(slot, frame, refused or set()):
        raise ValueError(reason)
    options = catalogue(slot, frame, scope)
    valid = {o.id for o in options}
    if option_ids:  # the agent may narrow the options; ids it invents are dropped, never shown
        keep = {str(i) for i in option_ids if str(i) in valid} | {OTHER}
        chosen = [o for o in options if o.id in keep]
        if sum(o.id != OTHER for o in chosen) >= min(2, len(options) - 1):
            options = chosen
    allowed_digits = {d for o in options for d in DIGITS.findall(o.label)}
    if scope and scope.first and scope.last:
        allowed_digits |= set(DIGITS.findall(f"{scope.first} {scope.last}"))
    if option_labels:
        for oid, label in option_labels.items():
            target = next((o for o in options if o.id == oid), None)
            if target is None:
                continue
            label = str(label).strip()
            # a translated label may not add numbers (dates, results); otherwise the default stays
            if 0 < len(label) <= 80 and not set(DIGITS.findall(label)) - set(DIGITS.findall(target.label)):
                span = re.search(r"\(\d{4}-\d{2}-\d{2} to \d{4}-\d{2}-\d{2}\)", target.label)
                if span and not DIGITS.search(label):  # keep the dates Python computed for the week
                    label = f"{label} {span.group(0)}"
                target.label = label
    text = (question or "").strip() or labels(frame.language)[slot]
    if len(text) > 200:
        problems.append("The question is too long. Ask one short question.")
    if text.count("?") > 1:
        problems.append("Ask only one question at a time.")
    if stray := set(DIGITS.findall(text)) - allowed_digits:
        problems.append(
            f"The question contains numbers that are not in the options ({', '.join(sorted(stray))}). "
            "Do not put results or invented dates in a question."
        )
    if problems:
        raise ValueError(" ".join(problems))
    return Clarification(
        id=uuid.uuid4().hex,
        slot=slot,
        question=text,
        options=options,
        date_min=scope.first if scope and slot == "period" else None,
        date_max=scope.last if scope and slot == "period" else None,
        note=note,
        language=frame.language,
        ui=labels(frame.language),
    )


def backend_question(frame: Frame, scope: DataScope | None, refused: set[str] | None = None, note: str | None = None,
                     slot: str | None = None) -> Clarification | None:
    """The question the backend asks itself when the model could not (or for a period problem)."""
    slot = slot or next((s for s in SLOTS if s in (frame.missing() + sorted(refused or set())) and not frame.has(s)), None)
    if slot is None:
        return None
    return build_clarification(slot, frame, scope, refused, note=note)


# ---- replies --------------------------------------------------------------------------------------


@dataclass
class Pending:
    clarification: Clarification
    frame: Frame


class ReplyProblem(Exception):
    """A reply that cannot be used as given; the message is for the user. Pass a ReplyText or
    PeriodProblem so it can be shown in the user's language (see localization.reply_note)."""


def apply_option(pending: Pending, option_id: str, scope: DataScope | None, text: str | None = None,
                 start_date: str | None = None, end_date: str | None = None) -> tuple[Frame, str]:
    """A clicked option -> the updated frame, and how to show the user's choice in the chat."""
    clar, frame = pending.clarification, pending.frame.model_copy(deep=True)
    option = next((o for o in clar.options if o.id == option_id), None)
    if option is None:
        raise ReplyProblem(ReplyText("wrong_option", "That option does not belong to this question."))
    if option.id == OTHER:
        text = (text or "").strip()
        if not text:
            raise ReplyProblem(ReplyText("missing_answer", "Please type your answer."))
        return answer_with_text(pending, text, scope), text
    slot = clar.slot
    if slot == "period":
        if option.id == "date_range":
            try:
                start, end = date.fromisoformat(str(start_date)), date.fromisoformat(str(end_date))
            except ValueError:
                raise ReplyProblem(ReplyText("missing_dates", "Please give both dates as YYYY-MM-DD.")) from None
            period = Period(start=start, end=end)
            shown = f"{start} to {end}"
        else:
            period = Period(weeks_back={"latest_week": 0, "previous_week": 1}[option.id])
            shown = option.label
        if problem := period_problem(period, scope):
            raise ReplyProblem(problem)
        frame.period = period
    elif slot == "metric":
        frame.metric = option.id  # type: ignore[assignment]
        shown = option.label
    elif slot == "pollutant":
        frame.pollutants = [option.id]
        shown = option.label
    else:
        frame.sensors = [option.id]
        shown = option.label
    frame.free_text.pop(slot, None)
    frame.answers.append(f"{clar.question} -> {shown}")
    return frame, shown


def answer_with_text(pending: Pending, text: str, scope: DataScope | None) -> Frame:
    """Legacy direct-call helper: unread fields stay missing; the live API uses the interpreter."""
    frame = pending.frame.model_copy(deep=True)
    slot = pending.clarification.slot
    found = frame.read(text, scope)
    if slot not in found:
        frame.free_text[slot] = text
    if "period" in found and (problem := period_problem(frame.period, scope)):
        raise ReplyProblem(problem)
    frame.answers.append(f"{pending.clarification.question} -> {text}")
    return frame


def text_answers_pending(pending: Pending, text: str) -> bool:
    """Is typed text an answer to the open question (True) or a new, complete request (False)?
    Short replies ("the average", "last week", "from 8 to 14 Nov") are answers; a full question
    starts over, so it is never merged into a request it was not about."""
    return not reads_as_new_request(text)


def resolved_values(frame: Frame, tool_args: list[dict]) -> Frame:
    """The frame after an answered request, with the values the tools actually used,
    so a follow-up keeps them."""
    done = frame.model_copy(deep=True)
    done.free_text = {}
    for call in tool_args:
        args = call.get("args", {})
        if call.get("tool") not in ("compare_sensors", "summarize_air_quality", "check_traffic", "compare_districts",
                                    "check_data_quality", "summarize_traffic", "air_overview"):
            continue
        if not done.period:
            if "weeks_before_latest" in args:
                done.period = Period(weeks_back=int(args["weeks_before_latest"]))
            elif args.get("start_date") and args.get("end_date"):
                done.period = Period(start=date.fromisoformat(args["start_date"]), end=date.fromisoformat(args["end_date"]))
        if not done.pollutants and args.get("pollutant"):
            done.pollutants = [args["pollutant"]]
        if not done.metric and call["tool"] in ("compare_sensors", "compare_districts") and args.get("rank_by"):
            done.metric = args["rank_by"]
        if not done.sensors and call["tool"] == "summarize_air_quality" and args.get("sensor_id"):
            done.sensors = [str(args["sensor_id"])]
    return done


def settle_unanswered(frame: Frame, slot: str) -> None:
    """The reply to a pollutant or sensor question did not give one ("I don't know", "any of them"): rather
    than putting the same question again, answer with the general overview, which says what it covered.
    A ranking measure is still asked for: it changes which sensor comes first."""
    if slot not in ("pollutant", "sensor"):
        return
    frame.intent, frame.ranks_sensors, frame.metric = "overview", False, None
    frame.clarification_note = None


def for_follow_up(frame: Frame, leading_sensor: str | None = None) -> Frame:
    """What the next question may inherit: the period the user was just shown (an assumed one included,
    so a follow-up like "Was it the traffic?" stays on the same days) and their own choices. The 'assumed'
    flag is dropped: the answer to the first question already said which period it used."""
    kept = frame.model_copy(deep=True)
    kept.assumed = []
    kept.discussed = [leading_sensor] if leading_sensor and not kept.sensors else []
    return kept
