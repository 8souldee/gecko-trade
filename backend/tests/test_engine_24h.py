"""
Gecko Trade — Phase 5 24-Hour Engine Automated Tests.
Verifies crypto 24/7 vs market-hours standby scheduling, news all-day polling,
restart recovery + downtime tracking + clean shutdown flag, atomic trade
idempotency (zero double-trades), alert deduplication, webhook SSRF guard,
and Phase 5 API endpoints (/api/engine/status, /api/alerts/recent).
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_TMP_DIR = tempfile.TemporaryDirectory(prefix="gecko_p5_test_")
os.environ["GECKO_DB_PATH"] = str(Path(_TMP_DIR.name) / "p5_test.db")
os.environ["GECKO_ENV"] = "dev"
os.environ.pop("GECKO_API_KEY", None)

from fastapi.testclient import TestClient

from database import GeckoDatabase
from engine import GeckoEngine
import main as main_mod
from market_data import ASSETS
from scheduler import AlertDispatcher, EngineScheduler, _is_safe_webhook_url, make_trade_idempotency_key
from security import rate_limiter


def _bars(n: int = 40, base: float = 50000.0):
    t0 = int(time.time() * 1000) - n * 60_000
    return [{"t": t0 + i * 60_000, "o": base, "h": base + 50, "l": base - 50, "c": base + 10, "v": 100, "tbv": 55} for i in range(n)]


class TestSchedulerAndRecovery(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="gecko_sched_")
        self.db = GeckoDatabase(db_path=Path(self.td.name) / "sched.db")

    def tearDown(self):
        self.td.cleanup()

    def test_crypto_24_7_and_closed_market_standby(self):
        sched = EngineScheduler(self.db)
        closed_ms = {"markets": {"INDIA": {"open": False}, "US": {"open": False}}}
        t0 = 1_798_000_000.0
        plan1 = sched.plan_cycle(selected_asset_id="NIFTY", assets=ASSETS, market_status=closed_ms, cycle_count=1, now_ts=t0)
        self.assertEqual(plan1["schedules"]["CRYPTO"], "ACTIVE_24_7")
        self.assertEqual(plan1["schedules"]["INDIA"], "STANDBY_CLOSED")
        self.assertEqual(plan1["schedules"]["US_GLOBAL"], "STANDBY_CLOSED")
        self.assertTrue(plan1["poll_news"])
        # Immediately next cycle (10s later): crypto still polled, closed India/US skipped!
        plan2 = sched.plan_cycle(selected_asset_id="NIFTY", assets=ASSETS, market_status=closed_ms, cycle_count=2, now_ts=t0 + 10)
        self.assertFalse(plan2["poll_news"])
        self.assertTrue(any(aid in ("BTCUSDT", "ETHUSDT", "SOLUSDT") for aid in plan2["targets"]))
        self.assertNotIn("NIFTY", plan2["targets"])
        self.assertNotIn("RELIANCE", plan2["targets"])
        self.assertNotIn("NVDA", plan2["targets"])
        # After 31 minutes, closed standby poll refreshes once + news polls again
        plan3 = sched.plan_cycle(selected_asset_id="NIFTY", assets=ASSETS, market_status=closed_ms, cycle_count=3, now_ts=t0 + 1860)
        self.assertTrue(plan3["poll_news"])
        self.assertIn("NIFTY", plan3["targets"])

    def test_restart_recovery_and_no_double_trades(self):
        eng1 = GeckoEngine(db_path=self.db.db_path)
        eng1.cycle_count = 7
        eng1.scheduler.heartbeat(7, now_ts=time.time() - 45)
        eng1.market.candles["BTCUSDT"] = _bars(40)
        eng1.market.feed_mode["BTCUSDT"] = "live-binance-vision"
        p1 = eng1.enter_position("BTCUSDT", "CE", source="AI Auto")
        self.assertTrue(p1)
        # Same candle + same side + AI Auto MUST be blocked as duplicate intent
        p_dup = eng1.enter_position("BTCUSDT", "CE", source="AI Auto")
        self.assertEqual(p_dup, {})
        eng1.mark_clean_shutdown()

        # Simulate restart from same DB
        eng2 = GeckoEngine(db_path=self.db.db_path)
        self.assertTrue(eng2.scheduler.recovered_from_restart)
        self.assertTrue(eng2.scheduler.was_clean_shutdown)
        self.assertEqual(eng2.cycle_count, 7)
        self.assertIsNotNone(eng2.open_pos)
        self.assertEqual(eng2.open_pos["asset_id"], "BTCUSDT")
        # Even after restart, same auto intent cannot double-trade
        eng2.market.candles["BTCUSDT"] = eng1.market.candles["BTCUSDT"]
        eng2.market.feed_mode["BTCUSDT"] = "live-binance-vision"
        self.assertEqual(eng2.enter_position("BTCUSDT", "CE", source="AI Auto"), {})
        self.assertEqual(self.db.count_trade_intents(), 1)

        # Unclean crash detection
        eng2.scheduler.heartbeat(9, now_ts=time.time() - 120)
        eng3 = GeckoEngine(db_path=self.db.db_path)
        self.assertTrue(eng3.scheduler.recovered_from_restart)
        self.assertFalse(eng3.scheduler.was_clean_shutdown)
        self.assertGreaterEqual(eng3.scheduler.downtime_sec, 100.0)


class TestAlertDispatcher(unittest.TestCase):
    def test_dedup_and_webhook_ssrf_guard(self):
        ad = AlertDispatcher(dedup_window_sec=600)
        t0 = 1000.0
        self.assertTrue(ad.should_emit("FLIP", "BTC / USDT", "Supertrend flipped BULL", now_ts=t0))
        self.assertFalse(ad.should_emit("FLIP", "BTC / USDT", "Supertrend flipped BULL", now_ts=t0 + 60))
        self.assertEqual(ad.suppressed_count, 1)
        self.assertTrue(ad.should_emit("FLIP", "BTC / USDT", "Supertrend flipped BULL", now_ts=t0 + 601))

        self.assertTrue(_is_safe_webhook_url("https://hooks.example.com/gecko"))
        self.assertFalse(_is_safe_webhook_url("http://hooks.example.com/insecure"))
        self.assertFalse(_is_safe_webhook_url("https://169.254.169.254/latest/meta-data/"))
        self.assertFalse(_is_safe_webhook_url("https://127.0.0.1/admin"))
        self.assertNotEqual(
            make_trade_idempotency_key("BTCUSDT", "CE", 1000, "AI Auto"),
            make_trade_idempotency_key("BTCUSDT", "CE", 2000, "AI Auto"),
        )


class TestPhase5ApiEndpoints(unittest.TestCase):
    def setUp(self):
        rate_limiter.reset()
        os.environ.pop("GECKO_API_KEY", None)
        self.client = TestClient(main_mod.app)

    def test_engine_status_alerts_and_auth(self):
        r = self.client.get("/api/engine/status")
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertEqual(j["schedules"]["CRYPTO"], "ACTIVE_24_7")
        self.assertIn("trade_intents_claimed", j)
        self.assertIn("recovered_from_restart", j)

        ra = self.client.get("/api/alerts/recent")
        self.assertEqual(ra.status_code, 200)
        self.assertIn("suppressed_duplicates", ra.json())
        self.assertIn("push_configured", ra.json())

        os.environ["GECKO_API_KEY"] = "p5-secret-key"
        try:
            self.assertEqual(self.client.get("/api/engine/status").status_code, 401)
            self.assertEqual(self.client.get("/api/alerts/recent").status_code, 401)
        finally:
            os.environ.pop("GECKO_API_KEY", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
