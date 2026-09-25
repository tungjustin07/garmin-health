"""
Claude-powered insight generation.
Passes today's full record + 30-day history CSV to Claude and parses:
  - narrative: prose digest (3-5 sentences)
  - tags: structured list for Supabase filtering
"""

import json
import logging
import os
from datetime import date
from typing import Optional

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"), override=True)
log = logging.getLogger("claude_analyze")

CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6")

_client: Optional[Anthropic] = None


def _get_client() -> Anthropic:
    global _client
    if _client is None:
        _client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    return _client


def generate_insights(today: dict, history: list[dict]) -> dict:
    """
    Returns dict with keys: narrative (str), tags (list[str]), model (str).
    """
    prompt = _build_prompt(today, history)
    log.info(f"Calling Claude ({CLAUDE_MODEL}) for insights...")
    msg = _get_client().messages.create(
        model=CLAUDE_MODEL,
        max_tokens=1000,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = msg.content[0].text
    result = _parse_response(raw)
    result["model"] = CLAUDE_MODEL
    log.info(f"Insights generated: {len(result['narrative'])} chars, tags={result['tags']}")
    return result


def _build_prompt(today: dict, history: list[dict]) -> str:
    today_json   = json.dumps(today, indent=2, default=str)
    history_csv  = _history_to_csv(history)
    log_date     = today.get("log_date", "")

    return f"""You are a personal health analytics assistant. Surface non-obvious patterns that fitness trackers miss — especially how work stress, travel, weather, alcohol, and workout timing interact with sleep and recovery.

## Today's Data ({log_date})
```json
{today_json}
```

## Last 30 Days (CSV — oldest first)
```
{history_csv}
```

## Task

Write a morning digest (3–5 sentences) covering:
1. Last night's sleep quality and what it likely means for today's energy/focus
2. Recovery signals — resting HR vs baseline, stress levels, body battery; note if a workout 2 days ago might explain any drop
3. Any pattern you detect from the data — alcohol, travel, weather pressure drops — compare against their baseline. Only flag a pattern if it appears 3+ times in history.
4. One direct, specific recommendation for today (workout intensity, sleep target, etc.)

Rules:
- Be direct. No filler ("make sure to stay hydrated", "listen to your body").
- Cite specific numbers when making a claim ("HRV of 48 is 11 pts below your 30-day avg of 59").
- If sleep_notes is present, treat it as ground-truth context (illness, disruption, travel stress) and weave it into the narrative. Do not repeat the note verbatim.
- If manual log data is absent (null mood/alcohol/caffeine), do not mention those fields.
- HRV data is not available for this device (Garmin 935) — do not mention HRV.
- If travel_day is true, factor in jet lag recovery timeline.
- Max 200 words.

After the narrative, output ONLY this JSON block (nothing after it):
```json
{{"tags": ["tag1", "tag2"]}}
```

Valid tags: sleep_debt, sleep_surplus, post_workout_fatigue,
high_stress_day, low_stress_day, push_day, recovery_day, body_battery_low,
alcohol_sleep_impact, travel_day,
jet_lag_recovery, weather_pressure_drop, late_caffeine, sick_day, mood_sleep_correlation"""


def _history_to_csv(history: list[dict]) -> str:
    if not history:
        return "No history available."
    cols = [
        "log_date", "sleep_score", "sleep_duration_min", "deep_sleep_min", "rem_sleep_min",
        "stress_avg", "time_at_rest_min", "time_high_stress_min",
        "body_battery_start", "body_battery_end", "resting_hr",
        "workout_count", "workout_load", "workout_duration_min",
        "workout_last_end_hour", "workout_avg_hr",
        "training_readiness", "weekly_intensity_total", "weekly_intensity_goal",
        "travel_day",
        "temp_high_f", "barometric_trend", "mood_score", "alcohol_units", "caffeine_cutoff",
        "sleep_notes",
    ]
    lines = [",".join(cols)]
    for row in history:
        lines.append(",".join(str(row.get(c) if row.get(c) is not None else "") for c in cols))
    return "\n".join(lines)


def generate_weekly_insights(this_week: list, prior_week: list) -> dict:
    """
    Generates a weekly summary comparing this week vs the prior week.
    Returns dict with keys: narrative (str), tags (list[str]), model (str).
    """
    prompt = _build_weekly_prompt(this_week, prior_week)
    log.info(f"Calling Claude ({CLAUDE_MODEL}) for weekly insights...")
    msg = _get_client().messages.create(
        model=CLAUDE_MODEL,
        max_tokens=1500,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = msg.content[0].text
    result = _parse_response(raw)
    result["model"] = CLAUDE_MODEL
    log.info(f"Weekly insights: {len(result['narrative'])} chars, tags={result['tags']}")
    return result


def _build_weekly_prompt(this_week: list, prior_week: list) -> str:
    this_csv  = _history_to_csv(this_week)
    prior_csv = _history_to_csv(prior_week)

    this_start  = this_week[0]["log_date"]  if this_week  else "?"
    this_end    = this_week[-1]["log_date"] if this_week  else "?"
    prior_start = prior_week[0]["log_date"] if prior_week else "?"
    prior_end   = prior_week[-1]["log_date"] if prior_week else "?"

    # Compute averages and trends for context
    def avg(rows, key):
        vals = [float(r[key]) for r in rows if r.get(key) is not None]
        return round(sum(vals) / len(vals), 1) if vals else None

    def min_max(rows, key):
        vals = [float(r[key]) for r in rows if r.get(key) is not None]
        return (min(vals), max(vals)) if vals else (None, None)

    this_avg  = {k: avg(this_week, k)  for k in ["sleep_duration_min", "resting_hr", "stress_avg", "steps", "workout_count", "workout_load", "active_calories", "temp_high_f"]}
    prior_avg = {k: avg(prior_week, k) for k in ["sleep_duration_min", "resting_hr", "stress_avg", "steps", "workout_count", "workout_load", "active_calories", "temp_high_f"]}
    rhr_min, rhr_max = min_max(this_week, "resting_hr")

    def fmt_avg(key, unit=""):
        t = this_avg.get(key)
        p = prior_avg.get(key)
        if t is None:
            return "no data"
        delta = f" ({'+' if t > p else ''}{round(t-p,1)} vs prior)" if p is not None else ""
        return f"{t}{unit}{delta}"

    rhr_range = f"{rhr_min}–{rhr_max} bpm" if rhr_min is not None else "no data"
    rhr_trend = "climbing" if rhr_max > rhr_min + 5 else "stable" if rhr_max <= rhr_min + 5 else "declining"

    context = f"""
This week averages ({this_start} – {this_end}):
- Sleep: {fmt_avg('sleep_duration_min', 'min')}
- Resting HR: {fmt_avg('resting_hr', ' bpm')} (range: {rhr_range}, trend: {rhr_trend})
- Avg Stress: {fmt_avg('stress_avg')}
- Steps/day: {fmt_avg('steps')}
- Active cal/day: {fmt_avg('active_calories')}
- Workouts: {fmt_avg('workout_count')} ({fmt_avg('workout_load', ' avg load')})
- Avg temp: {fmt_avg('temp_high_f', '°F')}
""".strip()

    return f"""You are a personal health analytics assistant writing a weekly review email.

## This Week ({this_start} – {this_end})
```
{this_csv}
```

## Prior Week ({prior_start} – {prior_end})
```
{prior_csv}
```

## Pre-computed Averages
{context}

## Task

Write a weekly health review (4–6 sentences) covering:
1. Overall week assessment — was this a good or tough week for recovery/sleep?
2. Workout recovery — did your resting HR stay stable or climb after high-load days? How well did body battery recover between workouts?
3. HR trend — is your RHR trending up (overtraining/stress signal), stable (consistent recovery), or down (good adaptation)?
4. Weather impact — did temperature or barometric changes correlate with activity levels, RHR, or sleep quality?
5. One concrete recommendation for the week ahead

Rules:
- Be direct. Cite numbers. No filler phrases.
- Focus on RHR trends (climbing = overtraining/stress, stable = consistent, declining = recovery), body battery recovery patterns, and workout load progression.
- Temperature and barometric trends are in the data — flag if they clearly correlate with activity or sleep.
- Max 300 words.

After the narrative, output ONLY this JSON block (nothing after it):
```json
{{"tags": ["tag1", "tag2"]}}
```

Valid tags: great_week, tough_week, improving_recovery, declining_recovery,
sleep_debt, sleep_surplus, consistent_sleep, erratic_sleep,
rhr_climbing, rhr_stable, rhr_trending_down,
high_activity_week, low_activity_week,
workout_volume_up, workout_volume_down, heavy_workout_load, strong_recovery,
travel_week, recovery_week_recommended, push_week_ok,
weather_impact_notable, temperature_extreme, barometric_drop"""


def _parse_response(raw: str) -> dict:
    """Split prose narrative from the trailing JSON tags block."""
    narrative = raw.strip()
    tags = []
    if "```json" in raw:
        parts = raw.split("```json")
        narrative = parts[0].strip()
        try:
            json_block = parts[1].split("```")[0].strip()
            tags = json.loads(json_block).get("tags", [])
        except Exception:
            log.warning("Could not parse insight tags from Claude response")
    return {"narrative": narrative, "tags": tags}
