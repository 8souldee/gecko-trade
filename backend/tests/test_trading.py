"""
Gecko Trade — Phase 4 Trading Engine Automated Tests.
Verifies cost model (brokerage/taxes/slippage), SIMULATED options Delta/Gamma/Theta
loss cap & theta decay, same-candle-both-hit=LOSS, next-open entry (zero look-ahead),
risk-based sizing, trailing stop monotonicity, IST daily rollover, walk-forward
calibration (no 52-74% clamp), and Phase 4 API routes.
"""
from __future__ import annotations

import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_TMP_DIR = tempfile.TemporaryDirectory(prefix="gecko_trade_test_")
os.environ["GECKO_DB_PATH"] = str(Path(_TMP_DIR.name) / "trade_test.db")
os.environ["GECKO_ENV"] = "dev"
os.environ.pop("GECKO_API_KEY", None)

from fastapi.testclient import TestClient

from engine import GeckoEngine
import main as main_mod
from market_data import ASSET_MAP
from security import rate_limiter
from trading.cost_model import compute_round_trip_costs, simulate_option_pnl
from trading.risk_manager import calculate_position_size, check_ist_rollover, compute_trailing_stop
from trading.walkforward import run_walkforward_backtest, simulate_barrier_trade


def _synth_bars(n: int = 360, base: float = 100.0):
    bars = []
    for i in range(n):
        wave = math.sin(i * 0.25) * 3.0 + math.sin(i * 0.07) * 5.0
        o = base + wave
        c = base + math.sin((i + 1) * 0.25) * 3.0 + math.sin((i + 1) * 0.07) * 5.0
        bars.append({
            "t": 1_700_000_000_000 + i * 3_600_000,
            "o": round(o, 2),
            "h": round(max(o, c) + 0.8, 2),
            "l": round(min(o, c) - 0.8, 2),
            "c": round(c, 2),
            "v": 1000.0,
            "tbv": 520.0,
        })
    return bars


class TestCostModel(unittest.TestCase):
    def test_round_trip_costs_per_market(self):
        c_crypto = compute_round_trip_costs(10000.0, ASSET_MAP["BTCUSDT"])
        # 0.10% taker*2 + 0.05% slip*2 = 0.30% of 10,000 = 30.0
        self.assertAlmostEqual(c_crypto["total_cost"], 30.0, places=2)

        c_fno = compute_round_trip_costs(25000.0, ASSET_MAP["NIFTY"])
        self.assertEqual(c_fno["brokerage"], 40.0)
        self.assertGreater(c_fno["taxes"], 0.0)
        self.assertGreater(c_fno["slippage"], 0.0)

        c_eq = compute_round_trip_costs(25000.0, ASSET_MAP["RELIANCE"])
        self.assertGreater(c_eq["total_cost"], 0.0)

        c_us = compute_round_trip_costs(10000.0, ASSET_MAP["NVDA"])
        self.assertEqual(c_us["brokerage"], 0.0)
        self.assertGreater(c_us["slippage"], 0.0)

    def test_simulated_option_theta_decay_and_loss_cap(self):
        flat = simulate_option_pnl(
            entry_price=25000.0, exit_price=25000.0, side="CE",
            bars_held=20, bar_minutes=60, atr_pct=0.5, notional_budget=20000.0,
        )
        self.assertIn("SIMULATED_OPTIONS_MODEL", flat["pnl_label"])
        self.assertLess(flat["gross_pnl"], 0.0)  # Theta eats flat option buyer!

        crash = simulate_option_pnl(
            entry_price=25000.0, exit_price=18000.0, side="CE",
            bars_held=5, bar_minutes=60, atr_pct=0.5, notional_budget=20000.0,
        )
        self.assertGreaterEqual(crash["gross_pnl"], -20000.0)  # Long option capped at premium paid


class TestRiskManager(unittest.TestCase):
    def test_position_sizing_and_cap(self):
        s = calculate_position_size(equity=100000.0, entry=100.0, stop_loss=98.0, risk_per_trade_pct=1.0, max_position_pct=25.0)
        # 2% stop -> 1% risk budget = 1000 => raw notional 50,000 -> capped at 25% = 25,000
        self.assertEqual(s["notional"], 25000.0)
        self.assertEqual(s["risk_amount"], 500.0)

        s2 = calculate_position_size(equity=100000.0, entry=100.0, stop_loss=90.0, risk_per_trade_pct=1.0, max_position_pct=25.0)
        # 10% stop -> 1% risk budget = 1000 => notional 10,000 (< cap)
        self.assertEqual(s2["notional"], 10000.0)
        self.assertEqual(s2["risk_amount"], 1000.0)

    def test_trailing_stop_never_loosens(self):
        sl1, ch1 = compute_trailing_stop(side="CE", entry=100.0, init_sl=98.0, current_sl=98.0, cur_price=103.0, dec=2)
        self.assertTrue(ch1)
        self.assertGreater(sl1, 98.0)

        sl2, ch2 = compute_trailing_stop(side="CE", entry=100.0, init_sl=98.0, current_sl=sl1, cur_price=101.0, dec=2)
        self.assertFalse(ch2)
        self.assertEqual(sl2, sl1)

    def test_ist_rollover(self):
        rolled, new_day, eq, reset_ks = check_ist_rollover("2020-01-01", 95000.0)
        self.assertTrue(rolled)
        self.assertEqual(eq, 95000.0)
        self.assertTrue(reset_ks)
        self.assertNotEqual(new_day, "2020-01-01")


class TestWalkForwardSimulation(unittest.TestCase):
    def test_same_candle_both_hit_counts_as_loss_and_next_open_fill(self):
        bars = [
            {"t": 1000, "o": 100.0, "h": 100.5, "l": 99.5, "c": 100.0, "v": 100},
            # Entry bar opens at 101.0 (NOT signal bar close 100.0!) and touches BOTH SL and TP
            {"t": 2000, "o": 101.0, "h": 120.0, "l": 80.0, "c": 115.0, "v": 500},
        ]
        t = simulate_barrier_trade(
            candles=bars, entry_idx=1, side="CE", atr=1.0,
            asset=ASSET_MAP["BTCUSDT"], horizon=5, sl_atr_mult=1.5, tp_rr=2.0, notional=10000.0,
        )
        self.assertIsNotNone(t)
        self.assertEqual(t["entry"], 101.0)
        self.assertTrue(t["both_hit"])
        self.assertEqual(t["reason"], "SL_BOTH_HIT")
        self.assertEqual(t["hit_tp_before_sl"], 0)
        self.assertLess(t["net_pnl"], 0.0)
        self.assertEqual(t["sim_option_label"], "SIMULATED_OPTIONS_MODEL")

    def test_walkforward_report_honesty_and_cost_accounting(self):
        bars = _synth_bars(360)
        rep = run_walkforward_backtest(bars, ASSET_MAP["BTCUSDT"], interval="1h", horizon=12)
        self.assertEqual(len(rep["folds"]), 3)
        self.assertIn("SIMULATED_UNDERLYING_LINEAR", rep["pnl_label"])
        self.assertIn("SIMULATED_OPTIONS_MODEL", rep["sim_option_label"])
        self.assertIn("do not guarantee or promise future profit", rep["disclaimer"])
        self.assertIn(rep["edge_verdict"], ("PROVEN_OOS_EDGE", "NO_EDGE", "UNPROVEN_LOW_SAMPLE"))
        if rep["trades_count"] > 0:
            reconciled = round(rep["gross_pnl"] - rep["total_fees_taxes"] - rep["total_slippage"], 2)
            self.assertAlmostEqual(reconciled, rep["net_pnl"], places=1)
        if rep["edge_verdict"] != "PROVEN_OOS_EDGE":
            self.assertEqual(rep["recommended_action"], "WAIT")


class TestTradingEngineAndApi(unittest.TestCase):
    def setUp(self):
        rate_limiter.reset()
        os.environ.pop("GECKO_API_KEY", None)
        self.client = TestClient(main_mod.app)

    def test_paper_trade_deducts_fees_and_labels_simulated(self):
        td = tempfile.TemporaryDirectory(prefix="gecko_pt_")
        try:
            eng = GeckoEngine(db_path=Path(td.name) / "pt.db")
            bars = _synth_bars(40, base=50000.0)
            eng.market.candles["BTCUSDT"] = bars
            eng.market.feed_mode["BTCUSDT"] = "live-binance-vision"
            pos = eng.enter_position("BTCUSDT", "CE", source="Manual")
            self.assertIn("SIMULATED_UNDERLYING_LINEAR", pos["pnl_label"])
            trade = eng.exit_position("Manual")
            self.assertIsNotNone(trade)
            self.assertGreater(trade["fees_taxes"] + trade["slippage"], 0.0)
            self.assertEqual(trade["sim_option_label"], "SIMULATED_OPTIONS_MODEL")
            self.assertAlmostEqual(trade["pnl"], trade["gross_pnl"] - trade["fees_taxes"] - trade["slippage"], places=1)
        finally:
            td.cleanup()

    def test_trading_endpoints_and_auth(self):
        rc = self.client.get("/api/trading/costs")
        self.assertEqual(rc.status_code, 200)
        self.assertIn("CRYPTO", rc.json()["profiles"])

        mock_hist = {"source": "mock", "interval": "1h", "range": "15d", "cached": False, "bars": _synth_bars(240)}
        with patch("trading.history_fetcher.fetch_deep_history", new=AsyncMock(return_value=mock_hist)):
            rw = self.client.get("/api/trading/walkforward/BTCUSDT?interval=1h&horizon=12")
            self.assertEqual(rw.status_code, 200)
            self.assertEqual(len(rw.json()["folds"]), 3)

        os.environ["GECKO_API_KEY"] = "trade-secret"
        try:
            self.assertEqual(self.client.get("/api/trading/costs").status_code, 401)
            self.assertEqual(self.client.get("/api/trading/walkforward/BTCUSDT").status_code, 401)
        finally:
            os.environ.pop("GECKO_API_KEY", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
