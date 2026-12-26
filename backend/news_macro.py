"""
Gecko Trade — Macro & Country/Index-Scoped 24-Hour News Intelligence (Phase 3).
Pulls live public RSS feeds with real pubDate parsing, exact + near-duplicate removal,
6-hour exponential age decay, asset tagging, and major-event flags (RBI/Fed/Budget/Crash).
Persists to SQLite (news_items). Core logic works 100% without Gemini.
Never inserts fake/simulated headlines.
"""
from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, List

from core.config import get_settings
from core.http_client import fetch_with_retry
from core.logging_setup import redact_secrets
from hive.news_engine import (
    MAX_NEWS_AGE_SEC,
    annotate_news_for_now,
    deduplicate_news,
    enrich_news_item,
    score_headline_detailed,
)

# Free public RSS feeds (zero API key required — verified live Dec 26, 2026)
RSS_SOURCES = [
    ("INDIA", "ET Markets RSS", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms", ["INDIA", "NIFTY", "BANK", "RBI", "FII"]),
    ("CRYPTO", "Yahoo Crypto RSS", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=BTC-USD,ETH-USD&region=US&lang=en-US", ["CRYPTO", "BTC", "ETH", "SOL", "ETF"]),
    ("US", "Yahoo S&P 500 RSS", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=^GSPC&region=US&lang=en-US", ["US", "FED", "TECH", "GLOBAL"]),
    ("GLOBAL", "Yahoo Gold RSS", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=GC=F&region=US&lang=en-US", ["GLOBAL", "GOLD", "US", "GEO"]),
]


def score_headline(text: str) -> float:
    return float(score_headline_detailed(text)["score"])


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
        loaded = self.db.load_recent_news(max_age_sec=MAX_NEWS_AGE_SEC, limit=120) if self.db else []
        self.items: List[Dict[str, Any]] = annotate_news_for_now(loaded)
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
        errors: List[str] = []
        now_ts = time.time()

        for country, source_label, url, base_tags in RSS_SOURCES:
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
                    title = (item.findtext("title") or "").strip()
                    if not title:
                        continue
                    pub_date = (item.findtext("pubDate") or "").strip()
                    entry = enrich_news_item(
                        title=title,
                        country=country,
                        base_tags=base_tags,
                        source=source_label,
                        pub_date=pub_date,
                        fetched_ts=now_ts,
                        inferred_tags=infer_tags(title, []),
                    )
                    # Exclude stale >24h headlines right away
                    if (now_ts - float(entry["pub_ts"])) > MAX_NEWS_AGE_SEC:
                        continue
                    fetched.append(entry)
                    count += 1
                    if count >= 12:
                        break
                self.source_status[country] = {"ok": count > 0, "items": count, "error": None if count else "No <=24h RSS items"}
            except Exception as e:
                err = redact_secrets(str(e))[:120]
                self.source_status[country] = {"ok": False, "items": 0, "error": err}
                errors.append(f"{country}: {err}")

        if fetched:
            deduped_new = deduplicate_news(fetched)
            if self.db:
                self.db.upsert_news_items(deduped_new)
            custom = [x for x in self.items if x.get("country") == "CUSTOM"]
            self.items = annotate_news_for_now(custom + deduped_new, now_ts=now_ts)[:80]
            self.live_rss_ok = True
            self.last_error = "; ".join(errors) if errors else None
        else:
            self.live_rss_ok = False
            self.last_error = "; ".join(errors) or "All RSS feeds failed"

    def inject_custom(self, text: str, asset_tags: List[str]) -> Dict[str, Any]:
        entry = enrich_news_item(
            title=text,
            country="CUSTOM",
            base_tags=asset_tags,
            source="custom",
            pub_date="",
            fetched_ts=time.time(),
            inferred_tags=infer_tags(text, []),
        )
        entry["impact"] = "HIGH"
        self.items = annotate_news_for_now([entry] + self.items)[:80]
        if self.db:
            self.db.upsert_news_items([entry])
        return entry

    def get_24h_items(self) -> List[Dict[str, Any]]:
        return annotate_news_for_now(self.items)

    def get_scoped(self, asset: Dict[str, Any]) -> List[Dict[str, Any]]:
        scored: List[Dict[str, Any]] = []
        asset_tags = set(asset["tags"])
        aid = asset["id"]
        for n in annotate_news_for_now(self.items):
            overlap = len(asset_tags.intersection(n.get("tags", [])))
            exact = 1 if n.get("country") == asset["country"] else 0
            asset_hit = 1 if aid in (n.get("assets_affected") or []) else 0
            rel = 100 if n.get("country") == "CUSTOM" else min(100, overlap * 22 + exact * 30 + asset_hit * 35)
            if rel >= 26:
                scored.append({**n, "relevance": rel})
        return scored

    def compute_macro_score(self, asset: Dict[str, Any]) -> Dict[str, Any]:
        scoped = self.get_scoped(asset)
        if not scoped:
            return {"score": 0.0, "regime": "NEUTRAL", "news_count": 0, "scoped": []}

        weighted = 0.0
        w_sum = 0.0
        for n in scoped[:12]:
            decay = float(n.get("decay_weight") or 0.0)
            if decay <= 0:
                continue
            impact = 1.4 if n.get("impact") == "HIGH" else 1.0
            rel = float(n.get("relevance", 50)) / 100.0
            w = decay * impact * rel
            weighted += float(n.get("score", 0.0)) * w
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
        current = annotate_news_for_now(self.items)
        out = []
        for region in ["INDIA", "US", "CRYPTO", "GLOBAL"]:
            items = [x for x in current if x.get("country") == region]
            w_num = sum(float(x["score"]) * float(x.get("decay_weight") or 1.0) for x in items)
            w_den = sum(float(x.get("decay_weight") or 1.0) for x in items)
            avg = (w_num / w_den * 100.0) if w_den else 0.0
            out.append({
                "region": region,
                "mood": round(avg, 1),
                "count": len(items),
                "latest": items[0]["text"] if items else "Waiting for <=24h headlines...",
            })
        return out
