# clinamen — DS2 Air Quality Agent

An assistant built for the DS2 Hackathon that turns air quality data from **Murska Sobota, Slovenia**, into answers people can understand.

Users ask questions in plain language. The agent selects a Python tool, the tool retrieves and analyses the data, and the app displays an explanation with charts. Sensors, periods, sources, and data quality warnings appear below each answer.

**Local development uses synthetic sample data.** The data is included in this repository; no separate download or database setup is required. Real DS2 data is read at runtime through the Connector APIs and needs an endpoint and a token for each dataset (see [Switch to real DS2 data](#switch-to-real-ds2-data)).

## Quick start

Requirements:

- **uv** and **Python 3.12**. The project requires `>=3.12,<3.13`; uv can download a suitable Python version if needed.
- An **Azure OpenAI GPT-5.4 deployment**, its endpoint, and its API key. Local Ollama is also supported below.
- Internet access for dependency downloads and Azure requests.

After cloning, run `uv sync --frozen`. If you do not already have a `.env`, copy the example:

```bash
cp .env.example .env
```

Edit `.env` with your own Azure details; do not overwrite an existing configured file. Keep the example's `DATA_MODE=sample` for local testing:

```dotenv
DATA_MODE=sample
LLM_PROVIDER=azure
LLM_MODEL=gpt-5.4
AZURE_OPENAI_DEPLOYMENT=gpt-5.4
AZURE_OPENAI_ENDPOINT=https://YOUR_RESOURCE.cognitiveservices.azure.com/
AZURE_OPENAI_API_KEY=YOUR_PRIVATE_KEY
AZURE_OPENAI_API_VERSION=2025-04-01-preview
AZURE_OPENAI_USE_RESPONSES=true
AZURE_OPENAI_REASONING_EFFORT=low
```

`AZURE_OPENAI_DEPLOYMENT` must match the deployment name in your Azure resource; it can differ from the underlying model name. Replace the placeholders, then start the app:

```bash
uv run uvicorn app.main:app --port 8080
```

Open [http://localhost:8080](http://localhost:8080). To check the effective provider, deployment, and data mode, open [the health endpoint](http://localhost:8080/api/health), then send a question to test connectivity.

### Local Ollama alternative

Without a `.env` or environment overrides, Python defaults remain **sample data + local Ollama**. To switch an Azure-configured `.env` back to local development, set:

```dotenv
DATA_MODE=sample
LLM_PROVIDER=ollama
LLM_MODEL=llama3.1:8b
OLLAMA_BASE_URL=http://localhost:11434/v1
```

Then run `ollama pull llama3.1:8b` and start the app as above. If the Ollama desktop app is running, no extra service is needed; otherwise run `ollama serve` in another terminal. `localhost` refers to the computer running the app, so each team member can use this URL for their own Ollama service.

## Try it

Enter this question in the chat:

> On how many days from 2026-11-08 to 2026-11-14 was the PM10 daily limit exceeded at sensor 5401?

With the included sample data, the expected result is **4 days**, with a PM10 period average of **47.9 µg/m³**. Daily limit checks are calculated separately from the period average.

Charts, sensors, the selected period, and data quality warnings appear directly below each answer. Open **Data & agent details** for source records, tool arguments, and answer checks. Fetch origin remains available in the API evidence (`sources[].origin`). While a request runs, the chat shows live progress and actual tool executions; it does not display private model reasoning.

**Sensor locations** places all sensors together on an interactive OpenStreetMap street map below the charts. Pan or zoom inside the page, select a marker for details, or open a sensor in a separate OpenStreetMap tab. Leaflet 1.9.4 is bundled locally under `app/static/vendor/leaflet` with its license; street tiles require an internet connection and load when the map is near the viewport. If tiles are unavailable, the sensor links remain usable. Sensors without valid coordinates are reported rather than placed at invented locations.

**Explore further** offers explicit next questions based on the completed analysis: the previous period, a different ranking measure, or supported limit checks. Clicking a suggestion sends the full question through the normal validation flow. Suggestions do not run automatically or silently fill missing parameters. Previous-period suggestions stay within the known data coverage.

More example questions:

- `Which air quality sensors are available, and what do they measure?`
- `Compare PM10 averages across all sensors from 2026-11-08 to 2026-11-14.`
- `And the week before that?`
- `What was the PM2.5 average at the Rakičan sensor?`

**Nine languages:** English, Slovenian, Hungarian, German, Italian, French, Turkish, Greek and Romanian. Users write in any of them and get questions, answers, follow-up suggestions and data notes in the same language; the page has a language picker for its own text. Other languages are refused politely before any analysis. Set `ENABLE_MULTILINGUAL=false` for English only (recommended with the local 8B model).

## Architecture

```text
Chat interface — HTML / CSS / JavaScript
    ↓ POST /api/chat/stream (live progress + final result)
FastAPI + session history
    ↓
Structured request interpretation (model, no analysis tools)
    ↓
Shared backend validation → localized clarification buttons if needed
    ↓
Pydantic AI — one agent
    ├─ find_sensors
    ├─ summarize_air_quality
    ├─ compare_sensors
    ├─ compare_districts
    ├─ check_traffic
    ├─ check_data_quality
    ├─ summarize_traffic
    ├─ describe_places
    ├─ air_overview
    └─ describe_data
           ↓
    Python calculations
           ↓
    Repository — normalize raw fields into sensors and measurements
           ↓
    Connector — HTTP, tokens, pagination, cache, source records
           ↓
    SampleTransport + sample_data/ or the real DS2 Connector

Tool results → model explanation → answer checks → interface
```

The model selects tools. Python calculates averages, maxima, completeness, and limit exceedances. The model receives computed summaries and code-written statements (`facts`) rather than a large collection of raw records.

`answer_check.py` checks numbers, pollutants, dates, and selected interpretations against tool results. If a check fails, the model is asked to rewrite its answer. If retries fail, the app displays the available code-written facts; if no usable facts are available, the API returns an error. These checks do not guarantee that every interpretation error will be caught.

Sources, cache status, charts, and warnings are recorded by the code. Fetch times and origins stay in the API evidence (`sources[].fetched_at`, `sources[].origin`); the page does not show the fetch time.

## Agent tools

| Tool | Purpose |
| --- | --- |
| `find_sensors` | Lists sensors, optionally filtered by location or pollutant. |
| `summarize_air_quality` | Summarizes one sensor's readings, gaps, and limit checks for a pollutant and period. |
| `compare_sensors` | Ranks sensors by **period average** or **highest hourly reading**, reporting incomplete comparisons. If no sensor has readings in at least 25% of the hours, it names no leader and reports each sensor's coverage instead. |
| `compare_districts` | Compares city districts, where sensor positions make that possible; otherwise says so. |
| `check_traffic` | Judges two things apart: whether the pollutant rises and falls with traffic hour by hour, and whether traffic was unusual on the most polluted days. The verdict reports both (`hourly_link`, `high_days`) and never claims a cause either way. |
| `check_data_quality` | Reports faulty readings, long gaps, and sensors that stopped reporting. |
| `summarize_traffic` | Vehicle counts: per day, busiest and quietest hours, change from the period before. |
| `describe_places` | Districts, settlements, streets, and bike-hire stations. |
| `air_overview` | Answers broad questions ("How is the air?", jogging, a briefing) across all sensors for PM10 and PM2.5, and says what it assumed. Sensors with readings in under 25% of the hours are listed apart; if every sensor is that thin, it gives no average and says there are too few readings. |
| `describe_data` | Answers questions about the datasets: fields, units, source, time range and updates (`knowledge/data_catalogue.json` plus live counts). |
| `get_air_quality_standards` | Retrieves official EU reference values and the WHO guidelines shown by the European Commission via Tavily. Keeps current and 2030 standards separate and shows the reference link and retrieval date. No sensor or measurement period required. |

### Official standards via Tavily

Set `TAVILY_API_KEY` in `.env` and restart the server. The existing `httpx` dependency calls the Tavily API;
no MCP server or extra SDK installation is needed. Try:

- `What is the EU daily PM2.5 limit, and what changes in 2030?`
- `How do EU and WHO reference values for PM10 differ?`
- `PM2.5 için EU sınırları ve WHO rehber değerleri neler?`

The reference tool extracts the known European Commission standards page. If extraction is unavailable, it
searches only `environment.ec.europa.eu` and accepts only that same official page, with complete tables.
Search snippets and generated search answers are never used as thresholds. Only parsed numeric fields reach
the agent; raw web text is not given to the model. EU legal limits/targets and WHO health guidelines remain
separate, as do annual, daily and hourly values.

Successful retrievals are cached for one week (`STANDARDS_CACHE_TTL_SECONDS=604800`) under
`.cache/ds2/references/`. A failed refresh uses the last saved web reference and preserves its original date.
Without a saved reference, the tool uses the bundled EU values and says live verification was unavailable;
it does not invent WHO values. `TAVILY_TIMEOUT_SECONDS=8` bounds each API request (at most two per refresh).
The reference source, retrieval date and live/saved/fallback status appear below the answer, separately from
DS2 measurement sources. The API key is never included in evidence or cache files.

**Sensor limit calculations continue to use `knowledge/air_quality_limits.json`.** Web retrieval does not
silently change those thresholds. The tool reports differences between fetched values and the daily/hourly
threshold values used for calculations. A reference lookup provides context, not a new compliance calculation;
WHO exceedance counts are not computed. Review a changed official reference before updating the bundled file.
Tavily is optional: an unavailable service or missing key does not affect health/readiness or ordinary sensor queries.

Requests unrelated to the pilot are declined politely without reading any data. A message that the model provider's content filter blocks also gets a polite refusal instead of an error, and is not retried.

Supported pollutant codes: `pm10`, `pm25`, `no2`, `o3`, and `pm1`. A supported code does not mean every sensor measures that pollutant.

### Period selection

- Use `start_date` and `end_date` for explicit dates; the end date is inclusive.
- `weeks_before_latest=0` selects the most recent seven-day window ending at the latest available reading.
- `weeks_before_latest=1` selects the preceding seven-day window.
- A chat question without a period is answered for the most recent 7 days with data (`ASSUME_LATEST_WEEK=true`, the default), and the answer says that the period was assumed. With `ASSUME_LATEST_WEEK=false` the backend asks for the period instead. The model never picks a period itself. The latest week is calculated from the latest data timestamp, not today's date.
- When explicit dates are supplied alongside `weeks_before_latest=0`, the zero is ignored. Combining explicit dates with a nonzero week offset returns an error.

### Request interpretation and clarification

The English demo uses structured model interpretation followed by backend validation:

1. A bounded, tool-free model call extracts structured intent, language, period, pollutant, sensors, ranking measure, and the relationship to the previous request or pending question. Local Ollama uses native JSON-schema output to avoid tool calls printed as text.
2. Populated parameters must cite text from the current message. The backend validates those quotes, explicit ISO dates, known sensors, supported measures, and period limits. Python calculates relative dates.
3. Missing required fields produce a localized question with stable option ids and an **Other** text field. Selecting an option settles it directly; typed replies, including Other, go through interpretation again.
4. Only a complete request reaches the analysis tools. The backend applies settled values to tool arguments in every language. It never relaxes these checks because text is non-English or difficult to interpret.

Independent requests start fresh. Explicit follow-ups can retain earlier choices. If the model cannot establish a continuation, it is instructed to start a new request and ask for missing details. Interpretation errors preserve the pending question so the user can retry. The selected parameters appear below each completed answer.

Natural-language understanding still depends on the selected model; matching a quote and validating a schema cannot prove the semantic interpretation is correct. Requests can be rephrased or corrected through follow-ups. Clarifications, progress steps, errors, data notes, chart titles and follow-ups are localized; the computed facts in the details panel stay in English, because the answer checks compare against them.

Multilingual mode (on by default) adds a separate meaning-preserving English normalization call before structured extraction. Translation is checked for changed numeric tokens and ISO dates. Language detection and interpretation quality are model-dependent: it works well with gpt-5.4 on Azure, while the local 8B model has shown inconsistencies.

## Sample data

| File | Contents |
| --- | --- |
| `sample_data/air_sensors.json` | Five synthetic sensors with names, locations, coordinates, and measured pollutants. |
| `sample_data/air_measurements.json` | 2,472 hourly measurement records covering November 1–21, 2026. |

The sample includes a pollution episode, missing values, a two-day outage at the Bakovci sensor, and no PM2.5 readings at the Rakičan sensor. PM1 measurement fields are empty.

Sensor names, locations, and values are **invented**. According to the generator's documentation, measurement fields follow the example in the hackathon guide; the sensor metadata format is an assumption. Compatibility with the real endpoints must be checked separately.

To regenerate the sample data:

```bash
uv run python scripts/make_sample_data.py
```

This overwrites both existing sample JSON files.

## Configuration

To change the defaults, create a `.env` file if you do not already have one:

```bash
cp .env.example .env
```

If the file already exists, edit it directly. Restart the app after changing settings.

| Variable | Default | Description |
| --- | --- | --- |
| `DATA_MODE` | `sample` | `sample`, or `connector` for real data. |
| `LLM_PROVIDER` | `ollama` | `azure`, `ollama`, `anthropic`, or `test` for automated tests. The `.env.example` and deployment files select `azure`. |
| `LLM_MODEL` | `llama3.1:8b` | A model available through the selected provider; Azure uses `AZURE_OPENAI_DEPLOYMENT` when set. |
| `AZURE_OPENAI_DEPLOYMENT` | Empty | Your Azure deployment name; deployment files use `gpt-5.4`. |
| `AZURE_OPENAI_ENDPOINT` | Environment only | Azure resource URL. |
| `AZURE_OPENAI_API_KEY` | Environment only | Private Azure key. |
| `AZURE_OPENAI_API_VERSION` | `2025-04-01-preview` | Azure API version; Responses requires `2025-03-01-preview` or later. |
| `AZURE_OPENAI_USE_RESPONSES` | `true` | Set false to use Chat Completions instead. |
| `AZURE_OPENAI_REASONING_EFFORT` | `low` | Reasoning effort used for interpretation and answers. |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Local model API URL. |
| `LLM_MAX_TOKENS` | `4000` | Model response token limit. |
| `LLM_TIMEOUT_SECONDS` | `45` | Time limit for one hosted model call. |
| `REQUEST_DEADLINE_SECONDS` | `100` | Time limit for one whole question (`504` with a retry message above it). `0` = no limit. |
| `LLM_EXTRACTION_MODEL` | Empty | Optional smaller/faster model of the same provider for the "understanding your request" step. Empty = `LLM_MODEL`. |
| `ASSUME_LATEST_WEEK` | `true` | A question without a period is answered for the most recent 7 days with data, and the answer says so. `false` = always ask. Other missing details are always asked. |
| `FETCH_WORKERS` | `3` | Parallel page / day requests to the Connector. `1` = strictly sequential. |
| `SCOPE_TTL_SECONDS` | `300` | How long the dataset's first/latest timestamp is remembered between questions. |
| `RATE_LIMIT_PER_MINUTE` | `30` | Questions per client per minute (`429` above it). `0` = unlimited. |
| `TRUSTED_PROXY_HOPS` | `0` | Reverse proxies in front of the app that append the client address to `X-Forwarded-For`. `0` ignores the header (a client can write any value into it); the chart sets `1` for the DS2 ingress. |
| `ENABLE_MULTILINGUAL` | `true` | Understand and answer in English, Slovenian, Hungarian, German, Italian, French, Turkish, Greek and Romanian. `false`: English only. |
| `PAGE_SIZE` | `1000` | Requested dataset page size; values above 1000 are cut. |
| `MAX_PAGES` | `25` | Maximum pages per fetch. |
| `CACHE_TTL_SECONDS` | `900` | Connector response cache lifetime. |
| `MEASUREMENTS_TIME_FILTER` | `true` | Sends `fromTime` / `toTime` in measurement requests. |
| `AUTH_SCHEME` | Empty | Sends the token directly; set to `Bearer` if the endpoint requires it. |

**Time:** days are counted on the UTC+1 ("CET") clock, the EU air-quality reporting convention, with no summer-time shift. The Connector's timestamps stay UTC instants; a reading at 23:30 UTC belongs to the next CET day. Dates in questions mean CET days, and the answer labels times "CET".

**Health:** `GET /api/live` (liveness, always 200) and `GET /api/ready` (readiness: 503 with `problems` until the model and, with `DATA_MODE=connector`, the `air_measurements` dataset are set up) are instant and offline; use them as the container probes. `GET /api/health` is also offline, but always 200 (`status` may be `degraded`), and reports `model_ready` and `model_error`. `GET /api/health?probe=true` also asks the Connector (one record per dataset) and the model server, and says what is wrong. The app starts even if the model cannot be set up (for example an empty `ANTHROPIC_API_KEY`); chat then answers with a clear 503 explaining what to fix.

**Reading large windows:** pages are read in parallel (`FETCH_WORKERS`). If the page budget runs out inside the requested window, the window is read again one CET day at a time (each day with its own budget), provided the endpoint honours `fromTime`/`toTime`. If data is still incomplete, the facts start with a WARNING and the answer must say so.

To use Anthropic, set `LLM_PROVIDER=anthropic`, `LLM_MODEL` to a model you can access, and `ANTHROPIC_API_KEY`. Changing the provider does not automatically change the model name. Local Ollama does not require an Anthropic key.

## Switch to real DS2 data

1. Obtain access details from the DS2 Portal. The route documented in the existing setup notes is: **Local Catalog → Consumer → My Acquired Assets → Data Offer → Request Access → Use Saved Agreement → Transfer → Fetch Data**.
2. Add each dataset's endpoint and token to `.env`. All datasets share one public endpoint; the token selects the dataset.

   ```dotenv
   DATA_MODE=connector
   DS2_AIR_MEASUREMENTS_URL=https://YOUR_CONNECTOR/api/public
   DS2_AIR_MEASUREMENTS_TOKEN=YOUR_MEASUREMENTS_TOKEN
   DS2_TRAFFIC_COUNTS_URL=https://YOUR_CONNECTOR/api/public
   DS2_TRAFFIC_COUNTS_TOKEN=YOUR_TRAFFIC_TOKEN
   DS2_AIR_SENSORS_URL=https://YOUR_CONNECTOR/api/public
   DS2_AIR_SENSORS_TOKEN=YOUR_SENSOR_CATALOGUE_TOKEN
   DS2_TRAFFIC_COUNTERS_URL=https://YOUR_CONNECTOR/api/public
   DS2_TRAFFIC_COUNTERS_TOKEN=YOUR_COUNTER_CATALOGUE_TOKEN
   # and the same pair for CITY_DISTRICTS, SETTLEMENTS, STREETS, BIKE_STATIONS and GEO
   ```

   These URLs and tokens are placeholders. Replace them with the actual values from the portal.

3. Fetch a small page from each dataset to inspect its format:

   ```bash
   uv run python scripts/profile_datasets.py
   ```

4. Restart the server and check [the health probe](http://localhost:8080/api/health?probe=true), then ask a question. Inspect API evidence: `sources[].origin` should be `api` for a fresh Connector retrieval, or `cache` for cached requests.

The profiler writes results to `.cache/profiles/`. In sample mode, the same command profiles synthetic data without calling real endpoints.

### What the Murska Sobota offers contain, and what the agent does about it

| Finding in the live data | What the agent does |
| --- | --- |
| The air-sensor list has 18 names and GeoJSON Point positions, but no pollutant capabilities. | Catalogue names and coordinates are authoritative. Pollutants, reporting intervals and last reports are observed in measurements and refreshed every 30 minutes. |
| The sensor catalogue is not configured. | Derive sensors from the last 30 days of measurements and look up known silent ids. |
| Sensor and traffic-counter coordinates are now available; bike stations still have no coordinates. | Map sensors, assign districts by outlines, and match the nearest counter within 1 km. Without catalogue locations, retain the unconfirmed fallback context. |
| Values of 65535, and PM10 and PM2.5 both exactly 0. | Removed before any average or limit check, counted, and reported. PM2.5 above PM10 is kept but flagged. |
| Traffic counts end on 2 November 2026, long before the air data. | Answers state that date. A traffic check on an assumed week moves to the latest week with counts and says so; dates the user chose are never moved. |
| The traffic-counter list has 13 names and positions. | Traffic checks use the nearest counter within 1 km. A listed counter may have no counts for the requested period. Without this list, sum counters reporting in at least 75% of hours as town-wide traffic. |
| The Connector accepts at most 1000 records per page. | `PAGE_SIZE` is capped at 1000. |
| Units are not stated in the data. | Pollutants are shown in µg/m³ as assumed; confirm this with the pilot before relying on limit checks. |

Reference datasets are loaded once per process; sensor measurement observations are refreshed every 30 minutes, with or without the sensor catalogue. Connector mode caches HTTP responses on disk; sample mode disables this disk cache. If an endpoint does not support time filtering, set `MEASUREMENTS_TIME_FILTER=false` and check whether the page limit leaves the results incomplete.

## Tests

### Automated tests

```bash
uv run pytest
```

The browser map module also has dependency-free Node.js checks:

```bash
node tests/js/sensor-map.test.cjs
```

Tests use sample data, mock HTTP responses, and scripted models. They do not require a running Ollama service or an API key. Coverage includes normalization, pagination, caching, calculations, period selection, answer checks, and the FastAPI flow.

`tests/test_multilingual.py` exercises the real structured interpreter with scripted model outputs across six languages, including missing fields, Other, new requests, follow-ups, invalid dates, and rejected extraction evidence. These tests check the validation boundary; real-model language quality requires live evaluation too.

The opt-in live language check is `uv run python scripts/live_multilingual_eval.py`. It requires a running sample-data server with `ENABLE_MULTILINGUAL=true`; it returns a nonzero status if a check fails. Keep this separate from the English demo evaluation.

### End-to-end evaluation with a real model

With the app running in one terminal, run this in another:

```bash
uv run python scripts/live_eval.py
```

To specify the server URL and report path:

```bash
uv run python scripts/live_eval.py --url http://localhost:8080 --out .cache/live_eval.json
```

The script sends analysis and clarification scenarios to the real model, including the latest week, follow-ups, missing data, unsupported measurements, daily limits, and selecting or typing clarification answers.

Expected values are specific to the included **sample data**. Run with `DATA_MODE=sample`, then inspect the PASS/FAIL totals and detailed JSON report.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /` | Chat interface. |
| `GET /api/live` | Liveness probe: 200 while the process serves requests. |
| `GET /api/ready` | Readiness probe: 200 when questions can be answered, otherwise 503 with `problems`. |
| `GET /api/health` | Data mode, model, and configured datasets (always 200; `?probe=true` checks the Connector and the model). |
| `POST /api/chat/stream` | Streams newline-delimited JSON: `session`, `step`, then `result` or `error`. Errors after streaming starts carry a `status` field; the HTTP response is already 200. |
| `POST /api/chat` | Sends a question; returns an answer, `session_id`, `evidence`, and `meta`. `meta.context_lost: true` means the server no longer knew the `session_id` (restart or eviction): the answer starts a fresh context. |
| `POST /api/reset` | Resets server-side conversation history for a `session_id`. |

Example request:

```bash
curl http://localhost:8080/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"Compare PM10 averages from 2026-11-08 to 2026-11-14."}'
```

For follow-up questions, include the previous response's `session_id` in the request body. Interactive API documentation is available at [http://localhost:8080/docs](http://localhost:8080/docs).

`/api/health` reports configuration; it does not independently verify connectivity to the model provider or data endpoints. Send a chat request to check the full flow.

## Docker and Marketplace packaging

This step requires a running Docker service and the `zip` command:

```bash
scripts/package.sh 0.1.0
```

The script builds a `linux/amd64` image and produces:

```text
dist/msairagent-0.1.0.tar
dist/msairagent-chart.zip
```

The chart in `deploy/chart/msairagent` defines a Flux `HelmRelease` that uses DS2's `ds2modulebase4` chart. The image name and tag come from `values.yaml`. The packaging script sets the requested tag in a temporary chart copy, so the ZIP matches the built image without editing the source chart. It fails early if Docker is unavailable.

Run **one replica with one worker** (the image starts uvicorn with `--workers 1`): conversations are kept in process memory (at most 200, oldest dropped), so another replica would not see them and a restart loses the context of follow-up questions. The browser keeps the chat history, and the page then says the earlier conversation is no longer available. The base chart's keys for replicas and probes are not confirmed; `values.yaml` notes the intended settings (`/api/live`, `/api/ready`, port 8080, 1 replica).

The Docker image and chart default to **Connector + Azure GPT-5.4**. The `.env` used on your laptop is excluded from the image. Before deployment, supply the following privately using the organizer's deployment-parameter procedure:

- `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, and your `AZURE_OPENAI_DEPLOYMENT` if it is not `gpt-5.4`.
- A `_URL` and `_TOKEN` pair for each of `DS2_AIR_SENSORS`, `DS2_AIR_MEASUREMENTS`, `DS2_TRAFFIC_COUNTERS`, `DS2_TRAFFIC_COUNTS`, `DS2_CITY_DISTRICTS`, `DS2_SETTLEMENTS`, `DS2_STREETS`, `DS2_BIKE_STATIONS`, and `DS2_GEO`. The chart's `values.yaml` must declare each of them, with empty values.
- Any confirmed endpoint-specific settings, such as `MEASUREMENTS_TIME_FILTER` or `AUTH_SCHEME`.

The blank entries in the committed chart are placeholders, not working credentials. Keep real values out of the image, chart ZIP, and public issue. Use the exact deployment that passed local tests. Inside a container, `localhost` refers to the container itself; accessing local Ollama requires an address reachable from that environment.

For a local container smoke test, use an existing private environment file (containing the intended data mode and endpoints):

```bash
docker run --rm --env-file .env -p 8081:8080 msairagent:0.1.0
```

Check `http://localhost:8081/api/health` and send a chat request. A successful image build alone does not verify Azure or Connector connectivity. Follow [the readiness checklist and four-minute demo plan](docs/demo.md) before submission.

Keep real tokens and API keys out of the repository and public GitHub issues. `.env` is ignored by Git.

## Project structure

```text
app/
  agent.py              Agent instructions, model selection, and tool definitions
  interpretation.py     Structured multilingual extraction and validated request merging
  localization.py       Localized clarification labels and input messages
  clarify.py            Request frames, choices, periods, and reply validation
  main.py               FastAPI endpoints and session management
  tools.py              Python tools called by the agent
  analysis.py           Calculations and code-written facts
  answer_check.py       Checks model answers against tool results
  repository.py         Raw data normalization, sensor list and period selection
  quality.py            Faulty-reading rules and gap figures
  context_tools.py      Data quality, traffic and place tools
  overview.py           General air overview and data description tools
  tool_args.py          Cleaning of tool arguments
  connector.py          HTTP, pagination, and disk caching
  datasets.py           Dataset keys and access configuration
  provenance.py         Source, chart, and warning models
  sample_transport.py   Serves sample data as mock HTTP responses
  config.py             Defaults and environment settings
  static/               Chat interface
sample_data/            Synthetic development data
knowledge/              Air quality references, source notes and unconfirmed sensor places
scripts/                Data generation, profiling, live evaluation, and packaging
tests/                  Automated tests
deploy/chart/           DS2 chart for the Marketplace
```

## Current scope and limitations

- Sensor comparison supports period averages and the highest hourly readings. Highest daily averages, medians, and other ranking measures require the user to choose a supported alternative.
- Comparisons calculate results for all matching sensors; explicit date ranges are limited to approximately two months.
- Traffic checks show whether readings moved together, never that traffic caused them, and report the hourly link and the high days separately. With the live data each sensor is compared with the nearest counter within 1 km, for weeks up to 2 November 2026; without counter positions all counters are added together.
- Units are not stated in the data. Values are assumed to be µg/m³; until the pilot confirms this (`units_confirmed` in `knowledge/air_quality_limits.json`), every limit result carries that assumption in the facts and in a note under the answer.
- Bike-hire data lists station names and slot counts only; it has no availability.
- Chats are stored in the browser's `localStorage`. Model context lives in server memory; successful responses retain the last six user turns. Restarting the server clears that context; the page then says the earlier conversation is no longer available.
- References are stored in `knowledge/air_quality_limits.json`. Current and post-2030 rules are distinguished; WHO values have not yet been added. Source: [European Commission air quality standards](https://environment.ec.europa.eu/topics/air/air-quality/eu-air-quality-standards_en).
- The live behaviour above was built from data fetched from the Connector on 4 December 2026. Offers and tokens can change.
- The packaged image was last checked locally (Connector + Azure, probes, questions, follow-up, restart) on 4 December 2026: see [docs/container-check-2026-12-04.md](docs/container-check-2026-12-04.md). It has not yet been run in the DS2 sandbox.

## Troubleshooting

| Situation | What to check |
| --- | --- |
| Model connection error | The error says which of these it is: Ollama not running or `OLLAMA_BASE_URL` wrong, model not installed (`ollama pull`), or a rejected / missing API key. `GET /api/health?probe=true` shows the same. For Azure, check the endpoint, key, deployment name, and API version. For Ollama, check that the service is running, `ollama list` contains the model, and `OLLAMA_BASE_URL` is correct. |
| `Address already in use` | Choose another port: `uv run uvicorn app.main:app --port 8081`. |
| API evidence reports `origin: sample` | The app is using `DATA_MODE=sample`. Configure Connector mode and restart the server. |
| `Computed facts shown` | The model's answer failed validation; the app is displaying computed facts. Inspect the checks under **Data & agent details**. |
| Connector returns 401 / 403 | Check that the token belongs to the dataset, is valid, and uses the required `AUTH_SCHEME`. |
| No data for the selected dates | Sample data covers November 1–21, 2026. An empty period does not mean zero pollution. |
