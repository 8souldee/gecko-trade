"""
Gecko Trade — Live Market Data Connector (zero synthetic candles).
- Zero-key LIVE 24/7 Crypto data from Binance Vision mirror (data-api.binance.vision)
- Zero-key public Yahoo Finance chart feed for NSE Indices, US Stocks & Gold
- Uses core HTTP retries, host allowlisting, and optional SQLite candle caching
- Never invents fake candles; falls back to cached real bars marked "delayed" or "offline"
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from core.config import get_settings
from core.http_client import fetch_with_retry
from core.logging_setup import redact_secrets

ASSETS: List[Dict[str, Any]] = [
    {"id": "BTCUSDT", "name": "BTC / USDT", "cat": "Crypto", "country": "CRYPTO", "tags": ["CRYPTO", "BTC", "ETF", "US", "GLOBAL"], "source": "binance", "symbol": "BTCUSDT", "step": 500, "cur": "$", "dec": 1, "flowLbl": "L/S"},
    {"id": "ETHUSDT", "name": "ETH / USDT", "cat": "Crypto", "country": "CRYPTO", "tags": ["CRYPTO", "ETH", "ETF", "GLOBAL"], "source": "binance", "symbol": "ETHUSDT", "step": 25, "cur": "$", "dec": 2, "flowLbl": "L/S"},
    {"id": "SOLUSDT", "name": "SOL / USDT", "cat": "Crypto", "country": "CRYPTO", "tags": ["CRYPTO", "SOL", "GLOBAL"], "source": "binance", "symbol": "SOLUSDT", "step": 2, "cur": "$", "dec": 2, "flowLbl": "L/S"},
    {"id": "NIFTY", "name": "NIFTY 50", "cat": "F&O", "country": "INDIA", "tags": ["INDIA", "NIFTY", "RBI", "FII", "GLOBAL"], "source": "yahoo", "symbol": "^NSEI", "step": 50, "cur": "₹", "dec": 2, "flowLbl": "PCR"},
    {"id": "BANKNIFTY", "name": "BANKNIFTY", "cat": "F&O", "country": "INDIA", "tags": ["INDIA", "BANK", "RBI", "FII", "GLOBAL"], "source": "yahoo", "symbol": "^NSEBANK", "step": 100, "cur": "₹", "dec": 2, "flowLbl": "PCR"},
    {"id": "RELIANCE", "name": "RELIANCE", "cat": "Stocks", "country": "INDIA", "tags": ["INDIA", "ENERGY", "NIFTY", "FII"], "source": "yahoo", "symbol": "RELIANCE.NS", "step": 10, "cur": "₹", "dec": 2, "flowLbl": "Deliv%"},
    {"id": "TCS", "name": "TCS", "cat": "Stocks", "country": "INDIA", "tags": ["INDIA", "IT", "US", "TECH"], "source": "yahoo", "symbol": "TCS.NS", "step": 20, "cur": "₹", "dec": 2, "flowLbl": "Deliv%"},
    {"id": "NVDA", "name": "NVDA", "cat": "Stocks", "country": "US", "tags": ["US", "TECH", "AI", "GLOBAL"], "source": "yahoo", "symbol": "NVDA", "step": 1, "cur": "$", "dec": 2, "flowLbl": "C/P Vol"},
    {"id": "XAUUSD", "name": "GOLD (XAU)", "cat": "Global", "country": "GLOBAL", "tags": ["GLOBAL", "GOLD", "US", "GEO", "ENERGY"], "source": "yahoo", "symbol": "GC=F", "step": 10, "cur": "$", "dec": 2, "flowLbl": "COT"},
    {"id": "US500", "name": "S&P 500", "cat": "Global", "country": "US", "tags": ["US", "GLOBAL", "TECH", "FED"], "source": "yahoo", "symbol": "^GSPC", "step": 25, "cur": "$", "dec": 2, "flowLbl": "VIX Flow"},
]

ASSET_MAP = {a["id"]: a for a in ASSETS}


async def fetch_binance_klines(symbol: str, interval: str = "1m", limit: int = 70) -> List[Dict[str, Any]]:
    settings = get_settings()
    url = "https://data-api.binance.vision/api/v3/klines"
    r = await fetch_with_retry(
        "GET",
        url,
        params={"symbol": symbol, "interval": interval, "limit": limit},
        timeout_sec=settings.http_timeout_sec,
        max_retries=settings.http_max_retries,
    )
    r.raise_for_status()
    rows = r.json()
    return [
        {
            "t": int(row[0]),
            "o": float(row[1]),
            "h": float(row[2]),
            "l": float(row[3]),
            "c": float(row[4]),
            "v": float(row[5]),
            "tbv": float(row[9]),  # taker buy base asset volume (real order flow)
        }
        for row in rows
    ]


async def fetch_yahoo_klines(symbol: str, interval: str = "5m", rng: str = "5d") -> List[Dict[str, Any]]:
    settings = get_settings()
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    r = await fetch_with_retry(
        "GET",
        url,
        params={"interval": interval, "range": rng},
        timeout_sec=settings.http_timeout_sec,
        max_retries=settings.http_max_retries,
    )
    r.raise_for_status()
    results = r.json().get("chart", {}).get("result") or []
    if not results:
        return []
    data = results[0]
    ts = data.get("timestamp") or []
    q = data["indicators"]["quote"][0]
    out: List[Dict[str, Any]] = []
    for i in range(len(ts)):
        o, h, l, c, v = q["open"][i], q["high"][i], q["low"][i], q["close"][i], q["volume"][i]
        if None in (o, h, l, c):
            continue
        out.append({
            "t": int(ts[i]) * 1000,
            "o": float(o),
            "h": float(h),
            "l": float(l),
            "c": float(c),
            "v": float(v or 0.0),
            "tbv": None,
        })
    return out[-70:]


class MarketDataStore:
    def __init__(self, db: Any = None) -> None:
        self.db = db
        self.candles: Dict[str, List[Dict[str, Any]]] = {}
        self.feed_mode: Dict[str, str] = {}
        self.last_error: Dict[str, str | None] = {}
        self.last_ok_ts: Dict[str, float] = {}
        self.flow_ratio: Dict[str, float] = {}
        self.bias: Dict[str, float] = {}
        for a in ASSETS:
            aid = a["id"]
            cached = self.db.load_candles_cache(aid, "1m", limit=70) if self.db else []
            self.candles[aid] = cached
            self.feed_mode[aid] = "delayed" if cached else "offline"
            self.last_error[aid] = "Loaded cached real bars — waiting for live refresh" if cached else "Waiting for first live fetch"
            self.last_ok_ts[aid] = 0.0
            self.flow_ratio[aid] = 1.0
            self.bias[aid] = 0.0

    async def refresh_asset(self, asset_id: str, interval: str = "1m") -> None:
        asset = ASSET_MAP[asset_id]
        try:
            if asset["source"] == "binance":
                rows = await fetch_binance_klines(asset["symbol"], interval=interval, limit=70)
                if len(rows) >= 20:
                    self.candles[asset_id] = rows
                    self.feed_mode[asset_id] = "live-binance-vision"
                    self.last_error[asset_id] = None
                    self.last_ok_ts[asset_id] = time.time()
                    tb = sum(x.get("tbv") or 0.0 for x in rows[-10:])
                    tv = sum(x["v"] for x in rows[-10:]) or 1.0
                    ratio = tb / max(tv - tb, 1e-6)
                    self.flow_ratio[asset_id] = max(0.55, min(1.65, ratio))
                    if self.db:
                        self.db.save_candles_cache(asset_id, interval, rows, "live-binance-vision")
                    return
                raise ValueError(f"Insufficient Binance klines returned ({len(rows)})")
            elif asset["source"] == "yahoo":
                yi = "5m" if interval in ("1m", "5m") else interval
                rows = await fetch_yahoo_klines(asset["symbol"], interval=yi, rng="5d")
                if len(rows) >= 20:
                    self.candles[asset_id] = rows
                    self.feed_mode[asset_id] = "live-yahoo"
                    self.last_error[asset_id] = None
                    self.last_ok_ts[asset_id] = time.time()
                    if self.db:
                        self.db.save_candles_cache(asset_id, interval, rows, "live-yahoo")
                    return
                raise ValueError(f"Insufficient Yahoo candles returned ({len(rows)})")
        except Exception as e:
            self.last_error[asset_id] = redact_secrets(str(e))[:180]
            if self.candles[asset_id]:
                self.feed_mode[asset_id] = "delayed"
            else:
                self.feed_mode[asset_id] = "offline"

    def status_snapshot(self) -> Dict[str, Any]:
        return {
            aid: {
                "mode": self.feed_mode[aid],
                "bars": len(self.candles[aid]),
                "last_ok_ts": self.last_ok_ts[aid],
                "last_error": self.last_error[aid],
            }
            for aid in self.feed_mode
        }
