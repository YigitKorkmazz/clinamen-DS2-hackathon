"""The Slovenian (Murska Sobota) datasets from the hackathon brief.

On the day the hackathon Catalogue offered no air-sensor list and no traffic-counter list: without
those two URLs the sensor list is derived from the measurements (see repository.py) and traffic is
read from all counters together.

Each dataset gets its own endpoint URL and its own token from the DS2 Local
Catalog on the day ("Fetch Data" -> API Access Details). They are configured as

    DS2_<KEY>_URL=...
    DS2_<KEY>_TOKEN=...

e.g. DS2_AIR_MEASUREMENTS_URL / DS2_AIR_MEASUREMENTS_TOKEN.
"""

import os
from dataclasses import dataclass

from app.config import Settings

SAMPLE_BASE_URL = "http://sample.local"
SAMPLE_TOKEN = "sample-token"


@dataclass(frozen=True)
class Dataset:
    key: str
    catalog_id: str  # id as listed in the Global Catalogue (per the brief)
    title: str
    used_by_agent: bool = False


DATASETS: dict[str, Dataset] = {
    d.key: d
    for d in [
        Dataset("air_sensors", "moms-air-quality-sensors", "Air quality sensors", True),
        # The catalogue id is spelled this way in the brief; check on the day.
        Dataset("air_measurements", "moms-air-qualkity-measurements", "Air quality measurements", True),
        Dataset("traffic_counters", "moms-traffic-counters", "Traffic counters", True),
        Dataset("traffic_counts", "moms-traffic-count", "Traffic counts", True),
        Dataset("settlements", "moms-settlements", "Settlements", True),
        Dataset("city_districts", "moms-city-districts", "City districts", True),
        Dataset("streets", "moms-streets", "Streets", True),
        Dataset("bike_stations", "bike-hire-docking-stations", "Bike-hire docking stations", True),
        # District and settlement outlines: one GeoJSON shape per request, ?id=<district or settlement id>.
        Dataset("geo", "moms-get-geo", "District and settlement outlines", True),
    ]
}


class DatasetNotConfigured(RuntimeError):
    pass


def endpoint_for(key: str, settings: Settings) -> tuple[str, str]:
    """Return (url, token) for a dataset key."""
    if key not in DATASETS:
        raise KeyError(f"Unknown dataset key: {key}")
    if settings.data_mode == "sample":
        return f"{SAMPLE_BASE_URL}/{key}", SAMPLE_TOKEN
    url = os.environ.get(f"DS2_{key.upper()}_URL", "").strip()
    token = os.environ.get(f"DS2_{key.upper()}_TOKEN", "").strip()
    if not url or not token:
        raise DatasetNotConfigured(
            f"Dataset '{key}' is not configured: set DS2_{key.upper()}_URL and DS2_{key.upper()}_TOKEN."
        )
    return url, token


def is_configured(key: str, settings: Settings) -> bool:
    try:
        endpoint_for(key, settings)
    except DatasetNotConfigured:
        return False
    return True


def configured_keys(settings: Settings) -> list[str]:
    keys = []
    for key in DATASETS:
        try:
            endpoint_for(key, settings)
            keys.append(key)
        except DatasetNotConfigured:
            pass
    return keys
