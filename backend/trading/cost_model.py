"""
Gecko Trade — Realistic Cost Model & Explicitly Labeled Simulated Options P&L (Phase 4).
Never hides fees/taxes/slippage, and NEVER calls underlying × leverage "real options P&L".
"""
from __future__ import annotations

import math
from typing import Any, Dict

# Explicit per-market round-trip transaction cost schedules (transparent estimates)
COST_PROFILES: Dict[str, Dict[str, Any]] = {
    "CRYPTO": {
        "name": "Crypto Spot (taker + slippage)",
        "flat_per_side": 0.0,
        "brokerage_pct_side": 0.10,   # 0.10% taker fee per side
        "stt_pct_sell": 0.0,
        "exchange_gst_pct_side": 0.0,
        "stamp_pct_buy": 0.0,
        "slippage_pct_side": 0.05,    # 0.05% per side
        "note": "0.10% taker fee + 0.05% slippage per side = ~0.30% round-trip on notional.",
    },
    "INDIA_EQUITY": {
        "name": "India Equity Intraday (est.)",
        "flat_per_side": 20.0,        # ₹20 flat or 0.03%, whichever is lower (approximated safely)
        "brokerage_pct_side": 0.03,
        "stt_pct_sell": 0.025,
        "exchange_gst_pct_side": 0.004,
        "stamp_pct_buy": 0.003,
        "slippage_pct_side": 0.04,
        "note": "Up to ₹20/side brokerage + 0.025% STT (sell) + exchange/GST/stamp + 0.04% slippage/side.",
    },
    "INDIA_FNO_SIM": {
        "name": "India F&O Simulated (underlying proxy)",
        "flat_per_side": 20.0,
        "brokerage_pct_side": 0.0,
        "stt_pct_sell": 0.02,         # Conservative index futures/options proxy on notional
        "exchange_gst_pct_side": 0.004,
        "stamp_pct_buy": 0.002,
        "slippage_pct_side": 0.04,
        "note": "₹20/side flat brokerage + taxes + 0.04% slippage/side. Real option premium chain unavailable on free feeds.",
    },
    "US_EQUITY": {
        "name": "US Equity / Index (est.)",
        "flat_per_side": 0.0,
        "brokerage_pct_side": 0.0,
        "stt_pct_sell": 0.003,        # SEC/TAF rough estimate
        "exchange_gst_pct_side": 0.0,
        "stamp_pct_buy": 0.0,
        "slippage_pct_side": 0.03,
        "note": "$0 brokerage + ~0.003% regulatory sell fee + 0.03% slippage/side.",
    },
}


def pick_cost_profile(asset: Dict[str, Any]) -> Dict[str, Any]:
    country = (asset.get("country") or "").upper()
    cat = (asset.get("cat") or "").upper()
    if country == "CRYPTO":
        return COST_PROFILES["CRYPTO"]
    if country == "INDIA":
        return COST_PROFILES["INDIA_FNO_SIM"] if "F&O" in cat else COST_PROFILES["INDIA_EQUITY"]
    return COST_PROFILES["US_EQUITY"]


def compute_round_trip_costs(
    notional: float,
    asset: Dict[str, Any],
    *,
    is_option_premium: bool = False,
) -> Dict[str, float]:
    """Return itemized brokerage, taxes, slippage, and total round-trip cost in account currency."""
    n = max(0.0, float(notional))
    prof = pick_cost_profile(asset)
    if prof["name"].startswith("India Equity"):
        brok_side = min(prof["flat_per_side"], n * (prof["brokerage_pct_side"] / 100.0))
        brokerage = brok_side * 2.0
    elif prof["flat_per_side"] > 0:
        brokerage = prof["flat_per_side"] * 2.0
    else:
        brokerage = n * (prof["brokerage_pct_side"] / 100.0) * 2.0

    # Option buyers pay higher STT (0.1% on sell premium) & wider bid-ask slippage (~0.35%/side)
    stt_pct = 0.10 if (is_option_premium and asset.get("country") == "INDIA") else prof["stt_pct_sell"]
    slip_pct = max(prof["slippage_pct_side"], 0.35) if is_option_premium else prof["slippage_pct_side"]

    taxes = (
        n * (stt_pct / 100.0)
        + n * (prof["exchange_gst_pct_side"] / 100.0) * 2.0
        + n * (prof["stamp_pct_buy"] / 100.0)
        + (brokerage * 0.18 if asset.get("country") == "INDIA" else 0.0)
    )
    slippage = n * (slip_pct / 100.0) * 2.0
    total = brokerage + taxes + slippage
    return {
        "brokerage": round(brokerage, 2),
        "taxes": round(taxes, 2),
        "slippage": round(slippage, 2),
        "total_cost": round(total, 2),
        "cost_pct_of_notional": round((total / n) * 100.0, 4) if n > 0 else 0.0,
    }


def simulate_option_pnl(
    *,
    entry_price: float,
    exit_price: float,
    side: str,
    bars_held: int,
    bar_minutes: int,
    atr_pct: float,
    notional_budget: float,
    days_to_expiry: float = 5.0,
) -> Dict[str, Any]:
    """
    Transparent analytical ATM Option P&L estimator (Delta + Gamma - Theta).
    ALWAYS clearly labeled SIMULATED because real exchange option chains / IV are unavailable free.
    """
    if entry_price <= 0 or notional_budget <= 0:
        return {"pnl_label": "SIMULATED_OPTIONS_MODEL", "net_pnl": 0.0, "est_entry_prem": 0.0, "est_exit_prem": 0.0}

    # Estimate annualized IV conservatively from recent bar ATR%
    bars_per_day = max(1.0, (24.0 * 60.0 if bar_minutes >= 60 else 375.0) / max(bar_minutes, 1))
    daily_vol = max(0.004, min(0.12, (atr_pct / 100.0) * math.sqrt(bars_per_day)))
    dte = max(0.5, days_to_expiry)
    # ATM BS approximation: premium ≈ 0.3989 * S * sigma_daily * sqrt(DTE)
    est_entry_prem = max(entry_price * 0.003, 0.3989 * entry_price * daily_vol * math.sqrt(dte))

    move = (exit_price - entry_price) if side == "CE" else (entry_price - exit_price)
    move_abs = move / entry_price
    delta = 0.50
    gamma_term = 0.5 * (0.28 / max(daily_vol * math.sqrt(dte), 0.005)) * (move_abs ** 2) * entry_price
    # Theta decay proportional to time held vs remaining DTE
    days_held = (max(0, bars_held) * max(1, bar_minutes)) / (24.0 * 60.0)
    theta_decay = est_entry_prem * (1.0 - math.sqrt(max(0.05, (dte - min(days_held, dte * 0.9)) / dte)))

    est_exit_prem = max(0.01, est_entry_prem + delta * move + gamma_term - theta_decay)
    qty = notional_budget / est_entry_prem
    gross_pnl = (est_exit_prem - est_entry_prem) * qty
    # Cap option buyer loss at premium paid (100% of notional_budget)
    gross_pnl = max(-notional_budget, gross_pnl)
    return {
        "pnl_label": "SIMULATED_OPTIONS_MODEL (estimated Delta/Gamma/Theta — NOT real option chain)",
        "est_entry_prem": round(est_entry_prem, 2),
        "est_exit_prem": round(est_exit_prem, 2),
        "delta_used": delta,
        "theta_decay_est": round(theta_decay * qty, 2),
        "gross_pnl": round(gross_pnl, 2),
    }
