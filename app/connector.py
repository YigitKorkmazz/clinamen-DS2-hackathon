"""HTTP access to the DS2 Connector data endpoints, with paging and a disk cache.

Per the hackathon guide: each dataset has an endpoint URL and a token, sent in
the Authorization header. Large datasets are paged with page/pageSize and the
records sit in an "items" array; some endpoints also accept fromTime/toTime.
Response shapes vary per dataset, so extraction is deliberately tolerant.
"""

import hashlib
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from app.config import Settings
from app.datasets import DATASETS, endpoint_for
from app.provenance import SourceRecord

LIST_KEYS = ("items", "data", "results", "records", "features", "rows")
PAGING_KEYS = ("page", "pageSize", "total")
MAX_PAGE_SIZE = 1000  # the live Connector answers HTTP 500 above this instead of capping


class DataSourceError(RuntimeError):
    """A data request failed. Messages never contain the token."""


@dataclass
class FetchResult:
    items: list[dict[str, Any]]
    source: SourceRecord
    first_body: Any = field(default=None, repr=False)  # raw first response, for the profiler


def extract_items(body: Any) -> tuple[list[dict[str, Any]], int | None, bool]:
    """Return (records, total, looks_paginated) from one response body."""
    if isinstance(body, list):
        return [r if isinstance(r, dict) else {"value": r} for r in body], None, False
    if isinstance(body, dict):
        paginated = any(k in body for k in PAGING_KEYS)
        total = body.get("total") if isinstance(body.get("total"), int) else None
        for key in LIST_KEYS:
            if isinstance(body.get(key), list):
                return [r if isinstance(r, dict) else {"value": r} for r in body[key]], total, paginated
        for value in body.values():  # unknown wrapper: first list of objects
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return value, total, paginated
        return [body], total, False
    return [], None, False


class ConnectorClient:
    def __init__(
        self,
        settings: Settings,
        transport: httpx.BaseTransport | None = None,
        origin_label: str = "api",
        use_cache: bool = True,
    ):
        self.settings = settings
        self.origin_label = origin_label
        self.use_cache = use_cache
        self._http = httpx.Client(timeout=settings.request_timeout_seconds, transport=transport)

    def close(self) -> None:
        self._http.close()

    # ---- public -----------------------------------------------------------

    def fetch(
        self,
        key: str,
        params: dict[str, Any] | None = None,
        *,
        all_pages: bool = True,
        page_size: int | None = None,
        max_pages: int | None = None,
        start_page: int = 1,
        use_cache: bool | None = None,
    ) -> FetchResult:
        url, token = endpoint_for(key, self.settings)
        params = {k: v for k, v in (params or {}).items() if v is not None}
        size = max(1, min(page_size or self.settings.page_size, MAX_PAGE_SIZE))
        limit = (max_pages or self.settings.max_pages) if all_pages else 1
        cache_on = self.use_cache if use_cache is None else use_cache

        cache_file = self._cache_path(key, url, params, size, limit, start_page)
        if cache_on:
            cached = self._read_cache(cache_file)
            if cached is not None:
                return self._result(key, url, params, cached, origin="cache")

        payload = self._download(key, url, token, params, size, limit, start_page)
        if cache_on:
            self._write_cache(cache_file, payload)
        return self._result(key, url, params, payload, origin=self.origin_label)

    def fetch_object(self, key: str, params: dict[str, Any]) -> tuple[Any, SourceRecord]:
        """One request without paging, for endpoints that return a single object (outlines by ?id=)."""
        url, token = endpoint_for(key, self.settings)
        cache_file = self._cache_path(key, url, params, 0, 0, 0)
        if self.use_cache and (cached := self._read_cache(cache_file)) is not None:
            return cached["first_body"], self._result(key, url, params, cached, origin="cache").source
        body = self._get(key, url, token, params)
        payload = {"fetched_at": datetime.now(UTC).isoformat(), "items": [body] if body else [], "total": None,
                   "pages": 1, "truncated": False, "first_body": body}
        if self.use_cache and body:
            self._write_cache(cache_file, payload)
        return body, self._result(key, url, params, payload, origin=self.origin_label).source

    # ---- internals ----------------------------------------------------------

    def _download(self, key, url, token, params, size, limit, start_page=1) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        total: int | None = None
        pages = 0
        truncated = False
        first_body = None
        previous_page: list[dict[str, Any]] | None = None
        fetched_at = datetime.now(UTC)

        page = start_page
        prefetched: dict[int, Any] = {}
        while True:
            if page in prefetched:
                body = prefetched.pop(page)
            else:
                body = self._get(key, url, token, {**params, "page": page, "pageSize": size})
            pages += 1
            if first_body is None:
                first_body = body
            page_items, page_total, paginated = extract_items(body)
            total = page_total if page_total is not None else total
            if pages == 2 and not prefetched and previous_page is not None and page_items != previous_page:
                # Page 2 differs from page 1, so the endpoint honours the page parameter: read the
                # rest in parallel. This only fills `prefetched`; the loop below runs exactly as before.
                prefetched = self._prefetch(key, url, token, params, size, page + 1, total, len(previous_page), limit - pages)

            if previous_page is not None and page_items == previous_page:
                # The endpoint ignores the page parameter: we cannot read further.
                truncated = total is None or len(items) < total
                break
            items.extend(page_items)
            previous_page = page_items

            if not paginated or not page_items:
                break
            if total is not None:
                if len(items) >= total:
                    break
                # The server may cap pageSize below what we asked for: keep going
                # as long as it reports more records.
            elif len(page_items) < size:
                break
            if pages >= limit:
                truncated = True
                break
            page += 1
        if total is not None and len(items) < total and paginated and not truncated:
            truncated = True  # an empty page arrived before the reported total

        return {
            "fetched_at": fetched_at.isoformat(),
            "items": items,
            "total": total,
            "pages": pages,
            "truncated": truncated,
            "first_body": first_body,
        }

    def _prefetch(self, key, url, token, params, size, first_page, total, per_page, budget) -> dict[int, Any]:
        """Fetch pages first_page.. in parallel (at most `budget` of them, fewer than FETCH_WORKERS at a time).

        Best effort: a page that fails is simply left out, and the sequential loop in _download then
        requests it itself, so errors, retries and truncation behave exactly as without prefetching."""
        workers = self.settings.fetch_workers
        if workers <= 1 or not isinstance(total, int) or per_page <= 0 or budget <= 0:
            return {}
        last_page = math.ceil(total / per_page)
        wanted = list(range(first_page, min(last_page, first_page + budget - 1) + 1))
        if len(wanted) < 2:
            return {}
        stop = threading.Event()  # first failure (429, timeout, 5xx...) stops further parallel requests

        def one(page: int) -> tuple[int, Any]:
            if stop.is_set():
                return page, None
            try:
                return page, self._get(key, url, token, {**params, "page": page, "pageSize": size})
            except DataSourceError:
                stop.set()
                return page, None

        with ThreadPoolExecutor(max_workers=workers) as pool:
            fetched = dict(pool.map(one, wanted))
        return {p: b for p, b in fetched.items() if b is not None}

    def _get(self, key: str, url: str, token: str, params: dict[str, Any]) -> Any:
        scheme = self.settings.auth_scheme.strip()
        headers = {"Authorization": f"{scheme} {token}" if scheme else token, "Accept": "application/json"}
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                response = self._http.get(url, params=params, headers=headers)
                if response.status_code in (401, 403):
                    raise DataSourceError(
                        f"'{key}': the endpoint rejected the token (HTTP {response.status_code}). "
                        "Tokens are per dataset; fetch a fresh one in the Local Catalog."
                    )
                if response.status_code >= 500 and attempt == 0:
                    time.sleep(1)
                    continue
                response.raise_for_status()
                try:
                    return response.json()
                except json.JSONDecodeError as exc:
                    raise DataSourceError(f"'{key}': the endpoint did not return JSON.") from exc
            except httpx.HTTPStatusError as exc:
                raise DataSourceError(f"'{key}': HTTP {exc.response.status_code} from the endpoint.") from None
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(1)
                    continue
        raise DataSourceError(f"'{key}': could not reach the endpoint ({type(last_error).__name__}).")

    def _result(self, key, url, params, payload, origin) -> FetchResult:
        record = SourceRecord(
            dataset=key,
            catalog_id=DATASETS[key].catalog_id,
            title=DATASETS[key].title,
            origin=origin,
            fetched_at=datetime.fromisoformat(payload["fetched_at"]),
            endpoint=url,
            params=params,
            records=len(payload["items"]),
            total_available=payload.get("total"),
            pages=payload.get("pages", 0),
            truncated=payload.get("truncated", False),
        )
        return FetchResult(items=payload["items"], source=record, first_body=payload.get("first_body"))

    def _cache_path(self, key, url, params, size, limit, start_page=1):
        digest = hashlib.sha256(
            json.dumps([key, url, params, size, limit, start_page], sort_keys=True, default=str).encode()
        ).hexdigest()[:24]
        return self.settings.cache_dir / f"{key}-{digest}.json"

    def _read_cache(self, path) -> dict[str, Any] | None:
        try:
            payload = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            return None
        age = datetime.now(UTC) - datetime.fromisoformat(payload["fetched_at"])
        if age.total_seconds() > self.settings.cache_ttl_seconds:
            return None
        return payload

    def _write_cache(self, path, payload) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload, default=str))
        except OSError:
            pass  # caching is best-effort
