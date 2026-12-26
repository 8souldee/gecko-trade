"""
Gecko Trade — FastAPI + WebSocket 24/7 Live Backend.
Run:
    uvicorn main:app --host 0.0.0.0 --port 8000 --reload
"""
from __future__ import annotations

import asyncio
import csv
import io
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from ai_analyst import generate_ai_brief
from backtester import run_backtest
from engine import GeckoEngine
from ipo_stocks import MAINBOARD_IPOS, analyze_custom_ipo, list_stock_profiles
from market_data import ASSET_MAP
from security import SecurityMiddleware, get_allowed_origins, is_production, validate_symbol

engine = GeckoEngine()
clients: List[WebSocket] = []
engine_task: Optional[asyncio.Task] = None


async def broadcast(payload: Dict[str, Any]) -> None:
    dead: List[WebSocket] = []
    for ws in list(clients):
        try:
            await ws.send_json(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        if ws in clients:
            clients.remove(ws)


async def engine_loop() -> None:
    while True:
        try:
            payload = await engine.step()
            await broadcast(payload)
        except Exception as e:
            engine.log("SYS", f"Engine cycle warning: {e}")
        await asyncio.sleep(2.5)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global engine_task
    engine_task = asyncio.create_task(engine_loop())
    try:
        yield
    finally:
        if engine_task:
            engine_task.cancel()


_prod = is_production()
app = FastAPI(
    title="Gecko Trade API",
    version="9.3.0-p1",
    lifespan=lifespan,
    docs_url=None if _prod else "/docs",
    redoc_url=None if _prod else "/redoc",
    openapi_url=None if _prod else "/openapi.json",
)

app.add_middleware(SecurityMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_origins(),
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key", "Authorization"],
)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
FRONTEND_INDEX = FRONTEND_DIR / "index.html"


@app.get("/")
async def serve_dashboard():
    if FRONTEND_INDEX.exists():
        return FileResponse(FRONTEND_INDEX)
    return {"name": "Gecko Trade API", "status": "running", "docs": "/docs"}


@app.get("/manifest.json")
async def serve_manifest():
    return FileResponse(FRONTEND_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/sw.js")
async def serve_sw():
    return FileResponse(FRONTEND_DIR / "sw.js", media_type="application/javascript")


@app.get("/icon.svg")
async def serve_icon():
    return FileResponse(FRONTEND_DIR / "icon.svg", media_type="image/svg+xml")


@app.get("/api/ipos")
async def get_ipos():
    return {"ipos": MAINBOARD_IPOS}


class IpoReq(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


@app.post("/api/ipo/analyze")
async def ipo_analyze(req: IpoReq):
    cleaned = req.name.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="IPO name required")
    return await analyze_custom_ipo(cleaned)


@app.get("/api/stocks")
async def get_stocks():
    live_map = {}
    for row in engine.scanner_snapshot():
        live_map[row["id"]] = row
    return {"stocks": list_stock_profiles(live_map)}


GLOBAL_INDICES = [
    {"id": "NIFTY", "name": "NIFTY 50", "yahoo": "^NSEI", "region": "India", "currency": "INR", "ref_close": 25280.40, "chg_pct": -0.96},
    {"id": "BANKNIFTY", "name": "BANK NIFTY", "yahoo": "^NSEBANK", "region": "India", "currency": "INR", "ref_close": 62977.10, "chg_pct": -0.02},
    {"id": "SENSEX", "name": "BSE SENSEX", "yahoo": "^BSESN", "region": "India", "currency": "INR", "ref_close": 82141.19, "chg_pct": -0.99},
    {"id": "INDIAVIX", "name": "India VIX", "yahoo": "^INDIAVIX", "region": "India", "currency": "", "ref_close": 12.66, "chg_pct": -3.19},
    {"id": "SPX", "name": "S&P 500", "yahoo": "^GSPC", "region": "US", "currency": "USD", "ref_close": 7430.93, "chg_pct": 0.71},
    {"id": "IXIC", "name": "NASDAQ", "yahoo": "^IXIC", "region": "US", "currency": "USD", "ref_close": 25187.15, "chg_pct": 0.63},
    {"id": "DJI", "name": "Dow Jones", "yahoo": "^DJI", "region": "US", "currency": "USD", "ref_close": 50539.15, "chg_pct": 0.86},
    {"id": "FTSE", "name": "FTSE 100", "yahoo": "^FTSE", "region": "UK", "currency": "GBP", "ref_close": 10938.00, "chg_pct": 0.28},
    {"id": "DAX", "name": "DAX 40", "yahoo": "^GDAXI", "region": "Germany", "currency": "EUR", "ref_close": 26305.62, "chg_pct": 1.41},
    {"id": "N225", "name": "Nikkei 225", "yahoo": "^N225", "region": "Japan", "currency": "JPY", "ref_close": 60245.04, "chg_pct": -0.61},
    {"id": "HSI", "name": "Hang Seng", "yahoo": "^HSI", "region": "Hong Kong", "currency": "HKD", "ref_close": 22697.41, "chg_pct": 0.46},
]


@app.get("/api/global-indices")
async def get_global_indices():
    return {
        "as_of": "2026-12-24",
        "status": "reference_fallback",
        "note": "Hardcoded Dec 24, 2026 close reference — live server-side index polling arrives in Phase 2.",
        "indices": GLOBAL_INDICES,
    }


@app.get("/api/health")
async def health():
    return {
        "name": "Gecko Trade",
        "version": "9.3.0-p1",
        "status": "ok",
        "cycle": engine.cycle_count,
        "phase": engine.phase,
        "live_rss_ok": engine.news.live_rss_ok,
        "news_error": engine.news.last_error,
        "news_sources": engine.news.source_status,
        "feeds": engine.market.status_snapshot(),
        "gemini_enabled": engine.news.gemini_enabled,
        "angel_configured": engine.angel.configured,
    }


@app.get("/api/state")
async def get_state():
    return engine.build_payload()


@app.get("/api/analyze/{asset_id}")
async def analyze(asset_id: str):
    aid = validate_symbol(asset_id)
    if aid not in ASSET_MAP:
        raise HTTPException(status_code=404, detail="Unknown asset id")
    return engine.analyze_asset(aid)


class SelectReq(BaseModel):
    asset_id: str = Field(..., min_length=1, max_length=20)
    timeframe: Optional[str] = Field(default=None, max_length=8)


@app.post("/api/select")
async def select_asset(req: SelectReq):
    aid = validate_symbol(req.asset_id)
    if aid not in ASSET_MAP:
        raise HTTPException(status_code=404, detail="Unknown asset id")
    engine.selected_asset_id = aid
    if req.timeframe in ("1m", "5m", "15m", "1h"):
        engine.timeframe = req.timeframe
    return engine.build_payload()


class ConfigReq(BaseModel):
    auto_decide: Optional[bool] = None
    auto_rotate: Optional[bool] = None
    min_confidence: Optional[int] = Field(default=None, ge=50, le=95)
    position_size_pct: Optional[int] = Field(default=None, ge=1, le=50)
    max_daily_loss: Optional[float] = Field(default=None, ge=100, le=10_000_000)
    cooldown_cycles: Optional[int] = Field(default=None, ge=0, le=200)
    trailing_sl: Optional[bool] = None
    reversal_exit: Optional[bool] = None


@app.get("/api/brokers/status")
async def brokers_status():
    return {
        "angel_one": engine.angel.status(),
        "database": engine.db.stats(),
    }


@app.get("/api/angel/quotes")
async def angel_quotes():
    return engine.angel.fetch_live_quotes()


@app.post("/api/angel/reconnect")
async def angel_reconnect():
    ok = engine.angel.connect(force=True)
    return {"ok": ok, "status": engine.angel.status()}


@app.post("/api/config")
async def update_config(req: ConfigReq):
    for k, v in req.model_dump(exclude_none=True).items():
        engine.config[k] = v
    engine.db.save_kv("config", engine.config)
    return {"config": engine.config}


class TradeReq(BaseModel):
    action: str = Field(..., min_length=2, max_length=10)  # "CE", "PE", or "EXIT"
    asset_id: Optional[str] = Field(default=None, max_length=20)


@app.post("/api/trade")
async def manual_trade(req: TradeReq):
    act = req.action.strip().upper()
    if act == "EXIT":
        engine.exit_position("Manual")
    elif act in ("CE", "PE"):
        aid = validate_symbol(req.asset_id or engine.selected_asset_id)
        if aid not in ASSET_MAP:
            raise HTTPException(status_code=404, detail="Unknown asset id")
        engine.enter_position(aid, act, source="Manual")
    else:
        raise HTTPException(status_code=400, detail="action must be CE, PE, or EXIT")
    return engine.build_payload()


class NewsReq(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)


@app.post("/api/news/inject")
async def inject_news(req: NewsReq):
    cleaned = req.text.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Headline text required")
    asset = ASSET_MAP[engine.selected_asset_id]
    entry = engine.news.inject_custom(cleaned, asset["tags"])
    engine.market.bias[asset["id"]] += entry["score"] * 0.45
    engine.log("NEWS", f"[CUSTOM] {entry['text']} ({entry['score']:+.2f})")
    return {"injected": entry, "state": engine.build_payload()}


@app.post("/api/reset")
async def reset_account():
    engine.reset_account()
    return engine.build_payload()


@app.post("/api/backtest/{asset_id}")
async def backtest_asset(asset_id: str):
    aid = validate_symbol(asset_id)
    if aid not in ASSET_MAP:
        raise HTTPException(status_code=404, detail="Unknown asset id")
    asset = ASSET_MAP[aid]
    macro = engine.news.compute_macro_score(asset)
    return run_backtest(
        candles=engine.market.candles[aid],
        asset=asset,
        macro_score=macro["score"],
        min_confidence=max(58, int(engine.config["min_confidence"]) - 3),
    )


@app.post("/api/ai/brief")
async def ai_brief():
    analysis = engine.analyze_asset(engine.selected_asset_id)
    return await generate_ai_brief(analysis)


@app.get("/api/trades/export")
async def export_trades_csv():
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Time", "Asset", "Contract", "Reason", "PnL_INR"])
    for t in engine.closed_trades:
        writer.writerow([t["time"], t["asset"], t["contract"], t["reason"], t["pnl"]])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=gecko-trade-log.csv"},
    )


@app.websocket("/ws/live")
async def ws_live(websocket: WebSocket):
    await websocket.accept()
    clients.append(websocket)
    try:
        await websocket.send_json(engine.build_payload())
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        if websocket in clients:
            clients.remove(websocket)
    except Exception:
        if websocket in clients:
            clients.remove(websocket)
