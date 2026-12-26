"""
Gecko Trade — Hive Mind Judge (Phase 3).
Combines Chart, 24h News, and Macro votes weighted by logged out-of-sample weights
AND each agent's live data trust. RiskAgent acts as a strict veto gatekeeper.
Outputs BUY CE / BUY PE / WAIT plus full vote breakdown & chart-vs-news attribution.
Never requires Gemini; never applies the old artificial 52–74% confidence clamp.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from hive.agents import run_chart_agent, run_macro_agent, run_news_agent, run_risk_agent

DECISION_THRESHOLD = 18.0


def judge_votes(
    *,
    chart_vote: Dict[str, Any],
    news_vote: Dict[str, Any],
    macro_vote: Dict[str, Any],
    risk_vote: Dict[str, Any],
    weights: Dict[str, float],
    weight_source: str = "baseline",
    oos_samples: int = 0,
) -> Dict[str, Any]:
    w_chart = float(weights.get("chart", 0.50)) * float(chart_vote["trust"])
    w_news = float(weights.get("news", 0.25)) * float(news_vote["trust"])
    w_macro = float(weights.get("macro", 0.25)) * float(macro_vote["trust"])
    eff_sum = w_chart + w_news + w_macro

    if eff_sum > 0:
        net_score = (
            float(chart_vote["signed_score"]) * w_chart
            + float(news_vote["signed_score"]) * w_news
            + float(macro_vote["signed_score"]) * w_macro
        ) / eff_sum
    else:
        net_score = 0.0

    # Composite trust: how much of the planned weight actually has fresh data
    base_sum = float(weights.get("chart", 0.50)) + float(weights.get("news", 0.25)) + float(weights.get("macro", 0.25))
    composite_trust = round(min(100.0, (eff_sum / (base_sum or 1.0)) * 100.0), 1)

    # Unclamped vote conviction (NOT a calibrated win probability — Phase 4 builds probability!)
    raw_conviction = abs(net_score) * (composite_trust / 100.0)
    conviction = round(min(100.0, raw_conviction), 1)

    vetoed = risk_vote["direction"] == "VETO"
    veto_reasons: List[str] = list((risk_vote.get("factors") or {}).get("veto_reasons") or [])

    if vetoed or composite_trust < 25.0:
        decision = "WAIT"
        signal = "WAIT"
        if not vetoed and composite_trust < 25.0:
            veto_reasons.append(f"Composite data trust too low ({composite_trust:.0f}%)")
            vetoed = True
    elif net_score >= DECISION_THRESHOLD:
        decision = "BUY CE"
        signal = "CE"
    elif net_score <= -DECISION_THRESHOLD:
        decision = "BUY PE"
        signal = "PE"
    else:
        decision = "WAIT"
        signal = "WAIT"

    cf = chart_vote.get("factors") or {}
    nf = news_vote.get("factors") or {}
    mf = macro_vote.get("factors") or {}

    why_signal = {
        "chart_factors": [
            f"Direction: {chart_vote['direction']} ({chart_vote['signed_score']:+.1f}, trust {int(chart_vote['trust']*100)}%)",
            f"Trend {cf.get('trend_score', 0):+.1f} · Momentum {cf.get('momentum_score', 0):+.1f} · MTF {cf.get('mtf_score', 0):+.1f} · Flow {cf.get('flow_score', 0):+.1f}",
            chart_vote["reason"],
        ],
        "news_factors": [
            f"Direction: {news_vote['direction']} ({news_vote['signed_score']:+.1f}, trust {int(news_vote['trust']*100)}%)",
            news_vote["reason"],
        ] + [f"[{x['direction']} · {x['age_minutes']:.0f}m · w={x['decay_weight']:.2f}] {x['text'][:90]}" for x in (nf.get("top_items") or [])[:3]],
        "macro_factors": [
            f"Direction: {macro_vote['direction']} ({macro_vote['signed_score']:+.1f}, trust {int(macro_vote['trust']*100)}%)",
            macro_vote["reason"],
        ],
        "risk_checks": veto_reasons if veto_reasons else list((risk_vote.get("factors") or {}).get("warnings") or ["No active risk veto"]),
    }

    return {
        "decision": decision,
        "signal": signal,
        "net_score": round(net_score, 1),
        "conviction": conviction,
        "conviction_note": "Vote conviction (0–100, uncalibrated — Phase 4 computes real target-before-SL probability)",
        "composite_trust": composite_trust,
        "vetoed": vetoed,
        "veto_reasons": veto_reasons,
        "decision_threshold": DECISION_THRESHOLD,
        "weights_used": {
            "chart": round(float(weights.get("chart", 0.50)), 4),
            "news": round(float(weights.get("news", 0.25)), 4),
            "macro": round(float(weights.get("macro", 0.25)), 4),
            "source": weight_source,
            "oos_samples": oos_samples,
            "effective_after_trust": {
                "chart": round(w_chart, 3),
                "news": round(w_news, 3),
                "macro": round(w_macro, 3),
            },
        },
        "votes": [chart_vote, news_vote, macro_vote, risk_vote],
        "why_signal": why_signal,
        "gemini_used": False,
        "gemini_note": "Core Hive Mind ran 100% deterministically without Gemini.",
    }


def evaluate_hive_mind(
    *,
    asset: Dict[str, Any],
    candles: List[Dict[str, Any]],
    feed_mode: str,
    last_error: Optional[str],
    micro: Dict[str, Any],
    news_items: List[Dict[str, Any]],
    live_rss_ok: bool,
    news_error: Optional[str],
    global_indices: Optional[Dict[str, Any]],
    market_status: Optional[Dict[str, Any]],
    weights: Dict[str, float],
    weight_source: str = "baseline",
    oos_samples: int = 0,
    kill_switch: bool = False,
    cooldown_left: int = 0,
    now_ts: Optional[float] = None,
) -> Dict[str, Any]:
    cv = run_chart_agent(
        asset=asset,
        candles=candles,
        feed_mode=feed_mode,
        last_error=last_error,
        micro=micro,
        market_status=market_status,
        now_ts=now_ts,
    )
    nv = run_news_agent(
        asset=asset,
        news_items=news_items,
        live_rss_ok=live_rss_ok,
        news_error=news_error,
        now_ts=now_ts,
    )
    mv = run_macro_agent(
        asset=asset,
        global_indices=global_indices,
        market_status=market_status,
        news_veto_events=nv.get("factors", {}).get("veto_events") or [],
        now_ts=now_ts,
    )
    rv = run_risk_agent(
        asset=asset,
        chart_vote=cv,
        news_vote=nv,
        macro_vote=mv,
        market_status=market_status,
        kill_switch=kill_switch,
        cooldown_left=cooldown_left,
    )
    return judge_votes(
        chart_vote=cv,
        news_vote=nv,
        macro_vote=mv,
        risk_vote=rv,
        weights=weights,
        weight_source=weight_source,
        oos_samples=oos_samples,
    )
