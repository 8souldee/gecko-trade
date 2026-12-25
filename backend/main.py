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
from pydantic import BaseModel

from ai_analyst import generate_ai_brief
from backtester import run_backtest
from engine import GeckoEngine
from ipo_stocks import MAINBOARD_IPOS, analyze_custom_ipo, list_stock_profiles
from market_data import ASSET_MAP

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


app = FastAPI(title="Gecko Trade API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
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
    name: str


@app.post("/api/ipo/analyze")
async def ipo_analyze(req: IpoReq):
    if not req.name.strip():
        raise HTTPException(status_code=400, detail="IPO name required")
    return await analyze_custom_ipo(req.name)


@app.get("/api/stocks")
async def get_stocks():
    live_map = {}
    for row in engine.scanner_snapshot():
        live_map[row["id"]] = row
    return {"stocks": list_stock_profiles(live_map)}


@app.get("/api/health")
async def health():
    return {
        "name": "Gecko Trade",
        "status": "ok",
        "cycle": engine.cycle_count,
        "phase": engine.phase,
        "live_rss_ok": engine.news.live_rss_ok,
        "gemini_enabled": engine.news.gemini_enabled,
    }


@app.get("/api/state")
async def get_state():
    return engine.build_payload()


@app.get("/api/analyze/{asset_id}")
async def analyze(asset_id: str):
    aid = asset_id.upper()
    if aid not in ASSET_MAP:
        raise HTTPException(status_code=404, detail="Unknown asset id")
    return engine.analyze_asset(aid)


class SelectReq(BaseModel):
    asset_id: str
    timeframe: Optional[str] = None


@app.post("/api/select")
async def select_asset(req: SelectReq):
    aid = req.asset_id.upper()
    if aid not in ASSET_MAP:
        raise HTTPException(status_code=404, detail="Unknown asset id")
    engine.selected_asset_id = aid
    if req.timeframe in ("1m", "5m", "15m", "1h"):
        engine.timeframe = req.timeframe
    return engine.build_payload()


class ConfigReq(BaseModel):
    auto_decide: Optional[bool] = None
    auto_rotate: Optional[bool] = None
    min_confidence: Optional[int] = None
    position_size_pct: Optional[int] = None
    max_daily_loss: Optional[float] = None
    cooldown_cycles: Optional[int] = None
    trailing_sl: Optional[bool] = None
    reversal_exit: Optional[bool] = None


@app.get("/api/brokers/status")
async def brokers_status():
    return {
        "angel_one": engine.angel.status(),
        "database": engine.db.stats(),
    }


@app.post("/api/config")
async def update_config(req: ConfigReq):
    for k, v in req.model_dump(exclude_none=True).items():
        engine.config[k] = v
    engine.db.save_kv("config", engine.config)
    return {"config": engine.config}


class TradeReq(BaseModel):
    action: str  # "CE", "PE", or "EXIT"
    asset_id: Optional[str] = None


@app.post("/api/trade")
async def manual_trade(req: TradeReq):
    act = req.action.upper()
    if act == "EXIT":
        engine.exit_position("Manual")
    elif act in ("CE", "PE"):
        aid = (req.asset_id or engine.selected_asset_id).upper()
        if aid not in ASSET_MAP:
            raise HTTPException(status_code=404, detail="Unknown asset id")
        engine.enter_position(aid, act, source="Manual")
    else:
        raise HTTPException(status_code=400, detail="action must be CE, PE, or EXIT")
    return engine.build_payload()


class NewsReq(BaseModel):
    text: str


@app.post("/api/news/inject")
async def inject_news(req: NewsReq):
    if not req.text.strip():
        raise HTTPException(status_code=400, detail="Headline text required")
    asset = ASSET_MAP[engine.selected_asset_id]
    entry = engine.news.inject_custom(req.text, asset["tags"])
    engine.market.bias[asset["id"]] += entry["score"] * 0.45
    engine.log("NEWS", f"[CUSTOM] {entry['text']} ({entry['score']:+.2f})")
    return {"injected": entry, "state": engine.build_payload()}


@app.post("/api/reset")
async def reset_account():
    engine.reset_account()
    return engine.build_payload()


@app.post("/api/backtest/{asset_id}")
async def backtest_asset(asset_id: str):
    aid = asset_id.upper()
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
