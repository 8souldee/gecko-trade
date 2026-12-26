"""
Gecko Trade — Live Market Data Connector.
- Zero-key LIVE 24/7 Crypto data from Binance public REST API (klines + taker volume)
- Zero-key public Yahoo Finance chart feed for NSE Indices, US Stocks & Gold
- Automatic safe fallback to realistic synthetic candles if a host/exchange is unreachable
"""
from __future__ import annotations

import random
import time
from typing import Any, Dict, List

import httpx

ASSETS: List[Dict[str, Any]] = [
    {"id": "BTCUSDT", "name": "BTC / USDT", "cat": "Crypto", "country": "CRYPTO", "tags": ["CRYPTO", "BTC", "ETF", "US", "GLOBAL"], "source": "binance", "symbol": "BTCUSDT", "base": 98400.0, "vol": 210.0, "step": 500, "cur": "$", "dec": 1, "flowLbl": "L/S"},
    {"id": "ETHUSDT", "name": "ETH / USDT", "cat": "Crypto", "country": "CRYPTO", "tags": ["CRYPTO", "ETH", "ETF", "GLOBAL"], "source": "binance", "symbol": "ETHUSDT", "base": 3560.0, "vol": 14.0, "step": 25, "cur": "$", "dec": 2, "flowLbl": "L/S"},
    {"id": "SOLUSDT", "name": "SOL / USDT", "cat": "Crypto", "country": "CRYPTO", "tags": ["CRYPTO", "SOL", "GLOBAL"], "source": "binance", "symbol": "SOLUSDT", "base": 214.0, "vol": 1.6, "step": 2, "cur": "$", "dec": 2, "flowLbl": "L/S"},
    {"id": "NIFTY", "name": "NIFTY 50", "cat": "F&O", "country": "INDIA", "tags": ["INDIA", "NIFTY", "RBI", "FII", "GLOBAL"], "source": "yahoo", "symbol": "^NSEI", "base": 24480.0, "vol": 24.0, "step": 50, "cur": "₹", "dec": 2, "flowLbl": "PCR"},
    {"id": "BANKNIFTY", "name": "BANKNIFTY", "cat": "F&O", "country": "INDIA", "tags": ["INDIA", "BANK", "RBI", "FII", "GLOBAL"], "source": "yahoo", "symbol": "^NSEBANK", "base": 52340.0, "vol": 68.0, "step": 100, "cur": "₹", "dec": 2, "flowLbl": "PCR"},
    {"id": "RELIANCE", "name": "RELIANCE", "cat": "Stocks", "country": "INDIA", "tags": ["INDIA", "ENERGY", "NIFTY", "FII"], "source": "yahoo", "symbol": "RELIANCE.NS", "base": 1298.0, "vol": 3.5, "step": 10, "cur": "₹", "dec": 2, "flowLbl": "Deliv%"},
    {"id": "TCS", "name": "TCS", "cat": "Stocks", "country": "INDIA", "tags": ["INDIA", "IT", "US", "TECH"], "source": "yahoo", "symbol": "TCS.NS", "base": 4185.0, "vol": 10.0, "step": 20, "cur": "₹", "dec": 2, "flowLbl": "Deliv%"},
    {"id": "NVDA", "name": "NVDA", "cat": "Stocks", "country": "US", "tags": ["US", "TECH", "AI", "GLOBAL"], "source": "yahoo", "symbol": "NVDA", "base": 142.8, "vol": 0.72, "step": 1, "cur": "$", "dec": 2, "flowLbl": "C/P Vol"},
    {"id": "XAUUSD", "name": "GOLD (XAU)", "cat": "Global", "country": "GLOBAL", "tags": ["GLOBAL", "GOLD", "US", "GEO", "ENERGY"], "source": "yahoo", "symbol": "GC=F", "base": 2648.0, "vol": 5.2, "step": 10, "cur": "$", "dec": 2, "flowLbl": "COT"},
    {"id": "US500", "name": "S&P 500", "cat": "Global", "country": "US", "tags": ["US", "GLOBAL", "TECH", "FED"], "source": "yahoo", "symbol": "^GSPC", "base": 6042.0, "vol": 9.5, "step": 25, "cur": "$", "dec": 2, "flowLbl": "VIX Flow"},
]

ASSET_MAP = {a["id"]: a for a in ASSETS}


def make_synthetic_candles(asset: Dict[str, Any], count: int = 70) -> List[Dict[str, Any]]:
    candles: List[Dict[str, Any]] = []
    price = asset["base"]
    now_ms = int(time.time() * 1000)
    for i in range(count - 1, -1, -1):
        drift = (random.random() - 0.49) * asset["vol"]
        o = price
        c = max(asset["vol"] * 2, o + drift)
        h = max(o, c) + random.random() * asset["vol"] * 0.45
        l = max(asset["vol"], min(o, c) - random.random() * asset["vol"] * 0.45)
        v = 180.0 + random.random() * 820.0
        candles.append({
            "t": now_ms - i * 60000,
            "o": round(o, asset["dec"]),
            "h": round(h, asset["dec"]),
            "l": round(l, asset["dec"]),
            "c": round(c, asset["dec"]),
            "v": round(v, 2),
            "tbv": None,
        })
        price = c
    return candles


async def fetch_binance_klines(symbol: str, interval: str = "1m", limit: int = 70) -> List[Dict[str, Any]]:
    # Primary: data-api.binance.vision (public market data mirror; avoids HTTP 451 geo-blocks on cloud hosts)
    url = "https://data-api.binance.vision/api/v3/klines"
    async with httpx.AsyncClient(timeout=6.0) as client:
        r = await client.get(url, params={"symbol": symbol, "interval": interval, "limit": limit})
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
                "tbv": float(row[9]),  # taker buy base asset volume (real order flow!)
            }
            for row in rows
        ]


async def fetch_yahoo_klines(symbol: str, interval: str = "5m", rng: str = "1d") -> List[Dict[str, Any]]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    headers = {"User-Agent": "Mozilla/5.0 GeckoTrade/9.3"}
    async with httpx.AsyncClient(timeout=6.0, headers=headers) as client:
        r = await client.get(url, params={"interval": interval, "range": rng})
        r.raise_for_status()
        data = r.json()["chart"]["result"][0]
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
                "v": float(v or 100.0),
                "tbv": None,
            })
        return out[-70:]


class MarketDataStore:
    def __init__(self) -> None:
        self.candles: Dict[str, List[Dict[str, Any]]] = {}
        self.feed_mode: Dict[str, str] = {}
        self.last_error: Dict[str, str | None] = {}
        self.last_ok_ts: Dict[str, float] = {}
        self.flow_ratio: Dict[str, float] = {}
        self.bias: Dict[str, float] = {}
        for a in ASSETS:
            self.candles[a["id"]] = []
            self.feed_mode[a["id"]] = "offline"
            self.last_error[a["id"]] = "Waiting for first live fetch"
            self.last_ok_ts[a["id"]] = 0.0
            self.flow_ratio[a["id"]] = 1.0
            self.bias[a["id"]] = 0.0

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
                    return
                raise ValueError(f"Insufficient Yahoo candles returned ({len(rows)})")
        except Exception as e:
            self.last_error[asset_id] = str(e)[:180]
            # Never fabricate synthetic candles! Mark delayed if real cache exists, else offline.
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
