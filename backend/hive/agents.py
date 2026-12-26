"""
Gecko Trade — Phase 3 Hive Mind Specialist Agents.
Four independent agents sharing one data store:
  1. ChartAgent  — trend, momentum, volume/flow, volatility
  2. NewsAgent   — last 24h deduplicated news with 6h half-life age decay & event flags
  3. MacroAgent  — live global indices, India VIX, market session/holiday status
  4. RiskAgent   — hard veto gate (offline/stale data, closed market, event risk, chop, kill-switch)

Every agent emits: agent, direction, strength (0..100), signed_score (-100..+100),
trust (0..1), data_age_sec, status, reason, factors.
Stale or missing data is always surfaced and automatically lowers trust.
Core logic works 100% without Gemini.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from hive.news_engine import active_event_vetoes, annotate_news_for_now

Direction = str  # "BULLISH" | "BEARISH" | "NEUTRAL" | "VETO"


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _dir_from_score(score: float, threshold: float = 12.0) -> Direction:
    if score >= threshold:
        return "BULLISH"
    if score <= -threshold:
        return "BEARISH"
    return "NEUTRAL"


def make_vote(
    *,
    agent: str,
    direction: Direction,
    signed_score: float,
    trust: float,
    data_age_sec: Optional[float],
    status: str,
    reason: str,
    factors: Optional[Dict[str, Any]] = None,
    strength: Optional[float] = None,
) -> Dict[str, Any]:
    sc = round(_clamp(signed_score, -100.0, 100.0), 1)
    st = round(_clamp(strength if strength is not None else abs(sc), 0.0, 100.0), 1)
    return {
        "agent": agent,
        "direction": direction,
        "strength": st,
        "signed_score": sc,
        "trust": round(_clamp(trust, 0.0, 1.0), 2),
        "data_age_sec": round(data_age_sec, 1) if data_age_sec is not None else None,
        "status": status,
        "reason": reason[:220],
        "factors": factors or {},
    }


def _market_is_open(asset: Dict[str, Any], market_status: Optional[Dict[str, Any]]) -> bool:
    if asset.get("country") == "CRYPTO":
        return True
    if not market_status:
        return True
    markets = market_status.get("markets") or {}
    key = asset.get("country", "GLOBAL")
    entry = markets.get(key) or markets.get("GLOBAL")
    return bool(entry.get("open", True)) if isinstance(entry, dict) else True


def run_chart_agent(
    *,
    asset: Dict[str, Any],
    candles: List[Dict[str, Any]],
    feed_mode: str,
    last_error: Optional[str],
    micro: Dict[str, Any],
    market_status: Optional[Dict[str, Any]] = None,
    now_ts: Optional[float] = None,
) -> Dict[str, Any]:
    ref = float(now_ts if now_ts is not None else time.time())
    if not candles or len(candles) < 25 or feed_mode == "offline":
        return make_vote(
            agent="chart",
            direction="NEUTRAL",
            signed_score=0.0,
            trust=0.0,
            data_age_sec=None,
            status="offline",
            reason=f"Offline or insufficient real bars ({len(candles)}/25): {last_error or 'waiting for live feed'}",
            factors={"bars": len(candles), "feed_mode": feed_mode},
        )

    last_bar_ts = float(candles[-1]["t"]) / 1000.0
    age_sec = max(0.0, ref - last_bar_ts)
    is_crypto = asset.get("country") == "CRYPTO"
    market_open = _market_is_open(asset, market_status)

    # Freshness & trust calibration
    if feed_mode == "delayed":
        status, trust = "delayed", 0.45
    elif is_crypto:
        if age_sec <= 300:
            status, trust = "live", 1.0
        elif age_sec <= 900:
            status, trust = "delayed", 0.60
        else:
            status, trust = "stale", 0.25
    elif market_open:
        # Yahoo equities/indices are often delayed 5-15m
        if age_sec <= 900:
            status, trust = "live", 0.95
        elif age_sec <= 2700:
            status, trust = "delayed", 0.65
        else:
            status, trust = "stale", 0.25
    else:
        status, trust = "delayed", 0.40

    # Relative volume using last COMPLETED bar (avoids false low volume on brand-new forming bar)
    if len(candles) >= 22:
        recent_vols = [max(float(c.get("v") or 0.0), 0.0) for c in candles[-22:-2]]
        cur_vol = max(float(candles[-2].get("v") or 0.0), 0.0)
    else:
        recent_vols = [max(float(c.get("v") or 0.0), 0.0) for c in candles[:-1]]
        cur_vol = max(float(candles[-1].get("v") or 0.0), 0.0)
    avg_vol = (sum(recent_vols) / len(recent_vols)) if recent_vols else 0.0
    vol_ratio = (cur_vol / avg_vol) if avg_vol > 0 else 1.0

    trend_sc = float(micro.get("trend_score") or 0.0)
    mom_sc = float(micro.get("momentum_score") or 0.0)
    mtf_sc = float(micro.get("mtf_score") or 0.0)
    flow_sc = float(micro.get("flow_score") or 0.0)
    atr_pct = float(micro.get("atr_pct") or 0.0)
    adx = micro.get("adx")
    rsi = micro.get("rsi")
    st_dir = micro.get("supertrend_dir", "?")

    # Combine trend (38%), momentum (28%), multi-EMA alignment (18%), volume/flow (16%)
    raw_score = trend_sc * 0.38 + mom_sc * 0.28 + mtf_sc * 0.18 + flow_sc * 0.16
    # Boost/dampen slightly by volume confirmation (high volume supports trend, dead volume lowers trust)
    if vol_ratio >= 1.35:
        raw_score *= 1.08
    elif vol_ratio < 0.45 and avg_vol > 0:
        trust *= 0.85

    # Volatility sanity note
    vol_note = "high-vol" if atr_pct >= 1.5 else "squeeze" if float(micro.get("bb_width_pct") or 1.0) < 0.8 else "normal-vol"
    direction = _dir_from_score(raw_score, threshold=14.0)
    reason = (
        f"ST {st_dir} · RSI {rsi} · ADX {adx} · vol {vol_ratio:.2f}x · ATR {atr_pct:.2f}% ({vol_note})"
    )
    if not market_open:
        reason = f"Market closed (last session bar) · {reason}"
    elif status == "stale":
        reason = f"Stale candles ({int(age_sec // 60)}m old) · {reason}"

    return make_vote(
        agent="chart",
        direction=direction,
        signed_score=raw_score,
        trust=trust,
        data_age_sec=age_sec,
        status=status,
        reason=reason,
        factors={
            "trend_score": round(trend_sc, 1),
            "momentum_score": round(mom_sc, 1),
            "mtf_score": round(mtf_sc, 1),
            "flow_score": round(flow_sc, 1),
            "rsi": rsi,
            "adx": adx,
            "atr_pct": round(atr_pct, 2),
            "supertrend_dir": st_dir,
            "vol_ratio": round(vol_ratio, 2),
            "vol_regime": vol_note,
            "bars": len(candles),
            "feed_mode": feed_mode,
        },
    )


def run_news_agent(
    *,
    asset: Dict[str, Any],
    news_items: List[Dict[str, Any]],
    live_rss_ok: bool,
    news_error: Optional[str],
    now_ts: Optional[float] = None,
) -> Dict[str, Any]:
    ref = float(now_ts if now_ts is not None else time.time())
    deduped = annotate_news_for_now(news_items, now_ts=ref)
    asset_id = asset["id"]
    asset_tags = set(asset.get("tags") or [])
    country = (asset.get("country") or "").upper()

    scoped: List[Dict[str, Any]] = []
    for n in deduped:
        overlap = len(asset_tags.intersection(n.get("tags") or []))
        exact_country = 1 if n.get("country") == country else 0
        exact_asset = 1 if asset_id in (n.get("assets_affected") or []) else 0
        rel = 100 if n.get("country") == "CUSTOM" else min(100, overlap * 22 + exact_country * 30 + exact_asset * 35)
        if rel >= 26:
            scoped.append({**n, "relevance": rel})

    veto_events = active_event_vetoes(deduped, country, now_ts=ref)

    if not scoped:
        status = "stale" if not live_rss_ok else "live"
        trust = 0.0 if not live_rss_ok else 0.35
        reason = (
            f"No 24h RSS news loaded ({news_error or 'feed offline'})"
            if not live_rss_ok
            else f"No relevant 24h headlines for {asset['name']} — neutral low-trust vote"
        )
        return make_vote(
            agent="news",
            direction="NEUTRAL",
            signed_score=0.0,
            trust=trust,
            data_age_sec=None,
            status=status,
            reason=reason,
            factors={"news_count": 0, "deduped_total_24h": len(deduped), "veto_events": veto_events, "top_items": []},
        )

    newest_age_sec = max(0.0, ref - max(float(x["pub_ts"]) for x in scoped))
    weighted_sum = 0.0
    weight_total = 0.0
    for item in scoped[:12]:
        decay = float(item.get("decay_weight") or 0.0)
        if decay <= 0:
            continue
        rel = float(item.get("relevance") or 50.0) / 100.0
        imp = 1.4 if item.get("impact") == "HIGH" else 1.0
        w = decay * rel * imp
        weighted_sum += float(item.get("score") or 0.0) * w
        weight_total += w

    raw_score = _clamp((weighted_sum / weight_total) * 100.0, -100.0, 100.0) if weight_total > 0 else 0.0
    # Trust reflects sample coverage, freshness of newest headline, and RSS health
    sample_factor = min(1.0, len(scoped) / 4.0)
    fresh_factor = 1.0 if newest_age_sec <= 4 * 3600 else 0.72 if newest_age_sec <= 12 * 3600 else 0.45
    rss_factor = 1.0 if live_rss_ok else 0.55
    trust = _clamp(sample_factor * fresh_factor * rss_factor, 0.15, 1.0)
    status = "live" if (live_rss_ok and newest_age_sec <= 6 * 3600) else "delayed" if newest_age_sec <= 18 * 3600 else "stale"

    direction = _dir_from_score(raw_score, threshold=12.0)
    top = [
        {
            "text": x["text"],
            "direction": x["direction"],
            "strength": x["strength"],
            "age_minutes": x["age_minutes"],
            "decay_weight": x["decay_weight"],
            "source": x.get("source", "live-rss"),
            "event_flags": x.get("event_flags") or [],
            "assets_affected": x.get("assets_affected") or [],
        }
        for x in scoped[:5]
    ]
    if veto_events:
        ev_names = ", ".join(sorted({v["event"] for v in veto_events}))
        reason = f"Event alert ({ev_names}) · {len(scoped)} deduped 24h items · newest {int(newest_age_sec // 60)}m ago"
    else:
        reason = f"{len(scoped)} deduped 24h items (6h decay) · score {raw_score:+.1f} · newest {int(newest_age_sec // 60)}m ago"

    return make_vote(
        agent="news",
        direction=direction,
        signed_score=raw_score,
        trust=trust,
        data_age_sec=newest_age_sec,
        status=status,
        reason=reason,
        factors={
            "news_count": len(scoped),
            "deduped_total_24h": len(deduped),
            "veto_events": veto_events,
            "top_items": top,
            "half_life_hours": 6.0,
        },
    )


def run_macro_agent(
    *,
    asset: Dict[str, Any],
    global_indices: Optional[Dict[str, Any]],
    market_status: Optional[Dict[str, Any]] = None,
    news_veto_events: Optional[List[Dict[str, Any]]] = None,
    now_ts: Optional[float] = None,
) -> Dict[str, Any]:
    ref = float(now_ts if now_ts is not None else time.time())
    if not global_indices or not global_indices.get("indices"):
        return make_vote(
            agent="macro",
            direction="NEUTRAL",
            signed_score=0.0,
            trust=0.0,
            data_age_sec=None,
            status="offline",
            reason="Global indices data unavailable — macro vote muted",
            factors={"live_count": 0, "total": 0},
        )

    as_of = float(global_indices.get("as_of_ts") or ref)
    age_sec = max(0.0, ref - as_of)
    idx_map = {x["id"]: x for x in global_indices["indices"] if x.get("status") == "live" and isinstance(x.get("chg_pct"), (int, float))}
    live_count = len(idx_map)
    total = int(global_indices.get("total") or len(global_indices["indices"]) or 1)
    if live_count == 0:
        return make_vote(
            agent="macro",
            direction="NEUTRAL",
            signed_score=0.0,
            trust=0.0,
            data_age_sec=age_sec,
            status="offline",
            reason="All global index quotes offline",
            factors={"live_count": 0, "total": total},
        )

    country = (asset.get("country") or "GLOBAL").upper()
    vix = idx_map.get("INDIAVIX", {}).get("price")
    vix_chg = idx_map.get("INDIAVIX", {}).get("chg_pct")

    def avg_chg(ids: List[str]) -> Optional[float]:
        vals = [float(idx_map[i]["chg_pct"]) for i in ids if i in idx_map]
        return (sum(vals) / len(vals)) if vals else None

    us_avg = avg_chg(["SPX", "IXIC", "DJI"])
    in_avg = avg_chg(["NIFTY", "BANKNIFTY", "SENSEX"])
    asia_avg = avg_chg(["N225", "HSI"])
    eu_avg = avg_chg(["FTSE", "DAX"])

    parts: List[tuple[str, float, float]] = []
    if country == "INDIA":
        if in_avg is not None: parts.append(("India", in_avg, 0.40))
        if us_avg is not None: parts.append(("US", us_avg, 0.30))
        if asia_avg is not None: parts.append(("Asia", asia_avg, 0.15))
        if eu_avg is not None: parts.append(("EU", eu_avg, 0.15))
    elif country == "CRYPTO":
        if us_avg is not None: parts.append(("US", us_avg, 0.55))
        if asia_avg is not None: parts.append(("Asia", asia_avg, 0.25))
        if eu_avg is not None: parts.append(("EU", eu_avg, 0.20))
    elif asset["id"] == "XAUUSD":
        # Gold often benefits from equity risk-off
        if us_avg is not None: parts.append(("Inverse US", -us_avg, 0.60))
        if eu_avg is not None: parts.append(("Inverse EU", -eu_avg, 0.40))
    else:
        if us_avg is not None: parts.append(("US", us_avg, 0.50))
        if eu_avg is not None: parts.append(("EU", eu_avg, 0.25))
        if asia_avg is not None: parts.append(("Asia", asia_avg, 0.25))

    w_sum = sum(w for _, _, w in parts)
    weighted_pct = (sum(v * w for _, v, w in parts) / w_sum) if w_sum else 0.0
    raw_score = _clamp(weighted_pct * 38.0, -100.0, 100.0)

    # India VIX penalty / fear tilt for Indian equities
    if country == "INDIA" and isinstance(vix, (int, float)):
        if vix >= 20.0:
            raw_score -= min(25.0, (vix - 18.0) * 4.0)
        elif isinstance(vix_chg, (int, float)) and vix_chg >= 10.0:
            raw_score -= 12.0

    coverage = live_count / max(total, 1)
    fresh_factor = 1.0 if age_sec <= 300 else 0.70 if age_sec <= 1800 else 0.35
    is_stale_flag = bool(global_indices.get("stale"))
    if is_stale_flag:
        fresh_factor *= 0.6
    trust = _clamp(coverage * fresh_factor, 0.1, 1.0)
    status = "delayed" if (is_stale_flag or coverage < 0.8 or age_sec > 300) else "live"
    if age_sec > 1800:
        status = "stale"

    direction = _dir_from_score(raw_score, threshold=10.0)
    summary_bits = [f"{lbl} {val:+.2f}%" for lbl, val, _ in parts]
    if isinstance(vix, (int, float)):
        summary_bits.append(f"India VIX {vix:.2f}")
    if news_veto_events:
        ev_str = ",".join(sorted({e["event"] for e in news_veto_events}))
        summary_bits.append(f"Events: {ev_str}")
    if market_status and market_status.get("is_holiday"):
        summary_bits.append("Holiday session")

    return make_vote(
        agent="macro",
        direction=direction,
        signed_score=raw_score,
        trust=trust,
        data_age_sec=age_sec,
        status=status,
        reason=" · ".join(summary_bits) if summary_bits else "Macro snapshot loaded",
        factors={
            "live_count": live_count,
            "total": total,
            "us_avg_pct": round(us_avg, 2) if us_avg is not None else None,
            "india_avg_pct": round(in_avg, 2) if in_avg is not None else None,
            "asia_avg_pct": round(asia_avg, 2) if asia_avg is not None else None,
            "eu_avg_pct": round(eu_avg, 2) if eu_avg is not None else None,
            "india_vix": vix,
            "india_vix_chg_pct": vix_chg,
            "event_flags": sorted({e["event"] for e in (news_veto_events or [])}),
        },
    )


def run_risk_agent(
    *,
    asset: Dict[str, Any],
    chart_vote: Dict[str, Any],
    news_vote: Dict[str, Any],
    macro_vote: Dict[str, Any],
    market_status: Optional[Dict[str, Any]] = None,
    kill_switch: bool = False,
    cooldown_left: int = 0,
) -> Dict[str, Any]:
    """Hard veto gatekeeper. Can force WAIT even when directional agents agree."""
    veto_reasons: List[str] = []
    warnings: List[str] = []

    if kill_switch:
        veto_reasons.append("Daily max-loss kill switch is active")
    if cooldown_left > 0:
        veto_reasons.append(f"Post-loss cooldown active ({cooldown_left} cycles left)")

    if chart_vote["status"] == "offline" or chart_vote["trust"] <= 0.0:
        veto_reasons.append("Price feed offline or <25 real candles")
    elif chart_vote["status"] == "stale":
        veto_reasons.append(f"Price candles are stale ({int((chart_vote['data_age_sec'] or 0) // 60)}m old)")

    market_open = _market_is_open(asset, market_status)
    if not market_open:
        veto_reasons.append("Market closed (weekend/holiday) — watch mode only")

    ev_list = news_vote.get("factors", {}).get("veto_events") or []
    if ev_list:
        codes = ", ".join(sorted({e["event"] for e in ev_list}))
        veto_reasons.append(f"Major event risk active ({codes})")

    cf = chart_vote.get("factors") or {}
    adx = cf.get("adx")
    atr_pct = float(cf.get("atr_pct") or 0.0)
    tq = cf.get("trend_quality") or ""
    rsi = cf.get("rsi")

    if isinstance(adx, (int, float)) and adx < 18.0:
        veto_reasons.append(f"Choppy range (ADX {adx:.1f} < 18) — theta decay risk")
    if isinstance(rsi, (int, float)) and (rsi >= 76.0 or rsi <= 24.0):
        veto_reasons.append(f"Exhaustion zone (RSI {rsi:.1f})")
    if atr_pct >= 2.2:
        veto_reasons.append(f"Extreme volatility spike (ATR {atr_pct:.2f}% >= 2.2%)")

    vix = (macro_vote.get("factors") or {}).get("india_vix")
    if asset.get("country") == "INDIA" and isinstance(vix, (int, float)) and vix >= 22.0:
        veto_reasons.append(f"India VIX elevated ({vix:.2f} >= 22)")

    # Severe cross-agent conflict
    c_sc = float(chart_vote.get("signed_score") or 0.0)
    n_sc = float(news_vote.get("signed_score") or 0.0)
    m_sc = float(macro_vote.get("signed_score") or 0.0)
    if abs(c_sc) >= 35 and abs(n_sc) >= 35 and (c_sc * n_sc) < 0 and news_vote["trust"] >= 0.4:
        veto_reasons.append("Strong conflict between Chart and 24h News")
    elif abs(c_sc) >= 30 and abs(m_sc) >= 30 and (c_sc * m_sc) < 0 and macro_vote["trust"] >= 0.5:
        warnings.append("Chart opposes global Macro bias")

    if news_vote["trust"] < 0.35:
        warnings.append("News data sparse/stale — reduced trust")
    if macro_vote["trust"] < 0.35:
        warnings.append("Global macro quotes sparse/stale — reduced trust")
    if chart_vote["status"] == "delayed" and market_open:
        warnings.append("Chart feed delayed — verify live price before acting")

    if veto_reasons:
        return make_vote(
            agent="risk",
            direction="VETO",
            signed_score=0.0,
            strength=100.0,
            trust=1.0,
            data_age_sec=chart_vote.get("data_age_sec"),
            status="live" if chart_vote["status"] != "offline" else "offline",
            reason="; ".join(veto_reasons[:3]),
            factors={"veto_reasons": veto_reasons, "warnings": warnings, "market_open": market_open},
        )

    return make_vote(
        agent="risk",
        direction="NEUTRAL",
        signed_score=0.0,
        strength=float(min(40, len(warnings) * 15)),
        trust=1.0,
        data_age_sec=chart_vote.get("data_age_sec"),
        status="live",
        reason="Clear — " + ("; ".join(warnings) if warnings else "no active risk veto"),
        factors={"veto_reasons": [], "warnings": warnings, "market_open": market_open},
    )
