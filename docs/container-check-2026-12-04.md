# Container check, 4 December 2026

The image `msairagent:0.1.0` was built with `scripts/package.sh 0.1.0` (linux/amd64, run under emulation on an Apple Silicon Mac) from the uncommitted working tree of the `hide-fetch-time` branch, with the traffic verdict, thin-data, unit-assumption, probe and single-worker changes. It was run locally with `DATA_MODE=connector`, the live Murska Sobota offers and Azure gpt-5.4 (`docker run --env-file .env`). **It was not run in the DS2 sandbox**, and the Helm chart was not rendered (the `ds2modulebase4` base chart is not available here).

## Package

| Check | Result |
| --- | --- |
| Image architecture | `amd64` |
| Command | `uvicorn app.main:app --host 0.0.0.0 --port 8080 --workers 1` |
| Image tag in `dist/msairagent-chart.zip` `values.yaml` | `0.1.0`, matches the image |
| Files in `/app` | `.venv`, `app`, `knowledge`, `sample_data`, `pyproject.toml`, `uv.lock`; no `.env` anywhere in the image |
| Secrets in the image environment | none (only the Python base image's `GPG_KEY`) |
| Secrets in the chart zip | all token and key values empty |
| Image size | 114 MB (`dist/msairagent-0.1.0.tar`) |

## Probes

| Endpoint | Result |
| --- | --- |
| `GET /api/live` | 200 `{"status": "alive"}` |
| `GET /api/ready` | 200 `{"status": "ready", "data_mode": "connector"}` |
| `GET /api/health` | 200, `status: ok`, Azure gpt-5.4, nine datasets configured |
| `GET /api/health?probe=true` | 200, `status: ok`: every dataset answered from the Connector (`origin: api`; 246,374 air measurement records, 712,063 traffic count records) and the model answered |

## Questions

| Question | Time | Tools | Result |
| --- | --- | --- | --- |
| Which sensor had the highest PM10 average in the most recent week with data? | 12.4 s | compare_sensors | Answered; names the leader's 55% coverage as uncertain; limit results say µg/m³ is assumed. |
| And the week before that? (same chat) | 11.8 s | compare_sensors | Follow-up kept PM10 and the measure and moved one week back. |
| Was the high PM10 at sensor 5408 from 2026-10-26 to 2026-11-01 caused by traffic? | 13.7 s | check_traffic | No counter within 1 km of MS Rakičan: says the data cannot tell, no causal claim. |
| What was the PM1 average at sensor 5408 in the most recent week with data? | 11.4 s | summarize_air_quality | Says 5408 does not measure PM1 and lists what it does measure. |
| What was the PM10 average at sensor 5408 from 2025-01-01 to 2025-01-07? | 10.6 s | summarize_air_quality | 24.4 µg/m³, 94% coverage, one day above the daily limit, unit assumption stated. |
| And the week before that? (after `docker restart`, old chat id) | 7.0 s | none | `meta.context_lost: true`; the agent asks for the pollutant instead of using the lost context. |
| Compare PM10 averages across all sensors from 2026-10-26 to 2026-11-01. Did it move with the traffic? | 26.6 s | compare_sensors, check_traffic | Ranking with sensors under 75% marked uncertain and those under 25% listed as not ranked. Traffic: "no link" with both parts given (hourly correlation −0.17, high days 95–98% of usual traffic), no causal claim. |

## Open

- Run the same image in the DS2 sandbox and confirm the base chart's keys for replicas and probes (see the operator note in `deploy/chart/msairagent/values.yaml`).
- Units are still unconfirmed by the pilot.
- In the last answer the limit sentence did not repeat the µg/m³ assumption; the note under the answer still shows it.
