"""
Gecko Trade — Real Mainboard IPO Calendar (India NSE/BSE) & Stock Fundamentals.
Data snapshot: Friday, 25 Dec 2026 (sourced from Zerodha, Groww, BSE India, Chittorgarh & Alphave).
Note: GMP is unofficial grey-market sentiment and is never guaranteed.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List

import httpx

MAINBOARD_IPOS: List[Dict[str, Any]] = [
    {
        "id": "transline-tech",
        "name": "Transline Technologies",
        "board": "Mainboard",
        "stage": "UPCOMING",
        "dates": "28–30 Dec 2026",
        "listing_date": "04 Jan 2027",
        "price_band": "₹252 – ₹265",
        "lot_size": "56 shares",
        "issue_size": "₹429.07 Cr",
        "subscription": "Opens Mon 28 Dec",
        "gmp": "+₹18 (+6.8%)",
        "gmp_note": "Unofficial · 25 Dec 2026",
        "sector": "Tech & Surveillance Solutions",
    },
    {
        "id": "oswal-cables",
        "name": "Oswal Cables",
        "board": "Mainboard",
        "stage": "UPCOMING",
        "dates": "28–30 Dec 2026",
        "listing_date": "04 Jan 2027",
        "price_band": "₹100 – ₹106",
        "lot_size": "141 shares",
        "issue_size": "Check RHP",
        "subscription": "Opens Mon 28 Dec",
        "gmp": "Not reported",
        "gmp_note": "Verify on BSE/NSE RHP",
        "sector": "Cables & Conductors",
    },
    {
        "id": "shriram-food",
        "name": "Shriram Food Industry",
        "board": "Mainboard",
        "stage": "UPCOMING",
        "dates": "28–30 Dec 2026",
        "listing_date": "04 Jan 2027",
        "price_band": "₹52 – ₹57",
        "lot_size": "260 shares",
        "issue_size": "₹150.48 Cr",
        "subscription": "Opens Mon 28 Dec",
        "gmp": "Not reported",
        "gmp_note": "Verify on BSE/NSE RHP",
        "sector": "Agri & Food Processing",
    },
    {
        "id": "anjali-labtech",
        "name": "Anjali LabTech",
        "board": "Mainboard",
        "stage": "CLOSED",
        "dates": "18–22 Dec 2026",
        "listing_date": "28 Dec 2026",
        "price_band": "₹512 – ₹539",
        "lot_size": "Check allotment",
        "issue_size": "Check RHP",
        "subscription": "Closed",
        "gmp": "+₹271 (+50.3%)",
        "gmp_note": "Unofficial · 25 Dec 2026",
        "sector": "Pharma / Lab Tech",
    },
    {
        "id": "supreet-chem",
        "name": "Supreet Chemicals",
        "board": "Mainboard",
        "stage": "CLOSED",
        "dates": "22–24 Dec 2026",
        "listing_date": "30 Dec 2026",
        "price_band": "₹134 – ₹142",
        "lot_size": "105 shares",
        "issue_size": "Check RHP",
        "subscription": "42.14x",
        "gmp": "+₹15 (+10.6%)",
        "gmp_note": "Unofficial · 25 Dec 2026",
        "sector": "Specialty Chemicals",
    },
    {
        "id": "krishna-buildspace",
        "name": "Krishna Buildspace",
        "board": "Mainboard",
        "stage": "CLOSED",
        "dates": "22–24 Dec 2026",
        "listing_date": "30 Dec 2026",
        "price_band": "₹129 – ₹136",
        "lot_size": "110 shares",
        "issue_size": "Check RHP",
        "subscription": "6.28x",
        "gmp": "Not reported",
        "gmp_note": "Allotment pending",
        "sector": "Infrastructure / Real Estate",
    },
    {
        "id": "sagar-defence",
        "name": "Sagar Defence Engineering",
        "board": "Mainboard",
        "stage": "CLOSED",
        "dates": "22–24 Dec 2026",
        "listing_date": "30 Dec 2026",
        "price_band": "₹93 – ₹98",
        "lot_size": "153 shares",
        "issue_size": "Check RHP",
        "subscription": "1.72x",
        "gmp": "+₹1 (+1.0%)",
        "gmp_note": "Unofficial · 25 Dec 2026",
        "sector": "Defence & Autonomous Systems",
    },
    {
        "id": "carlsberg-india",
        "name": "Carlsberg India",
        "board": "Mainboard",
        "stage": "LISTED",
        "dates": "17–21 Dec 2026",
        "listing_date": "24 Dec 2026",
        "price_band": "₹425 issue",
        "lot_size": "—",
        "issue_size": "Check RHP",
        "subscription": "Listed",
        "gmp": "Listed ₹510 (+20.0%)",
        "gmp_note": "Actual debut · 24 Dec 2026",
        "sector": "Beverages / Consumer",
    },
]

STOCK_PROFILES: Dict[str, Dict[str, Any]] = {
    "RELIANCE": {
        "name": "Reliance Industries",
        "country": "NSE",
        "sector": "Energy · Telecom · Retail",
        "pe": "24.8x",
        "roe": "9.6%",
        "roce": "10.8%",
        "face_value": "₹10",
        "debt_eq": "0.42",
        "competitors": ["Bharti Airtel", "DMart", "ONGC"],
        "profile": "India's largest conglomerate across O2C refining, Jio telecom, Reliance Retail, and New Energy.",
        "future_profit": "Retail scale, Jio tariffs, and New Energy commissioning drive multi-year profit visibility.",
        "long_term_bias": "ACCUMULATE",
    },
    "TCS": {
        "name": "Tata Consultancy Services",
        "country": "NSE",
        "sector": "IT Services",
        "pe": "28.9x",
        "roe": "51.2%",
        "roce": "64.1%",
        "face_value": "₹1",
        "debt_eq": "0.08",
        "competitors": ["Infosys", "HCLTech", "Accenture"],
        "profile": "Global IT services leader delivering cloud, banking software, and enterprise AI transformation.",
        "future_profit": "High free cash flow and steady enterprise tech demand; watch US client IT budgets.",
        "long_term_bias": "HOLD / COMPOUND",
    },
    "NVDA": {
        "name": "NVIDIA Corporation",
        "country": "NASDAQ",
        "sector": "Semiconductors",
        "pe": "44.5x",
        "roe": "91.8%",
        "roce": "76.4%",
        "face_value": "$0.001",
        "debt_eq": "0.15",
        "competitors": ["AMD", "Broadcom", "Intel"],
        "profile": "Data-center GPU and CUDA platform leader powering global AI training and inference.",
        "future_profit": "Hyperscaler AI capex sustains high margins; elevated expectations increase earnings volatility.",
        "long_term_bias": "HIGH GROWTH",
    },
}


def list_stock_profiles(live_scores: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for sym, prof in STOCK_PROFILES.items():
        live = live_scores.get(sym, {})
        out.append({
            "id": sym,
            **prof,
            "last": live.get("last"),
            "cur": live.get("cur", "₹"),
            "signal": live.get("signal", "WAIT"),
            "confidence": live.get("confidence", 50),
            "grade": live.get("grade", "NO-TRADE"),
        })
    return out


async def analyze_custom_ipo(company_name: str) -> Dict[str, Any]:
    from core.config import get_settings
    from core.http_client import fetch_with_retry
    from core.logging_setup import redact_secrets

    name = company_name.strip()
    api_key = get_settings().gemini_api_key
    if not api_key:
        return {
            "source": "local-checklist",
            "name": name,
            "summary": f"Connect your free GEMINI_API_KEY in Settings for a live AI breakdown of {name}.",
            "checklist": [
                "Check RHP for Face Value, Fresh Issue vs OFS split, and debt usage.",
                "Compare IPO P/E and ROE against top 3 listed sector peers.",
                "Verify QIB / Anchor investor quality before Day 3.",
                "Treat GMP strictly as unofficial sentiment—never guaranteed.",
            ],
        }

    prompt = (
        f"Analyze the Indian Mainboard IPO '{name}' concisely and honestly. "
        f"Never invent live GMP or subscription numbers you don't know. "
        f"Cover: Profile, Valuation (P/E, ROE, Face Value), Anchor Buyers, Competitors, Future Profit Outlook, Risks & Verdict."
    )
    last_err = "Unknown error"
    for model in ("gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.6-flash"):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
            r = await fetch_with_retry(
                "POST",
                url,
                headers=headers,
                json_body={"contents": [{"parts": [{"text": prompt}]}]},
                timeout_sec=14.0,
                max_retries=1,
            )
            if r.status_code == 200:
                text = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                return {"source": model, "name": name, "summary": text, "checklist": []}
            last_err = f"HTTP {r.status_code}: {redact_secrets(r.text)[:180]}"
        except Exception as e:
            last_err = redact_secrets(str(e))[:180]
    return {
        "source": "gemini-error",
        "name": name,
        "summary": f"Gemini API request failed: {last_err}",
        "checklist": [
            "Ensure you pasted a fresh AI Studio key (AQ... or AIza...) — leaked keys pasted in chat are auto-blocked by Google.",
            "Verify RHP details directly on NSE/BSE or SEBI filings.",
        ],
    }
