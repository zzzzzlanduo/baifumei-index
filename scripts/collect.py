#!/usr/bin/env python3
"""Archive one scheduled observation from the public BFM endpoints."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
from time import sleep
from urllib.parse import urlsplit

from update import fetch_json


def sample(base, name):
    """Retry transient failures and return an auditable status for each endpoint."""
    for attempt in range(3):
        try:
            payload = fetch_json(f"{base}/api/{name}", timeout=40)
            if not isinstance(payload, dict) or not payload.get("fetchedAt"):
                raise ValueError("unexpected response")
            if name == "radar":
                fields = {"fetchedAt", "sources", "items"}
                data = {field: payload[field] for field in sorted(fields)}
            else:
                fields = {"fetchedAt", "asof", "score", "factors", "coverage", "upstream", "sources"}
                data = {field: payload[field] for field in sorted(fields)}
                data["topics"] = [
                    {field: topic.get(field) for field in ("id", "symbol", "risk", "quote", "market")}
                    | {"socialScore": (topic.get("social") or {}).get("score")}
                    for topic in payload["topics"]
                ]
            return {"status": "ok", **data}
        except (OSError, ValueError, KeyError, TypeError) as error:
            if attempt < 2:
                sleep(5 * (attempt + 1))
            else:
                return {"status": "error", "reason": type(error).__name__}


def archive(api_base, directory, run_id):
    base = api_base.strip().rstrip("/")
    url = urlsplit(base)
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or url.path or url.query or url.fragment):
        raise ValueError("BFM_API_BASE must be the API's HTTPS origin")
    if not run_id.isascii() or not run_id.isdecimal():
        raise ValueError("run ID must consist of ASCII digits")

    started = datetime.now(timezone.utc)
    path = directory / "observations" / started.strftime("%Y/%m/%d") / f"{run_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        radar_job = pool.submit(sample, base, "radar")
        index_job = pool.submit(sample, base, "index")
        record = {"requestedAt": started.isoformat(), "radar": radar_job.result(), "index": index_job.result()}
    record["completedAt"] = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n",
                    encoding="utf-8")
    print(f"{path}: radar={record['radar']['status']}, index={record['index']['status']}")
    return any(record[endpoint]["status"] == "ok" for endpoint in ("radar", "index"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-base", required=True)
    parser.add_argument("--archive-dir", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    return 0 if archive(args.api_base, args.archive_dir, args.run_id) else 1


if __name__ == "__main__":
    raise SystemExit(main())
