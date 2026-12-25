# Gecko Trade — 24/7 Macro & Micro AI CE/PE Trading Engine

Gecko Trade is a live Python (**FastAPI + WebSocket**) autonomous paper-trading engine and dashboard that scores **Micro** structure, **Macro** country/index-specific news, and **What Lies Ahead** probability scenarios across Crypto, Indian F&O/Stocks, US Stocks, and Global indices.

> **Reality check:** Gecko Trade runs in **paper-trading mode** by default. No AI can predict markets with certainty—always validate over many trades and keep strict stop-losses.

---

## Quick Start (Zero API Keys Needed!)

```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Then open **http://localhost:8000** in your browser.

---

## What Gecko Trade Calculates Every Cycle
- **Micro:** EMA 9/21/50, VWAP, Bollinger Band width, RSI-14, MACD Histogram, ATR-14 volatility, auto Support/Resistance, multi-timeframe alignment, and live taker buy/sell order-flow ratio (on Binance pairs).
- **Macro:** Country & index-scoped live RSS news sentiment (`INDIA`, `US`, `CRYPTO`, `GLOBAL`) and macro regime (`RISK-ON BULL`, `RISK-OFF BEAR`, `RANGE / NEUTRAL`).
- **What Lies Ahead:** Volatility-adjusted **Bull Case / Base Case / Bear Case** probability & target projections, expected move range (`±ATR%`), key breakout trigger, and invalidation level.
- **24/7 Autonomous Risk Engine:** Auto-enters CE/PE setups, manages **Trailing Stop-Loss**, **early AI thesis reversal exits**, **loss cooldown cycles**, and a **Daily Max Loss kill-switch**.

---

## Free APIs You Can Use (No Card Needed for Most)

### Zero API Key Required (Built into Gecko Trade)
| Market / Data | Source | Cost |
|---|---|---|
| **Crypto 24/7 (BTC, ETH, SOL, etc.)** | **Binance Public REST / WebSocket** | Free, no key |
| **Indian/US Stocks, Indices & Gold** | **Yahoo Finance public chart API** | Free, unofficial |
| **Global & India Market News** | **Public RSS Feeds** (Economic Times, CoinDesk, Yahoo Finance) | Free, no key |

### Free API Key Apps (Optional Upgrades)
| Purpose | Provider | Free Tier |
|---|---|---|
| **AI Reasoning & News Scoring** | **Google AI Studio (Gemini API)** | Free tier available |
| **India F&O & Option Chain (Live NSE/BSE)** | **Angel One SmartAPI** | Free API access (with broker account) |
| **India F&O & Option Chain** | **Upstox Developer API** | Free API access (with broker account) |
| **India F&O & Option Chain** | **Fyers API** | Free API access (with broker account) |
| **India F&O & Orders** | **DhanHQ API** | Free data/trading tiers (with broker account) |
| **US Stocks & Crypto** | **Alpaca Markets** | Free paper-trading + market data |
| **Global Stocks & Fundamentals** | **Alpha Vantage / Finnhub / Twelve Data** | Free limited daily/minute quota |
| **News Headlines** | **NewsAPI / Marketaux / GNews** | Free dev tier |
| **Crypto Orderbook & Futures** | **Binance / Bybit / CoinGecko** | Free public endpoints |

*(Paid note: Zerodha **Kite Connect** is the most popular Indian broker API but charges a monthly fee for live API access.)*

---

## API Endpoints
- `GET /` — Serves the Gecko Trade dashboard
- `GET /api/health` — Engine status, cycle count, live RSS & Gemini flags
- `GET /api/state` — Full snapshot (active asset, scanner, wallet, journal)
- `GET /api/analyze/{asset_id}` — Micro + Macro + Forward Outlook for any symbol
- `POST /api/select` — Switch active symbol or timeframe
- `POST /api/config` — Update auto-decide, auto-rotate, risk limits
- `POST /api/trade` — Manual `CE`, `PE`, or `EXIT`
- `POST /api/news/inject` — Test a custom headline against the AI engine
- `WS /ws/live` — Real-time WebSocket stream every 2.5s
