"""
Supabase storage helpers for health-insights.
All writes are idempotent upserts on log_date (DATE PRIMARY KEY).
"""

import logging
import os
from datetime import date, datetime, timedelta, timezone
from typing import Optional, List

from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()
log = logging.getLogger("supabase_store")

_client: Optional[Client] = None


def _get_client() -> Client:
    global _client
    if _client is None:
        _client = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])
    return _client


_INT_COLUMNS = {
    "sleep_score", "sleep_duration_min", "deep_sleep_min", "light_sleep_min",
    "rem_sleep_min", "awake_min",
    "hrv_overnight_avg", "hrv_overnight_low",
    "stress_avg", "stress_max",
    "time_at_rest_min", "time_low_stress_min", "time_medium_stress_min", "time_high_stress_min",
    "body_battery_start", "body_battery_end", "body_battery_high", "body_battery_morning", "resting_hr",
    "steps", "active_calories", "total_calories",
    "active_min_moderate", "active_min_vigorous", "floors_climbed",
    "weekly_intensity_total", "weekly_intensity_moderate",
    "weekly_intensity_vigorous", "weekly_intensity_goal",
    "workout_count", "workout_duration_min", "training_readiness",
    "workout_last_end_hour", "workout_avg_hr", "workout_max_hr",
    "fitness_age",
    "meeting_count", "meeting_duration_min",
    "timezone_change_hours", "humidity_pct",
    "mood_score", "alcohol_units",
}


def _coerce_ints(record: dict) -> dict:
    """Round floats to int for columns defined as INTEGER/SMALLINT in the schema.
    Garmin sometimes returns whole numbers as floats ('153.0'); Postgres rejects
    those for int columns, so we normalize before upsert."""
    for key in _INT_COLUMNS:
        val = record.get(key)
        if isinstance(val, float):
            record[key] = int(round(val))
    return record


def upsert_health_log(record: dict):
    """Upsert all metric fields for a day. Preserves existing Claude insights."""
    client = _get_client()
    client.table("daily_health_log").upsert(_coerce_ints(record), on_conflict="log_date").execute()
    log.info(f"Upserted health log for {record.get('log_date')}")


def upsert_insights(log_date: date, insights: dict):
    """Write Claude-generated insights back without overwriting metrics."""
    client = _get_client()
    client.table("daily_health_log").update({
        "claude_insights":       insights["narrative"],
        "claude_insight_tags":   insights["tags"],
        "claude_model":          insights["model"],
        "insights_generated_at": datetime.now(timezone.utc).isoformat(),
    }).eq("log_date", str(log_date)).execute()
    log.info(f"Saved insights for {log_date}: tags={insights['tags']}")


def fetch_recent_history(days: int = 30) -> list[dict]:
    """
    Returns the last N rows ordered oldest-first.
    Only fetches columns needed for insight context.
    """
    client = _get_client()
    result = (
        client.table("daily_health_log")
        .select(
            "log_date, sleep_score, sleep_duration_min, deep_sleep_min, rem_sleep_min, "
            "hrv_overnight_avg, hrv_status, stress_avg, body_battery_start, body_battery_end, "
            "time_at_rest_min, time_high_stress_min, "
            "resting_hr, steps, workout_count, workout_types, workout_load, workout_duration_min, "
            "workout_last_end_hour, workout_avg_hr, workout_max_hr, "
            "active_min_vigorous, training_readiness, "
            "weekly_intensity_total, weekly_intensity_goal, "
            "meeting_count, meeting_duration_min, heavy_meeting_day, "
            "travel_day, travel_destination, timezone_change_hours, "
            "temp_high_f, temp_low_f, humidity_pct, barometric_trend, "
            "mood_score, alcohol_units, caffeine_cutoff, sick, sleep_notes"
        )
        .order("log_date", desc=True)
        .limit(days)
        .execute()
    )
    rows = result.data or []
    return list(reversed(rows))  # oldest-first for Claude context


def fetch_date_range(start: date, end: date) -> List[dict]:
    """Returns rows for a specific date range, oldest-first."""
    client = _get_client()
    result = (
        client.table("daily_health_log")
        .select(
            "log_date, sleep_score, sleep_duration_min, deep_sleep_min, rem_sleep_min, "
            "hrv_overnight_avg, hrv_status, stress_avg, body_battery_start, body_battery_end, body_battery_morning, "
            "time_at_rest_min, time_high_stress_min, "
            "resting_hr, steps, workout_count, workout_types, workout_load, workout_duration_min, "
            "workout_last_end_hour, workout_avg_hr, workout_max_hr, "
            "active_min_vigorous, training_readiness, "
            "weekly_intensity_total, weekly_intensity_moderate, "
            "weekly_intensity_vigorous, weekly_intensity_goal, "
            "meeting_count, meeting_duration_min, heavy_meeting_day, calendar_synced_at, "
            "travel_day, travel_destination, "
            "temp_high_f, temp_low_f, barometric_trend, "
            "mood_score, alcohol_units, caffeine_cutoff, sick, active_calories"
        )
        .gte("log_date", str(start))
        .lte("log_date", str(end))
        .order("log_date", desc=False)
        .execute()
    )
    return result.data or []


def fetch_null_sleep_dates(start: date, end: date) -> List[str]:
    """Returns dates in [start, end] that need a Garmin re-pull: either the row
    exists with sleep_score IS NULL (watch hadn't synced yet), or the row is
    missing entirely (e.g. a crash before that day's upsert ever ran).
    Walks the full calendar range rather than trusting existing rows — a
    missing row used to be permanently invisible to backfill, since a query
    filtered on an existing column can never match a row that isn't there.
    Used by run.py backfill to re-pull Garmin for gap days."""
    client = _get_client()
    result = (
        client.table("daily_health_log")
        .select("log_date, sleep_score")
        .gte("log_date", str(start))
        .lte("log_date", str(end))
        .execute()
    )
    sleep_by_date = {r["log_date"]: r["sleep_score"] for r in (result.data or [])}

    gaps = []
    d = start
    while d <= end:
        if sleep_by_date.get(str(d)) is None:  # missing row, or row with null sleep_score
            gaps.append(str(d))
        d += timedelta(days=1)
    return gaps
