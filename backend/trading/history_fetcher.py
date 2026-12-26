"""
Gecko Trade — Deep Free Historical Candle Fetcher (Phase 4).
Fetches much more than 1 month where free APIs allow (zero synthetic data):
- Yahoo Finance: 15m -> 60d (~1,500 bars), 1h -> 730d (~5,000 bars = 2 years), 1d -> 5y (~1,235 bars)
- Binance Vision (data-api.binance.vision): paginated backwards via endTime (up to 3,000+ bars)
"""
from __future__ import annotations

from typing import Any, Dict, List

from core.cache import TTLCache
from core.config import get_settings
from core.http_client import fetch_with_retry

history_cache = TTLCache(max_items=64)

YAHOO_RANGE_DEFAULTS = {
    "5m": "60d",
    "15m": "60d",
    "30m": "60d",
    "1h": "730d",
    "60m": "730d",
    "1d": "5y",
}


def _dedupe_sort(bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_ts = {int(b["t"]): b for b in bars}
    return [by_ts[t] for t in sorted(by_ts.keys())]


async def fetch_deep_history(
    asset: Dict[str, Any],
    interval: str = "1h",
    *,
    binance_pages: int = 3,
    yahoo_range: str | None = None,
) -> Dict[str, Any]:
    settings = get_settings()
    iv = interval.strip().lower()
    if iv not in ("5m", "15m", "30m", "1h", "60m", "1d"):
        iv = "1h"
    rng = yahoo_range or YAHOO_RANGE_DEFAULTS.get(iv, "730d")
    cache_key = f"deep:{asset['id']}:{iv}:{rng}:{binance_pages}"
    cached, is_stale, age = history_cache.get(cache_key, allow_stale=True)
    if cached is not None and not is_stale:
        return {**cached, "cached": True, "cache_age_sec": round(age, 1)}

    try:
        if asset["source"] == "binance":
            bi = "1h" if iv == "60m" else iv
            url = "https://data-api.binance.vision/api/v3/klines"
            end_time = None
            all_bars: List[Dict[str, Any]] = []
            for _ in range(max(1, min(5, binance_pages))):
                params: Dict[str, Any] = {"symbol": asset["symbol"], "interval": bi, "limit": 1000}
                if end_time is not None:
                    params["endTime"] = end_time
                r = await fetch_with_retry("GET", url, params=params, timeout_sec=settings.http_timeout_sec, max_retries=settings.http_max_retries)
                r.raise_for_status()
                rows = r.json()
                if not rows:
                    break
                page = [
                    {
                        "t": int(x[0]), "o": float(x[1]), "h": float(x[2]),
                        "l": float(x[3]), "c": float(x[4]), "v": float(x[5]), "tbv": float(x[9]),
                    }
                    for x in rows
                ]
                all_bars.extend(page)
                earliest = int(rows[0][0])
                if len(rows) < 1000:
                    break
                end_time = earliest - 1
            bars = _dedupe_sort(all_bars)
            span_days = round((bars[-1]["t"] - bars[0]["t"]) / 86_400_000.0, 1) if len(bars) >= 2 else 0.0
            payload = {"source": "data-api.binance.vision", "interval": bi, "range": f"{span_days}d", "bars": bars, "count": len(bars)}
        else:
            yi = "1h" if iv == "60m" else iv
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{asset['symbol']}"
            r = await fetch_with_retry("GET", url, params={"interval": yi, "range": rng}, timeout_sec=max(10.0, settings.http_timeout_sec), max_retries=settings.http_max_retries)
            r.raise_for_status()
            res = (r.json().get("chart", {}).get("result") or [])[0]
            ts = res.get("timestamp") or []
            q = res["indicators"]["quote"][0]
            raw_bars: List[Dict[str, Any]] = []
            for i in range(len(ts)):
                o, h, l, c, v = q["open"][i], q["high"][i], q["low"][i], q["close"][i], q["volume"][i]
                if None in (o, h, l, c):
                    continue
                raw_bars.append({
                    "t": int(ts[i]) * 1000, "o": float(o), "h": float(h),
                    "l": float(l), "c": float(c), "v": float(v or 0.0), "tbv": None,
                })
            bars = _dedupe_sort(raw_bars)
            span_days = round((bars[-1]["t"] - bars[0]["t"]) / 86_400_000.0, 1) if len(bars) >= 2 else 0.0
            payload = {"source": "query1.finance.yahoo.com", "interval": yi, "range": f"{rng} ({span_days}d)", "bars": bars, "count": len(bars)}
        if bars:
            history_cache.set(cache_key, payload, ttl_sec=600)
        return {**payload, "cached": False, "cache_age_sec": 0.0}
    except Exception as exc:
        if cached is not None:
            return {**cached, "cached": True, "stale": True, "cache_age_sec": round(age, 1), "error": str(exc)[:160]}
        raise
