"""
Gecko Trade — Backtest Entrypoint (Phase 4).
Delegates to the strict walk-forward candle-by-candle engine with fees, slippage,
same-candle-both-hit=loss, zero look-ahead, and calibrated probabilities.
"""
from __future__ import annotations

from typing import Any, Dict, List

from trading.walkforward import run_walkforward_backtest


def run_backtest(
    candles: List[Dict[str, Any]],
    asset: Dict[str, Any],
    macro_score: float = 0.0,  # Ignored intentionally to prevent future-news leakage!
    min_confidence: int = 62,
    leverage: float = 1.0,
    start_capital: float = 100000.0,
    interval: str = "1h",
) -> Dict[str, Any]:
    _ = (macro_score, min_confidence, leverage)
    return run_walkforward_backtest(
        candles=candles,
        asset=asset,
        interval=interval,
        start_capital=start_capital,
        include_costs=True,
    )
