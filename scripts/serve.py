#!/usr/bin/env python3
"""Serve the public BFM API and its standalone preview."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from radar import live_radar
from update import DAY, ROOT, SGT, TOPICS, build, fetch_json, yahoo_market

PUBLIC_FILES = {"/", "/index.html", "/app.js", "/styles.css", "/README.md", "/history.html", "/history.js", "/data/attention.json", "/data/attention.csv"}
SYMBOLS = sorted({topic["symbol"] for topic in TOPICS})


def live_index(now):
    cutoff = now.date() - DAY
    feed_url = os.environ.get("BFM_SOCIAL_FEED_URL")
    feed_status = "unconfigured"
    batches = []
    with ThreadPoolExecutor(max_workers=9) as pool:
        market_jobs = {symbol: pool.submit(yahoo_market, symbol) for symbol in SYMBOLS}
        if feed_url:
            try:
                batches = fetch_json(feed_url)
                if not isinstance(batches, list):
                    raise ValueError("expected an array of social batches")
                feed_status = "ok"
            except (OSError, ValueError) as error:
                print(f"Social feed: {type(error).__name__}", flush=True)
                batches = []
                feed_status = "error"
        markets = {symbol: job.result() for symbol, job in market_jobs.items()}

    prices = {symbol: bars for symbol, (bars, _) in markets.items() if bars}
    leads = {"reviewed": None, "items": []}
    try:
        index = build(cutoff, batches, prices, leads)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        if not batches:
            raise
        print(f"Invalid social batches: {type(error).__name__}", flush=True)
        index = build(cutoff, [], prices, leads)
        feed_status = "error"
    for topic in index["topics"]:
        topic["quote"] = markets[topic["symbol"]][1]
    index["fetchedAt"] = datetime.now(SGT).isoformat()
    index["upstream"] = {"social": feed_status, "marketCount": len(prices), "marketTotal": len(SYMBOLS)}
    return index


class CurrentData:
    """Coalesce simultaneous visitors into one fetch per interval per route."""

    def __init__(self, fetch, ttl):
        self.fetch = fetch
        self.ttl = ttl
        self.lock = Lock()
        self.body = None
        self.expires = 0

    def get(self):
        with self.lock:
            started = monotonic()
            if started >= self.expires:
                payload = self.fetch(datetime.now(SGT))
                self.body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
                self.expires = started + self.ttl
            return self.body


ROUTES = {"/api/index": CurrentData(live_index, 120), "/api/radar": CurrentData(live_radar, 60)}


def api_response(path, method):
    """Return a public JSON response shared by local preview and hosted WSGI."""
    if path != "/healthz" and path not in ROUTES:
        status, body = "404 Not Found", b'{"error":"Not found"}'
    elif method not in {"GET", "HEAD"}:
        status, body = "405 Method Not Allowed", b'{"error":"Use GET or HEAD"}'
    elif path == "/healthz":
        status, body = "200 OK", b'{"ok":true}'
    else:
        try:
            status, body = "200 OK", ROUTES[path].get()
        except Exception as error:
            print(f"{path}: {type(error).__name__}", flush=True)
            status, body = "503 Service Unavailable", b'{"error":"Data service unavailable"}'
    headers = [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Cache-Control", "no-store"),
        ("Access-Control-Allow-Origin", os.environ.get("BFM_ALLOWED_ORIGIN") or "*"),
        ("Content-Length", str(len(body))),
    ]
    if status.startswith("405"):
        headers.append(("Allow", "GET, HEAD"))
    return status, headers, body


def application(environ, start_response):
    method = environ["REQUEST_METHOD"]
    status, headers, body = api_response(environ["PATH_INFO"], method)
    start_response(status, headers)
    return [body] if method != "HEAD" else []


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def serve_api(self, path, head_only):
        status, headers, body = api_response(path, self.command)
        self.send_response(int(status.split()[0]))
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def serve_request(self, head_only=False):
        path = urlsplit(self.path).path
        if path in ROUTES or path == "/healthz":
            return self.serve_api(path, head_only)
        if path not in PUBLIC_FILES and path != "/assets/fonts/SourceHanSansSC-Subset.woff2":
            return self.send_error(404)
        return super().do_HEAD() if head_only else super().do_GET()

    def do_GET(self):
        self.serve_request()

    def do_HEAD(self):
        self.serve_request(head_only=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=os.environ.get("PORT", "8765"))
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        print(f"BFM running at http://{args.host}:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
