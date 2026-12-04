"""Serve sample_data/*.json as if it came from a Connector endpoint.

The real HTTP client (paging, auth header, extraction) runs unchanged against
this transport, so switching DATA_MODE to "connector" only swaps the URLs.
The response shape follows the paginated example in the hackathon guide.
"""

import json
from datetime import datetime
from pathlib import Path

import httpx

from app.datasets import SAMPLE_TOKEN


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class SampleTransport(httpx.MockTransport):
    def __init__(self, sample_dir: Path):
        self.sample_dir = sample_dir
        self._cache: dict[str, list[dict]] = {}
        super().__init__(self._handle)

    def _load(self, key: str) -> list[dict] | None:
        if key not in self._cache:
            path = self.sample_dir / f"{key}.json"
            if not path.exists():
                return None
            self._cache[key] = json.loads(path.read_text())["items"]
        return self._cache[key]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("Authorization", "").split()[-1:] != [SAMPLE_TOKEN]:
            return httpx.Response(401, json={"error": "unauthorized"})
        key = request.url.path.strip("/")
        items = self._load(key)
        if items is None:
            return httpx.Response(404, json={"error": f"no sample data for {key}"})

        q = request.url.params
        if "fromTime" in q or "toTime" in q:
            start = _parse_time(q["fromTime"]) if "fromTime" in q else None
            end = _parse_time(q["toTime"]) if "toTime" in q else None
            items = [
                r
                for r in items
                if "time" in r
                and (start is None or _parse_time(r["time"]) >= start)
                and (end is None or _parse_time(r["time"]) <= end)
            ]
        if "entityId" in q:
            items = [r for r in items if str(r.get("entity_id")) == q["entityId"]]
        if q.get("order") == "desc":
            items = items[::-1]
        page = int(q.get("page", 1))
        size = int(q.get("pageSize", 100))
        chunk = items[(page - 1) * size : page * size]
        return httpx.Response(200, json={"page": page, "pageSize": size, "total": len(items), "items": chunk})
