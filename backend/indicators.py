"""
Gecko Trade — Micro Technicals & Forward Outlook ("What Lies Ahead") Engine.
Computes EMA, RSI, MACD, VWAP, Bollinger Bands, ATR, Support/Resistance,
Order-Flow Taker Delta, Market Regime, and Bull/Base/Bear Scenario Projections.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List


def clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def calc_ema(values: List[float], period: int) -> List[float]:
    if not values:
        return []
    k = 2.0 / (period + 1)
    out = [values[0]]
    for i in range(1, len(values)):
        out.append(values[i] * k + out[i - 1] * (1.0 - k))
    return out


def calc_rsi(values: List[float], period: int = 14) -> float:
    if len(values) < period + 1:
        return 50.0
    gains = 0.0
    losses = 0.0
    for i in range(1, period + 1):
        diff = values[i] - values[i - 1]
        if diff >= 0:
            gains += diff
        else:
            losses -= diff
    avg_g = gains / period
    avg_l = losses / period
    for i in range(period + 1, len(values)):
        diff = values[i] - values[i - 1]
        avg_g = (avg_g * (period - 1) + (diff if diff > 0 else 0.0)) / period
        avg_l = (avg_l * (period - 1) + (-diff if diff < 0 else 0.0)) / period
    if avg_g == 0 and avg_l == 0:
        return 50.0
    if avg_l == 0:
        return 100.0
    rs = avg_g / avg_l
    return 100.0 - (100.0 / (1.0 + rs))


def calc_vwap(candles: List[Dict[str, Any]]) -> List[float]:
    pv = 0.0
    vol = 0.0
    out: List[float] = []
    for c in candles:
        typ = (c["h"] + c["l"] + c["c"]) / 3.0
        v = max(c.get("v", 1.0), 1e-9)
        pv += typ * v
        vol += v
        out.append(pv / vol)
    return out


def calc_bollinger(values: List[float], period: int = 20, mult: float = 2.0) -> Dict[str, List[float]]:
    upper: List[float] = []
    mid: List[float] = []
    lower: List[float] = []
    for i in range(len(values)):
        start = max(0, i - period + 1)
        window = values[start : i + 1]
        mean = sum(window) / len(window)
        var = sum((x - mean) ** 2 for x in window) / len(window)
        std = math.sqrt(var)
        mid.append(mean)
        upper.append(mean + mult * std)
        lower.append(mean - mult * std)
    return {"upper": upper, "mid": mid, "lower": lower}


def calc_atr(candles: List[Dict[str, Any]], period: int = 14) -> float:
    if len(candles) < 2:
        return candles[0]["c"] * 0.005 if candles else 1.0
    trs: List[float] = []
    for i in range(1, len(candles)):
        prev_c = candles[i - 1]["c"]
        h = candles[i]["h"]
        l = candles[i]["l"]
        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
    window = trs[-period:]
    return sum(window) / len(window)


def calc_supertrend(candles: List[Dict[str, Any]], period: int = 10, mult: float = 3.0) -> Dict[str, Any]:
    if len(candles) < 3:
        return {"line": [c["c"] for c in candles], "dir": [1 for _ in candles], "current_dir": "BULL"}
    trs: List[float] = [candles[0]["h"] - candles[0]["l"]]
    for i in range(1, len(candles)):
        pc = candles[i - 1]["c"]
        trs.append(max(candles[i]["h"] - candles[i]["l"], abs(candles[i]["h"] - pc), abs(candles[i]["l"] - pc)))
    atrs: List[float] = []
    for i in range(len(trs)):
        w = trs[max(0, i - period + 1) : i + 1]
        atrs.append(sum(w) / len(w))

    final_upper: List[float] = []
    final_lower: List[float] = []
    st_line: List[float] = []
    st_dir: List[int] = []

    for i, c in enumerate(candles):
        hl2 = (c["h"] + c["l"]) / 2.0
        bu = hl2 + mult * atrs[i]
        bl = hl2 - mult * atrs[i]
        if i == 0:
            final_upper.append(bu)
            final_lower.append(bl)
            st_dir.append(1)
            st_line.append(bl)
            continue
        pc = candles[i - 1]["c"]
        fu = bu if (bu < final_upper[i - 1] or pc > final_upper[i - 1]) else final_upper[i - 1]
        fl = bl if (bl > final_lower[i - 1] or pc < final_lower[i - 1]) else final_lower[i - 1]
        final_upper.append(fu)
        final_lower.append(fl)
        if st_dir[i - 1] == 1:
            d = -1 if c["c"] < fl else 1
        else:
            d = 1 if c["c"] > fu else -1
        st_dir.append(d)
        st_line.append(fl if d == 1 else fu)

    return {
        "line": st_line,
        "dir": st_dir,
        "current_dir": "BULL" if st_dir[-1] == 1 else "BEAR",
        "flipped": len(st_dir) >= 2 and st_dir[-1] != st_dir[-2],
    }


def calc_adx_di(candles: List[Dict[str, Any]], period: int = 14) -> Dict[str, float]:
    if len(candles) < period * 2:
        return {"adx": 20.0, "pdi": 20.0, "mdi": 20.0}
    plus_dm, minus_dm, tr_list = [], [], []
    for i in range(1, len(candles)):
        up_move = candles[i]["h"] - candles[i - 1]["h"]
        dn_move = candles[i - 1]["l"] - candles[i]["l"]
        plus_dm.append(up_move if (up_move > dn_move and up_move > 0) else 0.0)
        minus_dm.append(dn_move if (dn_move > up_move and dn_move > 0) else 0.0)
        pc = candles[i - 1]["c"]
        tr_list.append(max(candles[i]["h"] - candles[i]["l"], abs(candles[i]["h"] - pc), abs(candles[i]["l"] - pc)))
    s_tr = sum(tr_list[:period])
    s_p = sum(plus_dm[:period])
    s_m = sum(minus_dm[:period])
    dxs: List[float] = []
    p_di = 20.0
    m_di = 20.0
    for i in range(period, len(tr_list)):
        if i > period:
            s_tr = s_tr - (s_tr / period) + tr_list[i]
            s_p = s_p - (s_p / period) + plus_dm[i]
            s_m = s_m - (s_m / period) + minus_dm[i]
        p_di = 100.0 * (s_p / (s_tr or 1e-9))
        m_di = 100.0 * (s_m / (s_tr or 1e-9))
        dxs.append(100.0 * (abs(p_di - m_di) / max(p_di + m_di, 1e-9)))
    if not dxs:
        return {"adx": 20.0, "pdi": p_di, "mdi": m_di}
    init_n = min(period, len(dxs))
    adx = sum(dxs[:init_n]) / init_n
    for i in range(init_n, len(dxs)):
        adx = (adx * (period - 1) + dxs[i]) / period
    return {"adx": clamp(adx, 0.0, 100.0), "pdi": p_di, "mdi": m_di}


def calc_adx(candles: List[Dict[str, Any]], period: int = 14) -> float:
    return calc_adx_di(candles, period)["adx"]


def calc_bb_z(values: List[float], period: int = 20) -> float:
    w = values[-period:] if len(values) >= period else values
    if not w:
        return 0.0
    mean = sum(w) / len(w)
    std = math.sqrt(sum((x - mean) ** 2 for x in w) / len(w))
    return (values[-1] - mean) / std if std > 1e-9 else 0.0


def select_best_strategy(candles: List[Dict[str, Any]], horizon: int = 4) -> Dict[str, Any]:
    """Backtests 4 playbooks (PB, MR, SQ, MOM) on supplied candles and selects the best positive-edge strategy."""
    n = len(candles)
    if n < 70:
        return {"best": "WAIT", "best_label": "Low Data", "stats": {}, "current_signal": "WAIT"}
    closes = [c["c"] for c in candles]
    e9 = calc_ema(closes, 9)
    e21 = calc_ema(closes, 21)
    e50 = calc_ema(closes, 50)
    bb = calc_bollinger(closes, 20, 2.0)

    # Precompute Wilder RSI, ADX, ATR, BB-z & BB-width
    rsis = [50.0] * n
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
    tr_s = 0.0
    for i in range(1, n):
        pc = candles[i - 1]["c"]
        tr = max(candles[i]["h"] - candles[i]["l"], abs(candles[i]["h"] - pc), abs(candles[i]["l"] - pc))
        if i <= 14:
            tr_s += tr
            atrs[i] = tr_s / i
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
        pc = candles[i - 1]["c"]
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

    def sig_at(i: int, st: str) -> str:
        c0, cp = candles[i], candles[i - 1]
        last, prev = c0["c"], cp["c"]
        r, rp, a, atr = rsis[i], rsis[i - 1], adx_s[i], atrs[i]
        z, zp = bb_z[i], bb_z[i - 1]
        if st == "PB":
            if a < 18: return "WAIT"
            e50p = e50[max(0, i - 8)]
            if e21[i] > e50[i] >= e50p and last > e50[i] and (abs(prev - e21[i]) <= atr * 1.1 or c0["l"] <= e21[i] * 1.003) and last > prev and 44 <= r <= 67 and r > rp:
                return "CE"
            if e21[i] < e50[i] <= e50p and last < e50[i] and (abs(prev - e21[i]) <= atr * 1.1 or c0["h"] >= e21[i] * 0.997) and last < prev and 33 <= r <= 56 and r < rp:
                return "PE"
        elif st == "MR":
            if a > 36: return "WAIT"
            rng = max(c0["h"] - c0["l"], 1e-9)
            lw = (min(c0["o"], c0["c"]) - c0["l"]) / rng
            uw = (c0["h"] - max(c0["o"], c0["c"])) / rng
            if (zp <= -1.55 or z <= -1.55) and (r <= 39 or rp <= 35) and (last > prev or lw >= 0.40):
                return "CE"
            if (zp >= 1.55 or z >= 1.55) and (r >= 61 or rp >= 65) and (last < prev or uw >= 0.40):
                return "PE"
        elif st == "SQ":
            if i < 50: return "WAIT"
            ws = sorted(bb_w[i - 30 : i])
            th = ws[int(len(ws) * 0.35)]
            if not (bb_w[i - 1] <= th or bb_w[i - 2] <= th):
                return "WAIT"
            hi10 = max(x["h"] for x in candles[i - 10 : i])
            lo10 = min(x["l"] for x in candles[i - 10 : i])
            if last > hi10: return "CE"
            if last < lo10: return "PE"
        elif st == "MOM":
            if a < 20 or r > 70 or r < 30 or abs(z) >= 1.8:
                return "WAIT"
            if last > e9[i] > e21[i] > e50[i] and pdi_s[i] > mdi_s[i] and r >= 53:
                return "CE"
            if last < e9[i] < e21[i] < e50[i] and mdi_s[i] > pdi_s[i] and r <= 47:
                return "PE"
        return "WAIT"

    labels = {"PB": "Pullback", "MR": "Mean Rev", "SQ": "Squeeze", "MOM": "Momentum"}
    stats: Dict[str, Any] = {}
    for st in ("PB", "MR", "SQ", "MOM"):
        wins = losses = 0
        gw = gl = 0.0
        for i in range(55, n - horizon, 2):
            s = sig_at(i, st)
            if s == "WAIT":
                continue
            ret = ((closes[i + horizon] - closes[i]) / max(closes[i], 1e-9)) * (1.0 if s == "CE" else -1.0)
            if ret > 0:
                wins += 1; gw += ret
            else:
                losses += 1; gl += abs(ret)
        tot = wins + losses
        wr = round((wins / tot) * 100.0) if tot else 0
        pf = round(gw / gl, 2) if gl > 1e-9 else (9.9 if gw > 0 else 0.0)
        stats[st] = {"trades": tot, "wins": wins, "wr": wr, "pf": pf, "sig_now": sig_at(n - 1, st)}

    eligible = [(k, v) for k, v in stats.items() if v["trades"] >= 10 and v["pf"] >= 1.05]
    if eligible:
        best_k, best_v = max(eligible, key=lambda kv: kv[1]["pf"] * (0.7 + kv[1]["wr"] / 200.0))
        return {"best": best_k, "best_label": labels[best_k], "stats": stats, "current_signal": best_v["sig_now"]}
    return {"best": "WAIT", "best_label": "No Edge", "stats": stats, "current_signal": "WAIT"}


def calc_pivots(high: float, low: float, close: float, dec: int) -> Dict[str, float]:
    p = (high + low + close) / 3.0
    r1 = 2 * p - low
    s1 = 2 * p - high
    r2 = p + (high - low)
    s2 = p - (high - low)
    return {
        "P": round(p, dec),
        "R1": round(r1, dec),
        "S1": round(s1, dec),
        "R2": round(r2, dec),
        "S2": round(s2, dec),
    }


def calc_fib(high: float, low: float, dec: int) -> Dict[str, float]:
    diff = high - low
    return {
        "0.382": round(high - diff * 0.382, dec),
        "0.500": round(high - diff * 0.500, dec),
        "0.618": round(high - diff * 0.618, dec),
    }


def compute_micro_and_outlook(
    candles: List[Dict[str, Any]],
    asset: Dict[str, Any],
    macro_score: float,
    macro_regime: str,
    flow_ratio: float,
    weights: Dict[str, float] | None = None,
) -> Dict[str, Any]:
    closes = [c["c"] for c in candles]
    last = closes[-1]

    ema9 = calc_ema(closes, 9)
    ema21 = calc_ema(closes, 21)
    ema50 = calc_ema(closes, 50)
    ema12 = calc_ema(closes, 12)
    ema26 = calc_ema(closes, 26)
    macd_series = [ema12[i] - ema26[i] for i in range(len(closes))]
    macd_sig = calc_ema(macd_series, 9)
    macd_hist = macd_series[-1] - macd_sig[-1]

    vwap = calc_vwap(candles)
    bb = calc_bollinger(closes, 20, 2.0)
    rsi = calc_rsi(closes, 14)
    atr = calc_atr(candles, 14)
    atr_pct = (atr / last) * 100.0 if last else 0.0
    supertrend = calc_supertrend(candles, 10, 3.0)
    adx_info = calc_adx_di(candles, 14)
    adx = adx_info["adx"]
    bb_z = calc_bb_z(closes, 20)
    overbought = (rsi >= 70.0 and bb_z >= 1.7) or rsi >= 76.0
    oversold = (rsi <= 30.0 and bb_z <= -1.7) or rsi <= 24.0
    trend_quality = "OVERBOUGHT" if overbought else "OVERSOLD" if oversold else "STRONG TREND" if adx >= 28 else "TRENDING" if adx >= 18 else "CHOPPY"

    # Support & Resistance (last 35 candles)
    recent = candles[-35:] if len(candles) >= 35 else candles
    resistance = max(c["h"] for c in recent)
    support = min(c["l"] for c in recent)
    pivots = calc_pivots(resistance, support, last, asset["dec"])
    fib = calc_fib(resistance, support, asset["dec"])

    # Micro: Price structure + wick rejection / body momentum
    last_c = candles[-1]
    c_range = max(last_c["h"] - last_c["l"], 1e-9)
    body_pct = ((last_c["c"] - last_c["o"]) / c_range) * 100.0
    bb_width_pct = ((bb["upper"][-1] - bb["lower"][-1]) / last) * 100.0 if last else 0.0

    # Taker/Volume pressure (from live Binance taker buy volume if present)
    taker_buy_sum = 0.0
    vol_sum = 0.0
    for c in candles[-10:]:
        vol_sum += max(c.get("v", 1.0), 1e-9)
        if "tbv" in c and c["tbv"] is not None:
            taker_buy_sum += c["tbv"]
        else:
            rng = max(c["h"] - c["l"], 1e-9)
            taker_buy_sum += c.get("v", 1.0) * ((c["c"] - c["l"]) / rng)
    taker_buy_pct = (taker_buy_sum / vol_sum) * 100.0 if vol_sum else 50.0

    # --- Micro Factor Scores (-100..+100) ---
    ema_spread_pct = ((ema9[-1] - ema21[-1]) / last) * 100.0 if last else 0.0
    vwap_dist_pct = ((last - vwap[-1]) / last) * 100.0 if last else 0.0
    st_boost = 18.0 if supertrend["current_dir"] == "BULL" else -18.0
    trend_score = clamp(ema_spread_pct * 240.0 + vwap_dist_pct * 150.0 + st_boost, -100.0, 100.0)

    macd_norm = (macd_hist / max(atr, 1e-9)) * 110.0
    # Dampen chasing momentum in extreme RSI zones
    rsi_edge = (rsi - 50.0) * 2.1 if 30.0 <= rsi <= 70.0 else (0.0 if abs(bb_z) >= 1.7 else (rsi - 50.0) * 0.6)
    momentum_score = clamp(rsi_edge + macd_norm * 0.55, -100.0, 100.0)

    mtf_bits = (
        (1 if last >= ema9[-1] else -1)
        + (1 if ema9[-1] >= ema21[-1] else -1)
        + (1 if ema21[-1] >= ema50[-1] else -1)
    )
    mtf_score = clamp((mtf_bits / 3.0) * 85.0, -100.0, 100.0)
    mtf_label = "BULL" if mtf_bits >= 2 else "BEAR" if mtf_bits <= -2 else "MIX"

    flow_score = clamp(((taker_buy_pct - 50.0) * 2.5) + ((flow_ratio - 1.0) * 140.0), -100.0, 100.0)
    w = weights or {"trend": 0.28, "momentum": 0.22, "mtf": 0.14, "flow": 0.12, "macro": 0.24}
    w_micro_sum = (w["trend"] + w["momentum"] + w["mtf"] + w["flow"]) or 1.0
    micro_score = clamp(
        (trend_score * w["trend"] + momentum_score * w["momentum"] + mtf_score * w["mtf"] + flow_score * w["flow"]) / w_micro_sum,
        -100.0,
        100.0,
    )

    # Combined Micro + Macro Decision Score using live self-learned weights
    net_score = clamp(
        trend_score * w["trend"]
        + momentum_score * w["momentum"]
        + mtf_score * w["mtf"]
        + flow_score * w["flow"]
        + macro_score * w["macro"],
        -100.0,
        100.0,
    )
    confidence = int(round(clamp(50.0 + abs(net_score) * 0.24, 50.0, 74.0)))

    if overbought or oversold or adx < 18.0:
        signal = "WAIT"
        confidence = min(confidence, 55)
    elif net_score >= 22.0:
        signal = "CE"
    elif net_score <= -22.0:
        signal = "PE"
    else:
        signal = "WAIT"
        confidence = min(confidence, 55)

    # Micro vs Macro alignment conflict check
    conflict = (micro_score > 18 and macro_score < -18) or (micro_score < -18 and macro_score > 18)

    # Signal Quality Grade (A+, A, B, C, NO-TRADE)
    if signal == "WAIT":
        grade = "NO-TRADE"
    elif confidence >= 68 and not conflict and adx >= 25:
        grade = "A"
    elif confidence >= 60 and not conflict:
        grade = "B"
    else:
        grade = "C"

    step = asset["step"]
    atm_strike = round(last / step) * step
    risk_unit = max(atr * 1.45, last * 0.0025)
    target = last - risk_unit * 2.1 if signal == "PE" else last + risk_unit * 2.1
    stop_loss = last + risk_unit if signal == "PE" else last - risk_unit

    # Rough CE / PE Option Contract Picker (educational estimate based on ATR volatility)
    est_atm_prem = round(max(step * 0.35, atr * 2.6 + last * 0.0022), 2)
    est_itm_prem = round(est_atm_prem + step * 0.62, 2)
    est_otm_prem = round(max(step * 0.14, est_atm_prem * 0.56), 2)
    if signal == "WAIT":
        pick_text = "SKIP / WAIT — chop or low edge risks theta decay"
        recommended_strike = f"ATM {atm_strike}"
        est_prem = est_atm_prem
    elif grade in ("A+", "A"):
        pick_text = f"BUY {atm_strike} {signal} (ATM — balanced delta & theta)"
        recommended_strike = f"{atm_strike} {signal}"
        est_prem = est_atm_prem
    else:
        itm_strike = atm_strike - step if signal == "CE" else atm_strike + step
        pick_text = f"SAFER {itm_strike} {signal} (ITM, small size) or WAIT"
        recommended_strike = f"{itm_strike} {signal}"
        est_prem = est_itm_prem

    option_plan = {
        "recommendation": pick_text,
        "recommended_strike": recommended_strike,
        "side": signal,
        "est_premium": est_prem,
        "target_premium": round(est_prem * 1.45, 2),
        "sl_premium": round(est_prem * 0.72, 2),
        "breakeven": round(
            (atm_strike + est_atm_prem) if signal != "PE" else (atm_strike - est_atm_prem),
            asset["dec"],
        ),
        "choices": [
            {"tier": "ITM (Safer)", "strike": f"{atm_strike - step if signal != 'PE' else atm_strike + step} {signal if signal != 'WAIT' else 'CE'}", "est_prem": est_itm_prem, "delta": "~0.65"},
            {"tier": "ATM (Best)", "strike": f"{atm_strike} {signal if signal != 'WAIT' else 'CE'}", "est_prem": est_atm_prem, "delta": "~0.50"},
            {"tier": "OTM (High Risk)", "strike": f"{atm_strike + step if signal != 'PE' else atm_strike - step} {signal if signal != 'WAIT' else 'CE'}", "est_prem": est_otm_prem, "delta": "~0.32"},
        ],
    }

    if atr_pct > 1.0:
        vol_regime = "HIGH VOL"
    elif bb_width_pct < 0.8:
        vol_regime = "SQUEEZE"
    else:
        vol_regime = "NORMAL"

    # --- Forward Outlook ("What Lies Ahead") ---
    expected_move_1x = max(atr * 1.8, last * 0.003)
    expected_move_pct = (expected_move_1x / last) * 100.0 if last else 0.0

    bull_prob = int(round(clamp(50.0 + net_score * 0.38, 12.0, 82.0)))
    bear_prob = int(round(clamp(50.0 - net_score * 0.38, 12.0, 82.0)))
    base_prob = max(8, 100 - max(bull_prob, bear_prob) - int(min(bull_prob, bear_prob) * 0.55))
    total_p = bull_prob + base_prob + bear_prob
    bull_prob = int(round((bull_prob / total_p) * 100))
    bear_prob = int(round((bear_prob / total_p) * 100))
    base_prob = max(0, 100 - bull_prob - bear_prob)

    if signal == "CE":
        ahead_headline = f"Bullish continuation favored if price holds above {asset['cur']}{round(vwap[-1], asset['dec'])}"
        invalidation = f"Break below {asset['cur']}{round(stop_loss, asset['dec'])} weakens CE thesis"
    elif signal == "PE":
        ahead_headline = f"Bearish pressure favored while capped below {asset['cur']}{round(vwap[-1], asset['dec'])}"
        invalidation = f"Reclaim above {asset['cur']}{round(stop_loss, asset['dec'])} weakens PE thesis"
    else:
        ahead_headline = f"Range-bound watch between {asset['cur']}{round(support, asset['dec'])} and {asset['cur']}{round(resistance, asset['dec'])}"
        invalidation = "Wait for decisive candle close outside S/R or fresh macro catalyst"

    outlook = {
        "headline": ahead_headline,
        "invalidation": invalidation,
        "expected_move_abs": round(expected_move_1x, asset["dec"]),
        "expected_move_pct": round(expected_move_pct, 2),
        "vol_regime": vol_regime,
        "macro_regime": macro_regime,
        "trend_quality": trend_quality,
        "conflict": conflict,
        "scenarios": [
            {
                "name": "Bull Case",
                "prob": bull_prob,
                "target": round(last + expected_move_1x * 1.45, asset["dec"]),
                "trigger": f"Break above {asset['cur']}{round(resistance, asset['dec'])}",
            },
            {
                "name": "Base Case",
                "prob": base_prob,
                "target": round(last + (net_score / 100.0) * expected_move_1x * 0.4, asset["dec"]),
                "trigger": f"Consolidate near VWAP {asset['cur']}{round(vwap[-1], asset['dec'])}",
            },
            {
                "name": "Bear Case",
                "prob": bear_prob,
                "target": round(max(0.01, last - expected_move_1x * 1.45), asset["dec"]),
                "trigger": f"Break below {asset['cur']}{round(support, asset['dec'])}",
            },
        ],
    }

    return {
        "last": last,
        "signal": signal,
        "grade": grade,
        "confidence": confidence,
        "net_score": round(net_score, 1),
        "micro_score": round(micro_score, 1),
        "macro_score": round(macro_score, 1),
        "atm_strike": atm_strike,
        "target": round(target, asset["dec"]),
        "stop_loss": round(stop_loss, asset["dec"]),
        "option_plan": option_plan,
        "micro": {
            "rsi": round(rsi, 1),
            "macd_hist": round(macd_hist, 4 if asset["dec"] >= 2 else 2),
            "atr": round(atr, asset["dec"]),
            "atr_pct": round(atr_pct, 2),
            "adx": round(adx, 1),
            "trend_quality": trend_quality,
            "supertrend_dir": supertrend["current_dir"],
            "supertrend_flipped": supertrend["flipped"],
            "bb_width_pct": round(bb_width_pct, 2),
            "taker_buy_pct": round(taker_buy_pct, 1),
            "candle_body_pct": round(body_pct, 1),
            "trend_score": round(trend_score, 1),
            "momentum_score": round(momentum_score, 1),
            "mtf_score": round(mtf_score, 1),
            "mtf_label": mtf_label,
            "flow_score": round(flow_score, 1),
            "flow_ratio": round(flow_ratio, 2),
            "support": round(support, asset["dec"]),
            "resistance": round(resistance, asset["dec"]),
            "vwap": round(vwap[-1], asset["dec"]),
            "pivots": pivots,
            "fib": fib,
        },
        "series": {
            "ema9": [round(x, asset["dec"]) for x in ema9],
            "ema21": [round(x, asset["dec"]) for x in ema21],
            "vwap": [round(x, asset["dec"]) for x in vwap],
            "supertrend": [round(x, asset["dec"]) for x in supertrend["line"]],
            "supertrend_dir": supertrend["dir"],
            "bb_upper": [round(x, asset["dec"]) for x in bb["upper"]],
            "bb_lower": [round(x, asset["dec"]) for x in bb["lower"]],
        },
        "outlook": outlook,
        "adaptive": select_best_strategy(candles),
    }
