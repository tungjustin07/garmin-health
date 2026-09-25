"""
Garmin Connect data source.
Pulls sleep, HRV, stress, body battery, activity, and workout data for a given date.

Auth: token-based via garminconnect library (widget+cffi strategy bypasses 429).
Run setup_garmin_auth.py once to generate tokens stored in GARMIN_TOKENSTORE.
All API calls use .get() with None defaults — missing fields produce null columns, never crash.
"""

import logging
import os
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from garminconnect import Garmin
from garminconnect.exceptions import GarminConnectAuthenticationError

load_dotenv()
log = logging.getLogger("sources.garmin")


class GarminAuthExpired(RuntimeError):
    """Raised when Garmin tokens are dead. Surfaced loudly so run.py can fire a
    targeted re-auth alert instead of the misleading 'watch hasn't synced' message."""

GARMIN_TOKENSTORE = os.path.expanduser(
    os.getenv("GARMIN_TOKENSTORE", "~/.garmin_tokens")
)


def get_client() -> Garmin:
    client = Garmin()
    client.login(tokenstore=GARMIN_TOKENSTORE)
    return client


def fetch(target_date: date) -> dict:
    """
    Returns a normalized dict of Garmin metrics for target_date.
    Keys match daily_health_log columns.

    Set GARMIN_SYNC_RETRIES (default 0) to retry when sleep_score is None —
    useful for the daily digest where Garmin may not have finished syncing yet.
    Each retry waits GARMIN_SYNC_WAIT_MIN minutes (default 10).
    """
    max_retries  = int(os.getenv("GARMIN_SYNC_RETRIES", "0"))
    wait_minutes = int(os.getenv("GARMIN_SYNC_WAIT_MIN", "10"))

    for attempt in range(max_retries + 1):
        result = _fetch_once(target_date)
        if result.get("sleep_score") is not None:
            return result
        if attempt < max_retries:
            log.warning(
                f"sleep_score not yet available for {target_date} "
                f"(attempt {attempt+1}/{max_retries+1}) — "
                f"Garmin may still be syncing. Waiting {wait_minutes} min..."
            )
            time.sleep(wait_minutes * 60)

    if result.get("sleep_score") is None:
        log.warning(f"sleep_score still None after {max_retries+1} attempt(s) — Garmin data incomplete")
    return result


def _fetch_once(target_date: date, client: Optional[Garmin] = None) -> dict:
    client = client or get_client()
    cdate = str(target_date)
    log.info(f"Fetching Garmin data for {cdate}")

    sleep       = _call(client.get_sleep_data, cdate)
    hrv         = _get_hrv_payload(client, cdate)
    stress      = _call(client.get_stress_data, cdate)
    all_day     = _call(client.get_all_day_stress, cdate)
    body_bat    = _call(client.get_body_battery, cdate, cdate)
    summary     = _call(client.get_user_summary, cdate)
    rhr         = _call(client.get_rhr_day, cdate)
    activities  = _call(client.get_activities_by_date, cdate, cdate)
    readiness   = _call(client.get_training_readiness, cdate)
    max_metrics = _call(client.get_max_metrics, cdate)
    tr_status   = _call(client.get_training_status, cdate)
    respiration = _call(client.get_respiration_data, cdate)
    fitness_age = _call(client.get_fitnessage_data, cdate)
    intensity   = _call(client.get_intensity_minutes_data, cdate)

    result = {}
    result.update(_parse_sleep(sleep))
    result.update(_parse_hrv(hrv))
    result.update(_parse_stress(stress))
    result.update(_parse_all_day_stress(all_day))
    result.update(_parse_body_battery(body_bat))
    result["body_battery_morning"] = extract_morning_battery(body_bat, sleep, os.getenv("USER_TIMEZONE"))
    result.update(_parse_summary(summary))
    result.update(_parse_rhr(rhr))
    result.update(_parse_activities(activities))
    result.update(_parse_readiness(readiness))
    result.update(_parse_max_metrics(max_metrics))
    result.update(_parse_training_status(tr_status))
    result.update(_parse_respiration(respiration))
    result.update(_parse_fitness_age(fitness_age))
    result.update(_parse_intensity_minutes(intensity))
    result["garmin_synced_at"] = datetime.now(timezone.utc).isoformat()

    log.info(f"Garmin: sleep={result.get('sleep_score')} hrv={result.get('hrv_overnight_avg')} "
             f"stress={result.get('stress_avg')} vo2max={result.get('vo2_max')} "
             f"readiness={result.get('training_readiness')} workouts={result.get('workout_count', 0)}")
    return result


# ── Parsers ───────────────────────────────────────────────────────────────────

def _parse_sleep(data: Optional[dict]) -> dict:
    if not data:
        return {}
    dto = data.get("dailySleepDTO") or {}
    scores = dto.get("sleepScores") or {}
    # sleepNotes is a user-entered note from the Garmin Connect app.
    # Try common field names; Garmin has used both across API versions.
    raw_notes = (
        dto.get("sleepNotes")
        or dto.get("notes")
        or data.get("sleepNotes")
    )
    notes = raw_notes.strip() if isinstance(raw_notes, str) and raw_notes.strip() else None
    return {
        "sleep_score":        (scores.get("overall") or {}).get("value"),
        "sleep_start_utc":    _ms_to_iso(dto.get("sleepStartTimestampGMT")),
        "sleep_end_utc":      _ms_to_iso(dto.get("sleepEndTimestampGMT")),
        "sleep_duration_min": _sec_to_min(dto.get("sleepTimeSeconds")),
        "deep_sleep_min":     _sec_to_min(dto.get("deepSleepSeconds")),
        "light_sleep_min":    _sec_to_min(dto.get("lightSleepSeconds")),
        "rem_sleep_min":      _sec_to_min(dto.get("remSleepSeconds")),
        "awake_min":          _sec_to_min(dto.get("awakeSleepSeconds")),
        "sleep_respiration":  dto.get("averageRespirationValue"),
        "avg_overnight_spo2": dto.get("averageSpO2Value"),
        "sleep_notes":        notes,
    }


def _parse_hrv(data: Optional[dict]) -> dict:
    if not data:
        return {}
    summary = data.get("hrvSummary") or {}
    if not summary:
        # Some HRV endpoints return {"hrvSummaries": [...]} instead of {"hrvSummary": {...}}
        summaries = data.get("hrvSummaries") or []
        if summaries and isinstance(summaries, list):
            summary = summaries[0] or {}
    raw_status = summary.get("status") or ""
    return {
        "hrv_overnight_avg": summary.get("lastNightAvg") or summary.get("lastNight"),
        "hrv_overnight_low": summary.get("lastNight5MinLow") or summary.get("lastNightLow"),
        "hrv_status":        raw_status.lower() or None,
    }


def _parse_stress(data: Optional[dict]) -> dict:
    if not data:
        return {}
    return {
        "stress_avg": data.get("avgStressLevel"),
        "stress_max": data.get("maxStressLevel"),
    }


def _parse_all_day_stress(data: Optional[dict]) -> dict:
    """Bucket 3-min stress samples into rest/low/medium/high minutes.

    Garmin levels:  -2 off-wrist, -1 no data, 0 not measurable (exercising),
                    1-25 rest, 26-50 low, 51-75 medium, 76-100 high.
    Samples are 3 minutes apart, so count * 3 = minutes."""
    if not data:
        return {}
    values = data.get("stressValuesArray") or []
    INTERVAL_MIN = 3
    rest = low = medium = high = 0
    for entry in values:
        if len(entry) < 2 or entry[1] is None:
            continue
        level = entry[1]
        if 1 <= level <= 25:     rest += 1
        elif 26 <= level <= 50:  low += 1
        elif 51 <= level <= 75:  medium += 1
        elif 76 <= level <= 100: high += 1
    if rest + low + medium + high == 0:
        return {}
    return {
        "time_at_rest_min":       rest * INTERVAL_MIN,
        "time_low_stress_min":    low * INTERVAL_MIN,
        "time_medium_stress_min": medium * INTERVAL_MIN,
        "time_high_stress_min":   high * INTERVAL_MIN,
    }


def _parse_body_battery(data: Optional[list]) -> dict:
    if not data or not isinstance(data, list):
        return {}
    day = data[0] if data else {}
    values_array = day.get("bodyBatteryValuesArray") or []
    # Older Garmin data (e.g. 2016) returns entries like [ts, None] — filter
    # those out before max() so we don't TypeError on None > None.
    levels = [entry[1] for entry in values_array if len(entry) >= 2 and entry[1] is not None]
    if not levels:
        return {}
    return {
        "body_battery_start": levels[0],
        "body_battery_end":   levels[-1],
        "body_battery_high":  max(levels),
    }


def extract_morning_battery(
    body_bat: Optional[list],
    sleep_data: Optional[dict],
    tz_name: Optional[str] = None,
    window_hours: int = 2,
) -> Optional[int]:
    """Peak Body Battery in the `window_hours` after wake — the morning capacity
    signal Garmin Connect surfaces, distinct from body_battery_high (the all-day
    peak). Primary window is [sleepEnd, sleepEnd + window_hours] compared in GMT,
    since Body Battery samples and sleepEndTimestampGMT share the GMT epoch-ms
    frame. Falls back to the highest reading between 05:00–10:00 local (tz_name)
    when sleep end is unknown. Returns None when no sample lands in either window
    — callers leave the column NULL rather than substituting the all-day peak."""
    if not body_bat or not isinstance(body_bat, list):
        return None
    day = body_bat[0] or {}
    samples = []
    for entry in day.get("bodyBatteryValuesArray") or []:
        # Older data (e.g. 2016) returns [ts, None] — skip those.
        if len(entry) >= 2 and entry[0] is not None and entry[1] is not None:
            samples.append((int(entry[0]), int(entry[1])))
    if not samples:
        return None

    # Primary: post-wake window, compared in GMT epoch-ms.
    sleep_end_ms = ((sleep_data or {}).get("dailySleepDTO") or {}).get("sleepEndTimestampGMT")
    if sleep_end_ms:
        lo = int(sleep_end_ms)
        hi = lo + window_hours * 3600 * 1000
        windowed = [lv for ts, lv in samples if lo <= ts <= hi]
        if windowed:
            return max(windowed)

    # Fallback: highest reading between 05:00–10:00 local time.
    try:
        tz = ZoneInfo(tz_name) if tz_name else timezone.utc
    except Exception:
        tz = timezone.utc
    morning = [lv for ts, lv in samples
               if 5 <= datetime.fromtimestamp(ts / 1000, tz=tz).hour < 10]
    return max(morning) if morning else None


def _parse_summary(data: Optional[dict]) -> dict:
    if not data:
        return {}
    return {
        "steps":               data.get("totalSteps"),
        "active_calories":     data.get("activeKilocalories"),
        "total_calories":      data.get("burnedKilocalories"),
        "active_min_moderate": data.get("moderateIntensityMinutes"),
        "active_min_vigorous": data.get("vigorousIntensityMinutes"),
        "floors_climbed":      data.get("floorsAscended"),
    }


def _parse_rhr(data: Optional[dict]) -> dict:
    if not data:
        return {}
    metrics = (data.get("allMetrics") or {}).get("metricsMap") or {}
    rhr_list = metrics.get("WELLNESS_RESTING_HEART_RATE") or []
    if rhr_list:
        return {"resting_hr": rhr_list[0].get("value")}
    return {}


def _parse_readiness(data: Optional[dict]) -> dict:
    if not data:
        return {}
    # Top-level score or nested under dailyTrainingReadiness
    score = data.get("score") or (data.get("dailyTrainingReadiness") or {}).get("score")
    return {"training_readiness": score}


def _parse_max_metrics(data: Optional[list]) -> dict:
    if not data or not isinstance(data, list):
        return {}
    for entry in data:
        generic = entry.get("generic") or {}
        vo2 = generic.get("vo2MaxPreciseValue") or generic.get("vo2MaxValue")
        if vo2:
            return {"vo2_max": round(float(vo2), 1)}
    return {}


def _parse_training_status(data: Optional[dict]) -> dict:
    if not data:
        return {}
    # Response varies — try common structures
    latest = data.get("latestTrainingStatusRecord") or data.get("trainingStatusRecord") or data
    if isinstance(latest, list) and latest:
        latest = latest[0]
    return {
        "training_status":        latest.get("trainingStatus") or latest.get("trainingStatusFormattedValue"),
        "training_load_acute":    latest.get("acuteTrainingLoad") or latest.get("shortTermTrainingLoad"),
        "training_load_chronic":  latest.get("chronicTrainingLoad") or latest.get("longTermTrainingLoad"),
    }


def _parse_respiration(data: Optional[dict]) -> dict:
    if not data:
        return {}
    avg = data.get("avgWakingRespirationValue") or data.get("averageRespirationValue")
    return {"avg_respiration_rate": avg}


def _parse_fitness_age(data: Optional[dict]) -> dict:
    if not data:
        return {}
    age = data.get("biologicalAge") or data.get("fitnessAge")
    return {"fitness_age": int(age) if age else None}


def _parse_intensity_minutes(data: Optional[dict]) -> dict:
    if not data:
        return {}
    return {
        "weekly_intensity_total":    data.get("weeklyTotal"),
        "weekly_intensity_moderate": data.get("weeklyModerate"),
        "weekly_intensity_vigorous": data.get("weeklyVigorous"),
        "weekly_intensity_goal":     data.get("weekGoal"),
    }


def _parse_activities(activities: Optional[list]) -> dict:
    if not activities:
        return {"workout_count": 0, "workout_types": [], "workout_duration_min": 0, "workout_load": None}
    types    = [a.get("activityType", {}).get("typeKey") for a in activities if a.get("activityType")]
    duration = sum(int(a.get("duration", 0)) for a in activities) // 60
    load_sum = sum(float(a.get("activityTrainingLoad") or 0) for a in activities)
    readiness = activities[0].get("trainingReadinessScore") if activities else None

    # Latest workout end time (local) — key signal for sleep correlation
    last_end_hour = None
    latest_end_dt = None
    for a in activities:
        start_str = a.get("startTimeLocal")
        dur_secs  = a.get("duration")
        if start_str and dur_secs:
            try:
                start_dt = datetime.strptime(str(start_str)[:19], "%Y-%m-%d %H:%M:%S")
                end_dt   = start_dt + timedelta(seconds=int(dur_secs))
                if latest_end_dt is None or end_dt > latest_end_dt:
                    latest_end_dt = end_dt
                    last_end_hour = end_dt.hour
            except Exception:
                pass

    hr_avgs  = [a.get("averageHR") for a in activities if a.get("averageHR")]
    hr_maxes = [a.get("maxHR")     for a in activities if a.get("maxHR")]

    return {
        "workout_count":         len(activities),
        "workout_types":         [t for t in types if t],
        "workout_duration_min":  duration or None,
        "workout_load":          round(load_sum, 1) if load_sum else None,
        "training_readiness":    readiness,
        "workout_last_end_hour": last_end_hour,
        "workout_avg_hr":        int(round(sum(hr_avgs) / len(hr_avgs))) if hr_avgs else None,
        "workout_max_hr":        max(hr_maxes) if hr_maxes else None,
    }


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_hrv_payload(client: Garmin, cdate: str) -> dict:
    """
    Retrieve HRV payload with a fallback endpoint and explicit diagnostics.
    Garmin can return {} when HRV Status is unavailable for account/device/date.
    """
    primary = _call(client.get_hrv_data, cdate)
    if primary:
        return primary

    # Fallback range endpoint occasionally works when single-day endpoint does not.
    fallback = _call(client.connectapi, f"/hrv-service/hrv/daily/{cdate}/{cdate}")
    if fallback:
        return fallback

    log.info(
        "Garmin HRV data unavailable for %s (both single-day and range endpoints empty). "
        "This usually means HRV Status is not available for this account/device/date.",
        cdate,
    )
    return {}

def _call(fn, *args):
    """Call a Garmin API function. Re-raises auth errors as GarminAuthExpired
    so run.py can fire a targeted re-auth alert; swallows everything else as
    a warning (per-call failures shouldn't kill the whole fetch)."""
    try:
        time.sleep(0.3)  # gentle rate limiting
        return fn(*args)
    except GarminConnectAuthenticationError as e:
        raise GarminAuthExpired(
            f"Garmin auth dead during {fn.__name__}: {e}. "
            "Run setup_garmin_auth.py + update GARMIN_TOKEN_JSON GitHub secret."
        ) from e
    except Exception as e:
        msg = str(e).lower()
        if "401" in msg or "unauthorized" in msg or "social profile" in msg:
            raise GarminAuthExpired(
                f"Garmin auth dead during {fn.__name__} (detected via 401): {e}. "
                "Run setup_garmin_auth.py + update GARMIN_TOKEN_JSON GitHub secret."
            ) from e
        log.warning(f"{fn.__name__} failed: {e}")
        return None


def ping_auth() -> bool:
    """Lightweight auth check for run.py preflight. Raises GarminAuthExpired if
    tokens are dead. ~1 second."""
    client = get_client()
    name = client.get_full_name()
    log.info(f"Garmin auth OK ({name})")
    return True


def _sec_to_min(seconds) -> Optional[int]:
    return int(seconds) // 60 if seconds else None


def _ms_to_iso(ms) -> Optional[str]:
    if not ms:
        return None
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).isoformat()
