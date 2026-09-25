"""
Open-Meteo weather data source.
Free API, no key required. Returns temp, humidity, precipitation, and barometric trend.
"""

import logging
import os
from datetime import date
from typing import Optional

import httpx
from dotenv import load_dotenv

load_dotenv()
log = logging.getLogger("sources.weather")

USER_LAT = os.getenv("USER_LAT", "37.7749")
USER_LNG = os.getenv("USER_LNG", "-122.4194")

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"


def fetch(target_date: date) -> dict:
    """
    Returns weather metrics for target_date at the configured lat/lng.
    Keys match daily_health_log columns.
    """
    log.info(f"Fetching weather for {target_date} at {USER_LAT},{USER_LNG}")
    date_str = str(target_date)

    try:
        resp = httpx.get(OPEN_METEO_URL, params={
            "latitude":            USER_LAT,
            "longitude":           USER_LNG,
            "daily":               "temperature_2m_max,temperature_2m_min,precipitation_sum,relative_humidity_2m_mean",
            "hourly":              "surface_pressure",
            "temperature_unit":    "fahrenheit",
            "precipitation_unit":  "mm",
            "timezone":            "auto",
            "start_date":          date_str,
            "end_date":            date_str,
        }, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        log.warning(f"Weather fetch failed: {e}")
        return {}

    result = _parse(data)
    log.info(f"Weather: high={result.get('temp_high_f')}F low={result.get('temp_low_f')}F "
             f"humidity={result.get('humidity_pct')}% pressure={result.get('barometric_trend')}")
    return result


def _parse(data: dict) -> dict:
    daily   = data.get("daily") or {}
    hourly  = data.get("hourly") or {}

    temps_max = (daily.get("temperature_2m_max") or [None])
    temps_min = (daily.get("temperature_2m_min") or [None])
    precip    = (daily.get("precipitation_sum")  or [None])
    humidity  = (daily.get("relative_humidity_2m_mean") or [None])

    temp_high = round(temps_max[0], 1) if temps_max[0] is not None else None
    temp_low  = round(temps_min[0], 1) if temps_min[0] is not None else None
    precip_mm = round(precip[0], 1) if precip[0] is not None else None
    hum_pct   = int(humidity[0]) if humidity[0] is not None else None

    pressure_trend = _barometric_trend(hourly.get("surface_pressure") or [])

    return {
        "temp_high_f":      temp_high,
        "temp_low_f":       temp_low,
        "precip_mm":        precip_mm,
        "humidity_pct":     hum_pct,
        "barometric_trend": pressure_trend,
    }


def _barometric_trend(hourly_pressure: list) -> Optional[str]:
    """
    Compare average pressure of first 6 hours vs last 6 hours.
    Rising/falling/stable based on > 2 hPa delta.
    """
    if len(hourly_pressure) < 12:
        return None
    valid = [p for p in hourly_pressure if p is not None]
    if len(valid) < 12:
        return None
    morning = sum(valid[:6]) / 6
    evening = sum(valid[-6:]) / 6
    delta   = evening - morning
    if delta > 2:
        return "rising"
    elif delta < -2:
        return "falling"
    return "stable"
