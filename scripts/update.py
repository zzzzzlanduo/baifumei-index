#!/usr/bin/env python3
"""Compute BFM scores from standardized social observations and market closes."""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import json
from math import isfinite
from pathlib import Path
import re
from statistics import mean, median
import tempfile
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SGT = timezone(timedelta(hours=8))
DAY = timedelta(days=1)
HISTORY_SPAN = 369 * DAY
INTENTS = {"buy", "bought", "sell", "sold", "neutral", "news", "ad", "ignore"}
EXCLUDE = {"news", "ad", "ignore"}
BUY = {"buy", "bought"}
SELL = {"sell", "sold"}
HOSTS = {
    "xiaohongshu": ("xiaohongshu.com", "xhslink.com"),
    "weibo": ("weibo.com", "weibo.cn"),
    "zhihu": ("zhihu.com",),
}
CONFIG = json.loads((ROOT / "data/config.json").read_text())
TOPICS = CONFIG["topics"]
TOPIC_IDS = {topic["id"] for topic in TOPICS}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def snapshot_wrapper(path):
    key = path.stem if path.stem in {"demo", "radar"} else "live"
    return 'window.BFM_SNAPSHOTS ||= {};\nwindow.BFM_SNAPSHOTS.' + key + ' = '


def read_snapshot(path):
    if path.suffix == ".js":
        value = path.read_text(encoding="utf-8")
        prefix = snapshot_wrapper(path)
        if not value.startswith(prefix):
            raise ValueError("unrecognized snapshot format")
        return json.loads(value[len(prefix):].rstrip().removesuffix(";"))
    return read_json(path)


def fetch_json(url, *, timeout=10):
    if urlsplit(url).scheme != "https":
        raise ValueError("URL must use HTTPS")
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        payload = response.read(32 * 1024 * 1024 + 1)
    if len(payload) > 32 * 1024 * 1024:
        raise ValueError("response exceeds 32 MiB")
    return json.loads(payload)


def public_url(value, platform):
    parsed = urlsplit(value)
    host = parsed.hostname or ""
    if parsed.scheme != "https" or parsed.username or parsed.password or not any(
        host == domain or host.endswith("." + domain) for domain in HOSTS[platform]
    ):
        raise ValueError("invalid evidence URL for " + platform)
    return parsed._replace(query="", fragment="").geturl()


def observations(batches, asof):
    data = defaultdict(dict)
    seen_batches = set()
    for batch in sorted(batches, key=lambda row: (row["day"], row["platform"], row["series"])):
        platform = batch["platform"]
        day = date.fromisoformat(batch["day"])
        if platform not in HOSTS or not isinstance(batch["complete"], bool):
            raise ValueError("invalid batch platform or completeness")
        if not batch["complete"] or day > asof:
            continue
        key = (platform, day)
        if key in seen_batches:
            raise ValueError("duplicate complete platform/day: " + str(key))
        seen_batches.add(key)
        series = batch["series"]
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,59}", series):
            raise ValueError("invalid sampling series")
        items, links, authors = [], set(), set()
        for item in batch["items"]:
            intent, topic, author = item["intent"], item["topic"], item["author"]
            if intent not in INTENTS or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", author):
                raise ValueError("invalid intent or pseudonymous author ID")
            if topic and topic not in TOPIC_IDS and not re.fullmatch(r"[\w ·+＆-]{2,28}", topic):
                raise ValueError("invalid topic: " + topic)
            if intent in EXCLUDE:
                continue
            url = public_url(item["url"], platform)
            if url in links or (topic, author) in authors:
                continue
            links.add(url)
            authors.add((topic, author))
            items.append({
                "author": author, "topic": topic, "intent": intent, "url": url,
                "summary": str(item.get("summary", ""))[:180],
                "duplicate": item.get("duplicate") or url, "day": day.isoformat()
            })
        data[platform][day] = (series, items)
    return data


def percentile(value, baseline):
    return 100 * (sum(v < value for v in baseline) + 0.5 * sum(v == value for v in baseline)) / len(baseline)


def social_weeks(data):
    @lru_cache(maxsize=720)
    def week(end):
        selected, duplicates = {}, set()
        for platform in data:
            days = [d for offset in range(7) if (d := end - offset * DAY) in data[platform]]
            if not days:
                continue
            series, _ = data[platform][days[0]]
            days = [d for d in days if data[platform][d][0] == series and len(data[platform][d][1]) >= 40]
            if len(days) >= 5 and end - days[0] <= 2 * DAY:
                selected[platform] = (series, days)

        # Keep the originating public item when the same content appears on multiple platforms.
        members = sorted(
            ((platform, row) for platform, (_, days) in selected.items()
             for day in days for row in data[platform][day][1]),
            key=lambda member: (member[1]["day"], member[0], member[1]["url"]),
        )
        grouped = {platform: {} for platform in selected}
        for platform, row in members:
            if row["duplicate"] not in duplicates:
                duplicates.add(row["duplicate"])
                grouped[platform][row["topic"], row["author"]] = row

        result = {}
        for platform, (series, days) in selected.items():
            items = list(grouped[platform].values())
            # Window-level author deduplication can remove older rows. Retain the
            # original daily coverage count and recheck the weekly denominator.
            if len(items) < 40:
                continue
            by_topic = defaultdict(list)
            for row in items:
                if row["topic"]:
                    by_topic[row["topic"]].append(row)
            result[platform] = (series, days, items, by_topic)
        return result

    return week


def factors(rows, total):
    counts = Counter(row["intent"] for row in rows)
    purchases = sum(counts[signal] for signal in BUY)
    sales = sum(counts[signal] for signal in SELL)
    return (len(rows) / total, (purchases - sales) / (len(rows) + 10), counts["bought"] / (len(rows) + 10))


def matching_baseline(platform, series, previous):
    return [window[platform] for window in previous
            if platform in window and window[platform][0] == series]


def overall_intensity(current, previous):
    result = {}
    for platform, (series, _, items, _) in current.items():
        baseline = matching_baseline(platform, series, previous)
        if len(baseline) < 8:
            continue
        _, net_buy, execution = factors(items, len(items))
        prior = [factors(past_items, len(past_items)) for _, _, past_items, _ in baseline]
        net_rank = percentile(net_buy, [row[1] for row in prior])
        execution_rank = percentile(execution, [row[2] for row in prior])
        score = 0.7 * net_rank + 0.3 * execution_rank
        result[platform] = min(score, 50) if net_buy <= 0 else score
    return result


def social_score(topic, current, previous):
    components, platform_rows, evidence = [], [], []
    for platform, (series, days, items, grouped) in current.items():
        rows = grouped.get(topic, [])
        if len(rows) < 8:
            continue
        baseline = [
            factors(past_grouped.get(topic, []), len(past_items))
            for _, _, past_items, past_grouped in matching_baseline(platform, series, previous)
        ]
        if len(baseline) < 8:
            continue
        percentiles = [percentile(value, list(history)) for value, history in
                       zip(factors(rows, len(items)), zip(*baseline))]
        components.append(percentiles)
        buy = sum(row["intent"] in BUY for row in rows)
        sell = sum(row["intent"] in SELL for row in rows)
        bought = sum(row["intent"] == "bought" for row in rows)
        platform_rows.append({
            "platform": platform, "authors": len(rows), "buy": buy, "sell": sell,
            "bought": bought, "days": len(days), "baseline": len(baseline),
        })
        evidence.extend(
            {"platform": platform, **{key: row[key] for key in ("intent", "day", "url", "summary")}}
            for row in sorted(rows, key=lambda row: (row["day"], row["url"]), reverse=True)
            if row["intent"] not in {"neutral"} and row["summary"]
        )
    if len(components) < 2:
        return None
    attention, net_buy, execution = map(mean, zip(*components))
    stated = [row["buy"] / (row["buy"] + row["sell"]) if row["buy"] + row["sell"] else 0
              for row in platform_rows]
    evidence = sorted(evidence, key=lambda row: (row["day"], row["url"]), reverse=True)
    by_intent = [[row for row in evidence if row["intent"] in side] for side in (BUY, SELL)]
    return {
        "score": round(0.40 * attention + 0.45 * net_buy + 0.15 * execution, 1),
        "attention": round(attention, 1), "netBuy": round(net_buy, 1), "execution": round(execution, 1),
        "buyShare": round(mean(stated) * 100, 1), "platforms": platform_rows,
        "evidence": by_intent[0][:4] + by_intent[1][:2],
    }


def recent_counts(topic, current):
    results = []
    for platform, (_, _, _, grouped) in current.items():
        rows = grouped.get(topic, [])
        if len(rows) >= 3:
            results.append({
                "platform": platform, "authors": len(rows),
                "buy": sum(row["intent"] in BUY for row in rows),
                "sell": sum(row["intent"] in SELL for row in rows),
                "bought": sum(row["intent"] == "bought" for row in rows),
            })
    return results


def yahoo_market(symbol):
    endpoint = "/v8/finance/chart/" + quote(symbol, safe="") + "?range=2y&interval=1d"
    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        try:
            result = fetch_json("https://" + host + endpoint, timeout=5)["chart"]["result"][0]
            exchange_zone = ZoneInfo(result["meta"]["exchangeTimezoneName"])
            bars = result["indicators"]
            adjusted = bars["adjclose"][0]["adjclose"]
            volumes = bars["quote"][0]["volume"]
            rows = [
                [datetime.fromtimestamp(ts, exchange_zone).date().isoformat(), close, volume]
                for ts, close, volume in zip(result["timestamp"], adjusted, volumes)
                if close and isfinite(close) and close > 0 and volume and volume > 0
            ]
            meta = result["meta"]
            price, stamp = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
            latest = None
            if (isinstance(price, (int, float)) and isfinite(price) and price > 0
                    and isinstance(stamp, (int, float)) and isfinite(stamp) and stamp > 0):
                latest = {"price": price, "time": datetime.fromtimestamp(stamp, SGT).isoformat(),
                          "currency": meta.get("currency")}
            if rows or latest:
                return rows, latest
        except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError):
            continue
    return [], None


def yahoo_prices(symbol):
    return yahoo_market(symbol)[0]


class Market:
    def __init__(self, rows):
        self.rows = sorted({day: (float(close), float(volume))
                            for day, close, volume in rows
                            if isfinite(close) and close > 0 and isfinite(volume) and volume > 0}.items())
        self.days = [day for day, _ in self.rows]
        closes = [bar[0] for _, bar in self.rows]
        volumes = [bar[1] for _, bar in self.rows]
        self.features = {
            i: (closes[i] / closes[i - 20] - 1, closes[i] / mean(closes[i - 49:i + 1]) - 1,
                mean(volumes[i - 4:i + 1]) / mean(volumes[i - 19:i + 1]))
            for i in range(49, len(closes))
        }

    @lru_cache(maxsize=1000)
    def score(self, asof):
        index = bisect_right(self.days, (asof - DAY).isoformat()) - 1
        if index < 109 or asof - date.fromisoformat(self.days[index]) > 7 * DAY:
            return None
        values = self.features[index]
        prior = list(zip(*(self.features[i] for i in range(max(49, index - 252), index))))
        rank = [percentile(value, list(base)) for value, base in zip(values, prior)]
        return {
            "score": round(0.4 * rank[0] + 0.35 * rank[1] + 0.25 * rank[2], 1),
            "date": self.days[index], "return20": round(values[0] * 100, 2),
            "ma50": round(values[1] * 100, 2), "volumeRatio": round(values[2], 2),
        }

    def forward(self, asof, last_complete):
        first = bisect_right(self.days, asof.isoformat())
        end = first + 20
        if end >= len(self.days) or self.days[end] >= last_complete.isoformat():
            return None
        entry = self.rows[first][1][0]
        closes = [bar[0] for _, bar in self.rows[first + 1:end + 1]]
        return (self.days[end], 100 * (closes[-1] / entry - 1), 100 * (min(entry, *closes) / entry - 1))


def risk(social, market):
    if not social:
        return "数据不足"
    if (social["score"] >= 80 and social["netBuy"] >= 75 and social["buyShare"] >= 60
            and sum(row["buy"] >= 3 for row in social["platforms"]) >= 2
            and market and market["score"] >= 75 and market["return20"] > 0):
        return "高危预警"
    return "拥挤观察" if social["score"] >= 75 else "常规观察"


def build(asof, batches, prices, leads):
    data = observations(batches, asof)
    week = social_weeks(data)
    markets = {topic["id"]: Market(prices.get(topic["symbol"], [])) for topic in TOPICS}
    core = [topic for topic in TOPICS if topic.get("core")]
    groups = {topic["group"] for topic in core}
    earliest = min((day for days in data.values() for day in days), default=asof)
    history, outcomes, last_event = [], defaultdict(list), {}
    direction_history = defaultdict(list)
    start = max(asof - HISTORY_SPAN, earliest)
    for offset in range((asof - start).days + 1):
        day = start + offset * DAY
        current = week(day)
        previous = [week(day - 7 * n * DAY) for n in range(1, 13)]
        direction = {topic["id"]: social_score(topic["id"], current, previous) for topic in TOPICS}
        covered = [topic for topic in core if direction[topic["id"]]]
        intensity = overall_intensity(current, previous)
        main_score, factors = None, None
        if "xiaohongshu" in intensity and len(intensity) >= 2:
            group_breadth = []
            for group in groups:
                members = [direction[topic["id"]] for topic in core if topic["group"] == group]
                group_breadth.append(mean(row is not None and row["score"] >= 75 for row in members))
            strength = mean(intensity.values())
            breadth = mean(group_breadth)
            main_score = round(0.70 * strength + 30 * breadth, 1)
            factors = {"intensity": round(strength, 2), "breadth": round(100 * breadth, 2)}
            history.append([day.isoformat(), main_score])

        for topic, social in direction.items():
            if not social:
                continue
            market = markets[topic].score(day)
            status = risk(social, market)
            direction_history[topic].append([day.isoformat(), social["score"], status])
            if not market or day.isoformat() <= last_event.get(topic, ""):
                continue
            result = markets[topic].forward(day, asof)
            if result:
                exit_date, change, worst = result
                outcomes[status].append((change, worst))
                last_event[topic] = exit_date

    candidate_platforms = defaultdict(set)
    for platform, (_, _, _, grouped) in current.items():
        for topic, rows in grouped.items():
            if topic not in TOPIC_IDS and len(rows) >= 3:
                candidate_platforms[topic].add(platform)
    sources = {}
    for platform in CONFIG["platforms"]:
        latest = max(data.get(platform, {}), default=None)
        details = current.get(platform)
        sources[platform] = {
            "latest": latest.isoformat() if latest else None,
            "days": len(details[1]) if details else 0,
            "authors": len({row["author"] for row in details[2]}) if details else 0,
            "baseline": (sum(platform in past and past[platform][0] == details[0] for past in previous)
                         if details else 0),
        }
    topics = []
    for topic in TOPICS:
        key = topic["id"]
        market = markets[key].score(asof)
        topics.append({
            **topic, "market": market, "social": direction[key], "risk": risk(direction[key], market),
            "recent": recent_counts(key, current), "history": direction_history[key],
        })
    return {
        "version": CONFIG["version"], "asof": asof.isoformat(), "score": main_score,
        "factors": factors,
        "coverage": {
            "scored": len(covered), "core": len(core), "xiaohongshu": "xiaohongshu" in intensity,
            "platforms": len(intensity),
        },
        "history": history, "platforms": CONFIG["platforms"], "sources": sources, "topics": topics,
        "leadsReviewed": leads["reviewed"], "leads": [row for row in leads["items"] if row["date"] <= asof.isoformat()],
        "scans": [row for row in leads.get("scans", []) if row["date"] <= asof.isoformat()],
        "candidates": [{"name": topic, "platforms": sorted(platforms)}
                       for topic, platforms in sorted(candidate_platforms.items()) if len(platforms) >= 2],
        "validation": [
            {"state": status, "count": len(rows), "return20": round(median(row[0] for row in rows), 2),
             "worst20": round(median(row[1] for row in rows), 2)}
            for status, rows in sorted(outcomes.items())
        ],
    }


def write_snapshot(path, payload):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        if path.suffix == ".js":
            handle.write(snapshot_wrapper(path))
        json.dump(payload, handle, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if path.suffix == ".js":
            handle.write(";")
        handle.write("\n")
    temporary = Path(handle.name)
    temporary.chmod(0o644)
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asof", type=date.fromisoformat, default=datetime.now(SGT).date() - DAY,
                        help="last complete Singapore calendar day")
    parser.add_argument("--observations", type=Path, action="append", default=[], help="JSONL batch archive")
    parser.add_argument("--feed", action="append", default=[], help="HTTPS endpoint returning a JSON batch array")
    parser.add_argument("--quotes", type=Path, help="local historical adjusted close/volume JSON by symbol")
    parser.add_argument("--fetch-quotes", action="store_true", help="fetch Yahoo Finance chart history")
    parser.add_argument("--out", type=Path, required=True, help="offline review output file")
    args = parser.parse_args()
    batches = [json.loads(line) for path in args.observations for line in path.read_text().splitlines() if line.strip()]
    for feed in args.feed:
        incoming = fetch_json(feed)
        if not isinstance(incoming, list):
            raise ValueError("a social feed must return an array of complete or incomplete batch objects")
        batches.extend(incoming)
    prices = read_json(args.quotes) if args.quotes else {}
    if args.fetch_quotes:
        symbols = sorted({topic["symbol"] for topic in TOPICS})
        with ThreadPoolExecutor(max_workers=5) as executor:
            for symbol, rows in zip(symbols, executor.map(yahoo_prices, symbols)):
                if rows:
                    prices[symbol] = rows
                elif symbol not in prices:
                    print("Missing Yahoo Finance history for " + symbol)
    snapshot = build(args.asof, batches, prices, read_json(ROOT / "data/leads.json"))
    if args.out.exists():
        previous = read_snapshot(args.out)
        if snapshot["asof"] < previous["asof"]:
            raise ValueError("an older snapshot cannot replace a newer snapshot")
        if previous["version"] == snapshot["version"]:
            # Keep published history if the feed revises or loses older observations.
            earliest = (args.asof - HISTORY_SPAN).isoformat()

            def retained(new, old):
                by_day = {row[0]: row for row in new}
                by_day.update({row[0]: row for row in old if earliest <= row[0] < snapshot["asof"]})
                return sorted(by_day.values())

            snapshot["history"] = retained(snapshot["history"], previous["history"])
            old_topics = {topic["id"]: topic for topic in previous["topics"]}
            for topic in snapshot["topics"]:
                old_topic = old_topics.get(topic["id"], {})
                topic["history"] = retained(topic["history"], old_topic.get("history", []))
    write_snapshot(args.out, snapshot)


if __name__ == "__main__":
    main()
