"""
Gecko Trade — 24-Hour Deduplicated News Engine (Phase 3).
Features:
- Real RFC 2822 / ISO pubDate parsing (clamped <= now so age is never negative)
- Exact hash + near-duplicate Jaccard similarity removal
- Exponential 6-hour half-life age decay (older news counts less; >24h excluded)
- Explicit asset tagging, direction (BULLISH/BEARISH/NEUTRAL), strength (0..100), source
- High-risk macro event detector (RBI, Fed/FOMC, Union Budget, Crash/Halt, Geopolitical)
- Core logic works 100% deterministically WITHOUT Gemini; optional Gemini reader helper included
"""
from __future__ import annotations

import email.utils
import math
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from core.config import get_settings
from core.http_client import fetch_with_retry
from core.logging_setup import redact_secrets
from database import news_hash_id

HALF_LIFE_HOURS = 6.0
MAX_NEWS_AGE_SEC = 86400  # 24 hours

BULL_WORDS = {
    "rally", "bull", "bullish", "surge", "surges", "surged", "cut", "cuts", "beat", "beats",
    "high", "highs", "inflow", "inflows", "growth", "buy", "buying", "upgrade", "upgraded",
    "breakout", "strong", "boom", "gain", "gains", "support", "cool", "cools", "cooling",
    "positive", "soar", "soars", "rebound", "rebounds", "record", "jump", "jumps", "rise", "rises",
    "approval", "approved", "boost", "boosts", "profit", "profits", "optimism",
}
BEAR_WORDS = {
    "crash", "crashes", "bear", "bearish", "drop", "drops", "dropped", "fall", "falls", "fell",
    "hike", "hikes", "miss", "misses", "weak", "weakens", "outflow", "outflows", "sell", "selling",
    "downgrade", "downgraded", "breakdown", "inflation", "war", "tariff", "tariffs", "risk",
    "slip", "slips", "spike", "spikes", "negative", "loss", "losses", "plunge", "plunges",
    "liquidation", "liquidations", "hawkish", "fear", "halt", "halted", "slump", "slumps",
    "default", "ban", "crackdown", "lawsuit", "recession", "selloff", "tumble", "tumbles",
}

_STOP_WORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "will", "has",
    "have", "had", "into", "over", "after", "says", "said", "amid", "as", "on", "in", "to", "of",
    "at", "by", "is", "be", "it", "an", "a", "its", "new", "more", "than", "why", "how", "what",
}

_ASSET_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("NIFTY", ("nifty", "sensex", "dalal", "nse", "indian market", "indian stocks", "india equities")),
    ("BANKNIFTY", ("bank nifty", "banknifty", "hdfc bank", "icici bank", "sbi", "kotak", "rbi", "banking index")),
    ("RELIANCE", ("reliance", "jio", "mukesh ambani", "oil", "crude", "brent", "opec")),
    ("TCS", ("tcs", "tata consultancy", "infosys", "wipro", "it sector", "indian it")),
    ("NVDA", ("nvidia", "nvda", "cuda", "gpu", "semiconductor", "chipmaker", "ai chip")),
    ("BTCUSDT", ("bitcoin", "btc", "crypto", "spot etf", "blackrock", "fidelity")),
    ("ETHUSDT", ("ethereum", "eth", "ether", "crypto")),
    ("SOLUSDT", ("solana", "sol", "crypto")),
    ("XAUUSD", ("gold", "bullion", "xau", "precious metal", "safe haven")),
    ("US500", ("s&p", "spx", "wall street", "nasdaq", "dow jones", "fed", "fomc", "treasury", "powell", "us stocks")),
]

# Targeted event regexes to avoid false positives (e.g. "budget phone" != Union Budget)
_EVENT_PATTERNS: List[Tuple[str, re.Pattern[str], Tuple[str, ...], float]] = [
    ("RBI", re.compile(r"\brbi\s+(?:policy|rate|mpc|repo|governor|cuts?|hikes?|holds?|decision|meeting)\b", re.I), ("INDIA",), 6.0),
    ("FED_FOMC", re.compile(r"\b(?:fomc|federal reserve|fed\s+(?:rate|policy|decision|powell|cuts?|hikes?|minutes|meeting|holds?))\b", re.I), ("GLOBAL",), 6.0),
    ("BUDGET", re.compile(r"\b(?:union budget|budget speech|budget session|india budget|fiscal deficit)\b", re.I), ("INDIA",), 6.0),
    ("CPI_INFLATION", re.compile(r"\b(?:cpi|inflation)\s+(?:data|report|print|surges?|spikes?|jumps?|accelerates?|hotter)\b", re.I), ("GLOBAL",), 6.0),
    ("CRASH", re.compile(r"\b(?:market crash|flash crash|black monday|crash(?:es|ed)?\s+(?:by\s+)?\d+%|plunge[sd]?\s+(?:by\s+)?\d+%)\b", re.I), ("GLOBAL",), 12.0),
    ("HALT_CIRCUIT", re.compile(r"\b(?:circuit breaker|trading halted|market halt|exchange halt)\b", re.I), ("GLOBAL",), 12.0),
    ("GEOPOLITICAL", re.compile(r"\b(?:war breaks out|missile strike|military strike|invasion|nuclear threat|all-out war)\b", re.I), ("GLOBAL",), 12.0),
]

_SUFFIX_RE = re.compile(r"\s[-|–—]\s(?:Reuters|Bloomberg|CNBC|Yahoo Finance|ET Markets|Economic Times|LiveMint|Moneycontrol|CoinDesk|AP|AFP).*$", re.I)


def clean_headline(text: str) -> str:
    return " ".join(_SUFFIX_RE.sub("", (text or "").strip()).split())[:200]


def _tokenize(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]{2,}", text.lower())
    return {w for w in words if w not in _STOP_WORDS}


def is_near_duplicate(title_a: str, title_b: str, threshold: float = 0.72) -> bool:
    ta, tb = _tokenize(title_a), _tokenize(title_b)
    if not ta or not tb:
        return False
    inter = len(ta & tb)
    union = len(ta | tb)
    return (inter / union) >= threshold if union else False


def deduplicate_news(items: List[Dict[str, Any]], threshold: float = 0.72) -> List[Dict[str, Any]]:
    """Keep newest unique items; remove exact hash duplicates and near-duplicates."""
    ordered = sorted(items, key=lambda x: float(x.get("pub_ts") or x.get("fetched_ts") or 0.0), reverse=True)
    kept: List[Dict[str, Any]] = []
    seen_hashes: set[str] = set()
    kept_titles: List[str] = []
    for item in ordered:
        title = clean_headline(item.get("text", ""))
        if not title:
            continue
        hid = item.get("hash_id") or news_hash_id(title, item.get("country", ""))
        if hid in seen_hashes:
            continue
        if any(is_near_duplicate(title, kt, threshold=threshold) for kt in kept_titles):
            continue
        seen_hashes.add(hid)
        kept_titles.append(title)
        kept.append({**item, "hash_id": hid, "text": title})
    return kept


def parse_pub_ts(pub_date: str, fallback_ts: Optional[float] = None) -> Tuple[float, bool]:
    """Return (epoch_sec, is_estimated). Clamps future timestamps to now."""
    now_ts = time.time()
    raw = (pub_date or "").strip()
    if raw:
        try:
            dt = email.utils.parsedate_to_datetime(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return min(dt.timestamp(), now_ts), False
        except Exception:
            pass
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return min(dt.timestamp(), now_ts), False
        except Exception:
            pass
    return (fallback_ts if fallback_ts is not None else now_ts), True


def age_decay_weight(age_sec: float, half_life_hours: float = HALF_LIFE_HOURS) -> float:
    age_h = max(0.0, age_sec / 3600.0)
    if age_h > 24.0:
        return 0.0
    return round(math.pow(0.5, age_h / max(half_life_hours, 0.5)), 4)


_SPECULATIVE_RE = re.compile(
    r"(?:\?\s*|\b(?:will|could|would|might|should|may|if|whether|how to|prepare for|survive|history says|warning signs?|prediction|outlook|in 202[7-9]|in 203\d)\b)",
    re.I,
)


def detect_major_events(text: str) -> List[Dict[str, Any]]:
    raw = text or ""
    is_speculative = bool(_SPECULATIVE_RE.search(raw))
    hits: List[Dict[str, Any]] = []
    for code, pat, scopes, veto_hours in _EVENT_PATTERNS:
        if code in ("CRASH", "GEOPOLITICAL") and is_speculative:
            # Skip opinion/question clickbait (e.g. "Will the Stock Market Crash in 2027? What History Says.")
            continue
        if pat.search(raw):
            hits.append({"code": code, "scopes": list(scopes), "veto_hours": veto_hours})
    return hits


def score_headline_detailed(text: str) -> Dict[str, Any]:
    words = re.findall(r"[a-z]+", (text or "").lower())
    bull = sum(1 for w in words if w in BULL_WORDS)
    bear = sum(1 for w in words if w in BEAR_WORDS)
    raw = max(-0.95, min(0.95, (bull - bear) * 0.28))
    if raw >= 0.14:
        direction = "BULLISH"
    elif raw <= -0.14:
        direction = "BEARISH"
    else:
        direction = "NEUTRAL"
    strength = round(min(100.0, abs(raw) * 105.0), 1)
    return {"score": round(raw, 2), "direction": direction, "strength": strength, "bull_hits": bull, "bear_hits": bear}


def detect_assets_affected(text: str, country: str = "") -> List[str]:
    low = (text or "").lower()
    assets: List[str] = []
    for aid, kws in _ASSET_RULES:
        if any(k in low for k in kws):
            assets.append(aid)
    if not assets:
        c = (country or "").upper()
        if c == "INDIA":
            assets = ["NIFTY", "BANKNIFTY"]
        elif c == "CRYPTO":
            assets = ["BTCUSDT", "ETHUSDT"]
        elif c == "US":
            assets = ["US500"]
        else:
            assets = ["US500", "XAUUSD"]
    return assets


def enrich_news_item(
    title: str,
    country: str,
    base_tags: List[str],
    source: str,
    pub_date: str = "",
    fetched_ts: Optional[float] = None,
    inferred_tags: Optional[List[str]] = None,
) -> Dict[str, Any]:
    now_ts = float(fetched_ts if fetched_ts is not None else time.time())
    clean = clean_headline(title)
    pub_ts, estimated = parse_pub_ts(pub_date, fallback_ts=now_ts)
    sent = score_headline_detailed(clean)
    events = detect_major_events(clean)
    event_codes = [e["code"] for e in events]
    assets = detect_assets_affected(clean, country)
    impact = "HIGH" if (events or abs(sent["score"]) >= 0.45) else "MED"
    tags = list(dict.fromkeys(list(base_tags) + list(inferred_tags or [])))
    age_sec = max(0.0, now_ts - pub_ts)
    return {
        "hash_id": news_hash_id(clean, country),
        "text": clean,
        "country": country.upper(),
        "tags": tags,
        "assets_affected": assets,
        "score": sent["score"],
        "direction": sent["direction"],
        "strength": sent["strength"],
        "impact": impact,
        "event_flags": event_codes,
        "source": source,
        "fetched_ts": now_ts,
        "pub_ts": pub_ts,
        "pub_date_estimated": estimated,
        "age_minutes": round(age_sec / 60.0, 1),
        "decay_weight": age_decay_weight(age_sec),
        "time": datetime.fromtimestamp(pub_ts).strftime("%H:%M"),
    }


def annotate_news_for_now(items: List[Dict[str, Any]], now_ts: Optional[float] = None) -> List[Dict[str, Any]]:
    """Filter to <= 24h, deduplicate, and compute fresh age_minutes & decay_weight."""
    ref = float(now_ts if now_ts is not None else time.time())
    recent: List[Dict[str, Any]] = []
    for n in items:
        pts = float(n.get("pub_ts") or n.get("fetched_ts") or ref)
        age_sec = max(0.0, ref - pts)
        if age_sec > MAX_NEWS_AGE_SEC:
            continue
        score = float(n.get("score") or 0.0)
        direction = n.get("direction") or ("BULLISH" if score >= 0.14 else "BEARISH" if score <= -0.14 else "NEUTRAL")
        strength = float(n.get("strength") or round(min(100.0, abs(score) * 105.0), 1))
        events = n.get("event_flags")
        if events is None:
            events = [e["code"] for e in detect_major_events(n.get("text", ""))]
        assets = n.get("assets_affected")
        if not assets:
            assets = detect_assets_affected(n.get("text", ""), n.get("country", ""))
        recent.append({
            **n,
            "pub_ts": pts,
            "direction": direction,
            "strength": strength,
            "event_flags": events,
            "assets_affected": assets,
            "age_minutes": round(age_sec / 60.0, 1),
            "age_hours": round(age_sec / 3600.0, 2),
            "decay_weight": age_decay_weight(age_sec),
        })
    return deduplicate_news(recent)


def active_event_vetoes(
    items: List[Dict[str, Any]],
    asset_country: str,
    now_ts: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Return fresh major-event headlines that should force WAIT for this asset."""
    ref = float(now_ts if now_ts is not None else time.time())
    ac = (asset_country or "").upper()
    vetoes: List[Dict[str, Any]] = []
    for n in annotate_news_for_now(items, now_ts=ref):
        if n.get("source") == "custom" and not n.get("event_flags"):
            continue
        age_h = max(0.0, (ref - float(n["pub_ts"])) / 3600.0)
        for ev in detect_major_events(n.get("text", "")):
            applies = "GLOBAL" in ev["scopes"] or ac in ev["scopes"]
            if applies and age_h <= ev["veto_hours"]:
                vetoes.append({
                    "event": ev["code"],
                    "age_hours": round(age_h, 2),
                    "headline": n["text"][:120],
                    "source": n.get("source", "rss"),
                })
    return vetoes


async def enrich_headlines_with_gemini(headlines: List[str]) -> Dict[str, Any]:
    """
    Optional Gemini helper strictly for reading/summarizing news headlines.
    Core Hive Mind voting NEVER depends on this function succeeding.
    """
    api_key = get_settings().gemini_api_key
    if not api_key:
        return {"used": False, "reason": "GEMINI_API_KEY not set — deterministic scoring active"}
    if not headlines:
        return {"used": False, "reason": "No headlines supplied"}

    sample = "\n".join(f"- {clean_headline(h)}" for h in headlines[:10])
    prompt = (
        "Summarize the market tone of these 24h headlines in 2 concise bullet points. "
        "Flag any RBI, Fed/FOMC, Union Budget, crash, or war headline. Do not invent facts.\n"
        f"{sample}"
    )
    last = "Gemini unavailable"
    for model in ("gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.6-flash"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            r = await fetch_with_retry(
                "POST",
                url,
                headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
                json_body={"contents": [{"parts": [{"text": prompt}]}]},
                timeout_sec=10.0,
                max_retries=0,
            )
            if r.status_code == 200:
                txt = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                return {"used": True, "model": model, "summary": txt[:600]}
            last = f"HTTP {r.status_code}"
        except Exception as exc:
            last = redact_secrets(str(exc))[:120]
    return {"used": False, "reason": f"{last} — deterministic scoring active"}
