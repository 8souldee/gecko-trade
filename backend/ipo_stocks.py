"""
Gecko Trade — Mainboard IPO Analyzer & Stock Fundamentals Module.
Provides structured profiles (P/E, ROE, Face Value, Anchor Buyers, Competitors,
Future Profit Outlook, GMP) and optionally upgrades to Gemini 2.5 Flash live
analysis when GEMINI_API_KEY is configured.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List

import httpx

# Structured sample Mainboard IPO watchlist (clearly marked sample unless verified live / via AI)
MAINBOARD_IPOS: List[Dict[str, Any]] = [
    {
        "id": "nova-grid",
        "name": "NovaGrid Energy Ltd.",
        "board": "Mainboard (NSE/BSE)",
        "status": "SAMPLE PROFILE",
        "sector": "Renewable Power & Storage",
        "price_band": "₹410 – ₹432",
        "face_value": "₹10",
        "lot_size": "34 shares",
        "issue_size": "₹3,200 Cr",
        "pe": "29.4x",
        "roe": "18.6%",
        "eps": "₹14.69",
        "gmp": "+₹68 (+15.7%)",
        "gmp_num": 15.7,
        "anchor_buyers": ["SBI Mutual Fund", "ICICI Prudential MF", "Abu Dhabi Investment Auth", "Kotak MF"],
        "competitors": ["NTPC Green", "Tata Power", "Adani Green"],
        "future_profit": "Strong multi-year order book backed by grid-scale battery storage & solar tenders. Margins improving steadily, though capital-intensive debt needs watching.",
        "verdict": "SUBSCRIBE (LISTING + LONG)",
        "verdict_tone": "BULL",
        "profile": "Builds utility-scale solar parks and grid battery energy storage systems (BESS) across western and southern India.",
    },
    {
        "id": "medpulse-diag",
        "name": "MedPulse Diagnostics Ltd.",
        "board": "Mainboard (NSE/BSE)",
        "status": "SAMPLE PROFILE",
        "sector": "Healthcare & Diagnostics",
        "price_band": "₹645 – ₹678",
        "face_value": "₹5",
        "lot_size": "22 shares",
        "issue_size": "₹1,450 Cr",
        "pe": "48.2x",
        "roe": "22.1%",
        "eps": "₹14.07",
        "gmp": "+₹42 (+6.2%)",
        "gmp_num": 6.2,
        "anchor_buyers": ["HDFC Mutual Fund", "Nippon India MF", "Nomura India"],
        "competitors": ["Dr. Lal PathLabs", "Metropolis", "Vijaya Diagnostics"],
        "future_profit": "Healthy cash flows and high ROE from specialty pathology expansion into Tier-2 cities. Valuation is rich (~48x P/E), so near-term listing pop looks moderate.",
        "verdict": "APPLY FOR LONG TERM",
        "verdict_tone": "WAIT",
        "profile": "Operates 180+ diagnostic labs and collection hubs with growing B2B hospital testing partnerships.",
    },
    {
        "id": "finbridge-tech",
        "name": "FinBridge Cloud Systems",
        "board": "Mainboard (NSE/BSE)",
        "status": "SAMPLE PROFILE",
        "sector": "Enterprise FinTech SaaS",
        "price_band": "₹295 – ₹310",
        "face_value": "₹2",
        "lot_size": "48 shares",
        "issue_size": "₹980 Cr",
        "pe": "64.8x",
        "roe": "9.4%",
        "eps": "₹4.78",
        "gmp": "+₹8 (+2.6%)",
        "gmp_num": 2.6,
        "anchor_buyers": ["Axis Mutual Fund", "DSP MF", "Goldman Sachs India (select)"],
        "competitors": ["Intellect Design", "Newgen Software", "Oracle Financial"],
        "future_profit": "Fast top-line revenue growth, but heavy R&D and client acquisition keep ROE below 10%. High valuation leaves little margin of safety if growth slows.",
        "verdict": "WAIT / AVOID FOR NOW",
        "verdict_tone": "BEAR",
        "profile": "Provides cloud core-lending, KYC automation, and fraud-risk APIs for NBFCs and mid-sized banks.",
    },
]

STOCK_PROFILES: Dict[str, Dict[str, Any]] = {
    "RELIANCE": {
        "name": "Reliance Industries Ltd.",
        "country": "INDIA (NSE)",
        "sector": "Energy, Retail & Telecom",
        "pe": "24.8x",
        "roe": "9.6%",
        "roce": "10.8%",
        "face_value": "₹10",
        "debt_eq": "0.42",
        "competitors": ["Bharti Airtel (Jio)", "DMart (Retail)", "ONGC / IOC (O2C)"],
        "profile": "India's largest conglomerate across Oil-to-Chemicals (O2C), Jio telecom/digital, Reliance Retail, and New Energy solar/hydrogen investments.",
        "future_profit": "Retail expansion, Jio tariff hikes, and New Energy commercialization remain multi-year profit catalysts. Watch refining margins and capex intensity.",
        "long_term_bias": "ACCUMULATE ON DIPS",
    },
    "TCS": {
        "name": "Tata Consultancy Services",
        "country": "INDIA (NSE)",
        "sector": "IT Services & Consulting",
        "pe": "28.9x",
        "roe": "51.2%",
        "roce": "64.1%",
        "face_value": "₹1",
        "debt_eq": "0.08",
        "competitors": ["Infosys", "HCLTech", "Accenture"],
        "profile": "Global IT services leader delivering cloud transformation, banking software, and enterprise AI modernization with industry-leading margins and cash returns.",
        "future_profit": "US/EU banking IT spending recovery and GenAI enterprise deals drive steady profits. Key risk is rupee strength or slower US client budgets.",
        "long_term_bias": "QUALITY COMPOUNDER",
    },
    "NVDA": {
        "name": "NVIDIA Corporation",
        "country": "US (NASDAQ)",
        "sector": "Semiconductors & AI Compute",
        "pe": "44.5x",
        "roe": "91.8%",
        "roce": "76.4%",
        "face_value": "$0.001",
        "debt_eq": "0.15",
        "competitors": ["AMD", "Broadcom", "Intel"],
        "profile": "Dominant supplier of data-center GPUs, CUDA software ecosystem, and networking hardware powering global AI training and inference.",
        "future_profit": "Hyperscaler AI capex keeps revenue and margins exceptionally strong. Elevated expectations mean any guidance slowdown triggers sharp swings.",
        "long_term_bias": "HIGH-GROWTH LEADER",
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
    name = company_name.strip()
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return {
            "source": "gecko-local-template",
            "name": name,
            "summary": (
                f"To get a live AI research breakdown for **{name}** (company profile, P/E, ROE, "
                f"face value, anchor/institutional buyers, competitors, future profit outlook, and GMP risks), "
                f"connect your free **GEMINI_API_KEY** from Google AI Studio."
            ),
            "checklist": [
                "Check DRHP/RHP for Face Value, Fresh Issue vs OFS split, and Debt reduction plan.",
                "Compare IPO P/E ratio & ROE against top 3 listed sector peers.",
                "Review Anchor Investor list (top mutual funds / SWFs signal stronger conviction).",
                "Treat GMP (Grey Market Premium) strictly as unofficial sentiment—never guaranteed.",
            ],
        }

    prompt = (
        f"You are Gecko Trade's Mainboard IPO research analyst (India NSE/BSE focus). "
        f"Analyze the IPO: '{name}'. Be honest if you don't have live today's GMP/subscription data—do not invent fake live numbers. "
        f"Cover clearly in concise bullet points:\n"
        f"1. Company Profile & Business Model\n"
        f"2. Key Valuation Metrics to evaluate (P/E, ROE, Face Value, Issue Size / OFS vs Fresh Issue)\n"
        f"3. Likely/Known Major Anchor & Institutional Buyer interest\n"
        f"4. Top Listed Competitors\n"
        f"5. Future Profit Outlook & Key Risks\n"
        f"6. GMP Note & Final Verdict (Apply / Long-Term / Wait / Avoid)"
    )
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
        async with httpx.AsyncClient(timeout=12.0) as client:
            r = await client.post(url, json={"contents": [{"parts": [{"text": prompt}]}]})
            r.raise_for_status()
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            return {"source": "gemini-2.5-flash", "name": name, "summary": text, "checklist": []}
    except Exception as e:
        return {
            "source": "gemini-error-fallback",
            "name": name,
            "summary": f"Could not reach Gemini API right now ({e}). Use the checklist below to verify {name}'s DRHP/RHP manually.",
            "checklist": [
                "Verify Fresh Issue vs OFS ratio and Debt usage in RHP.",
                "Compare P/E & ROE vs top listed peers.",
                "Check QIB/Anchor investor quality before Day 3.",
            ],
        }
