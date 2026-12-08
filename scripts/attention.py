#!/usr/bin/env python3
"""Build a historical topic-attention series from public daily trending archives."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime
from functools import partial
from html import unescape
import json
from pathlib import Path
import re
from statistics import mean
import unicodedata

from radar import ALIASES
from update import DAY, INDEX_BENCHMARKS, Market, SGT, TOPICS, percentile, read_json, review_summary, write_snapshot, yahoo_prices

BASELINE_DAYS = 90
MIN_BASELINE = 60
MIN_TITLES = 15
EXTRA_ALIASES = {
    "黄金": r"(?:黄金.{0,6}(?:价格|涨|跌|投资|买入|加仓|基金)|(?:抢购|投资|买入|加仓)黄金)",
    "白银": r"(?:白银.{0,6}(?:价格|涨|跌|投资|基金))",
    "A 股半导体": r"(?:国产.{0,3}芯片|(?:A股|国产).{0,6}半导体)",
    "A 股宽基": r"(?:A股|上证指数|沪指).{0,12}(?:行情|成交|上涨|下跌|反弹|暴涨|暴跌|大涨|大跌)",
    "锂电池": r"(?:锂电|锂电池).{0,8}(?:基金|ETF|板块|涨停|股票)",
}
TOPIC_PATTERNS = {
    topic["id"]: re.compile("|".join(pattern for pattern in (
        ALIASES.get(topic["name"], ""), EXTRA_ALIASES.get(topic["name"], "")
    ) if pattern), re.I)
    for topic in TOPICS
}


def calendar_year_start(end):
    try:
        anniversary = end.replace(year=end.year - 1)
    except ValueError:
        anniversary = end.replace(year=end.year - 1, day=28)
    return anniversary + DAY


def days_between(start, end):
    return (start + offset * DAY for offset in range((end - start).days + 1))


TITLE_FIELDS = ("title", "query", "word", "keyword", "text", "display_query", "displayQuery")
ARCHIVE_LINK = re.compile(r"^\s*(?:\d+\.|[-*])\s+\[([^\]]+)\]\(([^)]+)\)", re.MULTILINE)


def archive_items(content):
    if isinstance(content, dict):
        content = next((content[key] for key in ("items", "data", "list", "words", "questions")
                        if key in content), None)
        if isinstance(content, dict):
            return archive_items(content)
    return content if isinstance(content, list) else []


def item_title(item):
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        title = next((item[key] for key in TITLE_FIELDS if isinstance(item.get(key), str) and item[key]), "")
        if title:
            return title
        return item_title(item.get("target"))
    return ""


def normalize_titles(titles):
    distinct = set()
    for title in titles:
        if title:
            normalized = unicodedata.normalize("NFKC", unescape(title)).casefold()
            normalized = re.sub(r"[\W_]+", "", normalized)
            if normalized:
                distinct.add(normalized)
    return distinct


def daily_titles(path, minimum=MIN_TITLES):
    if not path.is_file():
        return None
    content = read_json(path)
    distinct = normalize_titles(item_title(item) for item in archive_items(content))
    return distinct if len(distinct) >= minimum else None


def markdown_titles(path, platform, minimum):
    if not path.is_file():
        return None
    links = ARCHIVE_LINK.findall(path.read_text(encoding="utf-8"))
    domains = ("weibo.com", "weibo.cn", "/weibo?") if platform == "weibo" else ("zhihu.com",)
    titles = normalize_titles(title for title, target in links if any(domain in target for domain in domains))
    return titles if len(titles) >= minimum else None


def measure(titles):
    counts = Counter()
    for title in titles:
        matched = [topic for topic, pattern in TOPIC_PATTERNS.items() if pattern.pattern and pattern.search(title)]
        counts.update(matched)
        if matched:
            counts["overall"] += 1
    return {key: counts[key] / len(titles) for key in ("overall", *TOPIC_PATTERNS)}


def collect_archive(directory, timeline, platform="weibo"):
    archive, counts = {}, Counter()
    # Zhihu's search list can be shorter than Weibo's full trending board.
    minimum = 5 if platform == "zhihu" else MIN_TITLES
    for day in timeline:
        raw = directory / f"{day}.json"
        markdown = directory.parent / "archives" / f"{day}.md"
        if raw.is_file():
            counts["jsonFiles"] += 1
        if markdown.is_file():
            counts["markdownFiles"] += 1
        try:
            titles = daily_titles(raw, minimum)
        except (OSError, ValueError):
            titles = None
        if titles is None:
            try:
                titles = markdown_titles(markdown, platform, minimum)
            except (OSError, ValueError):
                titles = None
            if titles:
                counts["markdownUsed"] += 1
        if titles:
            archive[day] = (len(titles), measure(titles))
    counts["usableDays"] = len(archive)
    return archive, dict(counts)


def daily_series(start, end, archives):
    for day in days_between(start, end):
        current = {name: archive.get(day) for name, archive in archives.items()}
        prior_days = list(days_between(day - BASELINE_DAYS * DAY, day - DAY))
        baselines = {name: [archive[d][1] for d in prior_days if d in archive]
                     for name, archive in archives.items()}
        scores = None
        if all(current.values()) and all(len(series) >= MIN_BASELINE for series in baselines.values()):
            scores = {}
            for key in ("overall", *TOPIC_PATTERNS):
                ranks = []
                for platform, (_, daily) in current.items():
                    value = daily[key]
                    ranks.append(percentile(value, [past[key] for past in baselines[platform]]) if value else 0)
                scores[key] = round(mean(ranks), 1)
        yield {"date": day.isoformat(), "score": scores["overall"] if scores else None,
               "directions": {key: scores[key] for key in TOPIC_PATTERNS} if scores else {},
               "titles": {name: row[0] if row else None for name, row in current.items()},
               "baselineDays": {name: len(series) for name, series in baselines.items()}}


def evaluate(days, prices, end):
    mapping = {"overall": INDEX_BENCHMARKS, **{topic["id"]: [topic["symbol"]] for topic in TOPICS}}
    markets = {symbol: Market(rows) for symbol, rows in prices.items() if rows}
    last_exit, events = {}, []
    for row in days:
        if row["score"] is None:
            continue
        signal_day = date.fromisoformat(row["date"])
        for topic, score in {"overall": row["score"], **row["directions"]}.items():
            state = "高关注" if score >= 80 else "较低关注"
            for symbol in mapping[topic]:
                key = (topic, symbol, state)
                if symbol not in markets or row["date"] <= last_exit.get(key, ""):
                    continue
                outcome = markets[symbol].forward(signal_day, end)
                if outcome:
                    events.append({"topic": topic, "symbol": symbol, "state": state,
                                   "signalDate": row["date"], "score": score, **outcome})
                    last_exit[key] = outcome["exitDate"]
    return events


def write_report(destination, start, end, archives, prices, *, diagnostics=None):
    dates = list(daily_series(start, end, archives))
    covered = sum(row["score"] is not None for row in dates)
    events = evaluate(dates, prices, end)
    report = {
        "start": start.isoformat(), "end": end.isoformat(), "days": dates, "scoredDays": covered,
        "coverage": {name: {"inWindow": sum(start <= day <= end for day in archive),
                            "first": min(archive).isoformat() if archive else None,
                            "last": max(archive).isoformat() if archive else None}
                     for name, archive in archives.items()},
        "topics": [{"id": t["id"], "name": t["name"], "symbol": t["symbol"]} for t in TOPICS],
        "marketSymbols": sorted(symbol for symbol, rows in prices.items() if rows),
        "backtest": review_summary(events, ("topic", "symbol", "state")),
        "events": events,
        "archiveDiagnostics": diagnostics or {},
    }
    destination.mkdir(parents=True, exist_ok=True)
    write_snapshot(destination / "attention.json", report)
    with (destination / "attention.csv").open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(["日期", "总体关注度", "微博去重标题数", "知乎去重标题数",
                         *(topic["name"] for topic in TOPICS)])
        for row in dates:
            writer.writerow([row["date"], row["score"], row["titles"]["weibo"], row["titles"]["zhihu"],
                             *(row["directions"].get(topic["id"]) for topic in TOPICS)])
    print(f"Scored {covered}/{len(dates)} dates; backtested {len(events)} observations")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weibo", type=Path, required=True, help="directory containing raw daily JSON")
    parser.add_argument("--zhihu", type=Path, required=True, help="directory containing raw daily JSON")
    parser.add_argument("--zhihu-fallback", type=Path, help="optional separate daily Zhihu question board")
    parser.add_argument("--from", dest="start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat, default=datetime.now(SGT).date() - DAY)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--quotes", type=Path)
    parser.add_argument("--fetch-quotes", action="store_true")
    args = parser.parse_args()
    start, end = args.start or calendar_year_start(args.end), args.end
    if start > end:
        parser.error("--from must be on or before --end")
    timeline = list(days_between(start - BASELINE_DAYS * DAY, end))
    weibo, weibo_counts = collect_archive(args.weibo, timeline, "weibo")
    zhihu, zhihu_counts = collect_archive(args.zhihu, timeline, "zhihu")
    archives = {"weibo": weibo, "zhihu": zhihu}
    diagnostics = {"weibo": weibo_counts, "zhihuSearch": zhihu_counts, "zhihuSelected": "search"}
    if args.zhihu_fallback:
        alternative, details = collect_archive(args.zhihu_fallback, timeline, "zhihu")
        diagnostics["zhihuQuestions"] = details
        primary_days = sum(row["score"] is not None for row in daily_series(start, end, archives))
        alternate_days = sum(row["score"] is not None
                             for row in daily_series(start, end, {"weibo": weibo, "zhihu": alternative}))
        if alternate_days > primary_days:
            archives["zhihu"] = alternative
            diagnostics["zhihuSelected"] = "questions"
    print("Archive coverage:", json.dumps(diagnostics, ensure_ascii=False))
    prices = read_json(args.quotes) if args.quotes else {}
    if args.fetch_quotes and all(archives.values()):
        symbols = sorted({t["symbol"] for t in TOPICS} | set(INDEX_BENCHMARKS))
        fetch = partial(yahoo_prices, start=start - DAY, end=end + DAY)
        with ThreadPoolExecutor(max_workers=4) as pool:
            for symbol, rows in zip(symbols, pool.map(fetch, symbols)):
                if rows:
                    merged = {row[0]: row for row in prices.get(symbol, [])}
                    merged.update({row[0]: row for row in rows})
                    prices[symbol] = list(merged.values())
    report = write_report(args.out, start, end, archives, prices, diagnostics=diagnostics)
    if not report["scoredDays"]:
        parser.exit(1, "No dates met the two-platform coverage and baseline requirements.\n")


if __name__ == "__main__":
    main()
