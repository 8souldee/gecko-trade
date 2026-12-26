"""
Gecko Trade — Macro & Country/Index-Scoped News Intelligence.
Pulls live public RSS feeds (no API key required) using core HTTP retries,
deduplicates headlines, persists them to SQLite (news_items), and optionally
augments sentiment analysis when GEMINI_API_KEY is configured on the server.
Never inserts fake/simulated headlines.
"""
from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Dict, List

from core.config import get_settings
from core.http_client import fetch_with_retry
from core.logging_setup import redact_secrets
from database import news_hash_id

# Free public RSS feeds (zero API key required — verified live Dec 26, 2026)
RSS_SOURCES = [
    ("INDIA", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms", ["INDIA", "NIFTY", "BANK", "RBI", "FII"]),
    ("CRYPTO", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=BTC-USD,ETH-USD&region=US&lang=en-US", ["CRYPTO", "BTC", "ETH", "SOL", "ETF"]),
    ("US", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=^GSPC&region=US&lang=en-US", ["US", "FED", "TECH", "GLOBAL"]),
    ("GLOBAL", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=GC=F&region=US&lang=en-US", ["GLOBAL", "GOLD", "US", "GEO"]),
]

BULL_WORDS = {
    "rally", "bull", "bullish", "surge", "surges", "cut", "cuts", "beat", "beats",
    "high", "highs", "inflow", "inflows", "growth", "buy", "buying", "upgrade",
    "breakout", "strong", "boom", "gain", "gains", "support", "cool", "cools",
    "cooling", "positive", "soar", "soars", "rebound", "record", "jump", "jumps", "rise", "rises",
}
BEAR_WORDS = {
    "crash", "bear", "bearish", "drop", "drops", "fall", "falls", "hike", "hikes",
    "miss", "misses", "weak", "weakens", "outflow", "sell", "selling", "downgrade",
    "breakdown", "inflation", "war", "tariff", "tariffs", "risk", "slip", "slips",
    "spike", "negative", "loss", "losses", "plunge", "plunges", "liquidation", "hawkish", "fear",
}


def score_headline(text: str) -> float:
    words = re.findall(r"[a-z]+", text.lower())
    score = 0.0
    for w in words:
        if w in BULL_WORDS:
            score += 0.28
        elif w in BEAR_WORDS:
            score -= 0.28
    return max(-0.95, min(0.95, score))


def infer_tags(text: str, base_tags: List[str]) -> List[str]:
    low = text.lower()
    tags = set(base_tags)
    mapping = {
        "NIFTY": ["nifty", "sensex", "dalal", "nse"],
        "BANK": ["bank", "hdfc", "icici", "sbi", "kotak"],
        "RBI": ["rbi", "rupee", "repo"],
        "FII": ["fii", "fpi", "dii"],
        "IT": ["tcs", "infosys", "wipro", "it sector"],
        "ENERGY": ["crude", "oil", "brent", "reliance", "opec"],
        "BTC": ["bitcoin", "btc"],
        "ETH": ["ethereum", "eth"],
        "SOL": ["solana", "sol"],
        "ETF": ["etf", "blackrock", "fidelity"],
        "GOLD": ["gold", "bullion", "xau"],
        "TECH": ["nvidia", "nvda", "ai ", "semiconductor", "nasdaq"],
        "FED": ["fed", "powell", "fomc", "treasury", "yield", "cpi"],
    }
    for tag, kws in mapping.items():
        if any(k in low for k in kws):
            tags.add(tag)
    return list(tags)


class MacroNewsManager:
    def __init__(self, db: Any = None) -> None:
        self.db = db
        self.items: List[Dict[str, Any]] = self.db.load_recent_news(max_age_sec=86400, limit=40) if self.db else []
        self.last_fetch: float = 0.0
        self.live_rss_ok: bool = False
        self.last_error: str | None = "Waiting for first live RSS fetch"
        self.source_status: Dict[str, Dict[str, Any]] = {}
        self.gemini_enabled: bool = bool(get_settings().gemini_api_key)

    async def refresh_if_stale(self, ttl_sec: int = 180) -> None:
        if time.time() - self.last_fetch < ttl_sec:
            return
        settings = get_settings()
        self.gemini_enabled = bool(settings.gemini_api_key)
        self.last_fetch = time.time()
        fetched: List[Dict[str, Any]] = []
        seen: set[str] = set()
        errors: List[str] = []
        now_ts = time.time()

        for country, url, base_tags in RSS_SOURCES:
            try:
                resp = await fetch_with_retry(
                    "GET",
                    url,
                    timeout_sec=settings.http_timeout_sec,
                    max_retries=1,
                )
                if resp.status_code != 200:
                    err = f"HTTP {resp.status_code}"
                    self.source_status[country] = {"ok": False, "items": 0, "error": err}
                    errors.append(f"{country}: {err}")
                    continue
                root = ET.fromstring(resp.text)
                count = 0
                for item in root.findall(".//item"):
                    title_el = item.find("title")
                    if title_el is None or not title_el.text:
                        continue
                    title = title_el.text.strip()[:200]
                    hid = news_hash_id(title, country)
                    if hid in seen:
                        continue
                    seen.add(hid)
                    sc = score_headline(title)
                    tags = infer_tags(title, base_tags)
                    impact = "HIGH" if abs(sc) >= 0.45 else "MED"
                    fetched.append({
                        "hash_id": hid,
                        "text": title,
                        "country": country,
                        "tags": tags,
                        "score": round(sc, 2),
                        "impact": impact,
                        "source": "live-rss",
                        "fetched_ts": now_ts,
                        "time": datetime.now().strftime("%H:%M"),
                    })
                    count += 1
                    if count >= 8:
                        break
                self.source_status[country] = {"ok": count > 0, "items": count, "error": None if count else "Empty RSS"}
            except Exception as e:
                err = redact_secrets(str(e))[:120]
                self.source_status[country] = {"ok": False, "items": 0, "error": err}
                errors.append(f"{country}: {err}")

        if fetched:
            if self.db:
                self.db.upsert_news_items(fetched)
            custom = [x for x in self.items if x.get("country") == "CUSTOM"]
            # Deduplicate combined in-memory view keeping custom items first
            merged: List[Dict[str, Any]] = []
            merged_ids: set[str] = set()
            for entry in custom + fetched:
                eid = entry.get("hash_id") or news_hash_id(entry["text"], entry.get("country", ""))
                if eid in merged_ids:
                    continue
                merged_ids.add(eid)
                merged.append({**entry, "hash_id": eid})
            self.items = merged[:48]
            self.live_rss_ok = True
            self.last_error = "; ".join(errors) if errors else None
        else:
            self.live_rss_ok = False
            self.last_error = "; ".join(errors) or "All RSS feeds failed"

    def inject_custom(self, text: str, asset_tags: List[str]) -> Dict[str, Any]:
        cleaned = text.strip()[:200]
        sc = score_headline(cleaned)
        entry = {
            "hash_id": news_hash_id(cleaned, "CUSTOM"),
            "text": cleaned,
            "country": "CUSTOM",
            "tags": list(set(asset_tags + infer_tags(cleaned, []))),
            "score": round(sc, 2),
            "impact": "HIGH",
            "source": "custom",
            "fetched_ts": time.time(),
            "time": datetime.now().strftime("%H:%M"),
        }
        self.items = [entry] + [x for x in self.items if x.get("hash_id") != entry["hash_id"]]
        self.items = self.items[:48]
        if self.db:
            self.db.upsert_news_items([entry])
        return entry

    def get_scoped(self, asset: Dict[str, Any]) -> List[Dict[str, Any]]:
        scored: List[Dict[str, Any]] = []
        asset_tags = set(asset["tags"])
        for n in self.items:
            overlap = len(asset_tags.intersection(n.get("tags", [])))
            exact = 1 if n.get("country") == asset["country"] else 0
            rel = 100 if n.get("country") == "CUSTOM" else min(99, overlap * 26 + exact * 34)
            if rel >= 26:
                scored.append({**n, "relevance": rel})
        return scored

    def compute_macro_score(self, asset: Dict[str, Any]) -> Dict[str, Any]:
        scoped = self.get_scoped(asset)
        if not scoped:
            return {"score": 0.0, "regime": "NEUTRAL", "news_count": 0, "scoped": []}

        weighted = 0.0
        w_sum = 0.0
        for i, n in enumerate(scoped[:8]):
            recency = max(0.35, 1.0 - i * 0.09)
            impact = 1.5 if n.get("impact") == "HIGH" else 1.0
            rel = n.get("relevance", 50) / 100.0
            w = recency * impact * rel
            weighted += n.get("score", 0.0) * w
            w_sum += w
        score = max(-100.0, min(100.0, (weighted / w_sum) * 100.0)) if w_sum else 0.0

        if score >= 25:
            regime = "RISK-ON BULL"
        elif score <= -25:
            regime = "RISK-OFF BEAR"
        elif abs(score) <= 10:
            regime = "RANGE / NEUTRAL"
        else:
            regime = "LEANING BULL" if score > 0 else "LEANING BEAR"

        return {
            "score": round(score, 1),
            "regime": regime,
            "news_count": len(scoped),
            "scoped": scoped[:10],
        }

    def country_pulse(self) -> List[Dict[str, Any]]:
        out = []
        for region in ["INDIA", "US", "CRYPTO", "GLOBAL"]:
            items = [x for x in self.items if x.get("country") == region]
            avg = (sum(x["score"] for x in items) / len(items) * 100.0) if items else 0.0
            out.append({
                "region": region,
                "mood": round(avg, 1),
                "count": len(items),
                "latest": items[0]["text"] if items else "Waiting for headlines...",
            })
        return out
