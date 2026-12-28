"""
Gecko Trade — FastAPI + WebSocket 24/7 Live Backend (Phase 2).
Run locally:
    uvicorn main:app --host 0.0.0.0 --port 8000 --reload
"""
from __future__ import annotations

import asyncio
import csv
import io
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel, Field

from ai_analyst import generate_ai_brief
from backtester import run_backtest
from core.config import get_settings
from core.http_client import metrics as http_metrics
from core.logging_setup import redact_secrets, setup_logging
from engine import GeckoEngine
from health_page import render_health_html
from ipo_stocks import GMP_DISCLAIMER, MAINBOARD_IPOS, SNAPSHOT_DATE, analyze_custom_ipo, fetch_ipo_news, list_stock_profiles
from market_data import ASSET_MAP
from proxy_routes import fetch_global_indices_live, proxy_cache, router as proxy_router
from security import (
    SecurityMiddleware,
    get_allowed_origins,
    is_production,
    validate_symbol,
    verify_ws_auth,
)

settings = get_settings()
logger = setup_logging(settings.log_level)
STARTED_AT = time.time()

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
            msg = redact_secrets(str(e))
            logger.warning("Engine cycle warning: %s", msg)
            engine.log("SYS", f"Engine cycle warning: {msg}")
        await asyncio.sleep(2.5)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global engine_task
    logger.info("Gecko Trade API v%s starting (env=%s)", settings.version, settings.env)
    engine_task = asyncio.create_task(engine_loop())
    try:
        yield
    finally:
        if engine_task:
            engine_task.cancel()
        engine.mark_clean_shutdown()


_prod = is_production()
app = FastAPI(
    title="Gecko Trade API",
    version=settings.version,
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
app.include_router(proxy_router)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
FRONTEND_INDEX = FRONTEND_DIR / "index.html"


def _health_snapshot() -> Dict[str, Any]:
    cfg = get_settings()
    return {
        "name": "Gecko Trade",
        "version": cfg.version,
        "status": "ok",
        "uptime_sec": int(max(0.0, time.time() - STARTED_AT)),
        "cycle": engine.cycle_count,
        "phase": engine.phase,
        "config": cfg.public_summary(),
        "database": engine.db.stats(),
        "cache": proxy_cache.stats(),
        "http_metrics": http_metrics.snapshot(),
        "live_rss_ok": engine.news.live_rss_ok,
        "news_error": engine.news.last_error,
        "news_sources": engine.news.source_status,
        "feeds": engine.market.status_snapshot(),
        "gemini_enabled": bool(cfg.gemini_api_key),
        "angel_configured": engine.angel.configured,
        "angel": engine.angel.status(),
        "hive_weights": engine.hive_weights.summary(),
        "engine_24h": engine.engine_status(),
    }


@app.get("/")
@app.get("/app")
async def serve_dashboard():
    if FRONTEND_INDEX.exists():
        return FileResponse(FRONTEND_INDEX)
    return {"name": "Gecko Trade API", "version": settings.version, "status": "running", "health": "/health"}


@app.get("/health", response_class=HTMLResponse)
async def health_html():
    return HTMLResponse(content=render_health_html(_health_snapshot()))


@app.get("/manifest.json")
async def serve_manifest():
    return FileResponse(FRONTEND_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/sw.js")
async def serve_sw():
    return FileResponse(FRONTEND_DIR / "sw.js", media_type="application/javascript")


@app.get("/icon.svg")
async def serve_icon():
    return FileResponse(FRONTEND_DIR / "icon.svg", media_type="image/svg+xml")


@app.get("/nse_master.js")
async def serve_nse_master():
    p = FRONTEND_DIR / "nse_master.js"
    if not p.exists():
        raise HTTPException(status_code=404, detail="nse_master.js missing")
    return FileResponse(p, media_type="application/javascript")


@app.get("/bse_master.js")
async def serve_bse_master():
    p = FRONTEND_DIR / "bse_master.js"
    if not p.exists():
        raise HTTPException(status_code=404, detail="bse_master.js missing")
    return FileResponse(p, media_type="application/javascript")


@app.get("/gecko_logo.png")
async def serve_gecko_logo():
    p = FRONTEND_DIR / "gecko_logo.png"
    if not p.exists():
        raise HTTPException(status_code=404, detail="gecko_logo.png missing")
    return FileResponse(p, media_type="image/png")


@app.get("/styles.css")
async def serve_styles_css():
    p = FRONTEND_DIR / "styles.css"
    if not p.exists():
        raise HTTPException(status_code=404, detail="styles.css missing")
    return FileResponse(p, media_type="text/css")


@app.get("/app.js")
async def serve_app_js():
    p = FRONTEND_DIR / "app.js"
    if not p.exists():
        raise HTTPException(status_code=404, detail="app.js missing")
    return FileResponse(p, media_type="application/javascript")


@app.get("/icon-192.png")
async def serve_icon_192():
    p = FRONTEND_DIR / "icon-192.png"
    if not p.exists():
        raise HTTPException(status_code=404, detail="icon-192.png missing")
    return FileResponse(p, media_type="image/png")


@app.get("/icon-512.png")
async def serve_icon_512():
    p = FRONTEND_DIR / "icon-512.png"
    if not p.exists():
        raise HTTPException(status_code=404, detail="icon-512.png missing")
    return FileResponse(p, media_type="image/png")


@app.get("/api/engine/status")
async def get_engine_status():
    return engine.engine_status()


@app.get("/api/alerts/recent")
async def get_recent_alerts():
    return {
        "alerts": engine.alerts[:25],
        "suppressed_duplicates": engine.alert_dispatcher.suppressed_count,
        "push_configured": engine.alert_dispatcher.push_configured,
        "push_sent": engine.alert_dispatcher.push_sent_count,
        "push_failed": engine.alert_dispatcher.push_failed_count,
        "last_push_error": engine.alert_dispatcher.last_push_error,
    }


@app.get("/api/ipos")
async def get_ipos():
    news_key = "ipo:google_news"
    cached_news, is_stale, _ = proxy_cache.get(news_key, allow_stale=True)
    if cached_news is None or is_stale:
        fresh = await fetch_ipo_news("India Mainboard IPO GMP listing", limit=6)
        if fresh:
            proxy_cache.set(news_key, fresh, 600)
            news = fresh
        else:
            news = cached_news or []
    else:
        news = cached_news
    return {
        "snapshot_date": SNAPSHOT_DATE,
        "gmp_disclaimer": GMP_DISCLAIMER,
        "ipos": MAINBOARD_IPOS,
        "news": news,
    }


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


@app.get("/api/global-indices")
async def get_global_indices():
    return await fetch_global_indices_live()


@app.get("/api/health")
async def health():
    return _health_snapshot()


@app.get("/api/state")
async def get_state():
    return engine.build_payload()


@app.get("/api/analyze/{asset_id}")
async def analyze(asset_id: str):
    aid = validate_symbol(asset_id)
    if aid not in ASSET_MAP:
        raise HTTPException(status_code=404, detail="Unknown asset id")
    return engine.analyze_asset(aid)


@app.get("/api/hive/weights/status")
async def hive_weights_status():
    return {
        **engine.hive_weights.summary(),
        "db_votes": engine.db.stats(),
        "history": engine.db.load_weight_history(limit=20),
    }


@app.post("/api/hive/weights/evaluate")
async def hive_weights_evaluate():
    from hive.weight_optimizer import resolve_pending_outcomes
    resolved_now = resolve_pending_outcomes(engine.db, engine.market.candles, horizon_candles=4)
    summary = engine.hive_weights.evaluate_and_maybe_update()
    return {
        "resolved_now": resolved_now,
        **summary,
        "history": engine.db.load_weight_history(limit=10),
    }


@app.get("/api/hive/{asset_id}")
async def hive_asset(asset_id: str):
    aid = validate_symbol(asset_id)
    if aid not in ASSET_MAP:
        raise HTTPException(status_code=404, detail="Unknown asset id")
    res = engine.analyze_asset(aid)
    return {
        "asset": res["asset"],
        "last": res["last"],
        "feed_mode": res["feed_mode"],
        "hive_mind": res["hive_mind"],
        "weights": engine.hive_weights.summary(),
    }


@app.get("/api/news/24h")
async def get_news_24h():
    items = engine.news.get_24h_items()
    return {
        "count": len(items),
        "live_rss_ok": engine.news.live_rss_ok,
        "last_error": engine.news.last_error,
        "sources": engine.news.source_status,
        "half_life_hours": 6.0,
        "items": items[:50],
        "off_app_collection_note": (
            "Free options when app is closed: (1) GitHub Actions scheduled cron (free public repo, runs every 15-60m, "
            "no server sleep, but not exact real-time); (2) Render Free sleeps after 15m idle so it only collects while awake; "
            "(3) Oracle Cloud Always Free VM runs 24/7 with persistent SQLite."
        ),
    }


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
    min_confidence: Optional[int] = Field(default=None, ge=30, le=95)
    position_size_pct: Optional[int] = Field(default=None, ge=1, le=50)
    risk_per_trade_pct: Optional[float] = Field(default=None, ge=0.1, le=5.0)
    sim_leverage: Optional[float] = Field(default=None, ge=1.0, le=10.0)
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


@app.get("/api/trading/costs")
async def trading_costs():
    from trading.cost_model import COST_PROFILES
    return {
        "profiles": COST_PROFILES,
        "pnl_note": "Paper underlying P&L and simulated option P&L (estimated Delta/Gamma/Theta) are strictly separated and labeled SIMULATED.",
    }


@app.get("/api/trading/walkforward/{asset_id}")
async def trading_walkforward(
    asset_id: str,
    interval: str = "1h",
    horizon: int = 16,
    sl_atr_mult: float = 1.5,
    tp_rr: float = 2.0,
):
    from trading.history_fetcher import fetch_deep_history
    from trading.walkforward import run_walkforward_backtest

    aid = validate_symbol(asset_id)
    if aid not in ASSET_MAP:
        raise HTTPException(status_code=404, detail="Unknown asset id")
    iv = interval.strip().lower()
    if iv not in ("5m", "15m", "30m", "1h", "1d"):
        raise HTTPException(status_code=400, detail="interval must be 5m, 15m, 30m, 1h, or 1d")
    horizon = max(4, min(60, int(horizon)))
    sl_atr_mult = max(0.5, min(4.0, float(sl_atr_mult)))
    tp_rr = max(0.5, min(5.0, float(tp_rr)))

    asset = ASSET_MAP[aid]
    try:
        hist = await fetch_deep_history(asset, interval=iv, binance_pages=3)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Deep history fetch failed: {redact_secrets(str(exc))[:160]}")

    report = run_walkforward_backtest(
        candles=hist["bars"],
        asset=asset,
        interval=hist["interval"],
        horizon=horizon,
        sl_atr_mult=sl_atr_mult,
        tp_rr=tp_rr,
        position_pct=float(engine.config.get("position_size_pct", 25)),
        include_costs=True,
    )
    return {"history_source": hist["source"], "history_range": hist["range"], "history_cached": hist["cached"], **report}


@app.post("/api/backtest/{asset_id}")
async def backtest_asset(asset_id: str):
    from trading.history_fetcher import fetch_deep_history
    aid = validate_symbol(asset_id)
    if aid not in ASSET_MAP:
        raise HTTPException(status_code=404, detail="Unknown asset id")
    asset = ASSET_MAP[aid]
    candles = engine.market.candles[aid]
    interval = engine.timeframe
    hist_note = "in-memory live cache"
    if len(candles) < 200:
        try:
            hist = await fetch_deep_history(asset, interval="1h", binance_pages=3)
            candles = hist["bars"]
            interval = hist["interval"]
            hist_note = f"{hist['source']} ({hist['range']})"
        except Exception:
            pass
    report = run_backtest(candles=candles, asset=asset, interval=interval)
    report["history_source"] = hist_note
    return report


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
    if not verify_ws_auth(websocket):
        await websocket.close(code=1008, reason="Unauthorized")
        return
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
