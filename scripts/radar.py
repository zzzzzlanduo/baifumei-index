#!/usr/bin/env python3
"""Fetch and classify current public discussion rankings from NewsNow."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import os
import re
from urllib.parse import urlencode

from update import CONFIG, ROOT, SGT, fetch_json, public_url, read_json

ALIASES = {
    "黄金": r"金价|黄金ETF|现货黄金|黄金股|积存金|黄金概念",
    "白银": r"银价|白银ETF|现货白银|白银期货",
    "铜与工业金属": r"铜价|铜期货|铜ETF",
    "费城半导体": r"费城半导体|费半|\bSOXQ\b",
    "纳斯达克 100": r"纳斯达克100|纳指100|纳指基金|\bQQQM?\b",
    "光模块与 CPO": r"光模块|\bCPO\b|中际旭创|新易盛|天孚通信",
    "A 股半导体": r"国产芯片|芯片ETF|半导体ETF|先进封装|国产半导体|光刻机",
    "商业航天": r"商业航天|卫星互联网|太空算力",
    "人形机器人": r"人形机器人|具身智能|机器人ETF",
    "创业板": r"创业板指|创业板ETF",
    "港股科技": r"恒生科技|港股科技",
    "港股创新药": r"港股创新药|恒生生物科技",
    "比特币": r"比特币|\bBTC\b",
    "锂电池": r"锂电池|固态电池|电池ETF",
    "红利与高股息": r"红利ETF|高股息",
    "A 股宽基": r"沪深300|中证A500|上证50",
}
FINANCIAL = re.compile(r"股市|股价|涨停|板块|概念股|市值|板块异动|期货|基金|加仓|建仓|追涨|ETF|A股", re.I)


def matching_topics(title):
    names = {name for name, pattern in ALIASES.items() if re.search(pattern, title, re.I)}
    # Preserve new finance-related hashtags for review even before a proxy is chosen.
    if FINANCIAL.search(title):
        for tag in re.findall(r"#([^#\n]{2,36})#", title):
            theme = re.split(r"概念股|概念|板块|赛道|ETF|涨停|[，。！、]", tag, maxsplit=1, flags=re.I)[0].strip()
            if 2 <= len(theme) <= 16 and re.search(r"概念股|概念|板块|赛道|ETF", tag, re.I):
                if not any(re.search(pattern, tag, re.I) for pattern in ALIASES.values()):
                    names.add(theme)
    return sorted(names)


def scan(platform, source_id, endpoint, now):
    if not source_id:
        return {"status": "unconfigured"}, []
    try:
        feed = fetch_json(endpoint.rstrip("/") + "/api/s?" + urlencode({"id": source_id, "latest": ""}))
        if feed["status"] not in {"success", "cache"} or feed["id"] != source_id:
            raise ValueError("unexpected source response")
        updated = datetime.fromtimestamp(float(feed["updatedTime"]) / 1000, SGT)
        if not isinstance(feed["items"], list):
            raise ValueError("invalid item list")
        if not now - timedelta(hours=2) <= updated <= now + timedelta(minutes=5):
            return {"status": "stale", "updatedAt": updated.isoformat()}, []
        rows = []
        for rank, item in enumerate(feed["items"], start=1):
            try:
                link = item["url"]
                public_url(link, platform)
                title = item["title"].strip()
            except (KeyError, AttributeError, TypeError, ValueError):
                continue
            for topic in matching_topics(title):
                rows.append({"platform": platform, "topic": topic, "date": updated.date().isoformat(),
                             "title": title[:180], "url": link, "rank": rank})
        return {"status": "ok", "updatedAt": updated.isoformat(),
                "hits": len({row["url"] for row in rows})}, rows
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as error:
        print(f"{platform}: {type(error).__name__}")
        return {"status": "error"}, []


def live_radar(now):
    endpoint = os.environ.get("BFM_NEWSNOW_URL") or "https://newsnow.busiyi.world"
    sources = read_json(ROOT / "data/radar-sources.json")
    sources["xiaohongshu"] = os.environ.get("BFM_XIAOHONGSHU_SOURCE") or sources["xiaohongshu"]
    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        results = {platform: pool.submit(scan, platform, source_id, endpoint, now)
                   for platform, source_id in sources.items()}
        scans = {platform: future.result() for platform, future in results.items()}
    items = {}
    for row in sorted((row for _, hits in scans.values() for row in hits), key=lambda row: row["rank"]):
        items.setdefault((row["platform"], row["topic"], row["url"]), row)
    return {
        "fetchedAt": datetime.now(SGT).isoformat(),
        "platforms": CONFIG["platforms"],
        "sources": {key: status for key, (status, _) in scans.items()},
        "items": list(items.values()),
    }
