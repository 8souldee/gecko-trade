"""
Gecko Trade — AI Analyst Brief Generator.
Uses Google Gemini REST API automatically when GEMINI_API_KEY is set,
otherwise returns a sharp deterministic multi-factor brief with zero API setup.
"""
from __future__ import annotations

from typing import Any, Dict, List

from core.config import get_settings
from core.http_client import fetch_with_retry
from core.logging_setup import redact_secrets


async def generate_ai_brief(analysis: Dict[str, Any]) -> Dict[str, Any]:
    asset = analysis["asset"]
    m = analysis["micro"]
    o = analysis["outlook"]
    macro = analysis["macro"]
    api_key = get_settings().gemini_api_key

    hive = analysis.get("hive_mind") or {}
    hive_votes = hive.get("votes") or []
    vote_line = (
        "Hive Mind Votes: "
        + " | ".join(
            f"{v['agent'].upper()} {v['direction']} ({v['signed_score']:+.0f}, trust {int(v['trust']*100)}%)"
            for v in hive_votes
        )
        if hive_votes
        else f"Setup: {analysis['signal']} ({analysis['grade']} grade, {analysis['confidence']}% conviction)."
    )

    # Deterministic baseline brief (works 100% without Gemini)
    bullets: List[str] = [
        f"Decision: {hive.get('decision', analysis['signal'])} (trust {hive.get('composite_trust', 0)}%, weights: {hive.get('weights_used', {}).get('source', 'baseline')}).",
        vote_line,
        f"Micro ({analysis['micro_score']:+.1f}): Supertrend {m['supertrend_dir']}, ADX {m['adx']} ({m['trend_quality']}), RSI {m['rsi']}, Taker Buy {m['taker_buy_pct']}%.",
        f"24h News ({analysis['macro_score']:+.1f}): {o['macro_regime']} across {macro['news_count']} deduped {asset['country']} headlines.",
        f"Key Levels: Pivot {asset['cur']}{m['pivots']['P']}, Support {asset['cur']}{m['support']}, Resistance {asset['cur']}{m['resistance']}, Fib 0.618 {asset['cur']}{m['fib']['0.618']}.",
    ]
    if hive.get("vetoed"):
        warning = "RISK VETO: " + "; ".join(hive.get("veto_reasons") or ["WAIT forced"])
    elif o.get("conflict"):
        warning = f"Micro ({analysis['micro_score']:+.0f}) and Macro ({analysis['macro_score']:+.0f}) disagree — consider smaller position size or waiting for alignment."
    elif m["trend_quality"] == "CHOPPY":
        warning = f"ADX {m['adx']} signals choppy price action — options theta decay risk is higher."
    else:
        warning = "No major Micro/Macro conflict detected. Respect stop-loss and trailing rules."

    result = {
        "source": "gecko-hive-deterministic",
        "headline": o["headline"],
        "warning": warning,
        "bullets": bullets,
        "next_watch": o["invalidation"],
        "gemini_used": False,
    }

    if not api_key:
        return result

    # Optional Gemini API upgrade
    top_news = "; ".join(n["text"] for n in (macro.get("scoped") or [])[:4])
    prompt = (
        f"You are Gecko Trade, a concise, risk-aware options trading analyst. "
        f"Analyze {asset['name']} ({asset['country']}): Price={asset['cur']}{analysis['last']}, "
        f"Signal={analysis['signal']} ({analysis['grade']}, {analysis['confidence']}%), "
        f"Micro={analysis['micro_score']}, Macro={analysis['macro_score']} ({o['macro_regime']}), "
        f"RSI={m['rsi']}, ADX={m['adx']} ({m['trend_quality']}), Supertrend={m['supertrend_dir']}, "
        f"VWAP={m['vwap']}, Support={m['support']}, Resistance={m['resistance']}, "
        f"News=[{top_news}]. Give 3 crisp bullet points covering what lies ahead and the key risk."
    )
    last_err = None
    for model in ("gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.6-flash"):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
            r = await fetch_with_retry(
                "POST",
                url,
                headers=headers,
                json_body={"contents": [{"parts": [{"text": prompt}]}]},
                timeout_sec=10.0,
                max_retries=1,
            )
            if r.status_code == 200:
                data = r.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                result["source"] = model
                result["gemini_text"] = text
                last_err = None
                break
            last_err = f"HTTP {r.status_code}: {redact_secrets(r.text)[:160]}"
        except Exception as e:
            last_err = redact_secrets(str(e))[:160]
    if last_err:
        result["gemini_error"] = last_err

    return result
