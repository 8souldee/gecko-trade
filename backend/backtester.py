"""
Gecko Trade — Fast Historical Backtest Simulator.
Replays the Micro scoring + Supertrend + EMA/VWAP rules over recent candles
to report Win Rate, Profit Factor, Net P&L, Max Drawdown, and Equity Curve.
"""
from __future__ import annotations

from typing import Any, Dict, List

from indicators import compute_micro_and_outlook


def run_backtest(
    candles: List[Dict[str, Any]],
    asset: Dict[str, Any],
    macro_score: float = 0.0,
    min_confidence: int = 62,
    leverage: float = 6.0,
    start_capital: float = 100000.0,
) -> Dict[str, Any]:
    if len(candles) < 28:
        return {
            "asset": asset["name"],
            "trades_count": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "net_pnl": 0.0,
            "max_dd_pct": 0.0,
            "equity_curve": [start_capital],
            "trades": [],
        }

    cash = start_capital
    peak = start_capital
    max_dd = 0.0
    equity_curve = [round(cash, 2)]
    trades: List[Dict[str, Any]] = []
    pos = None

    for i in range(25, len(candles)):
        window = candles[: i + 1]
        cur = window[-1]
        res = compute_micro_and_outlook(
            candles=window,
            asset=asset,
            macro_score=macro_score,
            macro_regime="BACKTEST",
            flow_ratio=1.0,
        )

        if pos is not None:
            hit_tp = (pos["side"] == "CE" and cur["h"] >= pos["tp"]) or (pos["side"] == "PE" and cur["l"] <= pos["tp"])
            hit_sl = (pos["side"] == "CE" and cur["l"] <= pos["sl"]) or (pos["side"] == "PE" and cur["h"] >= pos["sl"])
            flip = res["signal"] != "WAIT" and res["signal"] != pos["side"] and res["confidence"] >= min_confidence + 3
            last_bar = i == len(candles) - 1

            if hit_tp or hit_sl or flip or last_bar:
                if hit_sl:
                    exit_p = pos["sl"]
                    reason = "SL"
                elif hit_tp:
                    exit_p = pos["tp"]
                    reason = "TP"
                elif flip:
                    exit_p = cur["c"]
                    reason = "Flip"
                else:
                    exit_p = cur["c"]
                    reason = "End"

                direction = 1.0 if pos["side"] == "CE" else -1.0
                move_pct = (exit_p - pos["entry"]) / pos["entry"] if pos["entry"] else 0.0
                pnl = pos["notional"] * move_pct * direction * leverage
                cash += pnl
                trades.append({
                    "bar": i,
                    "side": pos["side"],
                    "entry": round(pos["entry"], asset["dec"]),
                    "exit": round(exit_p, asset["dec"]),
                    "reason": reason,
                    "pnl": round(pnl, 2),
                })
                pos = None
        else:
            if res["signal"] != "WAIT" and res["confidence"] >= min_confidence:
                notional = cash * 0.25
                pos = {
                    "side": res["signal"],
                    "entry": cur["c"],
                    "tp": res["target"],
                    "sl": res["stop_loss"],
                    "notional": notional,
                }

        equity_curve.append(round(cash, 2))
        if cash > peak:
            peak = cash
        dd = ((peak - cash) / peak) * 100.0 if peak else 0.0
        if dd > max_dd:
            max_dd = dd

    wins = sum(1 for t in trades if t["pnl"] >= 0)
    losses = len(trades) - wins
    gross_win = sum(t["pnl"] for t in trades if t["pnl"] > 0)
    gross_loss = abs(sum(t["pnl"] for t in trades if t["pnl"] < 0))
    pf = round(gross_win / gross_loss, 2) if gross_loss > 0 else (99.0 if gross_win > 0 else 0.0)
    win_rate = round((wins / len(trades)) * 100.0, 1) if trades else 0.0
    best = max((t["pnl"] for t in trades), default=0.0)
    worst = min((t["pnl"] for t in trades), default=0.0)

    return {
        "asset": asset["name"],
        "cur": asset["cur"],
        "bars_tested": len(candles) - 25,
        "trades_count": len(trades),
        "wins": wins,
        "losses": losses,
        "win_rate": win_rate,
        "profit_factor": pf,
        "net_pnl": round(cash - start_capital, 2),
        "return_pct": round(((cash - start_capital) / start_capital) * 100.0, 2),
        "max_dd_pct": round(max_dd, 2),
        "best_trade": round(best, 2),
        "worst_trade": round(worst, 2),
        "equity_curve": equity_curve,
        "trades": trades[-25:][::-1],
    }
