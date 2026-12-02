"""One Pydantic AI agent with three tools. The model picks tools and explains
results; numbers, sources and timestamps come from the tools (see tools.py),
and the final answer is checked against the tool results (answer_check.py)."""

from dataclasses import dataclass

from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from app.answer_check import check_answer
from app.config import Settings
from app.tools import AirQualityTools

INSTRUCTIONS = """\
You help residents and city officers of Murska Sobota (Slovenia) understand air quality data
from the DS2 data space. Users are not experts.

How to work:
- Always get numbers from the tools. Never invent, estimate or recalculate numbers yourself.
- Use find_sensors to see which sensors exist and where they are. Use summarize_air_quality for
  one sensor and compare_sensors to compare several sensors.
- Pollutant codes are pm10, pm25, no2, o3 and pm1. Always use the pollutant the user asked about.
  If it is not measured or has no data, say so; never answer with a different pollutant.
  Only if the user names no pollutant, use pm10 and say that you chose it.
- Periods: for "the most recent week", "last week", "the week before" etc. use weeks_before_latest
  (0 = the most recent 7 days with data, 1 = the 7 days before that, ...). Never work out dates
  yourself. Use start_date/end_date (YYYY-MM-DD) only when the user gives dates.
- The data can be older than today: say "the most recent data", not "today".
- If a tool returns an error, fix the arguments and try again, or explain the problem.
- If the question is unclear (which place, which period), ask one short question instead of guessing.

How to answer:
- Each tool result contains "facts": sentences written by the system from the computed data.
  Base your answer on them and keep their meaning exactly: which value is a period average,
  which is a single hourly value, which limit is in force now and which only from 2030.
- A period average is never compared with a daily limit; only the daily checks in the facts are.
- If there are no readings, say there is no data. Never call a missing value 0.
- Mention data gaps or incomplete comparisons. Do not hide them.
- Answer in the language of the user's question (English if unsure). Start with the direct answer in one or two
  sentences, then explain what it means for health. Keep it short.
- Do not list URLs, endpoints or fetch times: the app shows the data sources next to your answer.
"""


@dataclass
class AgentDeps:
    tools: AirQualityTools
    sensor_context: str = ""


# retries=3: small local models often need a few attempts at valid tool arguments.
agent = Agent(deps_type=AgentDeps, output_type=str, instructions=INSTRUCTIONS, retries=3)


@agent.instructions
def data_context(ctx: RunContext[AgentDeps]) -> str:
    """Give the model the sensor list up front so small models need fewer tool hops."""
    try:
        sensors, _ = ctx.deps.tools.repo.sensors()
    except Exception:  # noqa: BLE001 - the tools will report the data problem properly
        return "The sensor list could not be loaded; call find_sensors to see the error."
    lines = [
        f"- {s.id}: {s.name} (area: {s.area or 'unknown'}; measures: {', '.join(s.pollutants) or 'unknown'})"
        for s in sensors
    ]
    ctx.deps.sensor_context = "\n".join(lines)
    return "Available air quality sensors:\n" + ctx.deps.sensor_context


@agent.output_validator
def validate_answer(ctx: RunContext[AgentDeps], output: str) -> str:
    """Reject answers whose numbers, pollutant or caveats don't match the tool results."""
    question = ctx.prompt if isinstance(ctx.prompt, str) else ""
    evidence = ctx.deps.tools.evidence
    problems = check_answer(output, question, ctx.messages, evidence.tool_calls, ctx.deps.sensor_context)
    if problems:
        evidence.answer_checks.extend(p for p in problems if p not in evidence.answer_checks)
        raise ModelRetry("Rewrite your answer. Problems found:\n- " + "\n- ".join(problems))
    return output


@agent.tool
def find_sensors(ctx: RunContext[AgentDeps], pollutant: str | None = None, place: str | None = None) -> dict:
    """List air quality sensors, optionally only those measuring a pollutant or matching a place.

    Args:
        pollutant: Optional pollutant code: pm10, pm25, no2, o3 or pm1.
        place: Optional part of a sensor name or area, for example "Rakičan" or "centre".
    """
    return ctx.deps.tools.find_sensors(pollutant, place)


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
        weeks_before_latest: 0 = the most recent 7 days with data (the default), 1 = the 7 days before that, and so on.
        start_date: Only when the user gives dates: first day, YYYY-MM-DD.
        end_date: Only when the user gives dates: last day, YYYY-MM-DD.
    """
    return ctx.deps.tools.summarize_air_quality(sensor_id, pollutant, start_date, end_date, weeks_before_latest)


@agent.tool
def compare_sensors(
    ctx: RunContext[AgentDeps],
    pollutant: str,
    sensor_ids: list[str] | str | None = None,
    weeks_before_latest: int | str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Compare sensors for one pollutant over the same period and rank them by period average.

    Args:
        pollutant: Pollutant code: pm10, pm25, no2, o3 or pm1.
        sensor_ids: Optional list of sensor ids. Omit to compare all sensors that measure the pollutant.
        weeks_before_latest: 0 = the most recent 7 days with data (the default), 1 = the 7 days before that, and so on.
        start_date: Only when the user gives dates: first day, YYYY-MM-DD.
        end_date: Only when the user gives dates: last day, YYYY-MM-DD.
    """
    return ctx.deps.tools.compare_sensors(pollutant, sensor_ids, start_date, end_date, weeks_before_latest)


def build_model(settings: Settings) -> tuple[Model, ModelSettings]:
    if settings.llm_provider == "anthropic":
        from pydantic_ai.models.anthropic import AnthropicModel

        # Reads ANTHROPIC_API_KEY. No temperature: current Claude models reject sampling params.
        return AnthropicModel(settings.llm_model), ModelSettings(max_tokens=settings.llm_max_tokens)
    if settings.llm_provider == "ollama":
        from pydantic_ai.models.ollama import OllamaModel
        from pydantic_ai.providers.ollama import OllamaProvider

        model = OllamaModel(settings.llm_model, provider=OllamaProvider(base_url=settings.ollama_base_url))
        return model, ModelSettings(max_tokens=settings.llm_max_tokens, temperature=0.1)
    from pydantic_ai.models.test import TestModel

    return TestModel(), ModelSettings()
