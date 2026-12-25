"""
Gecko Trade — AI Analyst Brief Generator.
Uses Google Gemini REST API automatically when GEMINI_API_KEY is set,
otherwise returns a sharp deterministic multi-factor brief with zero API setup.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List

import httpx


async def generate_ai_brief(analysis: Dict[str, Any]) -> Dict[str, Any]:
    asset = analysis["asset"]
    m = analysis["micro"]
    o = analysis["outlook"]
    macro = analysis["macro"]
    api_key = os.getenv("GEMINI_API_KEY")

    # Deterministic baseline brief
    bullets: List[str] = [
        f"Setup: {analysis['signal']} ({analysis['grade']} grade, {analysis['confidence']}% conviction) at ATM {analysis['atm_strike']}.",
        f"Micro ({analysis['micro_score']:+.1f}): Supertrend {m['supertrend_dir']}, ADX {m['adx']} ({m['trend_quality']}), RSI {m['rsi']}, Taker Buy {m['taker_buy_pct']}%.",
        f"Macro ({analysis['macro_score']:+.1f}): {o['macro_regime']} across {macro['news_count']} scoped {asset['country']} headlines.",
        f"Key Levels: Pivot {asset['cur']}{m['pivots']['P']}, Support {asset['cur']}{m['support']}, Resistance {asset['cur']}{m['resistance']}, Fib 0.618 {asset['cur']}{m['fib']['0.618']}.",
    ]
    if o.get("conflict"):
        warning = f"Micro ({analysis['micro_score']:+.0f}) and Macro ({analysis['macro_score']:+.0f}) disagree — consider smaller position size or waiting for alignment."
    elif m["trend_quality"] == "CHOPPY":
        warning = f"ADX {m['adx']} signals choppy price action — options theta decay risk is higher."
    else:
        warning = "No major Micro/Macro conflict detected. Respect stop-loss and trailing rules."

    result = {
        "source": "gecko-local-brain",
        "headline": o["headline"],
        "warning": warning,
        "bullets": bullets,
        "next_watch": o["invalidation"],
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
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key={api_key}"
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.post(url, json={"contents": [{"parts": [{"text": prompt}]}]})
            r.raise_for_status()
            data = r.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            result["source"] = "gemini-3.5-flash-lite"
            result["gemini_text"] = text
    except Exception:
        pass

    return result
