"""
Gecko Trade — Market Calendar & Holiday Detector (India NSE/BSE, US, Global, Crypto 24/7).
Detects weekends, major exchange holidays (including Christmas Dec 25), and trading hours.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Tuple

IST = timezone(timedelta(hours=5, minutes=30))
EST = timezone(timedelta(hours=-5))

# Key annual fixed/known NSE & US holidays (MM-DD for fixed, YYYY-MM-DD for variable)
INDIA_HOLIDAYS_FIXED: Dict[str, str] = {
    "01-26": "Republic Day",
    "05-01": "Maharashtra Day",
    "08-15": "Independence Day",
    "10-02": "Gandhi Jayanti",
    "12-25": "Christmas Day",
}

INDIA_HOLIDAYS_DATED: Dict[str, str] = {
    "2026-03-03": "Holi",
    "2026-04-03": "Good Friday",
    "2026-04-14": "Dr. B.R. Ambedkar Jayanti",
    "2026-11-08": "Diwali (Laxmi Pujan)",
    "2026-11-24": "Guru Nanak Jayanti",
    "2027-03-22": "Holi",
    "2027-03-26": "Good Friday",
}

US_HOLIDAYS_FIXED: Dict[str, str] = {
    "01-01": "New Year's Day",
    "06-19": "Juneteenth",
    "07-04": "Independence Day",
    "12-25": "Christmas Day",
}

US_HOLIDAYS_DATED: Dict[str, str] = {
    "2026-01-19": "MLK Jr. Day",
    "2026-02-16": "Presidents' Day",
    "2026-04-03": "Good Friday",
    "2026-05-25": "Memorial Day",
    "2026-09-07": "Labor Day",
    "2026-11-26": "Thanksgiving Day",
}


def _check_market(now_local: datetime, fixed: Dict[str, str], dated: Dict[str, str], open_hm: Tuple[int, int], close_hm: Tuple[int, int]) -> Dict[str, Any]:
    ymd = now_local.strftime("%Y-%m-%d")
    md = now_local.strftime("%m-%d")
    if ymd in dated:
        return {"open": False, "is_holiday": True, "reason": f"Holiday: {dated[ymd]}", "label": f"CLOSED ({dated[ymd]})"}
    if md in fixed:
        return {"open": False, "is_holiday": True, "reason": f"Holiday: {fixed[md]}", "label": f"CLOSED ({fixed[md]})"}
    if now_local.weekday() >= 5:
        day = "Saturday" if now_local.weekday() == 5 else "Sunday"
        return {"open": False, "is_holiday": False, "reason": f"Weekend ({day})", "label": f"CLOSED ({day})"}
    cur_m = now_local.hour * 60 + now_local.minute
    o_m = open_hm[0] * 60 + open_hm[1]
    c_m = close_hm[0] * 60 + close_hm[1]
    if o_m <= cur_m <= c_m:
        return {"open": True, "is_holiday": False, "reason": "Regular Session", "label": "OPEN"}
    return {"open": False, "is_holiday": False, "reason": "Outside trading hours", "label": "AFTER HOURS"}


def get_market_status() -> Dict[str, Any]:
    now_utc = datetime.now(timezone.utc)
    now_ist = now_utc.astimezone(IST)
    now_est = now_utc.astimezone(EST)

    india = _check_market(now_ist, INDIA_HOLIDAYS_FIXED, INDIA_HOLIDAYS_DATED, (9, 15), (15, 30))
    us = _check_market(now_est, US_HOLIDAYS_FIXED, US_HOLIDAYS_DATED, (9, 30), (16, 0))
    crypto = {"open": True, "is_holiday": False, "reason": "Always Open (24/7)", "label": "24/7 OPEN"}
    glob = us if us["is_holiday"] or not us["open"] else {"open": True, "is_holiday": False, "reason": "Futures Active", "label": "OPEN"}

    any_holiday = india["is_holiday"] or us["is_holiday"]
    holiday_names = []
    if india["is_holiday"]:
        holiday_names.append(f"India NSE/BSE — {india['reason']}")
    if us["is_holiday"]:
        holiday_names.append(f"US Markets — {us['reason']}")

    if any_holiday:
        banner = f"Market Holiday Today ({now_ist.strftime('%b %d, %Y')}): {' · '.join(holiday_names)}. Crypto remains 24/7 OPEN."
    elif not india["open"] and not us["open"]:
        banner = f"Stock/F&O markets are currently closed ({now_ist.strftime('%a %H:%M IST')}). Crypto markets remain 24/7 OPEN."
    else:
        banner = ""

    return {
        "date_ist": now_ist.strftime("%a, %d %b %Y"),
        "time_ist": now_ist.strftime("%H:%M IST"),
        "is_holiday": any_holiday,
        "banner": banner,
        "markets": {
            "INDIA": india,
            "US": us,
            "CRYPTO": crypto,
            "GLOBAL": glob,
        },
    }
