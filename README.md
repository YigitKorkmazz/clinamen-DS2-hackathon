# clinamen — DS2 Air Quality Agent

An assistant built for the DS2 Hackathon that turns air quality data from **Murska Sobota, Slovenia**, into answers people can understand.

Users ask questions in plain language. The agent selects a Python tool, the tool retrieves and analyses the data, and the app displays an explanation with charts. Sensors, periods, sources, and data quality warnings appear alongside each answer.

**Local development uses synthetic sample data.** The data is included in this repository; no separate download or database setup is required. Real DS2 data requires Connector endpoints and a token for each dataset.

## Quick start

Requirements:

- **uv** and **Python 3.12**. The project requires `>=3.12,<3.13`; uv can download a suitable Python version if needed.
- A running **Ollama** service and the `llama3.1:8b` model.
- Internet access for the initial dependency and model downloads.

After cloning the repository, run these commands from the project directory:

```bash
ollama pull llama3.1:8b
uv sync --frozen
uv run uvicorn app.main:app --port 8080
```

If the Ollama desktop app is running, you do not need to start another service. For a terminal-based setup, run `ollama serve` in a separate terminal.

Open [http://localhost:8080](http://localhost:8080).

**A `.env` file is optional.** The defaults use sample data and local Ollama:

```dotenv
DATA_MODE=sample
LLM_PROVIDER=ollama
LLM_MODEL=llama3.1:8b
OLLAMA_BASE_URL=http://localhost:11434/v1
```

`localhost` refers to the computer running the app. Each team member can use the same URL to connect to their own local Ollama service.

## Try it

Enter this question in the chat:

> On how many days from 2026-11-08 to 2026-11-14 was the PM10 daily limit exceeded at sensor 5401?

With the included sample data, the expected result is **4 days**, with a PM10 period average of **47.9 µg/m³**. Daily limit checks are calculated separately from the period average.

Use the **Sources** button to view charts, sensors, periods, and source records. In sample mode, the source is labelled **Sample data**.

More example questions:

- `Which air quality sensors are available, and what do they measure?`
- `Compare PM10 averages across all sensors from 2026-11-08 to 2026-11-14.`
- `And the week before that?`
- `What was the PM2.5 average at the Rakičan sensor?`

The current agent instructions ask it to answer in the user's language, using English if the language is unclear.

## Architecture

```text
Chat interface — HTML / CSS / JavaScript
    ↓ POST /api/chat
FastAPI + session history
    ↓
Pydantic AI — one agent
    ├─ find_sensors
    ├─ summarize_air_quality
    └─ compare_sensors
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

Sources, fetch times, cache status, charts, and warnings are recorded by the code.

## Agent tools

| Tool | Purpose |
| --- | --- |
| `find_sensors` | Lists sensors, optionally filtered by location or pollutant. |
| `summarize_air_quality` | Summarizes one sensor's readings, gaps, and limit checks for a pollutant and period. |
| `compare_sensors` | Ranks sensors by **period average** for the same pollutant and period, reporting incomplete comparisons. |

Supported pollutant codes: `pm10`, `pm25`, `no2`, `o3`, and `pm1`. A supported code does not mean every sensor measures that pollutant.

### Period selection

- Use `start_date` and `end_date` for explicit dates; the end date is inclusive.
- `weeks_before_latest=0` selects the most recent seven-day window ending at the latest available reading.
- `weeks_before_latest=1` selects the preceding seven-day window.
- If no period parameters are supplied, the tool defaults to the most recent seven-day window. This is calculated from the latest data timestamp, not today's date.
- When explicit dates are supplied alongside `weeks_before_latest=0`, the zero is ignored. Combining explicit dates with a nonzero week offset returns an error.

**A dynamic clarification flow with selectable options has not yet been implemented.** The current prompt asks for a short follow-up question when a request is unclear; the backend does not yet provide a structured multiple-choice flow.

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
| `LLM_PROVIDER` | `ollama` | `ollama`, `anthropic`, or `test` for automated tests. |
| `LLM_MODEL` | `llama3.1:8b` | A model available through the selected provider. |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Local model API URL. |
| `LLM_MAX_TOKENS` | `4000` | Model response token limit. |
| `PAGE_SIZE` | `200` | Requested dataset page size. |
| `MAX_PAGES` | `25` | Maximum pages per fetch. |
| `CACHE_TTL_SECONDS` | `900` | Connector response cache lifetime. |
| `MEASUREMENTS_TIME_FILTER` | `true` | Sends `fromTime` / `toTime` in measurement requests. |
| `AUTH_SCHEME` | Empty | Sends the token directly; set to `Bearer` if the endpoint requires it. |

To use Anthropic, set `LLM_PROVIDER=anthropic`, `LLM_MODEL` to a model you can access, and `ANTHROPIC_API_KEY`. Changing the provider does not automatically change the model name. Local Ollama does not require an Anthropic key.

## Switch to real DS2 data

The first version analyses only **air quality sensors** and **air quality measurements**. Keys for the other Slovenian datasets are defined and can be inspected by the profiler, but the agent does not yet use them in its analyses.

1. Obtain access details from the DS2 Portal. The route documented in the existing setup notes is: **Local Catalog → Consumer → My Acquired Assets → Data Offer → Request Access → Use Saved Agreement → Transfer → Fetch Data**.
2. Add each dataset's endpoint and token to `.env`:

   ```dotenv
   DATA_MODE=connector
   DS2_AIR_SENSORS_URL=https://YOUR_CONNECTOR/sensors
   DS2_AIR_SENSORS_TOKEN=YOUR_SENSORS_TOKEN
   DS2_AIR_MEASUREMENTS_URL=https://YOUR_CONNECTOR/measurements
   DS2_AIR_MEASUREMENTS_TOKEN=YOUR_MEASUREMENTS_TOKEN
   ```

   These URLs and tokens are placeholders. Replace them with the actual values from the portal.

3. Fetch a small page from each dataset to inspect its format:

   ```bash
   uv run python scripts/profile_datasets.py air_sensors air_measurements
   ```

4. Check fields, sensor identifiers, units, time zones, measurement frequency, and pagination. Adapt the normalization rules in `app/repository.py` if needed. Also verify that the first/last-record approach used to find the latest timestamp matches the endpoint's ordering.
5. Restart the server and ask a question using real data. The source panel should show `Connector API`, or `Cached API call` for cached requests.

The profiler writes results to `.cache/profiles/`. In sample mode, the same command profiles synthetic data without calling real endpoints.

Sensor metadata stays in memory for the lifetime of the process. Measurements are requested by date range; sensor filtering happens in Python. Connector mode caches HTTP responses on disk; sample mode disables this disk cache. If an endpoint does not support time filtering, set `MEASUREMENTS_TIME_FILTER=false` and check whether the page limit leaves the results incomplete.

## Tests

### Automated tests

```bash
uv run pytest
```

Tests use sample data, mock HTTP responses, and scripted models. They do not require a running Ollama service or an API key. Coverage includes normalization, pagination, caching, calculations, period selection, answer checks, and the FastAPI flow.

### End-to-end evaluation with a real model

With the app running in one terminal, run this in another:

```bash
uv run python scripts/live_eval.py
```

To specify the server URL and report path:

```bash
uv run python scripts/live_eval.py --url http://localhost:8080 --out .cache/live_eval.json
```

The script sends nine scenarios to the real model: the latest week, the preceding week, missing data, an unsupported sensor measurement, an empty period, PM1, daily limit exceedances, sensor inventory, and the PM2.5 limit's effective date.

Expected values are specific to the included **sample data**. Run with `DATA_MODE=sample`, then inspect the PASS/FAIL totals and detailed JSON report.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /` | Chat interface. |
| `GET /api/health` | Data mode, model, and configured datasets. |
| `POST /api/chat` | Sends a question; returns an answer, `session_id`, `evidence`, and `meta`. |
| `POST /api/reset` | Resets server-side conversation history for a `session_id`. |

Example request:

```bash
curl http://localhost:8080/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"Compare PM10 averages from 2026-11-08 to 2026-11-14."}'
```

For follow-up questions, include the previous response's `session_id` in the request body. Interactive API documentation is available at [http://localhost:8080/docs](http://localhost:8080/docs).

`/api/health` reports configuration; it does not independently verify connectivity to Ollama or data endpoints. Send a chat request to check the full flow.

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

The chart in `deploy/chart/msairagent` defines a Flux `HelmRelease` that uses DS2's `ds2modulebase4` chart. Environment variables are supplied through `values.yaml`. If the image tag changes, update `image.tag` in `templates/msairagentcomponent1.yaml` too; the script does not update it automatically.

The Docker image and chart default to **Connector + Anthropic**. Set endpoints, tokens, the model name, and the API key for deployment. Inside a container, `localhost` refers to the container itself; accessing Ollama on your computer requires an address reachable from that environment.

Keep real tokens and API keys out of the repository and public GitHub issues. `.env` is ignored by Git.

## Project structure

```text
app/
  agent.py              Agent instructions, model selection, and tool definitions
  main.py               FastAPI endpoints and session management
  tools.py              Python tools called by the agent
  analysis.py           Calculations and code-written facts
  answer_check.py       Checks model answers against tool results
  repository.py         Raw data normalization and period selection
  connector.py          HTTP, pagination, and disk caching
  datasets.py           Dataset keys and access configuration
  provenance.py         Source, chart, and warning models
  sample_transport.py   Serves sample data as mock HTTP responses
  config.py             Defaults and environment settings
  static/               Chat interface
sample_data/            Synthetic development data
knowledge/              Air quality references and source notes
scripts/                Data generation, profiling, live evaluation, and packaging
tests/                  Automated tests
deploy/chart/           DS2 chart for the Marketplace
```

## Current scope and limitations

- Sensor comparison ranks by period average. Separate ranking by the highest individual reading and a multiple-choice clarification flow are not yet implemented.
- A comparison uses at most eight sensors; explicit date ranges are limited to approximately two months.
- Traffic, bike stations, and district geometries are not yet part of the analysis flow.
- Chats are stored in the browser's `localStorage`. Model context lives in server memory; successful responses retain the last six user turns. Restarting the server clears that context.
- References are stored in `knowledge/air_quality_limits.json`. Current and post-2030 rules are distinguished; WHO values have not yet been added. Source: [European Commission air quality standards](https://environment.ec.europa.eu/topics/air/air-quality/eu-air-quality-standards_en).
- Real Connector formats and access behaviour must be verified against the actual endpoints.

## Troubleshooting

| Situation | What to check |
| --- | --- |
| Model connection error | Is Ollama running? Does `ollama list` show the selected model? Is `OLLAMA_BASE_URL` correct? |
| `Address already in use` | Choose another port: `uv run uvicorn app.main:app --port 8081`. |
| Sources show `Sample data` | The app is using `DATA_MODE=sample`. Configure Connector mode and restart the server. |
| `Computed facts shown` | The model's answer failed validation; the app is displaying computed facts. Inspect the checks in the source panel. |
| Connector returns 401 / 403 | Check that the token belongs to the dataset, is valid, and uses the required `AUTH_SCHEME`. |
| No data for the selected dates | Sample data covers November 1–21, 2026. An empty period does not mean zero pollution. |
