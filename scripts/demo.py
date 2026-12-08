"""Regenerate the explicitly labeled synthetic snapshot using the real scoring model."""
from datetime import date
import math
from random import Random

from update import CONFIG, DAY, ROOT, TOPICS, build, write_snapshot


def main():
    asof = date(2026, 12, 8)
    random = Random(82)
    hot = {"gold", "cpo", "cn-semis", "aerospace"}
    batches = []
    sample_days = 460
    for offset in range(sample_days):
        day = (asof - (sample_days - 1 - offset) * DAY).isoformat()
        for platform, details in CONFIG["platforms"].items():
            origin = details["url"].split("/", 3)[:3]
            items = []
            for sequence, topic in enumerate(TOPICS + [{"id": "算力租赁"}]):
                key = topic["id"]
                if key == "算力租赁" and offset < sample_days - 7:
                    continue
                crowded = 0.39 + 0.24 * math.sin(offset / 13 + sequence / 6)
                if offset >= sample_days - 7 and key in hot:
                    crowded = 0.94
                count = 4 + random.randrange(6) + (9 if crowded > 0.85 else 0)
                for index in range(count):
                    roll = random.random()
                    intent = ("bought" if roll < crowded * .57 else "buy" if roll < crowded
                              else "sell" if roll > .91 and crowded < .8 else "neutral")
                    token = f"{offset}-{sequence}-{index}"
                    items.append({
                        "author": f"{platform}-{token}", "topic": key, "intent": intent,
                        "url": "/".join(origin) + "/example/" + token,
                    })
            batches.append({"complete": True, "series": "demo-v1", "platform": platform, "day": day, "items": items})

    prices = {}
    for sequence, topic in enumerate(TOPICS):
        close = 40
        rows = []
        for offset in range(490):
            day = asof - (489 - offset) * DAY
            change = random.uniform(-.021, .023) + .002 * math.cos(offset / 11)
            volume = 800_000 + random.randrange(700_000)
            if topic["id"] in hot and offset >= 465:
                change += .017
                if offset >= 484:
                    volume *= 3
            close *= 1 + change
            rows.append([day.isoformat(), close, volume])
        prices[topic["symbol"]] = rows
    path = ROOT / "data/demo.js"
    write_snapshot(path, build(asof, batches, prices, {"reviewed": None, "items": []}))


if __name__ == "__main__":
    main()
