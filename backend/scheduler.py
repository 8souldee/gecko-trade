"""
Gecko Trade — 24-Hour Engine Scheduler & Deduplicated Alert Dispatcher (Phase 5).
- Crypto (BTC/ETH/SOL) polled 24/7
- Stocks/F&O/Global follow exchange market hours (standby poll every 30m when closed)
- News polled all day (every 3 min)
- Tracks restart recovery, downtime gap, and clean shutdown checkpoint
- Deduplicates alerts & optionally pushes to free Webhook or Telegram Bot (env vars only)
"""
from __future__ import annotations

import hashlib
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx

from core.config import get_settings
from core.logging_setup import redact_secrets, setup_logging

logger = setup_logging()


def make_trade_idempotency_key(asset_id: str, side: str, candle_ts_ms: int, source: str) -> str:
    raw = f"{asset_id.upper()}|{side.upper()}|{int(candle_ts_ms)}|{source.strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _is_safe_webhook_url(url: str) -> bool:
    try:
        p = urlparse(url)
        if p.scheme.lower() != "https" or not p.hostname:
            return False
        host = p.hostname.lower()
        if host in ("localhost", "127.0.0.1", "0.0.0.0", "169.254.169.254") or host.startswith(("10.", "192.168.", "172.16.")):
            return False
        return True
    except Exception:
        return False


class AlertDispatcher:
    def __init__(self, dedup_window_sec: int = 600) -> None:
        self.dedup_window_sec = dedup_window_sec
        self._recent: Dict[str, float] = {}
        self.suppressed_count: int = 0
        self.push_sent_count: int = 0
        self.push_failed_count: int = 0
        self.last_push_error: Optional[str] = None

    @property
    def push_configured(self) -> Dict[str, bool]:
        cfg = get_settings()
        return {
            "webhook": bool(cfg.alert_webhook_url),
            "telegram": bool(cfg.telegram_bot_token and cfg.telegram_chat_id),
        }

    def should_emit(self, level: str, asset_name: str, msg: str, now_ts: Optional[float] = None) -> bool:
        now = float(now_ts if now_ts is not None else time.time())
        key = hashlib.sha256(f"{level}|{asset_name}|{msg[:80]}".encode("utf-8")).hexdigest()[:20]
        last = self._recent.get(key, 0.0)
        if (now - last) < self.dedup_window_sec:
            self.suppressed_count += 1
            return False
        self._recent[key] = now
        if len(self._recent) > 500:
            cutoff = now - self.dedup_window_sec
            self._recent = {k: v for k, v in self._recent.items() if v >= cutoff}
        return True

    async def push_external(self, level: str, asset_name: str, msg: str) -> Dict[str, Any]:
        cfg = get_settings()
        text = f"[GECKO {level}] {asset_name}: {msg}"[:500]
        sent_to: List[str] = []

        if cfg.telegram_bot_token and cfg.telegram_chat_id:
            url = f"https://api.telegram.org/bot{cfg.telegram_bot_token}/sendMessage"
            try:
                async with httpx.AsyncClient(timeout=6.0) as client:
                    r = await client.post(url, json={"chat_id": cfg.telegram_chat_id, "text": text})
                if 200 <= r.status_code < 300:
                    sent_to.append("telegram")
                    self.push_sent_count += 1
                    self.last_push_error = None
                else:
                    self.push_failed_count += 1
                    self.last_push_error = f"Telegram HTTP {r.status_code}"
            except Exception as exc:
                self.push_failed_count += 1
                self.last_push_error = redact_secrets(str(exc))[:140]

        if cfg.alert_webhook_url:
            if not _is_safe_webhook_url(cfg.alert_webhook_url):
                self.push_failed_count += 1
                self.last_push_error = "Webhook blocked: HTTPS public host required"
            else:
                try:
                    async with httpx.AsyncClient(timeout=6.0) as client:
                        r = await client.post(cfg.alert_webhook_url, json={"source": "gecko-trade", "level": level, "asset": asset_name, "message": msg})
                    if 200 <= r.status_code < 300:
                        sent_to.append("webhook")
                        self.push_sent_count += 1
                        self.last_push_error = None
                    else:
                        self.push_failed_count += 1
                        self.last_push_error = f"Webhook HTTP {r.status_code}"
                except Exception as exc:
                    self.push_failed_count += 1
                    self.last_push_error = redact_secrets(str(exc))[:140]

        return {"sent_to": sent_to, "error": self.last_push_error}


class EngineScheduler:
    """
    Market-hours-aware 24-hour polling planner with restart recovery.
    """
    def __init__(self, db: Any) -> None:
        self.db = db
        now = time.time()
        self.started_ts: float = now
        self.last_heartbeat_ts: float = now
        self.last_news_ts: float = 0.0
        self.last_crypto_ts: float = 0.0
        self.last_india_ts: float = 0.0
        self.last_us_ts: float = 0.0
        self.last_global_idx_ts: float = 0.0
        self.recovered_from_restart: bool = False
        self.was_clean_shutdown: bool = True
        self.downtime_sec: float = 0.0
        self.restored_cycle_count: int = 0
        self._load_previous_state(now)

    def _load_previous_state(self, now: float) -> None:
        prev = self.db.load_engine_state() if self.db else None
        if not prev:
            return
        prev_hb = float(prev.get("last_heartbeat_ts") or 0.0)
        if prev_hb > 0:
            self.recovered_from_restart = True
            self.was_clean_shutdown = bool(prev.get("last_shutdown_clean", 0))
            self.downtime_sec = round(max(0.0, now - prev_hb), 1)
        self.restored_cycle_count = int(prev.get("cycle_count") or 0)
        self.last_news_ts = float(prev.get("last_news_ts") or 0.0)
        self.last_crypto_ts = float(prev.get("last_crypto_ts") or 0.0)
        self.last_india_ts = float(prev.get("last_india_ts") or 0.0)
        self.last_us_ts = float(prev.get("last_us_ts") or 0.0)

    def plan_cycle(
        self,
        *,
        selected_asset_id: str,
        assets: List[Dict[str, Any]],
        market_status: Dict[str, Any],
        cycle_count: int,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        now = float(now_ts if now_ts is not None else time.time())
        markets = market_status.get("markets") or {}
        in_open = bool((markets.get("INDIA") or {}).get("open", False))
        us_open = bool((markets.get("US") or {}).get("open", False))

        poll_news = (now - self.last_news_ts) >= 180.0
        gi_ttl = 60.0 if (in_open or us_open) else 600.0
        poll_global_indices = (now - self.last_global_idx_ts) >= gi_ttl

        crypto_ids = [a["id"] for a in assets if a.get("country") == "CRYPTO"]
        india_ids = [a["id"] for a in assets if a.get("country") == "INDIA"]
        us_ids = [a["id"] for a in assets if a.get("country") in ("US", "GLOBAL")]

        targets: List[str] = []
        # Selected asset always gets checked if crypto or market open or never fetched
        sel_meta = next((a for a in assets if a["id"] == selected_asset_id), None)
        if sel_meta:
            c = sel_meta.get("country")
            if c == "CRYPTO":
                targets.append(selected_asset_id)
            elif c == "INDIA" and (in_open or (now - self.last_india_ts) >= 1800.0):
                targets.append(selected_asset_id)
            elif c in ("US", "GLOBAL") and (us_open or (now - self.last_us_ts) >= 1800.0):
                targets.append(selected_asset_id)

        # Crypto rotates 24/7 every cycle
        if crypto_ids:
            targets.append(crypto_ids[cycle_count % len(crypto_ids)])
            self.last_crypto_ts = now

        # India & US follow market hours (standby refresh every 30m when closed)
        if india_ids and (in_open or (now - self.last_india_ts) >= 1800.0):
            targets.append(india_ids[cycle_count % len(india_ids)])
            self.last_india_ts = now
        if us_ids and (us_open or (now - self.last_us_ts) >= 1800.0):
            targets.append(us_ids[cycle_count % len(us_ids)])
            self.last_us_ts = now

        if poll_news:
            self.last_news_ts = now
        if poll_global_indices:
            self.last_global_idx_ts = now

        # Deduplicate preserving order
        seen: set[str] = set()
        uniq_targets = []
        for t in targets:
            if t not in seen:
                seen.add(t)
                uniq_targets.append(t)

        return {
            "targets": uniq_targets,
            "poll_news": poll_news,
            "poll_global_indices": poll_global_indices,
            "schedules": {
                "CRYPTO": "ACTIVE_24_7",
                "INDIA": "ACTIVE_MARKET_OPEN" if in_open else "STANDBY_CLOSED",
                "US_GLOBAL": "ACTIVE_MARKET_OPEN" if us_open else "STANDBY_CLOSED",
                "NEWS": "ACTIVE_ALL_DAY",
            },
        }

    def heartbeat(self, cycle_count: int, now_ts: Optional[float] = None) -> None:
        now = float(now_ts if now_ts is not None else time.time())
        self.last_heartbeat_ts = now
        if self.db:
            self.db.save_engine_state(
                started_ts=self.started_ts,
                last_heartbeat_ts=now,
                last_news_ts=self.last_news_ts,
                last_crypto_ts=self.last_crypto_ts,
                last_india_ts=self.last_india_ts,
                last_us_ts=self.last_us_ts,
                cycle_count=cycle_count,
                last_shutdown_clean=False,
            )

    def mark_clean_shutdown(self, cycle_count: int) -> None:
        if self.db:
            self.db.save_engine_state(
                started_ts=self.started_ts,
                last_heartbeat_ts=time.time(),
                last_news_ts=self.last_news_ts,
                last_crypto_ts=self.last_crypto_ts,
                last_india_ts=self.last_india_ts,
                last_us_ts=self.last_us_ts,
                cycle_count=cycle_count,
                last_shutdown_clean=True,
            )

    def status(self, market_status: Dict[str, Any], cycle_count: int) -> Dict[str, Any]:
        now = time.time()
        markets = market_status.get("markets") or {}
        in_open = bool((markets.get("INDIA") or {}).get("open", False))
        us_open = bool((markets.get("US") or {}).get("open", False))
        return {
            "uptime_sec": int(max(0.0, now - self.started_ts)),
            "heartbeat_age_sec": round(max(0.0, now - self.last_heartbeat_ts), 1),
            "cycle_count": cycle_count,
            "recovered_from_restart": self.recovered_from_restart,
            "was_clean_shutdown": self.was_clean_shutdown,
            "last_downtime_sec": self.downtime_sec,
            "schedules": {
                "CRYPTO": "ACTIVE_24_7",
                "INDIA": "ACTIVE_MARKET_OPEN" if in_open else "STANDBY_CLOSED",
                "US_GLOBAL": "ACTIVE_MARKET_OPEN" if us_open else "STANDBY_CLOSED",
                "NEWS": "ACTIVE_ALL_DAY (every 3m)",
            },
            "last_polls_age_sec": {
                "news": round(now - self.last_news_ts, 1) if self.last_news_ts else None,
                "crypto": round(now - self.last_crypto_ts, 1) if self.last_crypto_ts else None,
                "india": round(now - self.last_india_ts, 1) if self.last_india_ts else None,
                "us_global": round(now - self.last_us_ts, 1) if self.last_us_ts else None,
            },
        }
