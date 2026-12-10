from dataclasses import dataclass
from datetime import date, datetime, time, timezone
import os
from typing import Any
from zoneinfo import ZoneInfo

import httpx

PRAYER_ORDER = ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha")

FALLBACK_TIMINGS: dict[str, str] = {
    "Fajr": "05:30",
    "Dhuhr": "12:45",
    "Asr": "15:45",
    "Maghrib": "18:15",
    "Isha": "19:45",
}


@dataclass(frozen=True)
class PrayerTimeItem:
    name: str
    time_24h: str
    time_display: str
    is_next: bool


@dataclass(frozen=True)
class DailyPrayerSchedule:
    city: str
    country: str
    date_iso: str
    timezone_name: str
    items: list[PrayerTimeItem]
    next_prayer_name: str
    countdown_target: str  # "Iftar" or "Suhoor"
    countdown_label: str
    is_fallback: bool


# In-memory daily cache: key = (YYYY-MM-DD, city_lower, country_lower)
_DAILY_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}


def default_campus_location() -> tuple[str, str]:
    city = os.getenv("CAMPUS_CITY", "Linz").strip() or "Linz"
    country = os.getenv("CAMPUS_COUNTRY", "Austria").strip() or "Austria"
    return city, country


def _clean_hhmm(raw: str) -> str:
    """Strip timezone suffixes like '05:14 (CET)' -> '05:14'."""
    token = raw.strip().split(" ")[0]
    parts = token.split(":")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return f"{int(parts[0]):02d}:{int(parts[1]):02d}"
    return "12:00"


def _format_12h(hhmm: str) -> str:
    hour_str, minute_str = hhmm.split(":")
    dt = time(int(hour_str), int(minute_str))
    hour_12 = dt.hour % 12 or 12
    meridiem = "AM" if dt.hour < 12 else "PM"
    return f"{hour_12}:{dt.minute:02d} {meridiem}"


def _format_remaining(minutes_left: int, target: str) -> str:
    if minutes_left <= 0:
        return f"< 1m to {target}"
    hours, mins = divmod(minutes_left, 60)
    if hours > 0 and mins > 0:
        return f"{hours}h {mins}m to {target}"
    if hours > 0:
        return f"{hours}h to {target}"
    return f"{mins}m to {target}"


def _build_schedule(
    *,
    city: str,
    country: str,
    today_iso: str,
    timings: dict[str, str],
    timezone_name: str,
    is_fallback: bool,
) -> DailyPrayerSchedule:
    try:
        tz = ZoneInfo(timezone_name)
    except Exception:
        tz = timezone.utc

    now_local = datetime.now(tz)
    now_minutes = now_local.hour * 60 + now_local.minute

    parsed_minutes: list[tuple[str, str, int]] = []
    minutes_by_name: dict[str, int] = {}
    for name in PRAYER_ORDER:
        hhmm = _clean_hhmm(timings.get(name, FALLBACK_TIMINGS[name]))
        h, m = (int(x) for x in hhmm.split(":"))
        total_mins = h * 60 + m
        parsed_minutes.append((name, hhmm, total_mins))
        minutes_by_name[name] = total_mins

    next_prayer_name = PRAYER_ORDER[0]
    for name, _hhmm, total_mins in parsed_minutes:
        if total_mins > now_minutes:
            next_prayer_name = name
            break

    # Ramadan countdown: time to Maghrib (Iftar) during daytime, or Fajr (Suhoor) after Maghrib / before Fajr
    fajr_mins = minutes_by_name["Fajr"]
    maghrib_mins = minutes_by_name["Maghrib"]
    if fajr_mins <= now_minutes < maghrib_mins:
        countdown_target = "Iftar"
        remaining = maghrib_mins - now_minutes
    else:
        countdown_target = "Suhoor"
        if now_minutes >= maghrib_mins:
            remaining = (24 * 60 - now_minutes) + fajr_mins
        else:
            remaining = fajr_mins - now_minutes
    countdown_label = _format_remaining(remaining, countdown_target)

    items = [
        PrayerTimeItem(
            name=name,
            time_24h=hhmm,
            time_display=_format_12h(hhmm),
            is_next=(name == next_prayer_name),
        )
        for name, hhmm, _total_mins in parsed_minutes
    ]

    return DailyPrayerSchedule(
        city=city,
        country=country,
        date_iso=today_iso,
        timezone_name=timezone_name,
        items=items,
        next_prayer_name=next_prayer_name,
        countdown_target=countdown_target,
        countdown_label=countdown_label,
        is_fallback=is_fallback,
    )


async def get_today_prayer_times(
    city: str | None = None,
    country: str | None = None,
) -> DailyPrayerSchedule:
    """Fetch today's prayer times from Aladhan API with daily cache and fallback."""
    default_city, default_country = default_campus_location()
    resolved_city = (city or "").strip() or default_city
    resolved_country = (country or "").strip() or default_country

    today = date.today()
    today_iso = today.isoformat()
    cache_key = (today_iso, resolved_city.lower(), resolved_country.lower())

    cached = _DAILY_CACHE.get(cache_key)
    if cached is not None:
        return _build_schedule(
            city=resolved_city,
            country=resolved_country,
            today_iso=today_iso,
            timings=cached["timings"],
            timezone_name=cached["timezone_name"],
            is_fallback=cached["is_fallback"],
        )

    date_param = today.strftime("%d-%m-%Y")
    url = f"https://api.aladhan.com/v1/timingsByCity/{date_param}"
    params = {"city": resolved_city, "country": resolved_country, "method": 3}

    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            payload = resp.json()

        data = payload.get("data") or {}
        raw_timings = data.get("timings") or {}
        meta = data.get("meta") or {}
        tz_name = str(meta.get("timezone") or "UTC")

        cleaned_timings = {
            name: _clean_hhmm(str(raw_timings[name]))
            for name in PRAYER_ORDER
            if name in raw_timings
        }
        if len(cleaned_timings) == len(PRAYER_ORDER):
            # Evict stale dates while keeping multi-city entries for today
            stale_keys = [k for k in _DAILY_CACHE if k[0] != today_iso]
            for stale_key in stale_keys:
                _DAILY_CACHE.pop(stale_key, None)
            _DAILY_CACHE[cache_key] = {
                "timings": cleaned_timings,
                "timezone_name": tz_name,
                "is_fallback": False,
            }
            return _build_schedule(
                city=resolved_city,
                country=resolved_country,
                today_iso=today_iso,
                timings=cleaned_timings,
                timezone_name=tz_name,
                is_fallback=False,
            )
    except Exception:
        pass

    return _build_schedule(
        city=resolved_city,
        country=resolved_country,
        today_iso=today_iso,
        timings=FALLBACK_TIMINGS,
        timezone_name="UTC",
        is_fallback=True,
    )
