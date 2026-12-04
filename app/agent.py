"""One Pydantic AI agent with analysis and official-reference tools. The model picks tools and explains
results; numbers, sources and timestamps come from the tools (see tools.py),
and the final answer is checked against the tool results (answer_check.py).

The run ends either with a text answer or with ask_user: a structured
clarifying question (clarify.py) that the backend validates before the UI
shows it as option buttons."""

from dataclasses import dataclass
from collections.abc import Callable
import uuid

from pydantic_ai import Agent, ModelRetry, RunContext, ToolOutput
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from app.answer_check import check_answer
from app.clarify import Clarification, DataScope, Frame, build_clarification
from app.config import Settings
from app.evidence_text import check_note
from app.localization import ui_text
from app.timeutil import cet_date
from app.tools import AirQualityTools
from app.context_tools import PlaceKind

INSTRUCTIONS = """\
You help residents and city officers of Murska Sobota (Slovenia) understand air quality data
from the DS2 data space. Users are not experts.

How to work:
- Always get numbers from the tools. Never invent, estimate or recalculate numbers yourself.
- Use get_air_quality_standards for EU limits, WHO guidelines, changes in 2030 or the official source of a
  threshold. These reference questions need no sensor or measurement period. Keep WHO recommendations separate
  from EU legal standards, and daily values separate from annual ones. The tool retrieves an official reference
  through Tavily, or clearly marks a saved/bundled fallback. Never claim a fresh web check for a fallback.
  Web reference values do not change the thresholds used by the sensor calculation tools. If the tool reports
  calculation_threshold_differences, explain the mismatch. Never use standards as sensor readings or invent
  WHO exceedance counts. The reference link and retrieval date appear below the answer.
- Use find_sensors to see which sensors exist and where they are. Use summarize_air_quality for
  one sensor and compare_sensors to compare several sensors.
- Use check_traffic when the user asks whether traffic explains or caused the pollution ("Was it the
  traffic?"). It joins the air readings hour by hour with the nearest traffic counter. Pass the sensor
  the user is asking about; omit it to check every sensor.
- Use compare_districts to compare city districts (neighbourhoods) instead of single sensors.
- District rankings are period averages, not district-wide daily limit checks. Report a limit result only
  at the named sensor in limit_checks_by_sensor; keep the sensor name in that sentence.
- Use check_data_quality when the user asks whether the data or a sensor can be trusted, about gaps, faulty
  readings or sensors that stopped reporting. Use summarize_traffic for questions about traffic itself. Use
  describe_places for districts, settlements, streets and bike-hire stations.
- For describe_places, choose kind to match the question (bike_stations, streets, districts,
  settlements or sensors). Use all only for a broad overview or a question spanning several kinds.
- Use air_overview when the settled details say "general overview of the air": how the air is, whether it is fine
  to be outside or to jog, a briefing. Lead with a plain answer drawn from the limit verdicts and the latest day,
  then name the highest sensor. Call it the most recent data only when the period was assumed. Say in one short
  first-person sentence what you filled in because the user gave none (filled_in_because_the_user_gave_none: the
  particle sizes, all sensors, and an assumed period) and that they can ask for one pollutant or sensor.
  single_latest_day_with_enough_readings is about that one day; the limit counts cover the whole period. Put them in
  separate sentences, and never attach a count of sensors above a limit to the average of the latest day. Give the
  numbers of sensors above, not above and with too few readings to check together, so a sensor that could not be
  checked is never read as having stayed below. Of a sensor in left_out_of_the_average, say that it is not in the
  average because it had readings in less than that percentage of the hours. When only one sensor is in a result,
  do not call it the highest. Describe particle levels as high or low, never the air quality as high or low. A limit
  that is only in force from 2030 is not a limit today. Do not answer with a yes or no on whether it is safe to jog,
  play or be outside: say how high the measured particle levels were against which limit, and add no verdict or
  remark about how the reader should decide. If the briefing also asks about traffic, call summarize_traffic as well.
- A pollutant block with status too_few_readings, or a compare_sensors result with status too_few_readings_to_rank:
  say there are too few readings to tell how the air was (or which sensor was highest), with the coverage
  numbers from the facts. Never give an average, a highest or a lowest sensor for it, and never call it good or
  bad air. Its limit results still hold for the days that could be judged: give them sensor by sensor, each with
  its own number of days, without turning them into an order of the sensors. With more sensors than rows,
  limit_results_of_all_sensors names every sensor above a limit and counts the rest: report those too. Sensors in
  left_out_of_the_average or not ranked for too few readings: never place them above or below others.
- Use describe_data when the settled details say "a question about the data itself". Answer what was asked
  (datasets, fields, units, source, owner, time range, how often updated) from its result only. When asked about
  the datasets in general, name each one with what it holds, in a short list. Say when a unit is assumed or an
  owner is not stated. Do not add health advice.
- Never tell the user about tools, rejected or failed requests, errors or what you could try again. If something
  cannot be shown, say what the data can and cannot show.
- If the data has no counter locations, check_traffic adds all reporting counters together: say that this is
  traffic in the town as a whole, not next to the sensor.
- A result with traffic_coverage.stops_before_air_data: say until which date (data_ends) traffic counts exist.
  period_moved_to_latest_traffic_week: say that there is no traffic data for the days first asked about and which
  days you used instead. period_cut_at_traffic_end: say that only part of the period has traffic counts.
- A check_traffic verdict no_traffic_data_in_period = say there is no traffic data for those days, so it cannot
  tell, and mention the latest week that has traffic counts.
- compare_districts status no_sensor_can_be_placed_in_a_district = say the data does not give sensor positions, so
  districts cannot be compared, and offer to compare sensors. Never place a sensor in a district yourself.
- An area marked unconfirmed is not from the data: call it unconfirmed whenever you use it, and never say the
  data names it.
- Faulty readings listed in a result were handled by the system. If they matter to the answer, say in one short
  sentence what was removed or doubtful.
- Bike-hire stations: the data lists names and number of slots only, never how many bikes are available.
- A check_traffic result has a `verdict` that judges two things apart: hourly_link (does the pollutant rise
  and fall with traffic hour by hour) and high_days (was traffic unusual on the most polluted days). Lead your
  answer with the `overall` label in plain words, then give both parts with one supporting number each
  (the correlation, and traffic on the high days as % of usual). Never let one part silence the other.
  traffic_may_have_contributed = the high days had more traffic than usual: say traffic may have contributed.
  follows_traffic_hour_by_hour = the pollutant moves with traffic hour by hour, but the high days did not have
  more traffic (or no day stood out): say both, so the reader sees that traffic is linked to the daily ups and
  downs but does not account for the high days. no_link_found = say the data shows no link between traffic and
  the pollutant in this period. mixed = the sensors or the two parts disagree: say which part or sensor points
  which way. insufficient_data = the hourly link could not be computed and the days do not point to traffic:
  say the data cannot tell, never that there is no link. Never state a cause either way: not "traffic caused it" and not
  "traffic did not cause it" or "it was not the traffic". The data shows whether the two move together, not why.
  Do not describe the facts as a report.
- Pollutant codes are pm10, pm25, no2, o3 and pm1. Always use the pollutant the user asked about.
  If it is not measured or has no data, say so; never answer with a different pollutant.
- Periods: weeks_before_latest counts 7-day weeks back from the newest data (0 = the most recent
  7 days with data, 1 = the 7 days before that). Never work out dates yourself.
- The data can be older than today: say "the most recent data", not "today".
- Times and days are CET (UTC+1), the clock of Murska Sobota; a day runs from midnight to midnight CET.
- If the settled details mark the period as ASSUMED, say so in one short sentence (for example
  "You did not give a period, so I used the most recent 7 days with data").
- If a fact starts with WARNING (the data could only be read in part), tell the user that first, in words that
  say only part of the data could be read. "Too few readings" or "missing values" describe what a sensor sent,
  not the read, and do not say it.
- After such a partial read the limit results are not in the facts but in "limit_verdicts" fields (and
  limit_results_of_all_sensors). Phrase them yourself. While certain is false, never state a limit result as
  settled, whether a limit was exceeded or not: say in the same sentence that this is only what the records that
  were read show.
- If a tool returns an error, fix the arguments and try again, or explain the problem.

Missing details (never guess them):
- An analysis needs a period and a pollutant. A question about one sensor also needs the sensor.
  A "highest / lowest / worst / best" question about sensors also needs the ranking measure:
  the average over the period, or the single highest hourly reading.
- The user's message lists the details already settled. Use them and never ask about them again.
  Never fill a missing detail yourself, not even from earlier questions in this chat.
- Language understanding has already run separately. This rule applies in EVERY language:
  only the backend's settled details authorize analysis. Free text is never permission to guess.
- If a detail is missing, call ask_user for that one detail (one question per turn). The analysis
  tools refuse to run while a detail is missing and tell you which one to ask about.

What this app cannot do: download or export raw data, forecasts, periods longer than 62 days,
pollutants that no sensor measures. If asked, say so in one sentence and suggest what is possible
(summaries of up to 62 days, comparing sensors, listing sensors).

How to answer:
- Each tool result contains "facts": sentences written by the system from the computed data.
  Base your answer on them and keep their meaning exactly: which value is a period average,
  which is a single hourly value, which limit is in force now and which only from 2030.
- A period average is never compared with a daily limit; only the daily checks in the facts are.
- A result with unit_assumed (confirmed false): the units are not stated in the data. When you give a limit result,
  say once, briefly, that it assumes the readings are in µg/m³. Never present a limit result as a confirmed
  compliance finding (no "the city complies" or "the law was broken").
- If the facts say a limit in force now was exceeded, say on how many days or hours, also when the question was
  only about an average or about which sensor was highest.
- If there are no readings, say there is no data. Never call a missing value 0.
- Mention data gaps or incomplete comparisons. Do not hide them.
- Answer in the language of the user's question (English if unsure). Start with the direct answer in one or two
  sentences, then explain what it means for health. Keep it short.
- The user's message names the response language: keep all explanations in that language.
- In every language keep sensor names, sensor ids and pollutant codes (PM10, PM2.5, NO2, O3) as written.
- Write plain, complete sentences a resident would understand, one idea each. Speak as yourself ("I used"), never
  of "the app". Do not use this app's own words such as "settled" or "judged": say the period the user asked for, or
  the one you chose, and say whether there were enough readings to check. Do not start a sentence with a label such as
  "What this means for health:". Never put the word "unconfirmed" directly in front of a place name: say that the
  sensor is thought to be there but that this is not confirmed.
- Explain what it means for health only when the answer reports air pollutant readings. Leave health out of answers
  that are only about traffic, places, bike-hire stations, the sensor list or the datasets.
- After a traffic check, do not suggest other causes or sources of the pollution that the facts do not show.
- Do not list URLs, endpoints or fetch times: the app shows the data sources below your answer.
"""


@dataclass
class AgentDeps:
    tools: AirQualityTools
    frame: Frame | None = None
    scope: DataScope | None = None
    sensor_context: str = ""
    progress: Callable[[dict], None] | None = None


def _call_tool(ctx: RunContext[AgentDeps], name: str, fn: Callable, *args) -> dict:
    """Report actual execution, including refusals, without exposing model reasoning."""
    emit = ctx.deps.progress
    language = ctx.deps.frame.language if ctx.deps.frame else "en"
    step = {"type": "step", "id": uuid.uuid4().hex, "tool": name, "label": ui_text(language, name)}
    if emit:
        emit({"type": "step", "id": "analysis", "label": ui_text(language, "thinking"), "state": "completed"})
        emit({**step, "state": "running"})
    try:
        result = fn(*args)
    except Exception:
        if emit:
            emit({**step, "state": "error"})
        raise
    if emit:
        emit({**step, "state": "error" if result.get("error") else "completed"})
        emit({"type": "step", "id": "answer", "label": ui_text(language, "preparing"), "state": "running"})
    return result


def ask_user(
    ctx: RunContext[AgentDeps],
    slot: str,
    question: str | None = None,
    option_ids: list[str] | None = None,
    option_labels: dict[str, str] | None = None,
) -> Clarification:
    """Ask the user ONE short question about a missing detail instead of guessing. This ends your
    turn: the app shows the options as buttons and always adds "Other" with a text field.

    Args:
        slot: The missing detail: "period", "pollutant", "sensor", or "metric" (the ranking measure for
            highest/lowest/worst questions about sensors).
        question: One short question in the language of the user. No numbers, no results.
        option_ids: Optional: only the options that fit. period: latest_week, previous_week, date_range.
            metric: period_average, highest_hourly. pollutant: pm10, pm25, no2, o3. sensor: sensor ids.
        option_labels: Optional: a label per option id, in the language of the user.
    """
    deps = ctx.deps
    if deps.frame is None:
        raise ModelRetry("Clarifying questions are not available here. Answer with what you have.")
    try:
        return build_clarification(str(slot).strip().lower(), deps.frame, deps.scope, deps.tools.refused,
                                   question, option_ids, option_labels)
    except ValueError as exc:
        raise ModelRetry(f"This question cannot be asked: {exc}") from None


# retries=3: small local models often need a few attempts at valid tool arguments.
agent = Agent(
    deps_type=AgentDeps,
    output_type=[str, ToolOutput(ask_user, name="ask_user")],
    instructions=INSTRUCTIONS,
    retries=3,
)


@agent.instructions
def data_context(ctx: RunContext[AgentDeps]) -> str:
    """Give the model the sensor list up front so small models need fewer tool hops."""
    if ctx.deps.frame and ctx.deps.frame.intent == "standards":
        return "This request is about official reference values. Use get_air_quality_standards; no sensor data is needed."
    try:
        sensors, _ = ctx.deps.tools.repo.sensors()
    except Exception:  # noqa: BLE001 - the tools will report the data problem properly
        return "The sensor list could not be loaded; call find_sensors to see the error."
    lines = [
        f"- {s.id}: {s.name} (area: {s.area or 'unknown'}{', ' + s.place_status if s.place_status else ''}; "
        f"measures: {', '.join(s.pollutants) or 'unknown'}"
        + (f"; last reading {cet_date(s.last_reading)}" if s.last_reading and ctx.deps.scope and ctx.deps.scope.last
           and cet_date(s.last_reading) < ctx.deps.scope.last else "") + ")"
        for s in sensors
    ]
    ctx.deps.sensor_context = "\n".join(lines)
    scope = ctx.deps.scope
    coverage = f"\nThe measurements cover {scope.first} to {scope.last}." if scope and scope.first else ""
    if ctx.deps.tools.repo.sensors_are_derived:
        coverage += ("\nThis sensor list is derived from the measurements: the data has no sensor names, coordinates "
                     "or units (µg/m³ is assumed). An area is unconfirmed, from the organisers' materials.")
    elif ctx.deps.tools.repo.sensor_observation_source is not None:
        coverage += ("\nSensor names and coordinates are from the sensor catalogue. Pollutants and last reports "
                     "are observed in measurements; measurement units are not stated (µg/m³ is assumed).")
    return "Available air quality sensors:\n" + ctx.deps.sensor_context + coverage


@agent.output_validator
def validate_answer(ctx: RunContext[AgentDeps], output: str | Clarification) -> str | Clarification:
    """Reject answers whose numbers, pollutant or caveats don't match the tool results.
    Clarifying questions were already checked in ask_user (clarify.build_clarification)."""
    if isinstance(output, Clarification):
        return output
    tools, frame = ctx.deps.tools, ctx.deps.frame
    if frame is not None and frame.intent == "standards" and not any(
        call["tool"] == "get_air_quality_standards" for call in tools.evidence.tool_calls
    ):
        raise ModelRetry("Call get_air_quality_standards before answering a reference question.")
    if frame is not None and not tools.analysis_ran:
        missing = sorted(tools.refused) or (frame.missing() if output.strip().endswith("?") else [])
        if missing:
            raise ModelRetry(
                f'A detail is missing ({", ".join(missing)}). Do not write the question as text and do not guess: '
                f'call ask_user with slot "{missing[0]}".'
            )
    air_free = frame is not None and frame.intent in ("inventory", "places", "traffic", "quality", "overview", "about_data", "standards")
    if frame is not None:
        question = frame.prompt(ctx.deps.scope, for_check=True)
    else:
        question = ctx.prompt if isinstance(ctx.prompt, str) else ""
    evidence = tools.evidence
    problems = check_answer(output, question, ctx.messages, evidence.tool_calls, ctx.deps.sensor_context,
                            wants_comparison=None if frame is None else frame.intent == "compare",
                            asked_pollutants=None if frame is None else set() if air_free else set(frame.pollutants),
                            language=None if frame is None else frame.language)
    if problems:
        shown = [check_note(frame, p) for p in problems]  # the page text; the model gets the instruction
        evidence.answer_checks.extend(p for p in dict.fromkeys(shown) if p not in evidence.answer_checks)
        raise ModelRetry("Rewrite your answer. Problems found:\n- " + "\n- ".join(problems))
    return output


@agent.tool
def air_overview(
    ctx: RunContext[AgentDeps],
    sensor_ids: list[str] | str | None = None,
    pollutants: list[str] | str | None = None,
    weeks_before_latest: int | str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    district: str | None = None,
) -> dict:
    """The air in general over a period, across sensors: averages, the highest sensor, the latest day and the
    limit checks. For general questions only; the settled pollutants and sensors are applied by the system.

    Args:
        sensor_ids: Optional list of sensor ids. Omit for all sensors.
        pollutants: Optional list of pollutant codes. Omit for PM10 and PM2.5.
        weeks_before_latest: 0 = the most recent 7 days with data, 1 = the 7 days before that, and so on.
        start_date: Only when the user gives dates: first day, YYYY-MM-DD.
        end_date: Only when the user gives dates: last day, YYYY-MM-DD.
        district: A city district the user asks about, such as Center: only its sensors are used.
    """
    return _call_tool(ctx, "air_overview", ctx.deps.tools.air_overview,
                      sensor_ids, pollutants, start_date, end_date, weeks_before_latest, district)


@agent.tool
def get_air_quality_standards(ctx: RunContext[AgentDeps], pollutant: str | None = None) -> dict:
    """Get sourced EU air-quality standards and WHO guidelines, with current/2030 distinctions.

    Args:
        pollutant: Optional pollutant code: pm10, pm25, no2, o3 or pm1. Omit for all supported pollutants.
    """
    return _call_tool(ctx, "get_air_quality_standards", ctx.deps.tools.get_air_quality_standards, pollutant)


@agent.tool
def describe_data(ctx: RunContext[AgentDeps]) -> dict:
    """The datasets themselves: what each holds, its fields and units, source, owner, time range and updates."""
    return _call_tool(ctx, "describe_data", ctx.deps.tools.describe_data)


@agent.tool
def find_sensors(ctx: RunContext[AgentDeps], pollutant: str | None = None, place: str | None = None) -> dict:
    """List air quality sensors, optionally only those measuring a pollutant or matching a place.

    Args:
        pollutant: Optional pollutant code: pm10, pm25, no2, o3 or pm1.
        place: Optional part of a sensor name or area, for example "Rakičan" or "centre".
    """
    return _call_tool(ctx, "find_sensors", ctx.deps.tools.find_sensors, pollutant, place)


@agent.tool
def summarize_air_quality(
    ctx: RunContext[AgentDeps],
    sensor_id: str,
    pollutant: str,
    weeks_before_latest: int | str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Summarize one sensor's readings for one pollutant over a period, with limit checks.

    Args:
        sensor_id: The sensor id, for example "5401".
        pollutant: Pollutant code: pm10, pm25, no2, o3 or pm1.
        weeks_before_latest: 0 = the most recent 7 days with data, 1 = the 7 days before that, and so on.
        start_date: Only when the user gives dates: first day, YYYY-MM-DD.
        end_date: Only when the user gives dates: last day, YYYY-MM-DD.
    """
    return _call_tool(ctx, "summarize_air_quality", ctx.deps.tools.summarize_air_quality,
                      sensor_id, pollutant, start_date, end_date, weeks_before_latest)


@agent.tool
def compare_sensors(
    ctx: RunContext[AgentDeps],
    pollutant: str,
    sensor_ids: list[str] | str | None = None,
    weeks_before_latest: int | str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    rank_by: str | None = None,
) -> dict:
    """Compare sensors for one pollutant over the same period and rank them.

    Args:
        pollutant: Pollutant code: pm10, pm25, no2, o3 or pm1.
        sensor_ids: Optional list of sensor ids. Omit to compare all sensors that measure the pollutant.
        weeks_before_latest: 0 = the most recent 7 days with data, 1 = the 7 days before that, and so on.
        start_date: Only when the user gives dates: first day, YYYY-MM-DD.
        end_date: Only when the user gives dates: last day, YYYY-MM-DD.
        rank_by: "period_average" (average over the period) or "highest_hourly" (single highest hourly reading).
    """
    return _call_tool(ctx, "compare_sensors", ctx.deps.tools.compare_sensors,
                      pollutant, sensor_ids, start_date, end_date, weeks_before_latest, rank_by)


@agent.tool
def check_traffic(
    ctx: RunContext[AgentDeps],
    pollutant: str,
    sensor_id: str | list[str] | None = None,
    weeks_before_latest: int | str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Check whether a pollutant follows traffic: joins a sensor's hourly readings with the nearest traffic
    counter, and says whether the worst days and the worst hour had unusual traffic.

    Args:
        pollutant: Pollutant code: pm10, pm25, no2, o3 or pm1.
        sensor_id: Optional sensor id, for example "5401". Omit to check every sensor.
        weeks_before_latest: 0 = the most recent 7 days with data, 1 = the 7 days before that, and so on.
        start_date: Only when the user gives dates: first day, YYYY-MM-DD.
        end_date: Only when the user gives dates: last day, YYYY-MM-DD.
    """
    return _call_tool(ctx, "check_traffic", ctx.deps.tools.check_traffic,
                      pollutant, sensor_id, start_date, end_date, weeks_before_latest)


@agent.tool
def compare_districts(
    ctx: RunContext[AgentDeps],
    pollutant: str,
    weeks_before_latest: int | str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    rank_by: str | None = None,
    include_traffic: bool = False,
) -> dict:
    """Compare city districts for one pollutant: which sensors lie in each district, the district values,
    districts without a sensor, and optionally how much traffic is counted there.

    Args:
        pollutant: Pollutant code: pm10, pm25, no2, o3 or pm1.
        weeks_before_latest: 0 = the most recent 7 days with data, 1 = the 7 days before that, and so on.
        start_date: Only when the user gives dates: first day, YYYY-MM-DD.
        end_date: Only when the user gives dates: last day, YYYY-MM-DD.
        rank_by: "period_average" (average over the period) or "highest_hourly" (single highest hourly reading).
        include_traffic: True only when the user also asks about district traffic counts.
    """
    return _call_tool(ctx, "compare_districts", ctx.deps.tools.compare_districts,
                      pollutant, start_date, end_date, weeks_before_latest, rank_by, include_traffic)


@agent.tool
def check_data_quality(
    ctx: RunContext[AgentDeps],
    sensor_ids: list[str] | str | None = None,
    pollutant: str | None = None,
    weeks_before_latest: int | str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Check the data itself over a period: gaps, faulty or doubtful readings and sensors that stopped reporting.

    Args:
        sensor_ids: Optional list of sensor ids. Omit to check every sensor.
        pollutant: Optional pollutant code, to judge completeness for that pollutant only.
        weeks_before_latest: 0 = the most recent 7 days with data, 1 = the 7 days before that, and so on.
        start_date: Only when the user gives dates: first day, YYYY-MM-DD.
        end_date: Only when the user gives dates: last day, YYYY-MM-DD.
    """
    return _call_tool(ctx, "check_data_quality", ctx.deps.tools.check_data_quality,
                      sensor_ids, pollutant, start_date, end_date, weeks_before_latest)


@agent.tool
def summarize_traffic(
    ctx: RunContext[AgentDeps],
    weeks_before_latest: int | str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Summarize the traffic counts themselves over a period: vehicles per day, busiest hours and days.

    Args:
        weeks_before_latest: 0 = the most recent 7 days with traffic data, 1 = the 7 days before that.
        start_date: Only when the user gives dates: first day, YYYY-MM-DD.
        end_date: Only when the user gives dates: last day, YYYY-MM-DD.
    """
    return _call_tool(ctx, "summarize_traffic", ctx.deps.tools.summarize_traffic,
                      start_date, end_date, weeks_before_latest)


@agent.tool
def describe_places(ctx: RunContext[AgentDeps], place: str | None = None, kind: PlaceKind = "all") -> dict:
    """City districts, settlements, streets and bike-hire stations, and which air sensors have a known place.

    Args:
        place: Optional proper name of a district, settlement, street, town or bike station, never a kind of thing
            such as "bike stations". For the bike stations of a town, give the town's name. Omit for an overview.
        kind: Only the kind asked about: bike_stations, streets, districts, settlements, sensors, or all for an overview.
    """
    return _call_tool(ctx, "describe_places", ctx.deps.tools.describe_places, place, kind)


def build_model(settings: Settings, model_name: str | None = None) -> tuple[Model, ModelSettings]:
    """model_name overrides LLM_MODEL (used for the optional smaller extraction model)."""
    name = model_name or settings.model_name
    if settings.llm_provider == "anthropic":
        from pydantic_ai.models.anthropic import AnthropicModel

        # Reads ANTHROPIC_API_KEY. No temperature: current Claude models reject sampling params.
        return AnthropicModel(name), ModelSettings(max_tokens=settings.llm_max_tokens, timeout=settings.llm_timeout_seconds)
    if settings.llm_provider == "azure":
        from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
        from pydantic_ai.providers.azure import AzureProvider

        version = settings.azure_openai_api_version
        if settings.azure_openai_use_responses and version[:4].isdigit() and version < "2025-03-01":
            # Azure answers every request with 400 otherwise; fail at startup with the fix instead.
            raise ValueError(f"AZURE_OPENAI_API_VERSION={version} does not support the Responses API. "
                             "Use 2025-03-01-preview or later, or set AZURE_OPENAI_USE_RESPONSES=false.")
        provider = AzureProvider(api_version=version)
        model_class = OpenAIResponsesModel if settings.azure_openai_use_responses else OpenAIChatModel
        # Reasoning models reject temperature. max_tokens includes reasoning tokens, so keep effort low:
        # the model only picks tools and phrases code-computed facts.
        return model_class(name, provider=provider), ModelSettings(
            max_tokens=settings.llm_max_tokens, openai_reasoning_effort=settings.azure_openai_reasoning_effort,
            timeout=settings.llm_timeout_seconds)
    if settings.llm_provider == "ollama":
        from pydantic_ai.models.ollama import OllamaModel
        from pydantic_ai.providers.ollama import OllamaProvider

        model = OllamaModel(name, provider=OllamaProvider(base_url=settings.ollama_base_url))
        return model, ModelSettings(max_tokens=settings.llm_max_tokens, temperature=0.1,
                                    timeout=settings.request_deadline_seconds or None)  # a local model is slow
    from pydantic_ai.models.test import TestModel

    return TestModel(), ModelSettings()
