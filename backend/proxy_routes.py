"""
Gecko Trade — Server-Side CORS-Free Proxy & Cached Feed Routes.
Lets Windows, Linux, Mac, iPhone, iPad, and Android browsers read Yahoo Finance,
Binance Vision, NSE CSV, RSS news feeds, Global Indices, and optional server-side
Gemini relays with zero CORS blocks, strict host allowlists, TTL caching, and retries.
"""
from __future__ import annotations

import asyncio
import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from core.cache import TTLCache
from core.config import get_settings
from core.http_client import HostBlockedError, fetch_with_retry
from core.logging_setup import redact_secrets
from security import ALLOWED_RSS_FEEDS, validate_interval, validate_range, validate_symbol

router = APIRouter(prefix="/api/proxy", tags=["proxy"])
proxy_cache = TTLCache(max_items=512)

GLOBAL_INDEX_DEFS: List[Dict[str, str]] = [
    {"id": "NIFTY", "name": "NIFTY 50", "yahoo": "^NSEI", "region": "India", "currency": "INR"},
    {"id": "BANKNIFTY", "name": "BANK NIFTY", "yahoo": "^NSEBANK", "region": "India", "currency": "INR"},
    {"id": "SENSEX", "name": "BSE SENSEX", "yahoo": "^BSESN", "region": "India", "currency": "INR"},
    {"id": "INDIAVIX", "name": "India VIX", "yahoo": "^INDIAVIX", "region": "India", "currency": ""},
    {"id": "SPX", "name": "S&P 500", "yahoo": "^GSPC", "region": "US", "currency": "USD"},
    {"id": "IXIC", "name": "NASDAQ", "yahoo": "^IXIC", "region": "US", "currency": "USD"},
    {"id": "DJI", "name": "Dow Jones", "yahoo": "^DJI", "region": "US", "currency": "USD"},
    {"id": "FTSE", "name": "FTSE 100", "yahoo": "^FTSE", "region": "UK", "currency": "GBP"},
    {"id": "DAX", "name": "DAX 40", "yahoo": "^GDAXI", "region": "Germany", "currency": "EUR"},
    {"id": "N225", "name": "Nikkei 225", "yahoo": "^N225", "region": "Japan", "currency": "JPY"},
    {"id": "HSI", "name": "Hang Seng", "yahoo": "^HSI", "region": "Hong Kong", "currency": "HKD"},
]

GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.6-flash")


def _parse_yahoo_quote(result: Dict[str, Any]) -> Dict[str, Any]:
    meta = result.get("meta") or {}
    price = meta.get("regularMarketPrice")
    closes_raw = ((result.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    closes = [float(c) for c in closes_raw if isinstance(c, (int, float))]
    if not isinstance(price, (int, float)) and closes:
        price = closes[-1]

    prev = meta.get("previousClose")
    if not isinstance(prev, (int, float)):
        if len(closes) >= 2:
            # With interval=1d&range=5d, closes[-2] is the true prior trading day's close
            prev = closes[-2]
        else:
            prev = meta.get("chartPreviousClose")

    chg_pct = None
    if isinstance(price, (int, float)) and isinstance(prev, (int, float)) and prev:
        chg_pct = round(((price - prev) / prev) * 100.0, 2)
    return {
        "price": round(float(price), 2) if isinstance(price, (int, float)) else None,
        "prev_close": round(float(prev), 2) if isinstance(prev, (int, float)) else None,
        "chg_pct": chg_pct,
        "market_time": meta.get("regularMarketTime"),
    }


@router.get("/yahoo")
async def proxy_yahoo_chart(
    symbol: str = Query(..., min_length=1, max_length=20),
    interval: str = Query("15m", max_length=8),
    range_: str = Query("1mo", alias="range", max_length=8),
):
    sym = validate_symbol(symbol)
    iv = validate_interval(interval)
    rng = validate_range(range_)
    settings = get_settings()
    ttl = 120 if iv in ("1d", "1wk", "1mo") else settings.cache_ttl_quote
    key = f"yahoo:{sym}:{iv}:{rng}"

    # allow_stale=True preserves an expired entry for honest "delayed" fallback if upstream fails
    cached, is_stale, age = proxy_cache.get(key, allow_stale=True)
    if cached is not None and not is_stale:
        return {**cached, "cached": True, "cache_age_sec": round(age, 1), "status": "live"}

    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
    try:
        resp = await fetch_with_retry(
            "GET",
            url,
            params={"interval": iv, "range": rng},
            timeout_sec=settings.http_timeout_sec,
            max_retries=settings.http_max_retries,
        )
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail=f"Yahoo upstream HTTP {resp.status_code}")
        data = resp.json()
        payload = {"symbol": sym, "interval": iv, "range": rng, "data": data}
        proxy_cache.set(key, payload, ttl)
        return {**payload, "cached": False, "cache_age_sec": 0.0, "status": "live"}
    except HostBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except Exception as exc:
        err = redact_secrets(str(exc))[:160]
        if cached is not None:
            return {
                **cached,
                "cached": True,
                "stale": True,
                "cache_age_sec": round(age, 1),
                "status": "delayed",
                "error": err,
            }
        raise HTTPException(status_code=502, detail=f"Yahoo feed offline: {err}")


@router.get("/search")
async def proxy_yahoo_search(q: str = Query(..., min_length=1, max_length=60)):
    cleaned = q.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Search query required")
    settings = get_settings()
    key = f"search:{cleaned.lower()}"
    cached, is_stale, age = proxy_cache.get(key, allow_stale=True)
    if cached is not None and not is_stale:
        return {**cached, "cached": True, "cache_age_sec": round(age, 1)}

    url = "https://query1.finance.yahoo.com/v1/finance/search"
    try:
        resp = await fetch_with_retry(
            "GET",
            url,
            params={"q": cleaned, "quotesCount": 12, "newsCount": 0},
            timeout_sec=settings.http_timeout_sec,
            max_retries=settings.http_max_retries,
        )
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail=f"Search upstream HTTP {resp.status_code}")
        data = resp.json()
        payload = {"query": cleaned, "quotes": data.get("quotes") or [], "status": "live"}
        proxy_cache.set(key, payload, settings.cache_ttl_search)
        return {**payload, "cached": False, "cache_age_sec": 0.0}
    except HTTPException:
        raise
    except Exception as exc:
        err = redact_secrets(str(exc))[:160]
        if cached is not None:
            return {**cached, "cached": True, "stale": True, "cache_age_sec": round(age, 1), "status": "delayed", "error": err}
        raise HTTPException(status_code=502, detail=f"Yahoo search offline: {err}")


@router.get("/binance")
async def proxy_binance_klines(
    symbol: str = Query("BTCUSDT", min_length=4, max_length=20),
    interval: str = Query("15m", max_length=5),
    limit: int = Query(500, ge=1, le=1000),
):
    sym = validate_symbol(symbol)
    iv = validate_interval(interval, binance=True)
    settings = get_settings()
    key = f"binance:{sym}:{iv}:{limit}"
    cached, is_stale, age = proxy_cache.get(key, allow_stale=True)
    if cached is not None and not is_stale:
        return {**cached, "cached": True, "cache_age_sec": round(age, 1), "status": "live"}

    url = "https://data-api.binance.vision/api/v3/klines"
    try:
        resp = await fetch_with_retry(
            "GET",
            url,
            params={"symbol": sym, "interval": iv, "limit": limit},
            timeout_sec=settings.http_timeout_sec,
            max_retries=settings.http_max_retries,
        )
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail=f"Binance Vision HTTP {resp.status_code}")
        payload = {"symbol": sym, "interval": iv, "source": "data-api.binance.vision", "klines": resp.json()}
        proxy_cache.set(key, payload, max(5, min(30, settings.cache_ttl_quote)))
        return {**payload, "cached": False, "cache_age_sec": 0.0, "status": "live"}
    except HTTPException:
        raise
    except Exception as exc:
        err = redact_secrets(str(exc))[:160]
        if cached is not None:
            return {**cached, "cached": True, "stale": True, "cache_age_sec": round(age, 1), "status": "delayed", "error": err}
        raise HTTPException(status_code=502, detail=f"Binance Vision offline: {err}")


@router.get("/nse-csv")
async def proxy_nse_csv():
    settings = get_settings()
    key = "nse:equity_l_csv"
    cached, is_stale, _ = proxy_cache.get(key, allow_stale=True)
    if cached is not None and not is_stale:
        return Response(content=cached, media_type="text/csv", headers={"X-Gecko-Cache": "HIT", "X-Gecko-Status": "live"})

    url = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
    try:
        resp = await fetch_with_retry(
            "GET",
            url,
            timeout_sec=max(10.0, settings.http_timeout_sec),
            max_retries=settings.http_max_retries,
        )
        if resp.status_code != 200 or "SYMBOL" not in resp.text[:200]:
            raise HTTPException(status_code=502, detail=f"NSE CSV upstream HTTP {resp.status_code}")
        proxy_cache.set(key, resp.text, settings.cache_ttl_nse_csv)
        return Response(content=resp.text, media_type="text/csv", headers={"X-Gecko-Cache": "MISS", "X-Gecko-Status": "live"})
    except HTTPException:
        raise
    except Exception as exc:
        if cached is not None:
            return Response(content=cached, media_type="text/csv", headers={"X-Gecko-Cache": "STALE", "X-Gecko-Status": "delayed"})
        raise HTTPException(status_code=502, detail=f"NSE CSV offline: {redact_secrets(str(exc))[:160]}")


@router.get("/rss")
async def proxy_rss(feed: str = Query("india", min_length=2, max_length=16)):
    feed_key = feed.strip().lower()
    url = ALLOWED_RSS_FEEDS.get(feed_key)
    if not url:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown RSS feed '{feed_key}'. Allowed: {', '.join(sorted(ALLOWED_RSS_FEEDS.keys()))}",
        )
    settings = get_settings()
    key = f"rss:{feed_key}"
    cached, is_stale, age = proxy_cache.get(key, allow_stale=True)
    if cached is not None and not is_stale:
        return {**cached, "cached": True, "cache_age_sec": round(age, 1), "status": "live"}

    try:
        resp = await fetch_with_retry(
            "GET",
            url,
            timeout_sec=settings.http_timeout_sec,
            max_retries=settings.http_max_retries,
        )
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail=f"RSS '{feed_key}' HTTP {resp.status_code}")
        root = ET.fromstring(resp.text)
        items: List[Dict[str, str]] = []
        for el in root.findall(".//item")[:25]:
            title = (el.findtext("title") or "").strip()
            link = (el.findtext("link") or "").strip()
            pub_date = (el.findtext("pubDate") or "").strip()
            if title:
                items.append({"title": title[:220], "link": link[:400], "pub_date": pub_date[:80]})
        payload = {"feed": feed_key, "count": len(items), "items": items}
        proxy_cache.set(key, payload, settings.cache_ttl_rss)
        return {**payload, "cached": False, "cache_age_sec": 0.0, "status": "live"}
    except HTTPException:
        raise
    except Exception as exc:
        err = redact_secrets(str(exc))[:160]
        if cached is not None:
            return {**cached, "cached": True, "stale": True, "cache_age_sec": round(age, 1), "status": "delayed", "error": err}
        raise HTTPException(status_code=502, detail=f"RSS '{feed_key}' offline: {err}")


async def _fetch_single_index(idx: Dict[str, str], timeout_sec: float, max_retries: int) -> Dict[str, Any]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{idx['yahoo']}"
    try:
        resp = await fetch_with_retry(
            "GET",
            url,
            params={"interval": "1d", "range": "5d"},
            timeout_sec=timeout_sec,
            max_retries=max_retries,
        )
        if resp.status_code != 200:
            return {**idx, "status": "offline", "price": None, "prev_close": None, "chg_pct": None, "error": f"HTTP {resp.status_code}"}
        result = resp.json().get("chart", {}).get("result") or []
        if not result:
            return {**idx, "status": "offline", "price": None, "prev_close": None, "chg_pct": None, "error": "Empty Yahoo result"}
        q = _parse_yahoo_quote(result[0])
        return {**idx, "status": "live" if q["price"] is not None else "offline", **q, "error": None}
    except Exception as exc:
        return {**idx, "status": "offline", "price": None, "prev_close": None, "chg_pct": None, "error": redact_secrets(str(exc))[:120]}


async def fetch_global_indices_live() -> Dict[str, Any]:
    settings = get_settings()
    key = "global:indices:all"
    cached, is_stale, age = proxy_cache.get(key, allow_stale=True)
    if cached is not None and not is_stale:
        return {**cached, "cached": True, "cache_age_sec": round(age, 1)}

    rows = await asyncio.gather(
        *[_fetch_single_index(idx, settings.http_timeout_sec, 1) for idx in GLOBAL_INDEX_DEFS]
    )
    live_count = sum(1 for r in rows if r["status"] == "live")
    if live_count == len(rows):
        overall = "live"
    elif live_count > 0:
        overall = "delayed"
    else:
        if cached is not None:
            return {**cached, "status": "delayed", "cached": True, "stale": True, "cache_age_sec": round(age, 1)}
        overall = "offline"

    payload = {
        "as_of_ts": int(time.time()),
        "status": overall,
        "live_count": live_count,
        "total": len(rows),
        "indices": list(rows),
    }
    if live_count > 0:
        proxy_cache.set(key, payload, 60)
    return {**payload, "cached": False, "cache_age_sec": 0.0}


@router.get("/global-indices")
async def proxy_global_indices():
    return await fetch_global_indices_live()


class GeminiRelayReq(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=6000)
    model: Optional[str] = Field(default=None, max_length=64)


@router.post("/gemini")
async def proxy_gemini(req: GeminiRelayReq):
    settings = get_settings()
    api_key = settings.gemini_api_key
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Server GEMINI_API_KEY is not configured. Set it in host env vars (never in chat/Git).",
        )
    models = (req.model,) if (req.model and req.model in GEMINI_MODELS) else GEMINI_MODELS
    last_err = "Unknown Gemini error"
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            resp = await fetch_with_retry(
                "POST",
                url,
                headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
                json_body={"contents": [{"parts": [{"text": req.prompt}]}]},
                timeout_sec=max(12.0, settings.http_timeout_sec),
                max_retries=1,
            )
            if resp.status_code == 200:
                data = resp.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                return {"ok": True, "model": model, "text": text}
            last_err = f"HTTP {resp.status_code}: {redact_secrets(resp.text)[:160]}"
        except Exception as exc:
            last_err = redact_secrets(str(exc))[:160]
    raise HTTPException(status_code=502, detail=f"Gemini relay failed: {last_err}")
