# Connector readiness and four-minute demo

This is a preparation checklist, not a claim that real Connector data or the DS2 deployment has already been validated. Sample values and dates are invented and must not be presented as pilot results.

## Before recording

1. Obtain the air-sensor and air-measurement endpoint/token pairs from the DS2 Portal. Store them privately. Set `DATA_MODE=connector` and restart the app.
2. Run `uv run python scripts/profile_datasets.py air_sensors air_measurements`. Inspect the small responses in `.cache/profiles/` and confirm:
   - Sensor IDs join correctly to measurement IDs; names, locations, and coordinates mean what the agent expects.
   - Pollutants use the expected units. Confirm timezone conventions and measurement frequency.
   - Pagination, `total`, and date filtering behave as documented; confirm ordering before trusting the first/last-record timestamp probe.
   - The requested date range returns the intended records. Adapt `app/repository.py` if field names differ; do not guess units or sensor locations.
3. Ask at least one explicit-date question and check the result against a small manually inspected response. Test a second pollutant and a missing-data case if available.
4. Confirm the UI says **Connector API** for a fresh retrieval. Cached calls must remain labelled **Cached API call**; use a clean cache for the live-retrieval scene if needed. Never display keys or authorization headers in the recording.
5. Test `Which sensor had the highest PM10?`, select a real available period and ranking measure, then try a follow-up. Confirm charts, sensors, warnings, and source details refer to that same request.
6. Build with `scripts/package.sh 0.1.0`, then run the image with the private `.env` as described in the README. Verify the container reports Azure, the intended deployment, and Connector mode, then send a real question. Recheck DS2-specific deployment parameters with the organizers; local Docker is not the sandbox.

If real endpoints are unavailable, keep rehearsing with clearly labelled sample data and leave these checks open. Do not claim a real-data integration has passed.

## Recording plan (at most four minutes)

| Time | Show | Explain |
| --- | --- | --- |
| 0:00–0:25 | App and one sentence about the user | “A resident or city officer can ask about air quality without knowing sensor IDs or the dataset schema.” Mention existing code/frameworks used. |
| 0:25–1:00 | Ask `Which sensor had the highest PM10?` | The agent asks for the missing period and measure instead of guessing. Choose options that match the real dataset. |
| 1:00–1:50 | Tool progress, answer, chart, and location context | Explain the computed result and the distinction between a period average and a single hourly peak. Use actual pilot results only. |
| 1:50–2:35 | Open **Data & agent details** | Show the Connector dataset, requested period, fetch origin, and records. Explain what the numbers mean and where they came from. |
| 2:35–3:20 | A follow-up or an incomplete-data example | Show that the app works for another question and exposes gaps rather than presenting missing data as zero. Do not promise a real gap exists before inspecting the data. |
| 3:20–3:50 | Return to the main result | State the practical benefit and current scope: sensor summaries/comparisons, no causal claim about traffic. |
| 3:50–4:00 | Finish | State the agent name and pilot; keep the final video within four minutes. |

The brief sets code freeze at **16:15 CET** and submission at **17:30 CET** on the team's event day. After freeze, package and record. Send the video link with team/pilot information by the stated channel. The Marketplace chart and accompanying GitHub issue are the optional bonus submission; credentials must go through the private organizer procedure, not the public issue. Confirm the final instructions at kick-off.
