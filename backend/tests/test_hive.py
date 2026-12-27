"""
Gecko Trade — Phase 3 Hive Mind Engine Automated Tests.
Verifies 24h news deduplication/decay/event vetoes, all 4 agents + Judge,
strict zero-look-ahead out-of-sample weight updates, v2->v3 DB migration,
and Phase 3 API endpoints without Gemini.
"""
from __future__ import annotations

import asyncio
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_TMP_DIR = tempfile.TemporaryDirectory(prefix="gecko_hive_test_")
os.environ["GECKO_DB_PATH"] = str(Path(_TMP_DIR.name) / "hive_test.db")
os.environ["GECKO_ENV"] = "dev"
os.environ.pop("GECKO_API_KEY", None)
os.environ.pop("GEMINI_API_KEY", None)

from fastapi.testclient import TestClient

from database import GeckoDatabase
from engine import GeckoEngine
from hive.agents import run_chart_agent, run_macro_agent, run_news_agent, run_risk_agent
from hive.judge import judge_votes
from hive.news_engine import (
    active_event_vetoes,
    age_decay_weight,
    annotate_news_for_now,
    deduplicate_news,
    detect_major_events,
    enrich_news_item,
    parse_pub_ts,
)
from hive.weight_optimizer import HiveWeightManager, resolve_pending_outcomes
import main as main_mod
from market_data import ASSET_MAP
from security import rate_limiter


def _make_candles(count: int = 40, base: float = 100.0, step: float = 0.5, start_ts_ms: int | None = None):
    now_ms = int(time.time() * 1000)
    t0 = start_ts_ms if start_ts_ms is not None else now_ms - count * 60_000
    out = []
    px = base
    for i in range(count):
        o = px
        c = px + step
        out.append({"t": t0 + i * 60_000, "o": o, "h": max(o, c) + 0.3, "l": min(o, c) - 0.3, "c": c, "v": 100.0, "tbv": 65.0})
        px = c
    return out


class TestNewsEngine24h(unittest.TestCase):
    def test_pub_date_parsing_and_clamping(self):
        ts, est = parse_pub_ts("Sat, 26 Dec 2026 08:00:00 +0000")
        self.assertFalse(est)
        self.assertGreater(ts, 1_700_000_000)

        fut_ts, fut_est = parse_pub_ts("Wed, 26 Dec 2099 00:00:00 +0000")
        self.assertFalse(fut_est)
        self.assertLessEqual(fut_ts, time.time() + 1.0)

        _, miss_est = parse_pub_ts("not-a-date")
        self.assertTrue(miss_est)

    def test_exact_and_near_dedup_and_decay(self):
        now_ts = time.time()
        items = [
            enrich_news_item("Bitcoin surges past key resistance - Yahoo Finance", "CRYPTO", ["CRYPTO"], "Yahoo", fetched_ts=now_ts),
            enrich_news_item("Bitcoin surges past key resistance - Reuters", "CRYPTO", ["CRYPTO"], "Reuters", fetched_ts=now_ts - 60),
            enrich_news_item("RBI holds repo rate steady amid inflation risk", "INDIA", ["INDIA"], "ET", fetched_ts=now_ts - 3600),
            {"text": "Ancient news", "country": "CRYPTO", "tags": ["CRYPTO"], "score": 0.9, "pub_ts": now_ts - 90000, "fetched_ts": now_ts - 90000},
        ]
        deduped = annotate_news_for_now(items, now_ts=now_ts)
        self.assertEqual(len(deduped), 2)
        self.assertAlmostEqual(age_decay_weight(0), 1.0, places=2)
        self.assertAlmostEqual(age_decay_weight(6 * 3600), 0.5, places=2)
        self.assertAlmostEqual(age_decay_weight(12 * 3600), 0.25, places=2)
        self.assertEqual(age_decay_weight(25 * 3600), 0.0)

    def test_major_event_vetoes_are_targeted_and_scoped(self):
        self.assertFalse(detect_major_events("Best budget smartphone launches in India"))
        self.assertFalse(detect_major_events("Will the Stock Market Crash in 2027? What History Says."))
        self.assertFalse(detect_major_events("How to prepare for a market crash if stocks fall"))
        self.assertTrue(any(e["code"] == "RBI" for e in detect_major_events("RBI policy rate decision due today")))
        self.assertTrue(any(e["code"] == "FED_FOMC" for e in detect_major_events("FOMC rate hike surprises Wall Street")))
        self.assertTrue(any(e["code"] == "BUDGET" for e in detect_major_events("Union Budget fiscal deficit target announced")))
        self.assertTrue(any(e["code"] == "CRASH" for e in detect_major_events("Flash crash sends equities lower")))
        self.assertTrue(any(e["code"] == "HALT_CIRCUIT" for e in detect_major_events("Trading halted after circuit breaker hit")))

        now_ts = time.time()
        rbi_item = enrich_news_item("RBI MPC holds repo rate steady", "INDIA", ["INDIA", "RBI"], "ET", fetched_ts=now_ts - 1800)
        self.assertTrue(active_event_vetoes([rbi_item], "INDIA", now_ts=now_ts))
        self.assertFalse(active_event_vetoes([rbi_item], "CRYPTO", now_ts=now_ts))


class TestHiveAgentsAndJudge(unittest.TestCase):
    def test_chart_news_macro_risk_and_judge_vetoes(self):
        now_ts = time.time()
        btc = ASSET_MAP["BTCUSDT"]
        nifty = ASSET_MAP["NIFTY"]

        # Offline chart -> trust 0 + Risk veto
        cv_off = run_chart_agent(asset=btc, candles=[], feed_mode="offline", last_error="timeout", micro={}, now_ts=now_ts)
        self.assertEqual(cv_off["status"], "offline")
        self.assertEqual(cv_off["trust"], 0.0)

        # Fresh bull news vs older bear news -> net bullish because of 6h decay
        fresh_bull = enrich_news_item("Bitcoin rally surge breakout record inflow", "CRYPTO", ["CRYPTO", "BTC"], "Yahoo", fetched_ts=now_ts - 300)
        old_bear = enrich_news_item("Bitcoin fall drop selloff fear", "CRYPTO", ["CRYPTO", "BTC"], "Yahoo", fetched_ts=now_ts - 18 * 3600)
        old_bear["pub_ts"] = now_ts - 18 * 3600
        nv = run_news_agent(asset=btc, news_items=[fresh_bull, old_bear], live_rss_ok=True, news_error=None, now_ts=now_ts)
        self.assertEqual(nv["direction"], "BULLISH")
        self.assertGreater(nv["signed_score"], 20.0)

        # Stale/offline RSS lowers trust
        nv_off = run_news_agent(asset=btc, news_items=[], live_rss_ok=False, news_error="429", now_ts=now_ts)
        self.assertEqual(nv_off["trust"], 0.0)
        self.assertEqual(nv_off["status"], "stale")

        # Macro with high India VIX penalizes India
        gi = {
            "as_of_ts": int(now_ts),
            "total": 4,
            "indices": [
                {"id": "NIFTY", "status": "live", "price": 25000, "chg_pct": 0.2},
                {"id": "SPX", "status": "live", "price": 7400, "chg_pct": 0.2},
                {"id": "INDIAVIX", "status": "live", "price": 24.5, "chg_pct": 12.0},
                {"id": "N225", "status": "live", "price": 60000, "chg_pct": 0.1},
            ],
        }
        mv_in = run_macro_agent(asset=nifty, global_indices=gi, now_ts=now_ts)
        self.assertLess(mv_in["signed_score"], 0.0)

        # Risk vetoes when ADX < 18 chop, kill switch, closed market, or major event
        candles = _make_candles(40, base=50000, step=20)
        cv_live = run_chart_agent(
            asset=btc, candles=candles, feed_mode="live-binance-vision", last_error=None,
            micro={"trend_score": 60, "momentum_score": 50, "mtf_score": 55, "flow_score": 40, "rsi": 58, "adx": 30, "atr_pct": 0.6, "supertrend_dir": "BULL"},
            now_ts=now_ts,
        )
        rv_ok = run_risk_agent(asset=btc, chart_vote=cv_live, news_vote=nv, macro_vote=run_macro_agent(asset=btc, global_indices=gi, now_ts=now_ts), kill_switch=False, cooldown_left=0)
        self.assertEqual(rv_ok["direction"], "NEUTRAL")

        j_buy = judge_votes(
            chart_vote=cv_live, news_vote=nv,
            macro_vote=run_macro_agent(asset=btc, global_indices=gi, now_ts=now_ts),
            risk_vote=rv_ok, weights={"chart": 0.5, "news": 0.25, "macro": 0.25},
        )
        self.assertEqual(j_buy["decision"], "BUY CE")
        self.assertFalse(j_buy["gemini_used"])
        self.assertIn("chart_factors", j_buy["why_signal"])
        self.assertIn("news_factors", j_buy["why_signal"])

        # Same votes but closed NSE holiday -> forced WAIT veto
        closed_status = {"is_holiday": True, "markets": {"INDIA": {"open": False, "is_holiday": True}}}
        rv_closed = run_risk_agent(asset=nifty, chart_vote=cv_live, news_vote=nv, macro_vote=mv_in, market_status=closed_status)
        self.assertEqual(rv_closed["direction"], "VETO")
        j_veto = judge_votes(chart_vote=cv_live, news_vote=nv, macro_vote=mv_in, risk_vote=rv_closed, weights={"chart": 0.5, "news": 0.25, "macro": 0.25})
        self.assertEqual(j_veto["decision"], "WAIT")
        self.assertTrue(j_veto["vetoed"])

        # Strong Chart vs News conflict triggers Risk veto
        bear_news = enrich_news_item("Bitcoin crash plunge liquidation selloff war fear", "CRYPTO", ["CRYPTO", "BTC"], "Yahoo", fetched_ts=now_ts - 60)
        nv_bear = run_news_agent(asset=btc, news_items=[bear_news, bear_news], live_rss_ok=True, news_error=None, now_ts=now_ts)
        # Use two distinct bear items so news trust >= 0.4
        bear_news2 = enrich_news_item("Crypto ETF massive outflow crackdown panic drop", "CRYPTO", ["CRYPTO", "BTC", "ETF"], "Yahoo", fetched_ts=now_ts - 120)
        nv_bear2 = run_news_agent(asset=btc, news_items=[bear_news, bear_news2], live_rss_ok=True, news_error=None, now_ts=now_ts)
        rv_conf = run_risk_agent(asset=btc, chart_vote=cv_live, news_vote=nv_bear2, macro_vote=mv_in)
        self.assertEqual(rv_conf["direction"], "VETO")


class TestOOSWeightOptimizer(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="gecko_oos_")
        self.db = GeckoDatabase(db_path=Path(self.td.name) / "oos.db")

    def tearDown(self):
        self.td.cleanup()

    def test_zero_lookahead_outcome_resolver(self):
        # Log vote at t=2000; only 2 later candles exist -> stays unresolved for horizon=4
        hive_dummy = {
            "signal": "CE", "net_score": 30, "composite_trust": 80,
            "votes": [
                {"agent": "chart", "signed_score": 40, "trust": 1.0},
                {"agent": "news", "signed_score": 10, "trust": 0.6},
                {"agent": "macro", "signed_score": 15, "trust": 0.8},
                {"agent": "risk", "direction": "NEUTRAL"},
            ],
        }
        self.db.log_agent_votes(asset_id="BTCUSDT", timeframe="1m", candle_ts_ms=2000, price=100.0, hive_result=hive_dummy)
        bars_short = [{"t": 2000, "c": 100}, {"t": 3000, "c": 101}, {"t": 4000, "c": 102}]
        self.assertEqual(resolve_pending_outcomes(self.db, {"BTCUSDT": bars_short}, horizon_candles=4), 0)

        bars_full = bars_short + [{"t": 5000, "c": 103}, {"t": 6000, "c": 105}]
        self.assertEqual(resolve_pending_outcomes(self.db, {"BTCUSDT": bars_full}, horizon_candles=4), 1)
        resolved = self.db.load_resolved_votes()
        self.assertEqual(len(resolved), 1)
        self.assertEqual(resolved[0]["outcome_price"], 105.0)
        self.assertAlmostEqual(resolved[0]["outcome_ret_pct"], 5.0, places=2)

    def test_weights_do_not_change_without_sufficient_oos_proof(self):
        wm = HiveWeightManager(db=self.db)
        for i in range(10):
            vid = self.db.log_agent_votes(
                asset_id="BTCUSDT", timeframe="1m", candle_ts_ms=i * 60_000, price=100.0,
                hive_result={"signal": "CE", "net_score": 30, "composite_trust": 90, "votes": [
                    {"agent": "chart", "signed_score": 40, "trust": 1.0},
                    {"agent": "news", "signed_score": 20, "trust": 1.0},
                    {"agent": "macro", "signed_score": 20, "trust": 1.0},
                    {"agent": "risk", "direction": "NEUTRAL"},
                ]},
                ts=1000 + i,
            )
            self.db.resolve_vote_outcome(vid, i * 60_000 + 240_000, 102.0, 2.0)

        res = wm.evaluate_and_maybe_update()
        self.assertEqual(res["source"], "baseline")
        self.assertFalse(res["last_eval"]["applied"])

    def test_oos_caps_unhelpful_news_and_audits_update(self):
        wm = HiveWeightManager(db=self.db)
        # 50 chronological rows: chart is strongly predictive, news is intentionally opposite on most rows
        for i in range(50):
            ret = 1.5 if i % 2 == 0 else -1.5
            chart_sc = (45.0 if ret > 0 else -45.0) if i % 5 != 0 else (-20.0 if ret > 0 else 20.0)
            # News hurts accuracy (opposite direction 80% of the time)
            news_sc = (-50.0 if ret > 0 else 50.0) if i % 5 != 0 else (20.0 if ret > 0 else -20.0)
            macro_sc = (25.0 if ret > 0 else -25.0) if i % 3 != 0 else (-15.0 if ret > 0 else 15.0)
            vid = self.db.log_agent_votes(
                asset_id="BTCUSDT", timeframe="1m", candle_ts_ms=i * 60_000, price=100.0,
                hive_result={"signal": "CE" if chart_sc > 0 else "PE", "net_score": chart_sc, "composite_trust": 100, "votes": [
                    {"agent": "chart", "signed_score": chart_sc, "trust": 1.0},
                    {"agent": "news", "signed_score": news_sc, "trust": 1.0},
                    {"agent": "macro", "signed_score": macro_sc, "trust": 1.0},
                    {"agent": "risk", "direction": "NEUTRAL"},
                ]},
                ts=1000 + i,
            )
            self.db.resolve_vote_outcome(vid, i * 60_000 + 240_000, 100.0 + ret, ret)

        res = wm.evaluate_and_maybe_update()
        self.assertFalse(res["last_eval"]["news_helps_oos"])
        hist = self.db.load_weight_history()
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["train_n"], 30)
        self.assertEqual(hist[0]["oos_n"], 20)
        if res["last_eval"]["applied"]:
            self.assertLessEqual(res["weights"]["news"], 0.16)
            self.assertGreater(res["weights"]["chart"], 0.50)

    def test_v2_to_v3_migration_preserves_trades(self):
        old_path = Path(self.td.name) / "v2.db"
        conn = sqlite3.connect(old_path)
        conn.executescript("""
            CREATE TABLE trades (id INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT, asset TEXT, contract TEXT, reason TEXT, pnl REAL);
            INSERT INTO trades (time, asset, contract, reason, pnl) VALUES ('10:00', 'NIFTY 50', '25000 CE', 'TP Hit', 1200.0);
            CREATE TABLE news_items (hash_id TEXT PRIMARY KEY, text TEXT, country TEXT, tags_json TEXT, score REAL, impact TEXT, source TEXT, fetched_ts REAL, time_label TEXT);
        """)
        conn.commit()
        conn.close()

        upgraded = GeckoDatabase(db_path=old_path)
        st = upgraded.stats()
        self.assertEqual(st["schema_version"], 4)
        self.assertEqual(st["saved_trades"], 1)
        self.assertEqual(upgraded.load_trades()[0]["pnl"], 1200.0)


class TestHiveApiEndpoints(unittest.TestCase):
    def setUp(self):
        rate_limiter.reset()
        os.environ["GECKO_ENV"] = "dev"
        os.environ.pop("GECKO_API_KEY", None)
        os.environ.pop("GEMINI_API_KEY", None)
        self.client = TestClient(main_mod.app)

    def test_hive_endpoints_and_deterministic_brief(self):
        r = self.client.get("/api/hive/BTCUSDT")
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertEqual(len(j["hive_mind"]["votes"]), 4)
        self.assertIn(j["hive_mind"]["decision"], ("BUY CE", "BUY PE", "WAIT"))
        self.assertFalse(j["hive_mind"]["gemini_used"])

        self.assertEqual(self.client.get("/api/hive/UNKNOWN99").status_code, 404)

        rw = self.client.get("/api/hive/weights/status")
        self.assertEqual(rw.status_code, 200)
        self.assertEqual(rw.json()["source"], "baseline")

        reval = self.client.post("/api/hive/weights/evaluate")
        self.assertEqual(reval.status_code, 200)
        self.assertIn("resolved_now", reval.json())

        rn = self.client.get("/api/news/24h")
        self.assertEqual(rn.status_code, 200)
        self.assertIn("off_app_collection_note", rn.json())

        rb = self.client.post("/api/ai/brief")
        self.assertEqual(rb.status_code, 200)
        self.assertEqual(rb.json()["source"], "gecko-hive-deterministic")
        self.assertFalse(rb.json()["gemini_used"])

        # Auth check on new Phase 3 endpoints
        os.environ["GECKO_API_KEY"] = "hive-secret-test"
        try:
            self.assertEqual(self.client.get("/api/hive/BTCUSDT").status_code, 401)
            self.assertEqual(self.client.get("/api/news/24h").status_code, 401)
            self.assertEqual(self.client.post("/api/hive/weights/evaluate").status_code, 401)
        finally:
            os.environ.pop("GECKO_API_KEY", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
