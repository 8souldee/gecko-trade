"""
Standalone free 24h RSS news pulse collector (no API keys required).
Run via cron or GitHub Actions workflow_dispatch to collect deduplicated news
even when the mobile app is closed.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import GeckoDatabase
from news_macro import MacroNewsManager


async def main() -> None:
    db = GeckoDatabase()
    mgr = MacroNewsManager(db=db)
    await mgr.refresh_if_stale(ttl_sec=0)
    items = mgr.get_24h_items()
    summary = {
        "live_rss_ok": mgr.live_rss_ok,
        "count_24h": len(items),
        "sources": mgr.source_status,
        "last_error": mgr.last_error,
        "top_5": [
            {"country": x["country"], "dir": x["direction"], "age_min": x["age_minutes"], "text": x["text"]}
            for x in items[:5]
        ],
    }
    out_file = BACKEND_DIR / "data" / "news_pulse.json"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
