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

import httpx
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


# ---------------------------------------------------------------------------
# Free Live Stock Fundamentals (Yahoo Finance v10 quoteSummary + cookie/crumb)
# ---------------------------------------------------------------------------
_FUND_MODULES = "summaryDetail,defaultKeyStatistics,financialData,assetProfile,price,earnings,incomeStatementHistory"
_yahoo_session: Dict[str, Any] = {"crumb": "", "cookies": None, "ts": 0.0}
_yahoo_lock = asyncio.Lock()


def _yv(obj: Any, key: str, raw: bool = False) -> Any:
    if not isinstance(obj, dict):
        return None
    node = obj.get(key)
    if not isinstance(node, dict):
        return node if node not in ("", None) else None
    return node.get("raw") if raw else (node.get("fmt") if node.get("fmt") is not None else node.get("raw"))


def _build_valuation_checklist(fd: Dict[str, Any], sd: Dict[str, Any], ks: Dict[str, Any], pr: Dict[str, Any]) -> Dict[str, Any]:
    """Transparent ratio checklist — strictly screening heuristics, NOT financial advice."""
    items: List[Dict[str, str]] = []
    score = 0
    total = 0

    pe = _yv(sd, "trailingPE", raw=True)
    fwd_pe = _yv(sd, "forwardPE", raw=True)
    if isinstance(pe, (int, float)) and pe > 0:
        total += 1
        if pe <= 22:
            score += 1
            items.append({"label": "P/E Ratio", "state": "PASS", "note": f"{pe:.1f}x (moderate valuation vs <=22x benchmark)"})
        elif pe <= 38:
            items.append({"label": "P/E Ratio", "state": "WARN", "note": f"{pe:.1f}x (fair-to-rich; verify earnings growth)"})
        else:
            items.append({"label": "P/E Ratio", "state": "FAIL", "note": f"{pe:.1f}x (expensive on trailing earnings)"})

    if isinstance(pe, (int, float)) and isinstance(fwd_pe, (int, float)) and pe > 0 and fwd_pe > 0:
        total += 1
        if fwd_pe < pe * 0.92:
            score += 1
            items.append({"label": "Earnings Trajectory", "state": "PASS", "note": f"Forward P/E {fwd_pe:.1f}x < trailing {pe:.1f}x (growth expected)"})
        elif fwd_pe <= pe * 1.05:
            items.append({"label": "Earnings Trajectory", "state": "WARN", "note": f"Forward P/E {fwd_pe:.1f}x ≈ trailing {pe:.1f}x (flat)"})
        else:
            items.append({"label": "Earnings Trajectory", "state": "FAIL", "note": f"Forward P/E {fwd_pe:.1f}x > trailing {pe:.1f}x (cooling expected)"})

    roe = _yv(fd, "returnOnEquity", raw=True)
    if isinstance(roe, (int, float)):
        total += 1
        roe_pct = roe * 100.0
        if roe_pct >= 15.0:
            score += 1
            items.append({"label": "ROE", "state": "PASS", "note": f"{roe_pct:.1f}% (>=15% capital efficiency)"})
        elif roe_pct >= 8.0:
            items.append({"label": "ROE", "state": "WARN", "note": f"{roe_pct:.1f}% (moderate return on equity)"})
        else:
            items.append({"label": "ROE", "state": "FAIL", "note": f"{roe_pct:.1f}% (<8% weak return on equity)"})

    de = _yv(fd, "debtToEquity", raw=True)
    if isinstance(de, (int, float)):
        total += 1
        if de <= 50.0:
            score += 1
            items.append({"label": "Debt / Equity", "state": "PASS", "note": f"{de:.1f}% (conservative leverage <=50%)"})
        elif de <= 100.0:
            items.append({"label": "Debt / Equity", "state": "WARN", "note": f"{de:.1f}% (moderate debt)"})
        else:
            items.append({"label": "Debt / Equity", "state": "FAIL", "note": f"{de:.1f}% (high leverage >100%)"})

    margin = _yv(fd, "profitMargins", raw=True)
    if isinstance(margin, (int, float)):
        total += 1
        m_pct = margin * 100.0
        if m_pct >= 10.0:
            score += 1
            items.append({"label": "Profit Margin", "state": "PASS", "note": f"{m_pct:.1f}% (>=10% net margin)"})
        elif m_pct > 0:
            items.append({"label": "Profit Margin", "state": "WARN", "note": f"{m_pct:.1f}% (thin positive margin)"})
        else:
            items.append({"label": "Profit Margin", "state": "FAIL", "note": f"{m_pct:.1f}% (net loss)"})

    fcf = _yv(fd, "freeCashflow", raw=True)
    if isinstance(fcf, (int, float)):
        total += 1
        if fcf > 0:
            score += 1
            items.append({"label": "Free Cash Flow", "state": "PASS", "note": "Positive free cash flow"})
        else:
            items.append({"label": "Free Cash Flow", "state": "FAIL", "note": "Negative free cash flow"})

    cur_px = _yv(pr, "regularMarketPrice", raw=True)
    tgt = _yv(fd, "targetMeanPrice", raw=True)
    if isinstance(cur_px, (int, float)) and isinstance(tgt, (int, float)) and cur_px > 0:
        gap = ((tgt - cur_px) / cur_px) * 100.0
        state = "PASS" if gap >= 10 else ("WARN" if gap >= -5 else "FAIL")
        items.append({"label": "vs Analyst Target", "state": state, "note": f"{gap:+.1f}% to mean target (not guaranteed)"})

    if total == 0:
        verdict = "INSUFFICIENT DATA"
    elif score / total >= 0.72:
        verdict = "STRONG QUALITY"
    elif score / total >= 0.45:
        verdict = "MIXED / WAIT"
    else:
        verdict = "WEAK / EXPENSIVE"

    return {
        "verdict": verdict,
        "passed": score,
        "checked": total,
        "items": items,
        "note": "Simple rule-based ratio checklist (not a buy/sell recommendation or profit guarantee).",
    }


def _parse_quote_summary(sym: str, res: Dict[str, Any]) -> Dict[str, Any]:
    sd = res.get("summaryDetail") or {}
    ks = res.get("defaultKeyStatistics") or {}
    fd = res.get("financialData") or {}
    ap = res.get("assetProfile") or {}
    pr = res.get("price") or {}
    ea = (res.get("earnings") or {}).get("financialsChart") or {}
    inc_hist = (res.get("incomeStatementHistory") or {}).get("incomeStatementHistory") or []

    quarterly = [
        {
            "period": q.get("fiscalQuarter") or q.get("date") or "",
            "revenue": _yv(q, "revenue"),
            "profit": _yv(q, "earnings"),
            "margin": _yv(q, "profitMargin"),
        }
        for q in (ea.get("quarterly") or [])[-4:]
    ]
    yearly: List[Dict[str, Any]] = []
    if ea.get("yearly"):
        for y in (ea.get("yearly") or [])[-4:]:
            yearly.append({
                "period": str(y.get("date") or ""),
                "revenue": _yv(y, "revenue"),
                "profit": _yv(y, "earnings"),
                "margin": _yv(y, "profitMargin"),
            })
    elif inc_hist:
        for y in inc_hist[:4]:
            rev_raw = _yv(y, "totalRevenue", raw=True)
            ni_raw = _yv(y, "netIncome", raw=True)
            margin_fmt = f"{(ni_raw / rev_raw) * 100:.1f}%" if isinstance(rev_raw, (int, float)) and rev_raw and isinstance(ni_raw, (int, float)) else None
            yearly.append({
                "period": str(_yv(y, "endDate") or ""),
                "revenue": _yv(y, "totalRevenue"),
                "profit": _yv(y, "netIncome"),
                "margin": margin_fmt,
            })
        yearly.reverse()

    return {
        "symbol": sym,
        "overview": {
            "name": _yv(pr, "longName") or _yv(pr, "shortName") or sym,
            "exchange": _yv(pr, "exchangeName") or "",
            "currency": _yv(pr, "currency") or "",
            "price": _yv(pr, "regularMarketPrice", raw=True),
            "sector": ap.get("sector") or "—",
            "industry": ap.get("industry") or "—",
            "website": ap.get("website") or "",
            "employees": ap.get("fullTimeEmployees"),
            "market_cap": _yv(pr, "marketCap") or _yv(sd, "marketCap") or _yv(ks, "enterpriseValue"),
            "market_cap_label": "Market Cap" if (_yv(pr, "marketCap") or _yv(sd, "marketCap")) else "Enterprise Value",
            "week52_low": _yv(sd, "fiftyTwoWeekLow"),
            "week52_high": _yv(sd, "fiftyTwoWeekHigh"),
            "beta": _yv(sd, "beta"),
            "analyst_rec": str(fd.get("recommendationKey") or "none").replace("_", " ").upper(),
            "analyst_target": _yv(fd, "targetMeanPrice"),
            "analyst_count": _yv(fd, "numberOfAnalystOpinions", raw=True),
            "summary": (
                (ap.get("longBusinessSummary") or "")[:697].rsplit(" ", 1)[0] + "…"
                if len(ap.get("longBusinessSummary") or "") > 700
                else (ap.get("longBusinessSummary") or "")
            ),
        },
        "fundamentals": {
            "pe_trailing": _yv(sd, "trailingPE"),
            "pe_forward": _yv(sd, "forwardPE"),
            "pb_ratio": _yv(ks, "priceToBook"),
            "peg_ratio": _yv(ks, "pegRatio"),
            "roe": _yv(fd, "returnOnEquity"),
            "roa": _yv(fd, "returnOnAssets"),
            "eps_trailing": _yv(ks, "trailingEps"),
            "book_value": _yv(ks, "bookValue"),
            "div_yield": _yv(sd, "dividendYield"),
            "debt_to_equity": _yv(fd, "debtToEquity"),
            "current_ratio": _yv(fd, "currentRatio"),
            "total_cash": _yv(fd, "totalCash"),
            "total_debt": _yv(fd, "totalDebt"),
            "free_cashflow": _yv(fd, "freeCashflow"),
            "profit_margin": _yv(fd, "profitMargins"),
            "operating_margin": _yv(fd, "operatingMargins"),
            "revenue_growth": _yv(fd, "revenueGrowth"),
            "earnings_growth": _yv(fd, "earningsGrowth"),
        },
        "financials": {
            "yearly": yearly,
            "quarterly": quarterly,
        },
        "checklist": _build_valuation_checklist(fd, sd, ks, pr),
        "source": "query1.finance.yahoo.com (quoteSummary)",
        "disclaimer": "Educational screening data only from free Yahoo Finance feed — verify with NSE/BSE filings before investing.",
    }


async def _fetch_yahoo_fundamentals_raw(sym: str, timeout_sec: float) -> Dict[str, Any]:
    hdrs = {"User-Agent": "Mozilla/5.0"}

    async def _refresh_crumb() -> None:
        async with httpx.AsyncClient(headers=hdrs, timeout=timeout_sec, follow_redirects=True) as client:
            await client.get("https://fc.yahoo.com")
            cr = await client.get("https://query1.finance.yahoo.com/v1/test/getcrumb")
            crumb_txt = cr.text.strip()
            if cr.status_code != 200 or not crumb_txt or "<html" in crumb_txt.lower():
                raise RuntimeError(f"Yahoo crumb unavailable (HTTP {cr.status_code})")
            _yahoo_session["crumb"] = crumb_txt
            _yahoo_session["cookies"] = client.cookies
            _yahoo_session["ts"] = time.time()

    async with _yahoo_lock:
        if not _yahoo_session["crumb"] or (time.time() - _yahoo_session["ts"]) > 2400:
            await _refresh_crumb()

    for attempt in range(2):
        async with httpx.AsyncClient(
            headers=hdrs,
            cookies=_yahoo_session["cookies"],
            timeout=timeout_sec,
            follow_redirects=True,
        ) as client:
            resp = await client.get(
                f"https://query1.finance.yahoo.com/v10/finance/quoteSummary/{sym}",
                params={"modules": _FUND_MODULES, "crumb": _yahoo_session["crumb"]},
            )
        if resp.status_code == 401 and attempt == 0:
            async with _yahoo_lock:
                await _refresh_crumb()
            continue
        if resp.status_code == 404:
            raise HTTPException(status_code=404, detail=f"No Yahoo fundamentals found for {sym}")
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail=f"Yahoo fundamentals HTTP {resp.status_code}")
        results = (resp.json().get("quoteSummary") or {}).get("result") or []
        if not results:
            raise HTTPException(status_code=404, detail=f"Empty fundamentals result for {sym}")
        return _parse_quote_summary(sym, results[0])

    raise HTTPException(status_code=502, detail="Yahoo fundamentals auth refresh exhausted")


@router.get("/fundamentals")
async def proxy_fundamentals(symbol: str = Query(..., min_length=1, max_length=20)):
    sym = validate_symbol(symbol)
    settings = get_settings()
    key = f"fund:{sym}"
    cached, is_stale, age = proxy_cache.get(key, allow_stale=True)
    if cached is not None and not is_stale:
        return {**cached, "cached": True, "cache_age_sec": round(age, 1), "status": "live"}

    try:
        payload = await _fetch_yahoo_fundamentals_raw(sym, max(10.0, settings.http_timeout_sec))
        proxy_cache.set(key, payload, 1800)  # 30 min TTL
        return {**payload, "cached": False, "cache_age_sec": 0.0, "status": "live"}
    except HTTPException:
        raise
    except Exception as exc:
        err = redact_secrets(str(exc))[:160]
        if cached is not None:
            return {**cached, "cached": True, "stale": True, "cache_age_sec": round(age, 1), "status": "delayed", "error": err}
        raise HTTPException(status_code=502, detail=f"Fundamentals unavailable: {err}")

