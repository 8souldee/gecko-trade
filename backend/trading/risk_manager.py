"""
Gecko Trade — Risk-Based Position Sizing, IST Daily Loss Rollover & Trailing Stop (Phase 4).
Paper-trading risk guardrails only. Never promises profit or removes market risk.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Tuple

IST = timezone(timedelta(hours=5, minutes=30))


def today_ist() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d")


def calculate_position_size(
    *,
    equity: float,
    entry: float,
    stop_loss: float,
    risk_per_trade_pct: float = 1.0,
    max_position_pct: float = 25.0,
) -> Dict[str, float]:
    """
    Size paper position so a stop-loss hit risks at most `risk_per_trade_pct` of equity,
    never exceeding `max_position_pct` capital allocation.
    """
    eq = max(0.0, float(equity))
    ep = float(entry)
    sl = float(stop_loss)
    if eq <= 0 or ep <= 0:
        return {"notional": 0.0, "qty": 0.0, "risk_amount": 0.0, "stop_dist_pct": 0.0}

    stop_dist = abs(ep - sl)
    stop_dist_pct = max(0.001, stop_dist / ep)  # Floor 0.1% to avoid blow-up sizing on tight SL
    risk_budget = eq * (max(0.1, min(5.0, risk_per_trade_pct)) / 100.0)
    risk_based_notional = risk_budget / stop_dist_pct
    cap_notional = eq * (max(1.0, min(50.0, max_position_pct)) / 100.0)
    notional = min(risk_based_notional, cap_notional)
    actual_risk = notional * stop_dist_pct
    return {
        "notional": round(notional, 2),
        "qty": round(notional / ep, 4),
        "risk_amount": round(actual_risk, 2),
        "stop_dist_pct": round(stop_dist_pct * 100.0, 3),
    }


def compute_trailing_stop(
    *,
    side: str,
    entry: float,
    init_sl: float,
    current_sl: float,
    cur_price: float,
    dec: int,
    activate_r: float = 1.0,
    trail_r: float = 0.85,
) -> Tuple[float, bool]:
    """
    Tightens SL only (never loosens) once trade moves >= activate_r in favor.
    Returns (new_sl, changed).
    """
    risk_dist = abs(entry - init_sl)
    if risk_dist <= 0:
        return current_sl, False
    if side == "CE" and cur_price >= entry + risk_dist * activate_r:
        candidate = round(max(current_sl, cur_price - risk_dist * trail_r), dec)
        if candidate > current_sl + risk_dist * 0.05:
            return candidate, True
    elif side == "PE" and cur_price <= entry - risk_dist * activate_r:
        candidate = round(min(current_sl, cur_price + risk_dist * trail_r), dec)
        if candidate < current_sl - risk_dist * 0.05:
            return candidate, True
    return current_sl, False


def check_ist_rollover(
    saved_day_ist: str,
    current_cash: float,
) -> Tuple[bool, str, float, bool]:
    """
    If IST calendar date changed, reset day_start_equity and clear daily kill switch.
    Returns (rolled_over, active_day_ist, new_day_start_equity, reset_kill_switch).
    """
    today = today_ist()
    if saved_day_ist and saved_day_ist != today:
        return True, today, float(current_cash), True
    return False, (saved_day_ist or today), float(current_cash), False
