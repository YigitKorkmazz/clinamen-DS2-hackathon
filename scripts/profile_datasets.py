"""Profile every configured dataset: run this first thing on the day.

For each dataset with DS2_<KEY>_URL and DS2_<KEY>_TOKEN set, fetch one small
page and print the response shape, the fields, their types, how often they are
empty, and a few sample rows. Also saves the result to .cache/profiles/.
Tokens are never printed.

    uv run python scripts/profile_datasets.py              # all configured datasets
    uv run python scripts/profile_datasets.py air_sensors  # just one
    DATA_MODE=sample uv run python scripts/profile_datasets.py   # dry run on sample data
"""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import ROOT, get_settings  # noqa: E402
from app.connector import ConnectorClient, DataSourceError, extract_items  # noqa: E402
from app.datasets import DATASETS, configured_keys  # noqa: E402
from app.health import OUTLINE_PROBE_ID  # noqa: E402
from app.sample_transport import SampleTransport  # noqa: E402

SAMPLE_ROWS = 3
PAGE_SIZE = 50


def type_name(v) -> str:
    return "null" if v is None else type(v).__name__


def profile(client: ConnectorClient, key: str) -> dict:
    if key == "geo":  # one outline per ?id=; without it the endpoint answers null
        body, source = client.fetch_object(key, {"id": OUTLINE_PROBE_ID})
    else:
        result = client.fetch(key, all_pages=False, page_size=PAGE_SIZE, use_cache=False)
        body, source = result.first_body, result.source
    items, total, paginated = extract_items(body)
    fields: dict[str, Counter] = {}
    for row in items:
        for k, v in row.items():
            fields.setdefault(k, Counter())[type_name(v)] += 1
    return {
        "dataset": key,
        "catalog_id": DATASETS[key].catalog_id,
        "endpoint": source.endpoint,
        "top_level": list(body.keys()) if isinstance(body, dict) else f"list[{len(body)}]",
        "paginated": paginated,
        "total": total,
        "rows_in_first_page": len(items),
        "fields": {
            k: {"types": dict(c), "empty_percent": round(100 * c.get("null", 0) / max(1, len(items)))}
            for k, c in fields.items()
        },
        "sample_rows": items[:SAMPLE_ROWS],
    }


def main() -> None:
    settings = get_settings()
    if settings.data_mode == "sample":
        client = ConnectorClient(settings, transport=SampleTransport(settings.sample_dir), origin_label="sample", use_cache=False)
        print("DATA_MODE=sample: profiling the synthetic sample data, not the real endpoints.\n")
    else:
        client = ConnectorClient(settings)

    keys = sys.argv[1:] or configured_keys(settings)
    if not keys:
        print("No datasets configured. Set DS2_<KEY>_URL and DS2_<KEY>_TOKEN in .env. Keys:", ", ".join(DATASETS))
        return

    out_dir = ROOT / ".cache" / "profiles"
    out_dir.mkdir(parents=True, exist_ok=True)
    for key in keys:
        print("=" * 72, f"\n{key}  ({DATASETS[key].catalog_id})")
        try:
            p = profile(client, key)
        except (DataSourceError, KeyError, RuntimeError) as exc:
            print("  FAILED:", exc)
            continue
        print(f"  endpoint: {p['endpoint']}")
        print(f"  top-level: {p['top_level']}   paginated: {p['paginated']}   total: {p['total']}")
        print(f"  rows in first page: {p['rows_in_first_page']}")
        print("  fields:")
        for name, f in p["fields"].items():
            print(f"    {name:<28} {', '.join(f'{t}:{n}' for t, n in f['types'].items()):<30} empty {f['empty_percent']}%")
        print("  sample rows:")
        for row in p["sample_rows"]:
            print("   ", json.dumps(row, ensure_ascii=False, default=str)[:300])
        (out_dir / f"{key}.json").write_text(json.dumps(p, ensure_ascii=False, indent=1, default=str))
    print(f"\nSaved profiles to {out_dir}")


if __name__ == "__main__":
    main()
