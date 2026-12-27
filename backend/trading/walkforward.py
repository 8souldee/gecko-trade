"""
Gecko Trade — Walk-Forward Candle-by-Candle Backtester & Probability Calibrator (Phase 4).
Key rigor:
- Probability = P(hit Target before Stop Loss within N candles)
- Enters at next candle's OPEN (zero close-fill look-ahead)
- If BOTH Target and Stop Loss hit inside one candle -> ALWAYS counted as a LOSS
- Full brokerage, taxes/STT/GST/stamp, and slippage deducted on every trade
- Expanding 3-fold walk-forward validation on untouched future test windows
- Laplace-smoothed probability buckets fitted ONLY on train folds (NO fake 52-74% clamp!)
- Reports Brier score, reliability bins, sample size, post-fee expectancy & edge verdict
- Outputs WAIT when no proven post-fee edge exists on unseen data. Never promises profit.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from indicators import calc_bollinger, calc_ema, clamp
from trading.cost_model import compute_round_trip_costs, pick_cost_profile, simulate_option_pnl

DISCLAIMER = "Paper simulation only — past walk-forward results do not guarantee or promise future profit."
INTERVAL_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "60m": 60, "1d": 1440}


def _precompute(candles: List[Dict[str, Any]]) -> Dict[str, List[float]]:
    n = len(candles)
    closes = [float(c["c"]) for c in candles]
    e9 = calc_ema(closes, 9)
    e21 = calc_ema(closes, 21)
    e50 = calc_ema(closes, 50)
    bb = calc_bollinger(closes, 20, 2.0)

    rsis = [50.0] * n
    if n >= 16:
        gains = sum(max(0.0, closes[i] - closes[i - 1]) for i in range(1, 15))
        losses = sum(max(0.0, closes[i - 1] - closes[i]) for i in range(1, 15))
        ag, al = gains / 14.0, losses / 14.0
        rsis[14] = 50.0 if (ag == 0 and al == 0) else (100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al))
        for i in range(15, n):
            d = closes[i] - closes[i - 1]
            ag = (ag * 13.0 + (d if d > 0 else 0.0)) / 14.0
            al = (al * 13.0 + (-d if d < 0 else 0.0)) / 14.0
            rsis[i] = 50.0 if (ag == 0 and al == 0) else (100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al))

    atrs = [closes[0] * 0.005] * n
    tr_sum = 0.0
    for i in range(1, n):
        pc = closes[i - 1]
        tr = max(candles[i]["h"] - candles[i]["l"], abs(candles[i]["h"] - pc), abs(candles[i]["l"] - pc))
        if i <= 14:
            tr_sum += tr
            atrs[i] = tr_sum / i
        else:
            atrs[i] = (atrs[i - 1] * 13.0 + tr) / 14.0

    adx_s = [20.0] * n
    pdi_s = [20.0] * n
    mdi_s = [20.0] * n
    s_tr = s_p = s_m = 0.0
    dxs: List[float] = []
    adx_v = 20.0
    for i in range(1, n):
        up = candles[i]["h"] - candles[i - 1]["h"]
        dn = candles[i - 1]["l"] - candles[i]["l"]
        pd = up if (up > dn and up > 0) else 0.0
        md = dn if (dn > up and dn > 0) else 0.0
        pc = closes[i - 1]
        tr = max(candles[i]["h"] - candles[i]["l"], abs(candles[i]["h"] - pc), abs(candles[i]["l"] - pc))
        if i <= 14:
            s_tr += tr; s_p += pd; s_m += md
        else:
            s_tr = s_tr - s_tr / 14.0 + tr
            s_p = s_p - s_p / 14.0 + pd
            s_m = s_m - s_m / 14.0 + md
        if i >= 14:
            pdi = 100.0 * s_p / (s_tr or 1e-9)
            mdi = 100.0 * s_m / (s_tr or 1e-9)
            dx = 100.0 * abs(pdi - mdi) / max(pdi + mdi, 1e-9)
            dxs.append(dx)
            if len(dxs) == 14:
                adx_v = sum(dxs) / 14.0
            elif len(dxs) > 14:
                adx_v = (adx_v * 13.0 + dx) / 14.0
            adx_s[i] = clamp(adx_v, 0.0, 100.0)
            pdi_s[i] = pdi
            mdi_s[i] = mdi

    bb_z = [0.0] * n
    bb_w = [0.0] * n
    for i in range(19, n):
        mid = bb["mid"][i]
        sd = (bb["upper"][i] - mid) / 2.0
        bb_z[i] = (closes[i] - mid) / sd if sd > 1e-9 else 0.0
        bb_w[i] = (4.0 * sd) / mid if mid > 0 else 0.0

    return {
        "closes": closes, "e9": e9, "e21": e21, "e50": e50,
        "rsi": rsis, "atr": atrs, "adx": adx_s, "pdi": pdi_s, "mdi": mdi_s,
        "bb_z": bb_z, "bb_w": bb_w,
    }


def _signal_and_quality(
    candles: List[Dict[str, Any]],
    ind: Dict[str, List[float]],
    i: int,
    strategy: str,
) -> Tuple[str, float]:
    """Return ('CE'|'PE'|'WAIT', raw_quality_0_to_100) using ONLY bars <= i."""
    c0, cp = candles[i], candles[i - 1]
    last, prev = c0["c"], cp["c"]
    r, rp = ind["rsi"][i], ind["rsi"][i - 1]
    a, atr = ind["adx"][i], ind["atr"][i]
    z, zp = ind["bb_z"][i], ind["bb_z"][i - 1]
    e9, e21, e50 = ind["e9"][i], ind["e21"][i], ind["e50"][i]
    pdi, mdi = ind["pdi"][i], ind["mdi"][i]

    side = "WAIT"
    if strategy == "PB":
        if a >= 18:
            e50p = ind["e50"][max(0, i - 8)]
            if e21 > e50 >= e50p and last > e50 and (abs(prev - e21) <= atr * 1.1 or c0["l"] <= e21 * 1.003) and last > prev and 44 <= r <= 67 and r > rp:
                side = "CE"
            elif e21 < e50 <= e50p and last < e50 and (abs(prev - e21) <= atr * 1.1 or c0["h"] >= e21 * 0.997) and last < prev and 33 <= r <= 56 and r < rp:
                side = "PE"
    elif strategy == "MR":
        if a <= 36:
            rng = max(c0["h"] - c0["l"], 1e-9)
            lw = (min(c0["o"], c0["c"]) - c0["l"]) / rng
            uw = (c0["h"] - max(c0["o"], c0["c"])) / rng
            if (zp <= -1.55 or z <= -1.55) and (r <= 39 or rp <= 35) and (last > prev or lw >= 0.40):
                side = "CE"
            elif (zp >= 1.55 or z >= 1.55) and (r >= 61 or rp >= 65) and (last < prev or uw >= 0.40):
                side = "PE"
    elif strategy == "SQ":
        if i >= 50:
            ws = sorted(ind["bb_w"][i - 30 : i])
            th = ws[int(len(ws) * 0.35)]
            if ind["bb_w"][i - 1] <= th or ind["bb_w"][i - 2] <= th:
                hi10 = max(x["h"] for x in candles[i - 10 : i])
                lo10 = min(x["l"] for x in candles[i - 10 : i])
                if last > hi10:
                    side = "CE"
                elif last < lo10:
                    side = "PE"
    elif strategy == "MOM":
        if a >= 20 and 30 <= r <= 70 and abs(z) < 1.8:
            if last > e9 > e21 > e50 and pdi > mdi and r >= 53:
                side = "CE"
            elif last < e9 < e21 < e50 and mdi > pdi and r <= 47:
                side = "PE"

    if side == "WAIT":
        return "WAIT", 0.0

    # Raw uncalibrated alignment score (0..100) for bucketing on train slice
    adx_part = clamp((a - 15.0) * 2.2, 0.0, 40.0)
    di_spread = clamp(abs(pdi - mdi) * 1.4, 0.0, 30.0)
    ema_gap = clamp((abs(e9 - e21) / max(last, 1e-9)) * 2500.0, 0.0, 30.0)
    return side, round(adx_part + di_spread + ema_gap, 1)


def simulate_barrier_trade(
    *,
    candles: List[Dict[str, Any]],
    entry_idx: int,
    side: str,
    atr: float,
    asset: Dict[str, Any],
    horizon: int = 16,
    sl_atr_mult: float = 1.5,
    tp_rr: float = 2.0,
    notional: float = 25000.0,
    bar_minutes: int = 60,
    include_costs: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    Simulate one trade candle-by-candle starting at candles[entry_idx]['o'] (zero look-ahead).
    If BOTH SL and Target touch in the same candle -> ALWAYS count as a LOSS (SL_BOTH_HIT).
    """
    if entry_idx >= len(candles):
        return None
    entry = float(candles[entry_idx]["o"])
    if entry <= 0:
        return None

    stop_dist = max(atr * sl_atr_mult, entry * 0.0025)
    tp_dist = stop_dist * tp_rr
    sl = entry - stop_dist if side == "CE" else entry + stop_dist
    tp = entry + tp_dist if side == "CE" else entry - tp_dist

    end_idx = min(len(candles) - 1, entry_idx + max(1, horizon) - 1)
    exit_price = float(candles[end_idx]["c"])
    exit_idx = end_idx
    reason = "TIME_EXIT"
    hit_tp_before_sl = 0
    both_hit = False

    for j in range(entry_idx, end_idx + 1):
        bar = candles[j]
        hi, lo = float(bar["h"]), float(bar["l"])
        if side == "CE":
            hit_sl = lo <= sl
            hit_tp = hi >= tp
        else:
            hit_sl = hi >= sl
            hit_tp = lo <= tp

        if hit_sl and hit_tp:
            # Conservative pessimistic rule: both touched in same candle => LOSS!
            exit_price = sl
            exit_idx = j
            reason = "SL_BOTH_HIT"
            hit_tp_before_sl = 0
            both_hit = True
            break
        if hit_sl:
            exit_price = sl
            exit_idx = j
            reason = "SL_HIT"
            hit_tp_before_sl = 0
            break
        if hit_tp:
            exit_price = tp
            exit_idx = j
            reason = "TP_HIT"
            hit_tp_before_sl = 1
            break

    direction = 1.0 if side == "CE" else -1.0
    move_pct = ((exit_price - entry) / entry) * direction
    gross_pnl = notional * move_pct
    costs = compute_round_trip_costs(notional, asset) if include_costs else {
        "brokerage": 0.0, "taxes": 0.0, "slippage": 0.0, "total_cost": 0.0, "cost_pct_of_notional": 0.0,
    }
    net_pnl = gross_pnl - costs["total_cost"]
    bars_held = (exit_idx - entry_idx) + 1
    atr_pct = (atr / entry) * 100.0 if entry > 0 else 0.5
    opt_sim = simulate_option_pnl(
        entry_price=entry,
        exit_price=exit_price,
        side=side,
        bars_held=bars_held,
        bar_minutes=bar_minutes,
        atr_pct=atr_pct,
        notional_budget=notional,
    )
    opt_costs = compute_round_trip_costs(notional, asset, is_option_premium=True) if include_costs else {"total_cost": 0.0}
    opt_net = opt_sim["gross_pnl"] - opt_costs["total_cost"]

    return {
        "entry_idx": entry_idx,
        "exit_idx": exit_idx,
        "entry_ts": int(candles[entry_idx]["t"]),
        "exit_ts": int(candles[exit_idx]["t"]),
        "side": side,
        "entry": round(entry, asset["dec"]),
        "exit": round(exit_price, asset["dec"]),
        "sl": round(sl, asset["dec"]),
        "tp": round(tp, asset["dec"]),
        "reason": reason,
        "both_hit": both_hit,
        "hit_tp_before_sl": hit_tp_before_sl,
        "bars_held": bars_held,
        "gross_pnl": round(gross_pnl, 2),
        "fees_taxes": round(costs["brokerage"] + costs["taxes"], 2),
        "slippage": round(costs["slippage"], 2),
        "total_cost": round(costs["total_cost"], 2),
        "net_pnl": round(net_pnl, 2),
        "ret_pct_after_cost": round((net_pnl / notional) * 100.0, 4) if notional > 0 else 0.0,
        "sim_option_net_pnl": round(opt_net, 2),
        "sim_option_label": "SIMULATED_OPTIONS_MODEL",
    }


def _run_slice_strategy(
    candles: List[Dict[str, Any]],
    ind: Dict[str, List[float]],
    asset: Dict[str, Any],
    strategy: str,
    start_i: int,
    end_i: int,
    *,
    horizon: int,
    sl_atr_mult: float,
    tp_rr: float,
    notional: float,
    bar_minutes: int,
    include_costs: bool,
) -> List[Dict[str, Any]]:
    trades: List[Dict[str, Any]] = []
    i = max(55, start_i)
    limit = min(len(candles) - 2, end_i - 1)
    while i < limit:
        side, qual = _signal_and_quality(candles, ind, i, strategy)
        if side == "WAIT":
            i += 1
            continue
        t = simulate_barrier_trade(
            candles=candles,
            entry_idx=i + 1,
            side=side,
            atr=ind["atr"][i],
            asset=asset,
            horizon=horizon,
            sl_atr_mult=sl_atr_mult,
            tp_rr=tp_rr,
            notional=notional,
            bar_minutes=bar_minutes,
            include_costs=include_costs,
        )
        if t is None:
            break
        t["strategy"] = strategy
        t["quality"] = qual
        trades.append(t)
        # No overlapping trades — advance past exit bar
        i = max(i + 1, t["exit_idx"] + 1)
    return trades


def _bucket_name(qual: float) -> str:
    if qual < 35.0:
        return "LOW"
    if qual < 60.0:
        return "MID"
    return "HIGH"


def _fit_calibration(train_trades: List[Dict[str, Any]]) -> Dict[str, float]:
    """Laplace-smoothed P(TP before SL in N candles) per bucket strictly from train data."""
    buckets = {"LOW": [0, 0], "MID": [0, 0], "HIGH": [0, 0]}
    all_hits = sum(t["hit_tp_before_sl"] for t in train_trades)
    all_n = len(train_trades)
    prior = (all_hits + 1.0) / (all_n + 2.0) if all_n > 0 else 0.33
    for t in train_trades:
        b = _bucket_name(t["quality"])
        buckets[b][0] += t["hit_tp_before_sl"]
        buckets[b][1] += 1
    out: Dict[str, float] = {}
    for b, (hits, cnt) in buckets.items():
        # Empirical Bayes shrinkage toward overall train rate so small bins don't swing wildly
        out[b] = round((hits + 2.0 * prior) / (cnt + 2.0), 4)
    return out


def _summarize_trades(trades: List[Dict[str, Any]], start_capital: float) -> Dict[str, Any]:
    cash = start_capital
    peak = start_capital
    max_dd = 0.0
    curve = [round(cash, 2)]
    for t in trades:
        cash += t["net_pnl"]
        curve.append(round(cash, 2))
        if cash > peak:
            peak = cash
        dd = ((peak - cash) / peak) * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd

    n = len(trades)
    wins = sum(1 for t in trades if t["net_pnl"] > 0)
    losses = n - wins
    tp_hits = sum(1 for t in trades if t["hit_tp_before_sl"] == 1)
    both_hits = sum(1 for t in trades if t["both_hit"])
    time_exits = sum(1 for t in trades if t["reason"] == "TIME_EXIT")
    gw = sum(t["net_pnl"] for t in trades if t["net_pnl"] > 0)
    gl = abs(sum(t["net_pnl"] for t in trades if t["net_pnl"] <= 0))
    pf = round(gw / gl, 2) if gl > 0 else (99.0 if gw > 0 else 0.0)
    expectancy_pct = round(sum(t["ret_pct_after_cost"] for t in trades) / n, 4) if n else 0.0
    avg_win = round(gw / wins, 2) if wins else 0.0
    avg_loss = round(-gl / losses, 2) if losses else 0.0
    gross_pnl = round(sum(t["gross_pnl"] for t in trades), 2)
    fees = round(sum(t["fees_taxes"] for t in trades), 2)
    slip = round(sum(t["slippage"] for t in trades), 2)
    opt_net = round(sum(t["sim_option_net_pnl"] for t in trades), 2)

    return {
        "trades_count": n,
        "wins": wins,
        "losses": losses,
        "tp_before_sl_hits": tp_hits,
        "tp_before_sl_pct": round((tp_hits / n) * 100.0, 1) if n else 0.0,
        "both_hit_losses": both_hits,
        "time_exits": time_exits,
        "win_rate": round((wins / n) * 100.0, 1) if n else 0.0,
        "profit_factor": pf,
        "expectancy_pct": expectancy_pct,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "gross_pnl": gross_pnl,
        "total_fees_taxes": fees,
        "total_slippage": slip,
        "net_pnl": round(cash - start_capital, 2),
        "return_pct": round(((cash - start_capital) / start_capital) * 100.0, 2) if start_capital else 0.0,
        "max_dd_pct": round(max_dd, 2),
        "sim_option_net_pnl": opt_net,
        "equity_curve": curve,
    }


def run_walkforward_backtest(
    candles: List[Dict[str, Any]],
    asset: Dict[str, Any],
    *,
    interval: str = "1h",
    horizon: int = 16,
    sl_atr_mult: float = 1.5,
    tp_rr: float = 2.0,
    start_capital: float = 100000.0,
    position_pct: float = 25.0,
    include_costs: bool = True,
) -> Dict[str, Any]:
    """
    3-fold expanding walk-forward test on untouched future test windows.
    NO look-ahead, NO artificial 52-74% probability clamp, honest post-fee verdict.
    """
    cost_prof = pick_cost_profile(asset)
    prob_def = f"Chance of hitting +{sl_atr_mult * tp_rr:.1f}x ATR Target before -{sl_atr_mult:.1f}x ATR Stop Loss within {horizon} candles"
    if len(candles) < 160:
        return {
            "asset": asset["name"],
            "symbol": asset["symbol"],
            "interval": interval,
            "bars_total": len(candles),
            "pnl_label": "SIMULATED_UNDERLYING_LINEAR (1x notional, after fees & slippage)",
            "sim_option_label": "SIMULATED_OPTIONS_MODEL (estimated Delta/Gamma/Theta — NOT real option chain)",
            "cost_profile": cost_prof["name"],
            "cost_note": cost_prof["note"],
            "probability_definition": prob_def,
            "trades_count": 0,
            "edge_verdict": "UNPROVEN_LOW_SAMPLE",
            "recommended_action": "WAIT",
            "sample_reliability": f"INSUFFICIENT ({len(candles)}/160 bars minimum for walk-forward)",
            "calibrated_prob_pct": None,
            "disclaimer": DISCLAIMER,
            "folds": [],
            "trades": [],
            "equity_curve": [start_capital],
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "net_pnl": 0.0,
            "max_dd_pct": 0.0,
        }

    bar_min = INTERVAL_MINUTES.get(interval.lower(), 60)
    ind = _precompute(candles)
    n = len(candles)
    notional = start_capital * (max(1.0, min(50.0, position_pct)) / 100.0)
    strategies = ("PB", "MR", "SQ", "MOM")

    # 3 expanding folds: train [0:40%]->test [40%:60%], [0:60%]->[60%:80%], [0:80%]->[80%:100%]
    cuts = [int(n * 0.40), int(n * 0.60), int(n * 0.80), n]
    fold_reports: List[Dict[str, Any]] = []
    oos_trades: List[Dict[str, Any]] = []
    last_cal: Dict[str, float] = {}
    last_strat = "WAIT"

    for f_idx in range(3):
        train_end = cuts[f_idx]
        test_end = cuts[f_idx + 1]
        best_s = "WAIT"
        best_score = -1e9
        best_train_trades: List[Dict[str, Any]] = []

        for st in strategies:
            tr_trades = _run_slice_strategy(
                candles, ind, asset, st, 55, train_end,
                horizon=horizon, sl_atr_mult=sl_atr_mult, tp_rr=tp_rr,
                notional=notional, bar_minutes=bar_min, include_costs=include_costs,
            )
            if len(tr_trades) < 10:
                continue
            tr_sum = _summarize_trades(tr_trades, start_capital)
            if tr_sum["expectancy_pct"] > 0 and tr_sum["profit_factor"] >= 1.05 and tr_sum["expectancy_pct"] > best_score:
                best_score = tr_sum["expectancy_pct"]
                best_s = st
                best_train_trades = tr_trades

        cal = _fit_calibration(best_train_trades) if best_s != "WAIT" else {}
        fold_test_trades: List[Dict[str, Any]] = []
        if best_s != "WAIT":
            raw_test = _run_slice_strategy(
                candles, ind, asset, best_s, train_end, test_end,
                horizon=horizon, sl_atr_mult=sl_atr_mult, tp_rr=tp_rr,
                notional=notional, bar_minutes=bar_min, include_costs=include_costs,
            )
            for t in raw_test:
                pred = cal.get(_bucket_name(t["quality"]), 0.33)
                t["fold"] = f_idx + 1
                t["pred_prob"] = round(pred, 4)
                t["brier"] = round((pred - t["hit_tp_before_sl"]) ** 2, 4)
                fold_test_trades.append(t)
                oos_trades.append(t)

        f_sum = _summarize_trades(fold_test_trades, start_capital)
        fold_reports.append({
            "fold": f_idx + 1,
            "train_bars": train_end,
            "test_bars": test_end - train_end,
            "selected_strategy": best_s,
            "train_trades": len(best_train_trades),
            "oos_trades": f_sum["trades_count"],
            "oos_net_pnl": f_sum["net_pnl"],
            "oos_pf": f_sum["profit_factor"],
            "oos_tp_pct": f_sum["tp_before_sl_pct"],
        })
        last_cal = cal
        last_strat = best_s

    overall = _summarize_trades(oos_trades, start_capital)
    oos_n = overall["trades_count"]
    brier = round(sum(t["brier"] for t in oos_trades) / oos_n, 4) if oos_n else None

    # Reliability bins strictly on untouched OOS trades
    bins: Dict[str, List[Dict[str, Any]]] = {"LOW": [], "MID": [], "HIGH": []}
    for t in oos_trades:
        bins[_bucket_name(t["quality"])].append(t)
    reliability_bins = [
        {
            "bucket": b,
            "n_trades": len(ts),
            "predicted_pct": round((sum(x["pred_prob"] for x in ts) / len(ts)) * 100.0, 1) if ts else None,
            "actual_tp_before_sl_pct": round((sum(x["hit_tp_before_sl"] for x in ts) / len(ts)) * 100.0, 1) if ts else None,
        }
        for b, ts in bins.items()
    ]

    if oos_n >= 100:
        sample_rel = f"HIGH (n={oos_n} unseen OOS trades)"
    elif oos_n >= 40:
        sample_rel = f"MEDIUM (n={oos_n} unseen OOS trades)"
    elif oos_n >= 15:
        sample_rel = f"LOW (n={oos_n} unseen OOS trades)"
    else:
        sample_rel = f"INSUFFICIENT (n={oos_n} unseen OOS trades)"

    if oos_n < 30:
        edge_verdict = "UNPROVEN_LOW_SAMPLE"
        rec_action = "WAIT"
    elif overall["profit_factor"] >= 1.15 and overall["expectancy_pct"] > 0 and overall["net_pnl"] > 0:
        edge_verdict = "PROVEN_OOS_EDGE"
        rec_action = "PAPER_CANDIDATE (still never guaranteed)"
    else:
        edge_verdict = "NO_EDGE"
        rec_action = "WAIT"

    # Current bar signal strictly from latest strategy if proven edge exists
    cur_sig = "WAIT"
    cur_prob_pct: Optional[float] = None
    if last_strat != "WAIT":
        s_now, q_now = _signal_and_quality(candles, ind, n - 1, last_strat)
        if s_now != "WAIT":
            if edge_verdict == "PROVEN_OOS_EDGE":
                cur_sig = s_now
                cur_prob_pct = round(last_cal.get(_bucket_name(q_now), 0.33) * 100.0, 1)
            else:
                # Honest rule: show WAIT when walk-forward shows no proven post-fee edge
                cur_sig = "WAIT"
                cur_prob_pct = round(last_cal.get(_bucket_name(q_now), 0.33) * 100.0, 1)

    return {
        "asset": asset["name"],
        "symbol": asset["symbol"],
        "cur": asset["cur"],
        "interval": interval,
        "bars_total": n,
        "horizon_candles": horizon,
        "sl_atr_mult": sl_atr_mult,
        "tp_rr": tp_rr,
        "notional_per_trade": round(notional, 2),
        "pnl_label": "SIMULATED_UNDERLYING_LINEAR (1x notional, after fees & slippage)",
        "sim_option_label": "SIMULATED_OPTIONS_MODEL (estimated Delta/Gamma/Theta — NOT real option chain)",
        "cost_profile": cost_prof["name"],
        "cost_note": cost_prof["note"],
        "probability_definition": prob_def,
        "same_candle_rule": "Both SL & Target touched in one candle -> ALWAYS counted as a LOSS",
        "edge_verdict": edge_verdict,
        "recommended_action": rec_action,
        "active_strategy": last_strat,
        "current_signal": cur_sig,
        "calibrated_prob_pct": cur_prob_pct,
        "sample_reliability": sample_rel,
        "brier_score": brier,
        "reliability_bins": reliability_bins,
        "folds": fold_reports,
        **overall,
        "trades": oos_trades[-25:][::-1],
        "disclaimer": DISCLAIMER,
    }
