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
4. Confirm API evidence reports `origin: api` for a fresh retrieval or `origin: cache` for a cached call; use a clean cache for the live-retrieval scene if needed. Never display keys or authorization headers in the recording.
5. Test `Which sensor had the highest PM10?`, select a real available period and ranking measure, then try a follow-up. Confirm charts, sensors, warnings, and source details refer to that same request.
6. Build with `scripts/package.sh 0.1.0`, then run the image with the private `.env` as described in the README. Verify the container reports Azure, the intended deployment, and Connector mode, then send a real question. Recheck DS2-specific deployment parameters with the organizers; local Docker is not the sandbox.

If real endpoints are unavailable, keep rehearsing with clearly labelled sample data and leave these checks open. Do not claim a real-data integration has passed.

## Notes for the live Murska Sobota data

- The air-sensor list (18 sensors) and the traffic-counter list (13 counters) have names and GeoJSON positions. Configure `DS2_AIR_SENSORS`, `DS2_AIR_MEASUREMENTS`, `DS2_TRAFFIC_COUNTERS`, `DS2_TRAFFIC_COUNTS`, `DS2_CITY_DISTRICTS`, `DS2_SETTLEMENTS`, `DS2_STREETS`, `DS2_BIKE_STATIONS` and `DS2_GEO` (`_URL` and `_TOKEN` each).
- Sensors appear on the OpenStreetMap sensor map below the charts, and traffic checks use the nearest counter within 1 km. Bike stations still have no positions.
- Units are not stated in the data: limit results assume µg/m³ and say so until the pilot confirms the units.
- Traffic counts end on 2 November 2026. Ask traffic questions about weeks before that, or show how the agent says the data is missing.
- Questions that show the live data well: `Which sensors have data problems?`, `Compare PM10 averages across all sensors in the latest week.`, then `Was it the traffic?`, `How busy was the traffic from 2026-10-26 to 2026-11-01?`, `Which bike stations are in Murska Sobota?`, `In which settlement is Cvetna ulica?`, and one question in Slovenian, Greek or Romanian.
- Traffic can be part of the story, but only as the check reports it: the hourly link and the traffic on the high days, reported separately, never a cause. Adjust the 3:20 line of the plan accordingly.

## Recording plan (at most four minutes)

| Time | Show | Explain |
| --- | --- | --- |
| 0:00–0:25 | App and one sentence about the user | “A resident or city officer can ask about air quality without knowing sensor IDs or the dataset schema.” Mention existing code/frameworks used. |
| 0:25–1:00 | Ask `Which sensor had the highest PM10?` | The agent asks which measure (period average or highest hourly reading) instead of guessing, and says it used the most recent 7 days with data because no period was given. |
| 1:00–1:50 | Tool progress, answer, chart, and location context | Explain the computed result and the distinction between a period average and a single hourly peak. Use actual pilot results only. |
| 1:50–2:35 | Open **Data & agent details** | Show the Connector dataset, requested period, records, tool arguments and answer checks. Explain what the numbers mean and where they came from. |
| 2:35–3:20 | A follow-up or an incomplete-data example | Show that the app works for another question and exposes gaps rather than presenting missing data as zero. Do not promise a real gap exists before inspecting the data. |
| 3:20–3:50 | Return to the main result | State the practical benefit and current scope: sensor summaries/comparisons, no causal claim about traffic. |
| 3:50–4:00 | Finish | State the agent name and pilot; keep the final video within four minutes. |

The brief sets code freeze at **16:15 CET** and submission at **17:30 CET** on the team's event day. After freeze, package and record. Send the video link with team/pilot information by the stated channel. The Marketplace chart and accompanying GitHub issue are the optional bonus submission; credentials must go through the private organizer procedure, not the public issue. Confirm the final instructions at kick-off.
