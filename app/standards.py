"""Official reference values fetched through Tavily; never changes measurement calculations.

Only a known Commission page is accepted. Raw page text never reaches the agent: a bounded
table parser produces typed values and code-written facts. A failed refresh retains the last
parsed snapshot, or the bundled EU reference if no web snapshot exists.
"""

import html
import re
import threading
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.analysis import load_limits
from app.config import Settings

EU_URL = "https://environment.ec.europa.eu/topics/air/air-quality/eu-air-quality-standards_en"
TITLE = "European Commission — EU air quality standards (including WHO guidelines)"
NAMES = {"pm10": "PM10", "pm25": "PM2.5", "no2": "NO2", "o3": "O3", "pm1": "PM1"}
PERIODS = {"calendar_year": "calendar-year average", "day": "daily average", "hour": "hourly average",
           "8h": "maximum daily 8-hour mean (3-year average for the ozone target)"}
_LOCK = threading.Lock()


class ReferenceValue(BaseModel):
    value: float = Field(gt=0, le=10000)
    allowed_exceedances: int | None = Field(None, ge=0, le=366)
    exceedance_unit: Literal["days", "hours"] | None = None


class StandardRow(BaseModel):
    pollutant: Literal["pm10", "pm25", "no2", "o3"]
    averaging: Literal["calendar_year", "day", "hour", "8h"]
    kind: Literal["limit", "target", "long_term_objective"] = "limit"
    unit: Literal["µg/m³"] = "µg/m³"
    eu_until_2030: ReferenceValue | None = None
    eu_from_2030: ReferenceValue | None = None
    who_guideline: ReferenceValue | None = None


class Snapshot(BaseModel):
    version: Literal[1] = 1
    url: Literal[EU_URL] = EU_URL
    checked_at: datetime
    rows: list[StandardRow] = Field(min_length=8, max_length=20)


def _plain(value: str) -> str:
    value = html.unescape(re.sub(r"<[^>]+>", "", value))
    return re.sub(r"\s+", " ", value.translate(str.maketrans("", "", "*_{}\\"))).strip()


def _value(cell: str) -> ReferenceValue | None:
    cell = _plain(cell)
    if cell in ("-", "–", "—", ""):
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[µμ]g\s*/\s*m[3³](?:\s*\(-\s*(\d+)\s*([dh])\))?", cell)
    if not m:
        raise ValueError("Unrecognised reference value")
    return ReferenceValue(value=float(m[1]), allowed_exceedances=int(m[2]) if m[2] else None,
                          exceedance_unit=("days" if m[3] == "d" else "hours") if m[3] else None)


def parse_tables(raw: str) -> list[StandardRow]:
    """Handles both markdown tables and Tavily's flattened annual table; rejects incomplete layouts."""
    if len(raw) > 200_000:
        raise ValueError("Reference page is too large")
    rows: dict[tuple, StandardRow] = {}
    keys = {"PM2.5": "pm25", "PM10": "pm10", "NO2": "no2", "Ozone": "o3", "O3": "o3"}
    periods = {"(calendar year)": "calendar_year", "(1 day)": "day", "(1 hour)": "hour",
               "(3yr avg 8h max)": "8h"}
    kinds = {"Limit value": "limit", "Target value": "target", "Long-term objective": "long_term_objective"}
    supported_columns = False
    for line in raw.splitlines():
        if "|" not in line:
            continue
        cells = [_plain(c) for c in line.strip().strip("|").split("|")]
        if cells[:2] == ["Pollutant", "Period"]:
            supported_columns = (len(cells) == 6 and cells[2:5] == ["Until 2030", "As of 2030", "Type of standard"]
                                 and cells[5].startswith("WHO"))
            continue
        if not supported_columns or len(cells) != 6 or cells[0] not in keys or cells[1] not in periods:
            continue
        if cells[4] not in kinds:
            raise ValueError("Unrecognised type of standard")
        row = StandardRow(pollutant=keys[cells[0]], averaging=periods[cells[1]], kind=kinds[cells[4]],
                          eu_until_2030=_value(cells[2]), eu_from_2030=_value(cells[3]),
                          who_guideline=_value(cells[5]))
        rows[(row.pollutant, row.averaging, row.kind)] = row
    # Tavily sometimes preserves the daily table but flattens the annual table into bold paragraphs.
    annual = raw.split("Short-term averages")[0]
    annual_columns = re.search(r"Pollutant\s*Period\s*Until 2030\s*As of 2030\s*Type of standard\s*WHO", _plain(annual))
    for name, key in keys.items():
        if not annual_columns or key == "o3" or (key, "calendar_year", "limit") in rows:
            continue
        for line in annual.splitlines():
            plain = _plain(line)
            if not plain.startswith(name + "(calendar year)") and not plain.startswith(name + " (calendar year)"):
                continue
            values = re.findall(r"\d+(?:\.\d+)?\s*[µμ]g\s*/\s*m[3³]", plain)
            if len(values) != 3 or "Limit value" not in plain:
                raise ValueError("Incomplete annual standard")
            rows[(key, "calendar_year", "limit")] = StandardRow(
                pollutant=key, averaging="calendar_year", eu_until_2030=_value(values[0]),
                eu_from_2030=_value(values[1]), who_guideline=_value(values[2]))
    required = {(p, a, "limit") for p in ("pm10", "pm25", "no2") for a in ("calendar_year", "day")}
    required |= {("no2", "hour", "limit"), ("o3", "8h", "target")}
    if not required <= rows.keys():
        raise ValueError("Required standard rows are missing")
    return list(rows.values())


def _official(url: str) -> bool:
    if not isinstance(url, str):
        return False
    p, known = urlsplit(url), urlsplit(EU_URL)
    return p.scheme == "https" and p.netloc == known.netloc and p.path.rstrip("/") == known.path


def _results(response: httpx.Response) -> list[dict]:
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        return []
    return [item for item in payload["results"] if isinstance(item, dict)]


class StandardsClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.settings, self.transport = settings, transport
        self.path = settings.cache_dir / "references" / "eu-standards-v1.json"

    def _fetch(self) -> Snapshot:
        headers = {"Authorization": "Bearer " + self.settings.tavily_api_key.get_secret_value()}
        with httpx.Client(base_url="https://api.tavily.com", headers=headers,
                          timeout=self.settings.tavily_timeout_seconds, transport=self.transport) as client:
            # The page is already known; search is a bounded fallback when extraction is unavailable.
            response = client.post("/extract", json={"urls": [EU_URL], "extract_depth": "advanced", "format": "markdown"})
            if response.is_success:
                for item in _results(response):
                    if _official(item.get("url", "")):
                        try:
                            return Snapshot(checked_at=datetime.now(UTC), rows=parse_tables(item.get("raw_content") or ""))
                        except ValueError:
                            pass
            response = client.post("/search", json={
                "query": "EU air quality standards Until 2030 As of 2030 WHO Guideline PM10 PM2.5",
                "include_domains": ["environment.ec.europa.eu"], "max_results": 3,
                "include_answer": False, "include_raw_content": True, "search_depth": "basic"})
            response.raise_for_status()
            for item in _results(response):
                if _official(item.get("url", "")):
                    try:
                        return Snapshot(checked_at=datetime.now(UTC), rows=parse_tables(item.get("raw_content") or ""))
                    except ValueError:
                        pass
        raise ValueError("No complete official reference table was retrieved")

    def _cached(self) -> Snapshot | None:
        try:
            snapshot = Snapshot.model_validate_json(self.path.read_text())
            # Reject malformed cache files and timestamps without a timezone or in the future.
            if snapshot.checked_at.tzinfo and snapshot.checked_at <= datetime.now(UTC):
                return snapshot
        except (OSError, ValueError, ValidationError):
            pass
        return None

    def get(self) -> tuple[Snapshot | None, str, str | None]:
        """(snapshot, live/cache/stale/bundled, safe reason). Never logs HTTP errors or credentials."""
        with _LOCK:
            cached = self._cached()
            if cached and (datetime.now(UTC) - cached.checked_at).total_seconds() < self.settings.standards_cache_ttl_seconds:
                return cached, "cache", None
            reason = "not_configured"
            if self.settings.tavily_api_key.get_secret_value():
                try:
                    snapshot = self._fetch()
                except (httpx.HTTPError, ValueError, KeyError, TypeError):
                    reason = "refresh_failed"
                else:
                    try:
                        self.path.parent.mkdir(parents=True, exist_ok=True)
                        temp = self.path.with_suffix(".tmp")
                        temp.write_text(snapshot.model_dump_json())
                        temp.replace(self.path)
                    except OSError:
                        pass  # a read-only cache must not discard a successful retrieval
                    return snapshot, "live", None
            return cached, "stale" if cached else "bundled", reason


def reference_result(settings: Settings, pollutants: list[str], client: StandardsClient | None = None) -> dict:
    snapshot, status, reason = (client or StandardsClient(settings)).get()
    checked = snapshot.checked_at.isoformat() if snapshot else None
    reference = {"title": TITLE, "url": EU_URL, "status": status, "checked_at": checked}
    facts, standards = [], []
    if snapshot:
        for row in snapshot.rows:
            if row.pollutant not in pollutants:
                continue
            standards.append(row.model_dump())
            name, period = NAMES[row.pollutant], PERIODS[row.averaging]
            for field, label in (("eu_until_2030", "EU until 2030"), ("eu_from_2030", "EU from 2030"),
                                 ("who_guideline", "WHO 2021 guideline (a health recommendation, not an EU legal limit)")):
                value = getattr(row, field)
                if value is None:
                    facts.append(f"{name}, {period}: no value is listed for {label} in the source table.")
                    continue
                allowance = (f"; allowed exceedances: {value.allowed_exceedances} {value.exceedance_unit} per year"
                             if value.allowed_exceedances is not None else "")
                kind = row.kind.replace("_", " ") if field != "who_guideline" else "guideline"
                facts.append(f"{name}, {period}, {label}: {value.value:g} {row.unit} ({kind}{allowance}).")
        date = snapshot.checked_at.date().isoformat()
        facts.insert(0, f"Reference values from the European Commission; retrieved on {date}."
                     + (" The refresh failed or is unavailable; this is the last saved web reference, not a fresh check."
                        if status == "stale" else ""))
    else:
        limits = load_limits(settings.knowledge_dir)
        facts.append("Live reference verification is unavailable. These are the bundled EU reference values; "
                     "WHO guidelines have not been retrieved. They have not been checked live for this answer.")
        for key in pollutants:
            info = limits["pollutants"][key]
            for rule in info["limits"]:
                standards.append({"pollutant": key, **rule, "unit": info["unit"]})
                allowance = f"; allowed exceedances: {rule['allowed_exceedances']}" if rule.get("allowed_exceedances") else ""
                facts.append(f"{NAMES[key]}, {rule['averaging']}, {rule['standard']}: {rule['value']:g} {info['unit']}{allowance}.")
            if info.get("no_daily_limit_now"):
                facts.append(info["no_daily_limit_now"])
    if "pm1" in pollutants:
        facts.append("PM1 is not listed in the retrieved EU reference table." if snapshot else "The bundled reference lists no EU limit for PM1.")
    facts.append("Sensor limit checks still use the bundled EU reference. Web retrieval does not change those thresholds. "
                 "Annual standards cannot be assessed from a few days of measurements.")
    # Compare the daily/hourly thresholds actually used by the calculation, not the descriptive labels.
    differences = []
    if snapshot:
        for key in pollutants:
            for check in load_limits(settings.knowledge_dir)["pollutants"][key].get("checks", []):
                field = "eu_until_2030" if check["in_force"] == "now" else "eu_from_2030"
                matches = [r for r in snapshot.rows if r.pollutant == key and r.averaging == check["averaging"]
                           and r.kind == ("target" if key == "o3" else "limit")]
                if matches and ((v := getattr(matches[0], field)) is None or v.value != check["value"]):
                    differences.append({"pollutant": key, "averaging": check["averaging"], "bundled_value": check["value"],
                                        "web_value": v.value if v else None})
        if differences:
            facts.insert(0, "The web reference differs from the thresholds used for sensor calculations. "
                         "Those calculations still use the bundled values.")
    return {"reference": reference, "standards": standards, "calculation_threshold_differences": differences,
            "facts": facts, **({"fallback_reason": reason} if reason else {})}
