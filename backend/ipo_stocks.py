"""
Gecko Trade — Verified Mainboard IPO Research Hub (India NSE/BSE) & Stock Profiles.
Data snapshot: Monday, 28 Dec 2026 (cross-checked from RHP notes, Chittorgarh,
Finology Ticker, Screener, 5paisa, InvestorGain, Alphave, Moneycontrol/Anand Rathi).
Note: GMP is unofficial grey-market sentiment, never regulated or guaranteed.
Several trackers halted GMP updates after SEBI's advisory dated 16 Dec 2026.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any, Dict, List
from urllib.parse import quote_plus

SNAPSHOT_DATE = "28 Dec 2026"
GMP_DISCLAIMER = (
    "GMP is unofficial, unregulated grey-market sentiment — never guaranteed. "
    "Verify final numbers in the official SEBI/NSE/BSE RHP before applying."
)

MAINBOARD_IPOS: List[Dict[str, Any]] = [
    {
        "id": "transline-tech",
        "name": "Transline Technologies",
        "board": "Mainboard",
        "stage": "OPEN",
        "dates": "28–30 Dec 2026",
        "listing_date": "04 Jan 2027",
        "price_band": "₹252 – ₹265",
        "lot_size": "56 shares (₹14,840)",
        "issue_size": "₹429.07 Cr (100% OFS · no fresh cash)",
        "subscription": "Opens Mon 28 Dec",
        "gmp": "+₹16 to +₹18 (+6.0% to +6.8%)",
        "gmp_note": "Unofficial · 25 Dec 2026",
        "sector": "Security Tech & AI Surveillance",
        "face_value": "₹2",
        "pe": "33.8x (FY26 upper band)",
        "roe": "32.9% – 36.9% (ROCE 47–53%)",
        "financials": "FY26 Rev ₹371.1 Cr · PAT ₹70.3 Cr (14.4% margin) · EPS ₹7.84 · D/E 0.48 · Order book ₹140 Cr (Sep 2026)",
        "makes": "Integrated video surveillance, biometric authentication, IT infra, and proprietary SaaS products (StorePulse, CamStore, CheckCam, IDOne, CamPulse).",
        "sells_to": "317 customers (FY26): Government agencies, PSUs, educational institutions, and enterprises across transport, retail, logistics & telecom.",
        "competitors": "Peer P/E range cited in RHP notes: 16.4x to 494.8x (median ~13.1x; verify exact listed peers in RHP).",
        "future_outlook": "Strong momentum (47% revenue CAGR FY24–26, 66-member R&D team in AI/IoT). Risks: 100% OFS (zero cash goes to company) and government/PSU tender dependency.",
    },
    {
        "id": "oswal-cables",
        "name": "Oswal Cables",
        "board": "Mainboard",
        "stage": "OPEN",
        "dates": "28–30 Dec 2026",
        "listing_date": "04 Jan 2027",
        "price_band": "₹100 – ₹106",
        "lot_size": "141 shares (₹14,946)",
        "issue_size": "₹435 Cr (₹300 Cr Fresh + ₹135 Cr OFS)",
        "subscription": "Opens Mon 28 Dec",
        "gmp": "+₹5.5 to +₹6 (+5.2% to +5.7%)",
        "gmp_note": "Unofficial · 26 Dec 2026",
        "sector": "High-Voltage Cables & Conductors",
        "face_value": "₹5",
        "pe": "Check RHP (peer avg ~36.2x)",
        "roe": "21.1% (FY26) · 24.3% (H1 FY27)",
        "financials": "FY26 Income ₹626.5 Cr · PAT ₹28.9 Cr (4.6% margin) · H1 FY27 Income ₹657.1 Cr · D/E 1.70x",
        "makes": "High-voltage conductors (up to 765 kV), aerial bunched cables, LV/MV power cables, railway signalling cables, and turnkey transmission EPC (plus 100 MW/200 MWh BESS project).",
        "sells_to": "200+ customers across 24 countries: Power utilities, RDSO (Railways), KEC International, Ducab EW India, Amara Raja Power Systems & Texmaco Rail.",
        "competitors": "Apar Industries, KEI Industries, Dynamic Cables, Universal Cables, Diamond Power Infrastructure.",
        "future_outlook": "Fresh cash funds 5.18x cable capacity expansion at Jaipur (28,200 → 146,200 km/yr) + ₹48 Cr debt repayment. Risks: high leverage (D/E 1.70x) and FY25→FY26 slight dip before H1 FY27 jump.",
    },
    {
        "id": "shriram-food",
        "name": "Shriram Food Industry",
        "board": "Mainboard",
        "stage": "OPEN",
        "dates": "28–30 Dec 2026",
        "listing_date": "04 Jan 2027",
        "price_band": "₹52 – ₹57",
        "lot_size": "260 shares (₹14,820)",
        "issue_size": "₹150.43 Cr (₹120.79 Cr Fresh + ₹29.64 Cr OFS)",
        "subscription": "Opens Mon 28 Dec",
        "gmp": "₹0 (0.0%)",
        "gmp_note": "Unofficial · 26 Dec 2026",
        "sector": "Agri-Commodity Trading & Food Processing",
        "face_value": "₹10",
        "pe": "18.5x post-issue (14.8x peer note)",
        "roe": "18.2% (ROCE 15.9%)",
        "financials": "FY26 Rev ₹1,346.2 Cr · PAT ₹32.4 Cr (~2.4% thin margin) · Rev CAGR 42.2% FY24–26",
        "makes": "Primarily agri-food commodity trading (83% of FY26 revenue) alongside food processing plants in Nagpur & Kachchh.",
        "sells_to": "Export-heavy: 87% of total revenue (90% of trading revenue) comes from international export buyers.",
        "competitors": "Check RHP peer median (~10.9x P/E per Chittorgarh vs 14.8–18.5x issue valuation).",
        "future_outlook": "Moderate plant utilization (43% Nagpur, 48% Kachchh) gives upside if scaled, BUT thin trading margins, export/tariff concentration, and low moat led SBI Securities to assign an AVOID rating.",
    },
    {
        "id": "anjali-labtech",
        "name": "Anjali LabTech",
        "board": "Mainboard",
        "stage": "LISTING TODAY",
        "dates": "18–22 Dec 2026",
        "listing_date": "28 Dec 2026",
        "price_band": "₹512 – ₹539",
        "lot_size": "27 shares (₹14,553)",
        "issue_size": "₹1,100 Cr (₹925 Cr Fresh + ₹175 Cr OFS)",
        "subscription": "103.3x – 108.7x overall (Retail ~25–26x)",
        "gmp": "+₹303 (+56.2%)",
        "gmp_note": "Unofficial · 27 Dec 2026 (pre-listing)",
        "sector": "Lab-Grown Diamonds & MPCVD Machines",
        "face_value": "₹5",
        "pe": "40.2x FY26 (post-issue ~₹9,010 Cr mcap)",
        "roe": "48.0% (ROCE 46.2%)",
        "financials": "FY26 Rev ₹615.5 Cr (+30%) · PAT ₹200.9 Cr (+37%, 32.2% net margin) · EBITDA margin 42.9% · Assets ₹980 Cr",
        "makes": "Designs & builds MPCVD diamond-growing machines in Surat, grows rough lab-grown diamonds (LGDs), processes stones, makes jewellery & offers color enhancement.",
        "sells_to": "Global & domestic LGD growers, polishers and jewellery houses — top 10 customers contribute 59.4% of revenue.",
        "competitors": "Goldiam International (indirect listed peer cited in RHP at ~24.5x P/E).",
        "future_outlook": "Strong margins & ₹515 Cr capex for in-house MPCVD machines. Risks: top-10 buyer concentration (59%), rising debtor days (74.8→96.5), and falling global LGD prices.",
    },
    {
        "id": "supreet-chem",
        "name": "Supreet Chemicals",
        "board": "Mainboard",
        "stage": "CLOSED",
        "dates": "22–24 Dec 2026",
        "listing_date": "30 Dec 2026 (Allotment 28 Dec)",
        "price_band": "₹134 – ₹142",
        "lot_size": "105 shares",
        "issue_size": "₹400 Cr (plus ₹99 Cr pre-IPO @ ₹142)",
        "subscription": "42.7x – 45.2x overall (Retail 18.9x)",
        "gmp": "+₹6 (+4.2%, range ₹0–₹15)",
        "gmp_note": "Unofficial · 27 Dec 2026",
        "sector": "Specialty Chemical Intermediates",
        "face_value": "Check RHP",
        "pe": "Check RHP",
        "roe": "Check RHP",
        "financials": "FY26 Rev ₹407.3 Cr (30.3% CAGR FY24–26) · PAT ₹58.2 Cr (50.8% CAGR) · Op Cash Flow ₹54.1 Cr",
        "makes": "B2B specialty chemical intermediates (15+ chemistries) for dyes, pigments, pharma & personal care (20% share), plus contract manufacturing in Vapi, Gujarat.",
        "sells_to": "276 customers (Q1 FY27): Nirchem Dyes (23.5% of FY26 rev), Cropnosys, Acutaas, Anupam Rasayan, Colourtex & Archroma; notable China exports.",
        "competitors": "Deepak Nitrite, Aarti Industries, Atul, Balaji Amines, Alkyl Amines, Neogen Chemicals, Rossari Biotech (all much larger).",
        "future_outlook": "Facility 4 expands capacity +86% (6,962 → 12,985 MTPA). Risks: ₹464 Cr capex vs ₹54 Cr OCF, rising debt, top-10 buyers = 55.5% FY26 rev, single-city Vapi plants.",
    },
    {
        "id": "krishna-buildspace",
        "name": "Krishna Buildspace",
        "board": "Mainboard",
        "stage": "CLOSED",
        "dates": "22–24 Dec 2026",
        "listing_date": "30 Dec 2026 (Allotment 28 Dec)",
        "price_band": "₹129 – ₹136",
        "lot_size": "110 shares",
        "issue_size": "₹134.64 Cr",
        "subscription": "6.52x overall (Retail 7.65x)",
        "gmp": "+₹10 (+7.4%)",
        "gmp_note": "Unofficial · 22 Dec 2026 (stopped post-SEBI advisory)",
        "sector": "Civil Construction & EPC",
        "face_value": "Check RHP",
        "pe": "Check RHP (P/B 4.92x)",
        "roe": "39.3% (ROCE 31.3%)",
        "financials": "FY26 Rev ₹255.8 Cr (21.9% CAGR FY24–26) · PAT ₹25.1 Cr · Book-to-Bill 2.55x",
        "makes": "End-to-end engineering, procurement & construction (EPC) contracts (85+ completed projects since 1995, based in Ahmedabad).",
        "sells_to": "Central & state government bodies and PSUs (including CPWD and NPCC) via competitive tender bidding.",
        "competitors": "Garuda Construction & Engineering, Ahluwalia Contracts, B.L. Kashyap & Sons, Globe Civil Projects.",
        "future_outlook": "High ROE/ROCE and 27-year execution track record. Risks: rich P/B vs peers (4.92x vs 1.77–3.10x), PSU payment delays & tender competition.",
    },
    {
        "id": "sagar-defence",
        "name": "Sagar Defence Engineering",
        "board": "Mainboard",
        "stage": "CLOSED",
        "dates": "22–24 Dec 2026",
        "listing_date": "30 Dec 2026 (Allotment 28 Dec)",
        "price_band": "₹93 – ₹98",
        "lot_size": "153 shares",
        "issue_size": "₹3,412 Cr (₹1,200 Cr Fresh + OFS)",
        "subscription": "1.74x overall",
        "gmp": "+₹1 (+1.0%)",
        "gmp_note": "Unofficial · 25 Dec 2026",
        "sector": "Defence & Autonomous Systems",
        "face_value": "₹2",
        "pe": "~160.7x FY26 (expensive)",
        "roe": "19.5% (FY26)",
        "financials": "FY26 Rev ₹254.6 Cr (+145%) · PAT ₹87.9 Cr · EBITDA margin 47.5% · H1 FY27 PAT ₹101.6 Cr",
        "makes": "Unmanned surface boats, underwater vehicles, drones & ground robots powered by patented GENISYS autonomy software (built India's first autonomous surface vessel).",
        "sells_to": "Indian Navy (armed interceptor boats, mine-hunting underwater vehicles) and defence/security agencies.",
        "competitors": "Verify defence-drone peer table in RHP (niche autonomy segment).",
        "future_outlook": "Explosive revenue growth (154% CAGR FY24–26) and India defence indigenization tailwind. Risks: extreme P/E (~161x), lumpy government orders & modest 1.74x subscription.",
    },
    {
        "id": "carlsberg-india",
        "name": "Carlsberg India",
        "board": "Mainboard",
        "stage": "LISTED",
        "dates": "17–21 Dec 2026",
        "listing_date": "24 Dec 2026 (Actual debut ₹509 NSE / ₹510 BSE)",
        "price_band": "₹404 – ₹425 issue",
        "lot_size": "35 shares (₹14,875)",
        "issue_size": "₹3,672.80 Cr",
        "subscription": "64.76x overall (Retail 7.84x)",
        "gmp": "Listed ₹509–₹510 (+19.8% to +20.0%)",
        "gmp_note": "Actual debut · 24 Dec 2026",
        "sector": "Brewery / Consumer Beverages",
        "face_value": "Check RHP",
        "pe": "Check live Fundamentals tab post-listing",
        "roe": "Check RHP",
        "financials": "Issue priced at ₹425; debuted at ₹509 (NSE) / ₹510 (BSE). Check full financial statements in RHP / NSE filings.",
        "makes": "Beer & malt beverages (Carlsberg, Tuborg brands in India) via nationwide brewing & distribution.",
        "sells_to": "Indian retail liquor outlets, state excise corporations, bars, hotels & restaurants.",
        "competitors": "Major Indian breweries & alcobev peers (verify RHP peer table).",
        "future_outlook": "Strong institutional demand (64.8x sub) and steady premium-beer growth trend. Risks: state excise tax policy, distribution regulations & barley/input cost swings.",
    },
]

STOCK_PROFILES: Dict[str, Dict[str, Any]] = {
    "RELIANCE": {
        "name": "Reliance Industries",
        "country": "NSE",
        "sector": "Energy · Telecom · Retail",
        "pe": "20.3x",
        "roe": "8.8%",
        "roce": "10.8%",
        "face_value": "₹10",
        "debt_eq": "0.44",
        "competitors": ["Bharti Airtel", "DMart", "ONGC"],
        "profile": "India's largest conglomerate across O2C refining, Jio telecom, Reliance Retail, and New Energy.",
        "future_profit": "Retail scale, Jio tariffs, and New Energy commissioning drive multi-year profit visibility.",
        "long_term_bias": "SEE LIVE FUNDAMENTALS",
    },
    "TCS": {
        "name": "Tata Consultancy Services",
        "country": "NSE",
        "sector": "IT Services",
        "pe": "17.4x",
        "roe": "45.6%",
        "roce": "64.1%",
        "face_value": "₹1",
        "debt_eq": "0.10",
        "competitors": ["Infosys", "HCLTech", "Accenture"],
        "profile": "Global IT services leader delivering cloud, banking software, and enterprise AI transformation.",
        "future_profit": "High free cash flow and steady enterprise tech demand; watch US client IT budgets.",
        "long_term_bias": "SEE LIVE FUNDAMENTALS",
    },
    "NVDA": {
        "name": "NVIDIA Corporation",
        "country": "NASDAQ",
        "sector": "Semiconductors",
        "pe": "15.2x",
        "roe": "117.4%",
        "roce": "76.4%",
        "face_value": "$0.001",
        "debt_eq": "0.15",
        "competitors": ["AMD", "Broadcom", "Intel"],
        "profile": "Data-center GPU and CUDA platform leader powering global AI training and inference.",
        "future_profit": "Hyperscaler AI capex sustains high margins; elevated expectations increase earnings volatility.",
        "long_term_bias": "SEE LIVE FUNDAMENTALS",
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


async def fetch_ipo_news(query: str = "India Mainboard IPO", limit: int = 8) -> List[Dict[str, str]]:
    """Fetch live Google News RSS headlines for IPOs (free, no API key needed)."""
    from core.http_client import fetch_with_retry

    url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-IN&gl=IN&ceid=IN:en"
    try:
        resp = await fetch_with_retry("GET", url, timeout_sec=7.0, max_retries=1)
        if resp.status_code != 200:
            return []
        root = ET.fromstring(resp.text)
        items: List[Dict[str, str]] = []
        for el in root.findall(".//item")[:limit]:
            title = (el.findtext("title") or "").strip()
            link = (el.findtext("link") or "").strip()
            pub_date = (el.findtext("pubDate") or "").strip()
            if title:
                items.append({"title": title[:220], "link": link[:400], "pub_date": pub_date[:40]})
        return items
    except Exception:
        return []


async def analyze_custom_ipo(company_name: str) -> Dict[str, Any]:
    from core.config import get_settings
    from core.http_client import fetch_with_retry
    from core.logging_setup import redact_secrets

    name = company_name.strip()
    matched = next(
        (x for x in MAINBOARD_IPOS if name.lower() in x["name"].lower() or x["id"] in name.lower().replace(" ", "-")),
        None,
    )
    news = await fetch_ipo_news(f"{name} IPO India", limit=6)
    api_key = get_settings().gemini_api_key
    checklist = [
        "Check RHP for Face Value, Fresh Issue vs OFS split, and debt usage.",
        "Compare IPO P/E and ROE against top 3 listed sector peers.",
        "Check top-10 customer concentration & QIB/Anchor quality before Day 3.",
        GMP_DISCLAIMER,
    ]

    if not api_key:
        summary = (
            f"Found verified snapshot data for {matched['name']} ({matched['stage']}). "
            f"Add optional GEMINI_API_KEY on Render for an AI summary of any unlisted IPO."
            if matched
            else f"Live news fetched for '{name}'. Add optional GEMINI_API_KEY on Render for an AI breakdown, or check the official SEBI/NSE/BSE RHP."
        )
        return {
            "source": "snapshot+google-news-rss" if matched else "google-news-rss",
            "name": matched["name"] if matched else name,
            "matched_ipo": matched,
            "news": news,
            "summary": summary,
            "checklist": checklist,
        }

    prompt = (
        f"Analyze the Indian Mainboard IPO '{name}' concisely and honestly. "
        f"Never invent live GMP or subscription numbers you don't know. "
        f"Cover: What it makes, Major buyers/customers, Competitors, Valuation (P/E, ROE, Face Value), Future Profit Outlook, Key Risks."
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
                return {
                    "source": model,
                    "name": matched["name"] if matched else name,
                    "matched_ipo": matched,
                    "news": news,
                    "summary": text,
                    "checklist": [],
                }
            last_err = f"HTTP {r.status_code}: {redact_secrets(r.text)[:180]}"
        except Exception as e:
            last_err = redact_secrets(str(e))[:180]
    return {
        "source": "gemini-error",
        "name": matched["name"] if matched else name,
        "matched_ipo": matched,
        "news": news,
        "summary": f"Live headlines loaded, but Gemini API failed: {last_err}",
        "checklist": checklist,
    }
