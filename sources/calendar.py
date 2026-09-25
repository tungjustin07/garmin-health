"""
Google Calendar data source.
Pulls meeting metrics and detects travel days from calendar events.

Auth: OAuth2 via google-auth. Run setup_gcal_auth.py once to generate token.
Travel detection uses event titles, locations, and timezone offsets — no extra API calls.
"""

import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import httpx
from dotenv import load_dotenv
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

load_dotenv()
log = logging.getLogger("sources.calendar")

GCAL_TOKEN_FILE = os.path.expanduser(
    os.getenv("GCAL_TOKEN_FILE", "~/.config/health-insights/gcal_token.json")
)
GCAL_SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]
USER_TIMEZONE = os.getenv("USER_TIMEZONE", "America/Los_Angeles")

# Events shorter than this are ignored (reminders, 5-min blocks, etc.)
MIN_MEETING_MIN = 15

# Calendar event titles/keywords to skip
SKIP_KEYWORDS = ["ooo", "out of office", "lunch", "block", "focus time", "commute",
                 "personal", "dentist appt", "doctor", "gym", "workout"]

# Travel signal keywords in event title or location
TRAVEL_KEYWORDS = ["flight", "travel", "hotel", "airport", "airbnb", "iad", "sfo", "lax",
                   "jfk", "ewr", "ord", "dfw", "atl", "sea", "bos", "mia", "den",
                   "→", "->", "departing", "arriving", "layover"]


def get_credentials() -> Credentials:
    if not os.path.exists(GCAL_TOKEN_FILE):
        raise FileNotFoundError(
            f"GCal token not found at {GCAL_TOKEN_FILE}. Run setup_gcal_auth.py first."
        )
    with open(GCAL_TOKEN_FILE) as f:
        creds = Credentials.from_authorized_user_info(json.load(f), GCAL_SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(GCAL_TOKEN_FILE, "w") as f:
            f.write(creds.to_json())
    return creds


def fetch(target_date: date) -> dict:
    """
    Returns meeting metrics and travel flags for target_date.
    Keys match daily_health_log columns.
    """
    log.info(f"Fetching calendar data for {target_date}")
    creds = get_credentials()

    # Day boundaries in UTC (GCal API expects RFC3339)
    day_start = datetime(target_date.year, target_date.month, target_date.day,
                         0, 0, 0, tzinfo=timezone.utc).isoformat()
    day_end   = datetime(target_date.year, target_date.month, target_date.day,
                         23, 59, 59, tzinfo=timezone.utc).isoformat()

    params = {
        "timeMin":      day_start,
        "timeMax":      day_end,
        "singleEvents": True,
        "orderBy":      "startTime",
        "maxResults":   250,
    }
    headers = {"Authorization": f"Bearer {creds.token}"}

    resp = httpx.get(
        "https://www.googleapis.com/calendar/v3/calendars/primary/events",
        params=params, headers=headers, timeout=20,
    )
    resp.raise_for_status()
    events = resp.json().get("items", [])

    result = _normalize(events, target_date)
    result["calendar_synced_at"] = datetime.now(timezone.utc).isoformat()
    log.info(f"Calendar: meetings={result.get('meeting_count')} "
             f"duration={result.get('meeting_duration_min')}min "
             f"travel={result.get('travel_day')}")
    return result


def _normalize(events: list, target_date: date) -> dict:
    meetings = []
    travel_signals = []

    for ev in events:
        title    = (ev.get("summary") or "").strip()
        location = (ev.get("location") or "").strip()

        # Detect travel regardless of whether we count it as a "meeting"
        if _is_travel_signal(title, location):
            travel_signals.append({"title": title, "location": location, "event": ev})

        if _should_skip(ev):
            continue

        start_str = (ev.get("start") or {}).get("dateTime")
        end_str   = (ev.get("end")   or {}).get("dateTime")
        if not start_str or not end_str:
            continue

        try:
            start_dt = datetime.fromisoformat(start_str)
            end_dt   = datetime.fromisoformat(end_str)
        except ValueError:
            continue

        duration_min = int((end_dt - start_dt).total_seconds() / 60)
        if duration_min < MIN_MEETING_MIN:
            continue

        meetings.append({"start": start_dt, "end": end_dt, "duration_min": duration_min})

    travel_result = _parse_travel(travel_signals)

    if not meetings:
        return {
            "meeting_count": 0,
            "meeting_duration_min": 0,
            "first_meeting_time": None,
            "last_meeting_time": None,
            **travel_result,
        }

    total_min   = sum(m["duration_min"] for m in meetings)
    first_start = min(m["start"] for m in meetings)
    last_end    = max(m["end"]   for m in meetings)

    # Convert to local time string for storage
    def _to_local_time(dt: datetime) -> str:
        try:
            local = dt.astimezone()
        except Exception:
            local = dt
        return local.strftime("%H:%M:%S")

    return {
        "meeting_count":        len(meetings),
        "meeting_duration_min": total_min,
        "first_meeting_time":   _to_local_time(first_start),
        "last_meeting_time":    _to_local_time(last_end),
        **travel_result,
    }


def _parse_travel(signals: list) -> dict:
    if not signals:
        return {"travel_day": False, "travel_destination": None, "timezone_change_hours": None}

    # Try to extract destination from title or location
    destination = None
    for s in signals:
        loc = s.get("location") or ""
        title = s.get("title") or ""
        # Prefer location field if it looks like a city
        if loc and len(loc) < 80:
            destination = loc.split(",")[0].strip()
            break
        # Fall back to parsing "Flight to X" or "→ X" patterns
        for pattern in [r"→\s*(.+)", r"->\s*(.+)", r"[Ff]light to (.+)", r"[Tt]ravel(?:ing)? to (.+)"]:
            m = re.search(pattern, title)
            if m:
                destination = m.group(1).strip()[:50]
                break
        if destination:
            break

    # Try to estimate timezone delta from event offsets
    tz_delta = None
    for s in signals:
        ev = s.get("event") or {}
        start_str = (ev.get("start") or {}).get("dateTime")
        if start_str:
            try:
                dt = datetime.fromisoformat(start_str)
                if dt.utcoffset() is not None:
                    event_offset_h = dt.utcoffset().total_seconds() / 3600
                    # Home timezone offset (approximate from USER_TIMEZONE env)
                    home_offset_h = _home_utc_offset()
                    delta = int(abs(event_offset_h - home_offset_h))
                    if delta > 0:
                        tz_delta = delta
                        break
            except Exception:
                pass

    return {
        "travel_day":             True,
        "travel_destination":     destination,
        "timezone_change_hours":  tz_delta,
    }


def _is_travel_signal(title: str, location: str) -> bool:
    combined = (title + " " + location).lower()
    return any(kw in combined for kw in TRAVEL_KEYWORDS)


def _should_skip(event: dict) -> bool:
    title = (event.get("summary") or "").lower()

    # Skip declined events
    for attendee in (event.get("attendees") or []):
        if attendee.get("self") and attendee.get("responseStatus") == "declined":
            return True

    # Skip all-day events (no dateTime, only date)
    if "dateTime" not in (event.get("start") or {}):
        return True

    # Skip blocked/personal holds
    if any(kw in title for kw in SKIP_KEYWORDS):
        return True

    return False


def _home_utc_offset() -> float:
    """Approximate UTC offset for the configured home timezone."""
    try:
        import zoneinfo
        tz = zoneinfo.ZoneInfo(USER_TIMEZONE)
        now = datetime.now(tz)
        return now.utcoffset().total_seconds() / 3600
    except Exception:
        return -8.0  # PST fallback
