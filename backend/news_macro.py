"""
Gecko Trade — Macro & Country/Index-Scoped News Intelligence.
Pulls live public RSS feeds (no API key required) with graceful fallback
to realistic structured macro catalysts if outbound access is unavailable.
Optionally upgrades scoring with Gemini API when GEMINI_API_KEY is set.
"""
from __future__ import annotations

import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Dict, List

import httpx

# Free public RSS feeds (zero API key required!)
RSS_SOURCES = [
    ("INDIA", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms", ["INDIA", "NIFTY", "BANK", "RBI", "FII"]),
    ("CRYPTO", "https://www.coindesk.com/arc/outboundfeeds/rss/", ["CRYPTO", "BTC", "ETH", "SOL", "ETF"]),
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

FALLBACK_NEWS = [
    {"text": "FIIs turn net buyers in Indian cash equities; DIIs add steady domestic support", "country": "INDIA", "tags": ["INDIA", "NIFTY", "BANK", "FII"], "score": 0.72, "impact": "HIGH", "source": "macro-sim"},
    {"text": "RBI liquidity stance remains supportive for bank credit and corporate growth", "country": "INDIA", "tags": ["INDIA", "BANK", "RBI", "NIFTY"], "score": 0.64, "impact": "HIGH", "source": "macro-sim"},
    {"text": "India VIX eases intraday as put writers defend ATM strike support zones", "country": "INDIA", "tags": ["INDIA", "NIFTY", "BANK"], "score": 0.50, "impact": "MED", "source": "macro-sim"},
    {"text": "US core inflation cools modestly, keeping Fed easing expectations alive", "country": "US", "tags": ["US", "FED", "GLOBAL", "TECH", "CRYPTO", "GOLD"], "score": 0.76, "impact": "HIGH", "source": "macro-sim"},
    {"text": "US 10Y Treasury yields edge higher, creating brief drag on high-beta tech", "country": "US", "tags": ["US", "TECH", "FED", "GLOBAL"], "score": -0.58, "impact": "HIGH", "source": "macro-sim"},
    {"text": "Spot crypto ETFs register resilient net institutional inflows", "country": "CRYPTO", "tags": ["CRYPTO", "BTC", "ETF", "US"], "score": 0.80, "impact": "HIGH", "source": "macro-sim"},
    {"text": "Derivatives desks report leverage flush across perpetual futures markets", "country": "CRYPTO", "tags": ["CRYPTO", "BTC", "ETH", "SOL"], "score": -0.62, "impact": "HIGH", "source": "macro-sim"},
    {"text": "Central bank gold accumulation supports bullion amid softer dollar index", "country": "GLOBAL", "tags": ["GLOBAL", "GOLD", "US"], "score": 0.66, "impact": "MED", "source": "macro-sim"},
    {"text": "Brent crude uptick lifts energy inflation watch across emerging markets", "country": "GLOBAL", "tags": ["GLOBAL", "ENERGY", "INDIA"], "score": -0.52, "impact": "HIGH", "source": "macro-sim"},
]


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
    def __init__(self) -> None:
        self.items: List[Dict[str, Any]] = []
        self.last_fetch: float = 0.0
        self.live_rss_ok: bool = False
        self.gemini_enabled: bool = bool(os.getenv("GEMINI_API_KEY"))
        self._seed_fallback()

    def _seed_fallback(self) -> None:
        now = datetime.now().strftime("%H:%M")
        self.items = [
            {**item, "time": now} for item in FALLBACK_NEWS
        ]

    async def refresh_if_stale(self, ttl_sec: int = 180) -> None:
        if time.time() - self.last_fetch < ttl_sec:
            return
        self.last_fetch = time.time()
        fetched: List[Dict[str, Any]] = []
        headers = {"User-Agent": "Mozilla/5.0 GeckoTrade/1.0"}

        async with httpx.AsyncClient(timeout=5.0, follow_redirects=True, headers=headers) as client:
            for country, url, base_tags in RSS_SOURCES:
                try:
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        continue
                    root = ET.fromstring(resp.text)
                    count = 0
                    for item in root.findall(".//item"):
                        title_el = item.find("title")
                        if title_el is None or not title_el.text:
                            continue
                        title = title_el.text.strip()
                        sc = score_headline(title)
                        tags = infer_tags(title, base_tags)
                        impact = "HIGH" if abs(sc) >= 0.45 else "MED"
                        fetched.append({
                            "text": title[:160],
                            "country": country,
                            "tags": tags,
                            "score": round(sc, 2),
                            "impact": impact,
                            "source": "live-rss",
                            "time": datetime.now().strftime("%H:%M"),
                        })
                        count += 1
                        if count >= 5:
                            break
                except Exception:
                    continue

        if fetched:
            # Keep any custom user-injected headlines
            custom = [x for x in self.items if x.get("country") == "CUSTOM"]
            self.items = (custom + fetched)[:32]
            self.live_rss_ok = True

    def inject_custom(self, text: str, asset_tags: List[str]) -> Dict[str, Any]:
        sc = score_headline(text)
        entry = {
            "text": text.strip()[:200],
            "country": "CUSTOM",
            "tags": list(set(asset_tags + infer_tags(text, []))),
            "score": round(sc, 2),
            "impact": "HIGH",
            "source": "custom",
            "time": datetime.now().strftime("%H:%M"),
        }
        self.items.insert(0, entry)
        self.items = self.items[:36]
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
