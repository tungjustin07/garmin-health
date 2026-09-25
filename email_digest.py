"""
Morning health digest email.
Renders HTML + plain text and sends via Resend.
"""

import logging
import os
import re
from datetime import date, timedelta
from typing import List

import resend
from dotenv import load_dotenv

load_dotenv()
log = logging.getLogger("email_digest")


def send(day: dict, insights: dict, dry_run: bool = False):
    subject  = _subject(day)
    html     = render_html(day, insights)
    text     = render_text(day, insights)

    if dry_run:
        print("\n" + "=" * 60)
        print(subject)
        print("=" * 60)
        print(text)
        return

    resend.api_key = os.environ["RESEND_API_KEY"]
    resend.Emails.send({
        "from":    os.environ["EMAIL_FROM"],
        "to":      [os.environ["EMAIL_TO"]],
        "subject": subject,
        "html":    html,
        "text":    text,
    })
    log.info(f"Email sent: {subject}")


def _subject(day: dict) -> str:
    sleep  = day.get("sleep_score", "?")
    bb     = day.get("body_battery_start", "?")
    stress = day.get("stress_avg", "?")
    travel = " ✈" if day.get("travel_day") else ""
    sick   = " 🤒" if day.get("sick") else ""
    return f"Health digest — {day.get('log_date', '')} | Sleep {sleep}  BB {bb}  Stress {stress}{travel}{sick}"


def render_html(day: dict, insights: dict) -> str:
    log_date    = day.get("log_date", "")
    sleep_score = day.get("sleep_score", "—")
    bb_start    = day.get("body_battery_start", "—")
    duration    = day.get("sleep_duration_min")
    dur_str     = f"{duration // 60}h {duration % 60}m" if duration else "—"
    rhr         = day.get("resting_hr", "—")
    travel      = day.get("travel_day", False)
    travel_dest = day.get("travel_destination") or ""
    temp_high   = day.get("temp_high_f")
    temp_low    = day.get("temp_low_f")
    weather_str = f"{temp_low}–{temp_high}°F" if temp_high else "—"
    mood        = day.get("mood_score")
    alcohol     = day.get("alcohol_units")
    narrative   = insights.get("narrative", "No insights generated.")
    tags        = insights.get("tags", [])

    # Render markdown bold in narrative
    narrative_html = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", narrative)
    narrative_html = narrative_html.replace("\n\n", "</p><p>").replace("\n", "<br>")
    narrative_html = f"<p>{narrative_html}</p>"

    tags_html = "".join(
        f'<span style="display:inline-block;margin:2px 4px 2px 0;padding:3px 8px;'
        f'background:#f0f0f0;border-radius:12px;font-size:11px;color:#555">{t}</span>'
        for t in tags
    ) if tags else ""

    def stat(label, val, sub=""):
        sub_html = f'<div style="font-size:10px;color:#aaa;margin-top:1px">{sub}</div>' if sub else ""
        return f"""<td style="padding:14px 12px;text-align:center;border-right:1px solid #f0f0f0">
          <div style="font-size:24px;font-weight:700;color:#1a1a1a;line-height:1">{val}</div>
          <div style="font-size:10px;color:#999;margin-top:3px;text-transform:uppercase;letter-spacing:.05em">{label}</div>
          {sub_html}
        </td>"""

    dashboard_url = os.getenv("GRAFANA_DASHBOARD_URL", "")
    dashboard_link_html = (
        f'<div style="padding:8px 32px 20px;text-align:right">'
        f'<a href="{dashboard_url}" style="font-size:12px;color:#4f6ef7;text-decoration:none;font-weight:500">View Dashboard →</a>'
        f'</div>'
    ) if dashboard_url else ""

    travel_badge = ""
    if travel:
        dest_str = f" → {travel_dest}" if travel_dest else ""
        travel_badge = (f'<div style="margin:0 32px 16px;padding:8px 14px;background:#fff8e1;'
                        f'border-left:3px solid #f59e0b;border-radius:0 6px 6px 0;font-size:13px;color:#92400e">'
                        f'✈ Travel day{dest_str}</div>')

    manual_row = ""
    if mood or alcohol is not None:
        parts = []
        if mood:
            parts.append(f"Mood: {mood}/10")
        if alcohol is not None:
            parts.append(f"Alcohol: {alcohol} unit{'s' if alcohol != 1 else ''}")
        caffeine = day.get("caffeine_cutoff")
        if caffeine and caffeine != "none":
            parts.append(f"Caffeine cutoff: {caffeine.replace('_', ' ')}")
        manual_row = (f'<div style="margin:0 32px 8px;font-size:12px;color:#888">'
                      f'{" · ".join(parts)}</div>')

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#f5f5f5;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,sans-serif">
  <div style="max-width:580px;margin:28px auto;background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 2px 16px rgba(0,0,0,.08)">

    <!-- Header -->
    <div style="background:#111;padding:24px 32px 20px">
      <p style="margin:0 0 4px;font-size:11px;color:#666;text-transform:uppercase;letter-spacing:.1em">Morning Health Digest</p>
      <h1 style="margin:0;font-size:22px;font-weight:700;color:#fff">{log_date}</h1>
      <p style="margin:6px 0 0;font-size:13px;color:#888">{dur_str} sleep · Stress {day.get("stress_avg", "—")} · {weather_str}</p>
    </div>

    <!-- Stats row -->
    <table style="width:100%;border-collapse:collapse;border-bottom:1px solid #f0f0f0">
      <tr>
        {stat("Sleep Score", sleep_score)}
        {stat("Body Battery", bb_start)}
        {stat("Stress", day.get("stress_avg", "—"))}
        {stat("Resting HR", rhr, "bpm")}
      </tr>
    </table>

    <!-- Travel badge (shown only on travel days) -->
    <div style="height:8px"></div>
    {travel_badge}
    {manual_row}

    <!-- Insights -->
    <div style="padding:20px 32px 24px">
      <div style="background:#f7f8ff;border-left:3px solid #4f6ef7;padding:16px 18px;border-radius:0 8px 8px 0">
        <p style="margin:0 0 8px;font-size:10px;font-weight:700;color:#4f6ef7;text-transform:uppercase;letter-spacing:.08em">AI Insights</p>
        <div style="font-size:14px;line-height:1.7;color:#222">{narrative_html}</div>
      </div>
      {f'<div style="margin-top:12px">{tags_html}</div>' if tags_html else ""}
    </div>
    {dashboard_link_html}

  </div>
</body>
</html>"""


def render_text(day: dict, insights: dict) -> str:
    duration = day.get("sleep_duration_min")
    dur_str  = f"{duration // 60}h {duration % 60}m" if duration else "—"
    lines = [
        f"HEALTH DIGEST — {day.get('log_date', '')}",
        "=" * 52,
        f"Sleep:         {day.get('sleep_score', '—')} / 100  ({dur_str})",
        f"Body Battery:  {day.get('body_battery_start', '—')} → {day.get('body_battery_end', '—')}",
        f"Stress:        {day.get('stress_avg', '—')}",
        f"Resting HR:    {day.get('resting_hr', '—')} bpm",
        f"Meetings:      {day.get('meeting_count', 0)} events / {day.get('meeting_duration_min', 0)} min",
    ]
    if day.get("travel_day"):
        dest = f" → {day.get('travel_destination')}" if day.get("travel_destination") else ""
        lines.append(f"Travel:        Yes{dest}")
    temp_h = day.get("temp_high_f")
    temp_l = day.get("temp_low_f")
    if temp_h:
        lines.append(f"Weather:       {temp_l}–{temp_h}°F  [{day.get('barometric_trend', '')}]")
    if day.get("mood_score"):
        lines.append(f"Mood:          {day.get('mood_score')}/10")
    if day.get("alcohol_units") is not None:
        lines.append(f"Alcohol:       {day.get('alcohol_units')} units")
    lines += [
        "",
        "INSIGHTS",
        "-" * 52,
        insights.get("narrative", ""),
        "",
        f"Tags: {', '.join(insights.get('tags', []))}",
    ]
    dashboard_url = os.getenv("GRAFANA_DASHBOARD_URL", "")
    if dashboard_url:
        lines.append(f"\nDashboard:     {dashboard_url}")
    return "\n".join(lines)


# ── Weekly digest ─────────────────────────────────────────────────────────────

WEEKLY_SLEEP_GATE = 5            # <5/7 sleep coverage → skip digest, send stub alert
WORKOUT_GOAL_PER_WEEK = 4        # target real workouts/week
WORKOUT_REAL_MIN_DURATION = 60   # "real workout" = activity ≥60 min
ACTIVE_DAY_STEPS_THRESHOLD = 7000
SLEEP_LONG_THRESHOLD_MIN = 420   # ≥7h
BODY_BATTERY_MORNING_LOW = 60    # morning capacity below this = low-recovery day (alert signal)


def send_weekly(week_start: date, week_end: date, this_week: List[dict],
                prior_week: List[dict], insights: dict, dry_run: bool = False):
    """Pre-flight gate: if sleep coverage <5/7, skip the digest and send a one-line
    alert email instead. Sleep is the north star — without it, the digest is noise."""
    total_days = (week_end - week_start).days + 1
    sleep_cov  = _non_null_count(this_week, "sleep_score")

    if sleep_cov < WEEKLY_SLEEP_GATE:
        _send_pipeline_broken_alert(
            week_start, week_end, sleep_cov, total_days, this_week, dry_run
        )
        return

    # Load 60d history for personalized meeting threshold (one extra query)
    history = []
    try:
        import supabase_store
        history = supabase_store.fetch_date_range(
            week_end - timedelta(days=59), week_end
        )
    except Exception as e:
        log.warning(f"meeting-threshold history load failed: {e}")

    subject = _weekly_subject(week_start, week_end, this_week)
    html    = _render_weekly_html(week_start, week_end, this_week, prior_week, history, insights)
    text    = _render_weekly_text(week_start, week_end, this_week, prior_week, history, insights)

    if dry_run:
        print("\n" + "=" * 60)
        print(subject)
        print("=" * 60)
        print(text)
        return

    resend.api_key = os.environ["RESEND_API_KEY"]
    resend.Emails.send({
        "from":    os.environ["EMAIL_FROM"],
        "to":      [os.environ["EMAIL_TO"]],
        "subject": subject,
        "html":    html,
        "text":    text,
    })
    log.info(f"Weekly email sent: {subject}")


def _send_pipeline_broken_alert(week_start: date, week_end: date, sleep_cov: int,
                                total: int, this_week: List[dict], dry_run: bool):
    """One-line alert that replaces the digest when sleep data is too sparse.
    Better silence than a 0/7 email."""
    cal_cov     = _non_null_count(this_week, "calendar_synced_at")
    weather_cov = _non_null_count(this_week, "temp_high_f")

    subject = f"⚠ Health pipeline broken — sleep {sleep_cov}/{total} this week"
    text = (
        f"WEEKLY DIGEST SKIPPED — pipeline data too sparse to be useful.\n"
        f"\n"
        f"Week:            {week_start} – {week_end}\n"
        f"Sleep coverage:  {sleep_cov}/{total}  (need ≥{WEEKLY_SLEEP_GATE})\n"
        f"Calendar:        {cal_cov}/{total}\n"
        f"Weather:         {weather_cov}/{total}\n"
        f"\n"
        f"Likely cause (in rough order):\n"
        f"  1. Garmin tokens expired — re-run setup_garmin_auth.py + push GARMIN_TOKEN_JSON secret\n"
        f"  2. Watch not syncing — open Garmin Connect to force-upload\n"
        f"  3. CI cron silently failing — check GitHub Actions run history\n"
        f"\n"
        f"Digest will resume once sleep coverage ≥{WEEKLY_SLEEP_GATE}/{total}.\n"
    )
    html = (
        f'<div style="font-family:-apple-system,BlinkMacSystemFont,sans-serif;'
        f'max-width:580px;margin:28px auto;padding:24px;background:#fff;'
        f'border-left:4px solid #dc2626;border-radius:6px">'
        f'<h2 style="margin:0 0 12px;font-size:18px;color:#991b1b">⚠ Weekly digest skipped</h2>'
        f'<p style="margin:0 0 12px;color:#555">Pipeline data was too sparse this week to write a useful review.</p>'
        f'<pre style="background:#f7f7f7;padding:12px;border-radius:4px;font-size:13px;'
        f'line-height:1.5;white-space:pre-wrap">{text}</pre>'
        f'</div>'
    )

    if dry_run:
        print("\n" + "=" * 60)
        print(subject)
        print("=" * 60)
        print(text)
        return

    resend.api_key = os.environ["RESEND_API_KEY"]
    resend.Emails.send({
        "from":    os.environ["EMAIL_FROM"],
        "to":      [os.environ["EMAIL_TO"]],
        "subject": subject,
        "html":    html,
        "text":    text,
    })
    log.warning(f"Pipeline-broken alert sent: sleep {sleep_cov}/{total}")


def _weekly_subject(week_start: date, week_end: date, this_week: List[dict]) -> str:
    avg_sleep = _week_avg(this_week, "sleep_duration_min")
    avg_score = _week_avg(this_week, "sleep_score")
    avg_rhr   = _week_avg(this_week, "resting_hr")
    sleep_str = f"{int(avg_sleep)//60}h{int(avg_sleep)%60}m" if avg_sleep else "?"
    score_str = str(int(avg_score)) if avg_score else "?"
    rhr_str   = str(int(avg_rhr)) if avg_rhr else "?"
    return f"Weekly health review — {week_start.strftime('%b %-d')}–{week_end.strftime('%-d')} | Sleep {score_str}  Avg {sleep_str}  RHR {rhr_str}"


def _render_weekly_html(week_start: date, week_end: date, this_week: List[dict],
                        prior_week: List[dict], history: List[dict], insights: dict) -> str:
    """Sleep-first weekly digest. Widgets self-gate — if a section's data is
    missing, the section is omitted entirely (never rendered as 0/7)."""
    narrative = insights.get("narrative", "")
    tags      = insights.get("tags", [])
    narrative_html = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", narrative)
    narrative_html = narrative_html.replace("\n\n", "</p><p>").replace("\n", "<br>")
    narrative_html = f"<p>{narrative_html}</p>"

    tags_html = "".join(
        f'<span style="display:inline-block;margin:2px 4px 2px 0;padding:3px 8px;'
        f'background:#f0f0f0;border-radius:12px;font-size:11px;color:#555">{t}</span>'
        for t in tags
    ) if tags else ""

    sleep_block_html    = _sleep_widget_html(this_week, prior_week)
    recovery_block_html = _recovery_widget_html(this_week, prior_week)
    movement_block_html = _movement_widget_html(this_week)
    meeting_block_html  = _meeting_widget_html(this_week, history)
    highlights_html     = _highlights_html(this_week)

    w_dashboard_url = os.getenv("GRAFANA_DASHBOARD_URL", "")
    w_dashboard_link_html = (
        f'<div style="padding:8px 32px 20px;text-align:right">'
        f'<a href="{w_dashboard_url}" style="font-size:12px;color:#4f6ef7;text-decoration:none;font-weight:500">View Dashboard →</a>'
        f'</div>'
    ) if w_dashboard_url else ""

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#f5f5f5;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,sans-serif">
  <div style="max-width:580px;margin:28px auto;background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 2px 16px rgba(0,0,0,.08)">

    <div style="background:#111;padding:24px 32px 20px">
      <p style="margin:0 0 4px;font-size:11px;color:#666;text-transform:uppercase;letter-spacing:.1em">Weekly Health Review</p>
      <h1 style="margin:0;font-size:22px;font-weight:700;color:#fff">{week_start.strftime('%b %-d')} – {week_end.strftime('%b %-d, %Y')}</h1>
      <p style="margin:6px 0 0;font-size:12px;color:#666">vs prior week</p>
    </div>

    {sleep_block_html}
    {recovery_block_html}
    {movement_block_html}
    {meeting_block_html}
    {highlights_html}

    <div style="padding:20px 32px 24px">
      <div style="background:#f7f8ff;border-left:3px solid #4f6ef7;padding:16px 18px;border-radius:0 8px 8px 0">
        <p style="margin:0 0 8px;font-size:10px;font-weight:700;color:#4f6ef7;text-transform:uppercase;letter-spacing:.08em">Weekly AI Review</p>
        <div style="font-size:14px;line-height:1.7;color:#222">{narrative_html}</div>
      </div>
      {f'<div style="margin-top:12px">{tags_html}</div>' if tags_html else ""}
    </div>
    {w_dashboard_link_html}

  </div>
</body>
</html>"""


def _render_weekly_text(week_start: date, week_end: date, this_week: List[dict],
                        prior_week: List[dict], history: List[dict], insights: dict) -> str:
    lines = [
        f"WEEKLY HEALTH REVIEW — {week_start.strftime('%b %-d')} – {week_end.strftime('%b %-d, %Y')}",
        "=" * 56,
        "",
    ]

    sleep_block = _sleep_widget_text(this_week, prior_week)
    if sleep_block:
        lines += sleep_block + [""]

    recovery_block = _recovery_widget_text(this_week, prior_week)
    if recovery_block:
        lines += recovery_block + [""]

    movement_block = _movement_widget_text(this_week)
    if movement_block:
        lines += movement_block + [""]

    meeting_block = _meeting_widget_text(this_week, history)
    if meeting_block:
        lines += meeting_block + [""]

    highlights = _highlights_text(this_week)
    if highlights:
        lines += highlights + [""]

    lines += [
        "WEEKLY REVIEW",
        "-" * 56,
        insights.get("narrative", ""),
        "",
        f"Tags: {', '.join(insights.get('tags', []))}",
    ]
    dashboard_url = os.getenv("GRAFANA_DASHBOARD_URL", "")
    if dashboard_url:
        lines.append(f"\nDashboard:     {dashboard_url}")
    return "\n".join(lines)


# ── Widget helpers ────────────────────────────────────────────────────────────

def _delta_arrow(this_val, prior_val, higher_is_better=True):
    """Return ('↑', '↓', or '') and a color based on delta direction + desirability."""
    if this_val is None or prior_val is None:
        return "", "#1a1a1a"
    if not isinstance(this_val, (int, float)) or not isinstance(prior_val, (int, float)):
        return "", "#1a1a1a"
    delta = this_val - prior_val
    if abs(delta) < 0.5:
        return "", "#1a1a1a"
    good = (delta > 0) == higher_is_better
    arrow = "↑" if delta > 0 else "↓"
    return arrow, ("#16a34a" if good else "#dc2626")


def _real_workout_count(rows: List[dict]) -> int:
    """Days with at least one workout of WORKOUT_REAL_MIN_DURATION+ minutes."""
    return sum(1 for r in rows
               if (r.get("workout_duration_min") or 0) >= WORKOUT_REAL_MIN_DURATION)


def _active_day_count(rows: List[dict]) -> int:
    return sum(1 for r in rows if (r.get("steps") or 0) >= ACTIVE_DAY_STEPS_THRESHOLD)


def _long_sleep_count(rows: List[dict]) -> int:
    return sum(1 for r in rows
               if (r.get("sleep_duration_min") or 0) >= SLEEP_LONG_THRESHOLD_MIN)


def _best_worst_sleep(rows: List[dict]):
    """Return (best_row, worst_row) by sleep_score, or (None, None) if no data."""
    valid = [r for r in rows if r.get("sleep_score") is not None]
    if not valid:
        return None, None
    return (max(valid, key=lambda r: r["sleep_score"]),
            min(valid, key=lambda r: r["sleep_score"]))


def _latest_weekly_intensity(rows: List[dict]):
    """Garmin's rolling weekly intensity at end of week. Returns dict or None."""
    for r in reversed(rows):
        if r.get("weekly_intensity_total") is not None:
            return {
                "total":    r["weekly_intensity_total"],
                "moderate": r.get("weekly_intensity_moderate"),
                "vigorous": r.get("weekly_intensity_vigorous"),
                "goal":     r.get("weekly_intensity_goal"),
            }
    return None


def _compute_meeting_threshold(history: List[dict]):
    """Personalized meeting-count threshold where sleep starts degrading.
    Needs ≥20 valid (meeting_count + sleep_score) days. Returns dict or None."""
    valid = [r for r in history
             if r.get("meeting_count") is not None
             and r.get("sleep_score") is not None]
    if len(valid) < 20:
        return None

    by_count: dict = {}
    for r in valid:
        by_count.setdefault(r["meeting_count"], []).append(r["sleep_score"])
    counts = sorted(by_count.keys())
    if len(counts) < 3:
        return None

    biggest_drop = 0.0
    best_t = None
    for t in counts:
        below = [s for c, ss in by_count.items() if c < t for s in ss]
        above = [s for c, ss in by_count.items() if c >= t for s in ss]
        if len(below) < 3 or len(above) < 3:
            continue
        delta = sum(below) / len(below) - sum(above) / len(above)
        if delta > biggest_drop:
            biggest_drop = delta
            best_t = t

    if best_t is None or biggest_drop < 3:  # not significant
        return None

    light = [s for c, ss in by_count.items() if c < best_t for s in ss]
    heavy = [s for c, ss in by_count.items() if c >= best_t for s in ss]
    return {
        "threshold": best_t,
        "light_avg": round(sum(light) / len(light), 1),
        "heavy_avg": round(sum(heavy) / len(heavy), 1),
        "n_light":   len(light),
        "n_heavy":   len(heavy),
        "drop":      round(biggest_drop, 1),
    }


# ── Widget renderers (text) ───────────────────────────────────────────────────

def _sleep_widget_text(this_week: List[dict], prior_week: List[dict]) -> list:
    avg_score = _week_avg(this_week, "sleep_score")
    avg_dur   = _week_avg(this_week, "sleep_duration_min")
    if avg_score is None and avg_dur is None:
        return []

    lines = ["SLEEP — your north star"]
    if avg_score is not None:
        p = _week_avg(prior_week, "sleep_score")
        arrow, _ = _delta_arrow(avg_score, p)
        delta = f"  (vs {round(p,1)} last week {arrow})" if p else ""
        lines.append(f"  Avg sleep score:  {round(avg_score,1)}{delta}")
    if avg_dur is not None:
        p = _week_avg(prior_week, "sleep_duration_min")
        cur = f"{int(avg_dur)//60}h {int(avg_dur)%60}m"
        arrow, _ = _delta_arrow(avg_dur, p)
        delta = f"  (vs {int(p)//60}h {int(p)%60}m last week {arrow})" if p else ""
        lines.append(f"  Avg sleep:        {cur}{delta}")
    long_n = _long_sleep_count(this_week)
    total  = len([r for r in this_week if r.get("sleep_duration_min") is not None])
    if total:
        lines.append(f"  Nights ≥7h:       {long_n}/{total}")
    best, worst = _best_worst_sleep(this_week)
    if best and worst and best is not worst:
        b_dur = best.get("sleep_duration_min") or 0
        w_dur = worst.get("sleep_duration_min") or 0
        lines.append(f"  Best night:       {best['log_date']} ({best['sleep_score']}, "
                     f"{b_dur//60}h {b_dur%60}m)")
        lines.append(f"  Worst night:      {worst['log_date']} ({worst['sleep_score']}, "
                     f"{w_dur//60}h {w_dur%60}m)")
    return lines


def _recovery_widget_text(this_week: List[dict], prior_week: List[dict]) -> list:
    avg_m = _week_avg(this_week, "body_battery_morning")
    if avg_m is None:
        return []
    lines = ["RECOVERY — morning battery"]
    p = _week_avg(prior_week, "body_battery_morning")
    arrow, _ = _delta_arrow(avg_m, p)
    delta = f"  (vs {round(p)} last week {arrow})" if p else ""
    lines.append(f"  Avg morning battery: {round(avg_m)}{delta}")
    rated = [r for r in this_week if r.get("body_battery_morning") is not None]
    low   = [r for r in rated if r["body_battery_morning"] < BODY_BATTERY_MORNING_LOW]
    if low:
        lines.append(f"  Low mornings (<{BODY_BATTERY_MORNING_LOW}): {len(low)}/{len(rated)}")
        for r in low:
            lines.append(f"    ⚠ {r['log_date']}: {r['body_battery_morning']}")
    else:
        lines.append(f"  Low mornings (<{BODY_BATTERY_MORNING_LOW}): 0/{len(rated)}")
    return lines


def _movement_widget_text(this_week: List[dict]) -> list:
    has_workouts  = any(r.get("workout_count") for r in this_week)
    has_intensity = _latest_weekly_intensity(this_week) is not None
    has_steps     = any(r.get("steps") for r in this_week)
    if not (has_workouts or has_intensity or has_steps):
        return []

    lines = ["MOVEMENT"]
    if has_workouts:
        n = _real_workout_count(this_week)
        flag = "" if n >= WORKOUT_GOAL_PER_WEEK else f"  ⚠ short by {WORKOUT_GOAL_PER_WEEK - n}"
        lines.append(f"  Real workouts (≥{WORKOUT_REAL_MIN_DURATION}min): {n}/{WORKOUT_GOAL_PER_WEEK}{flag}")
    wi = _latest_weekly_intensity(this_week)
    if wi and wi["total"] is not None:
        goal = wi.get("goal") or 150
        pct  = int(round(100 * wi["total"] / goal)) if goal else 0
        remaining = max(0, goal - wi["total"])
        bar_filled = min(12, round(12 * wi["total"] / goal)) if goal else 0
        bar = "━" * bar_filled + "░" * (12 - bar_filled)
        flag = "" if wi["total"] >= goal else f"  {remaining} to go"
        lines.append(f"  Intensity mins:   {wi['total']}/{goal}  {bar}{flag}")
    if has_steps:
        active = _active_day_count(this_week)
        total  = len([r for r in this_week if r.get("steps") is not None])
        lines.append(f"  Days active:      {active}/{total} (steps ≥{ACTIVE_DAY_STEPS_THRESHOLD:,})")
    return lines


def _meeting_widget_text(this_week: List[dict], history: List[dict]) -> list:
    has_meetings = any(r.get("meeting_count") is not None for r in this_week)
    threshold    = _compute_meeting_threshold(history)
    if not has_meetings and not threshold:
        return []

    lines = ["MEETINGS & SLEEP"]
    if threshold:
        lines.append(f"  Light days (<{threshold['threshold']} meetings):  sleep avg {threshold['light_avg']}  (n={threshold['n_light']})")
        lines.append(f"  Heavy days (≥{threshold['threshold']} meetings): sleep avg {threshold['heavy_avg']}  (n={threshold['n_heavy']})")
        lines.append(f"  Your sleep degrades around {threshold['threshold']}+ meetings/day "
                     f"(−{threshold['drop']} pts).")
    elif has_meetings:
        avg_meetings = _week_avg(this_week, "meeting_count")
        avg_minutes  = _week_avg(this_week, "meeting_duration_min")
        lines.append(f"  Avg this week: {avg_meetings or 0} meetings/day, "
                     f"{int(avg_minutes or 0)} min/day")
        lines.append(f"  Personalized threshold needs ≥20 days of history.")
    return lines


def _highlights_text(this_week: List[dict]) -> list:
    travel_days = [r for r in this_week if r.get("travel_day")]
    heavy_days  = [r for r in this_week if r.get("heavy_meeting_day")]
    if not travel_days and not heavy_days:
        return []
    lines = ["THIS WEEK'S HIGHLIGHTS"]
    if travel_days:
        dests = [d.get("travel_destination") for d in travel_days if d.get("travel_destination")]
        dest_str = f" → {', '.join(set(dests))}" if dests else ""
        lines.append(f"  ✈ {len(travel_days)} travel day{'s' if len(travel_days)!=1 else ''}{dest_str}")
    if heavy_days:
        dates = ", ".join(d["log_date"] for d in heavy_days)
        lines.append(f"  Heavy meeting days: {len(heavy_days)} ({dates})")
    return lines


# ── Widget renderers (HTML) ───────────────────────────────────────────────────

def _section_html(title: str, body: str) -> str:
    """Standard section frame: tinted band + uppercase label + body."""
    return (f'<div style="padding:18px 32px 8px;border-bottom:1px solid #f5f5f5">'
            f'<p style="margin:0 0 10px;font-size:10px;font-weight:700;'
            f'color:#888;text-transform:uppercase;letter-spacing:.1em">{title}</p>'
            f'{body}</div>')


def _row_html(label: str, value: str, badge: str = "") -> str:
    badge_html = f' <span style="color:#dc2626;font-size:12px">{badge}</span>' if badge else ""
    return (f'<div style="display:flex;justify-content:space-between;align-items:baseline;'
            f'padding:4px 0;font-size:14px"><span style="color:#666">{label}</span>'
            f'<span style="color:#1a1a1a;font-weight:600">{value}{badge_html}</span></div>')


def _sleep_widget_html(this_week: List[dict], prior_week: List[dict]) -> str:
    avg_score = _week_avg(this_week, "sleep_score")
    avg_dur   = _week_avg(this_week, "sleep_duration_min")
    if avg_score is None and avg_dur is None:
        return ""

    body_parts = []
    if avg_score is not None:
        p = _week_avg(prior_week, "sleep_score")
        arrow, color = _delta_arrow(avg_score, p)
        prior_str = (f' <span style="color:{color};font-size:12px">'
                     f'{arrow} vs {round(p,1)}</span>') if p else ""
        body_parts.append(_row_html("Avg sleep score", f"{round(avg_score,1)}{prior_str}"))
    if avg_dur is not None:
        p = _week_avg(prior_week, "sleep_duration_min")
        cur = f"{int(avg_dur)//60}h {int(avg_dur)%60}m"
        arrow, color = _delta_arrow(avg_dur, p)
        prior_str = (f' <span style="color:{color};font-size:12px">'
                     f'{arrow} vs {int(p)//60}h {int(p)%60}m</span>') if p else ""
        body_parts.append(_row_html("Avg sleep", f"{cur}{prior_str}"))
    long_n = _long_sleep_count(this_week)
    total  = len([r for r in this_week if r.get("sleep_duration_min") is not None])
    if total:
        badge = "" if long_n >= 5 else f"⚠ {total - long_n} short"
        body_parts.append(_row_html("Nights ≥7h", f"{long_n}/{total}", badge))
    best, worst = _best_worst_sleep(this_week)
    if best and worst and best is not worst:
        b_dur = best.get("sleep_duration_min") or 0
        w_dur = worst.get("sleep_duration_min") or 0
        body_parts.append(_row_html("Best night",
            f'{best["log_date"]} <span style="color:#16a34a">({best["sleep_score"]}, '
            f'{b_dur//60}h {b_dur%60}m)</span>'))
        body_parts.append(_row_html("Worst night",
            f'{worst["log_date"]} <span style="color:#dc2626">({worst["sleep_score"]}, '
            f'{w_dur//60}h {w_dur%60}m)</span>'))
    return _section_html("Sleep — your north star", "".join(body_parts))


def _recovery_widget_html(this_week: List[dict], prior_week: List[dict]) -> str:
    avg_m = _week_avg(this_week, "body_battery_morning")
    if avg_m is None:
        return ""
    body_parts = []
    p = _week_avg(prior_week, "body_battery_morning")
    arrow, color = _delta_arrow(avg_m, p)
    prior_str = (f' <span style="color:{color};font-size:12px">{arrow} vs {round(p)}</span>') if p else ""
    body_parts.append(_row_html("Avg morning battery", f"{round(avg_m)}{prior_str}"))

    rated = [r for r in this_week if r.get("body_battery_morning") is not None]
    low   = [r for r in rated if r["body_battery_morning"] < BODY_BATTERY_MORNING_LOW]
    if low:
        body_parts.append(_row_html(
            f"Low mornings (&lt;{BODY_BATTERY_MORNING_LOW})",
            f'<span style="color:#dc2626">{len(low)}/{len(rated)}</span>', "⚠"))
        dates = ", ".join(f'{r["log_date"]} ({r["body_battery_morning"]})' for r in low)
        body_parts.append(
            f'<p style="margin:8px 0 0;font-size:12px;color:#888">{dates}</p>')
    else:
        body_parts.append(_row_html(
            f"Low mornings (&lt;{BODY_BATTERY_MORNING_LOW})",
            f'<span style="color:#16a34a">0/{len(rated)}</span>'))
    return _section_html("Recovery — morning battery", "".join(body_parts))


def _movement_widget_html(this_week: List[dict]) -> str:
    has_workouts  = any(r.get("workout_count") for r in this_week)
    wi            = _latest_weekly_intensity(this_week)
    has_steps     = any(r.get("steps") for r in this_week)
    if not (has_workouts or wi or has_steps):
        return ""

    body_parts = []
    if has_workouts:
        n = _real_workout_count(this_week)
        badge = "" if n >= WORKOUT_GOAL_PER_WEEK else f"⚠ short {WORKOUT_GOAL_PER_WEEK - n}"
        body_parts.append(_row_html(f"Real workouts (≥{WORKOUT_REAL_MIN_DURATION}min)",
                                    f"{n}/{WORKOUT_GOAL_PER_WEEK}", badge))
    if wi and wi["total"] is not None:
        goal = wi.get("goal") or 150
        bar_filled = min(12, round(12 * wi["total"] / goal)) if goal else 0
        bar = ("━" * bar_filled) + ("░" * (12 - bar_filled))
        badge = "" if wi["total"] >= goal else f"{goal - wi['total']} to go"
        bar_color = "#16a34a" if wi["total"] >= goal else "#f59e0b"
        body_parts.append(_row_html("Intensity mins",
            f'{wi["total"]}/{goal} <span style="color:{bar_color};font-family:monospace;'
            f'font-size:12px">{bar}</span>', badge))
    if has_steps:
        active = _active_day_count(this_week)
        total  = len([r for r in this_week if r.get("steps") is not None])
        body_parts.append(_row_html(f"Days active (steps ≥{ACTIVE_DAY_STEPS_THRESHOLD:,})",
                                    f"{active}/{total}"))
    return _section_html("Movement", "".join(body_parts))


def _meeting_widget_html(this_week: List[dict], history: List[dict]) -> str:
    threshold    = _compute_meeting_threshold(history)
    has_meetings = any(r.get("meeting_count") is not None for r in this_week)
    if not (threshold or has_meetings):
        return ""

    body_parts = []
    if threshold:
        body_parts.append(_row_html(
            f"Light days (<{threshold['threshold']} mtg)",
            f'sleep avg {threshold["light_avg"]} '
            f'<span style="color:#888;font-size:12px">n={threshold["n_light"]}</span>'))
        body_parts.append(_row_html(
            f"Heavy days (≥{threshold['threshold']} mtg)",
            f'<span style="color:#dc2626">sleep avg {threshold["heavy_avg"]}</span> '
            f'<span style="color:#888;font-size:12px">n={threshold["n_heavy"]}</span>'))
        body_parts.append(
            f'<p style="margin:8px 0 0;font-size:13px;color:#666;font-style:italic">'
            f'Sleep degrades around {threshold["threshold"]}+ meetings/day '
            f'(−{threshold["drop"]} pts).</p>'
        )
    elif has_meetings:
        avg_meetings = _week_avg(this_week, "meeting_count")
        avg_minutes  = _week_avg(this_week, "meeting_duration_min")
        body_parts.append(_row_html("This week avg",
            f'{avg_meetings or 0} meetings/day, {int(avg_minutes or 0)} min/day'))
        body_parts.append(
            '<p style="margin:8px 0 0;font-size:12px;color:#888">'
            'Personalized threshold needs ≥20 days of history.</p>'
        )
    return _section_html("Meetings &amp; sleep", "".join(body_parts))


def _highlights_html(this_week: List[dict]) -> str:
    travel_days = [r for r in this_week if r.get("travel_day")]
    heavy_days  = [r for r in this_week if r.get("heavy_meeting_day")]
    if not travel_days and not heavy_days:
        return ""

    body_parts = []
    if travel_days:
        dests = [d.get("travel_destination") for d in travel_days if d.get("travel_destination")]
        dest_str = f" → {', '.join(set(dests))}" if dests else ""
        body_parts.append(
            f'<p style="margin:4px 0;font-size:14px">'
            f'<span style="color:#f59e0b">✈</span> '
            f'{len(travel_days)} travel day{"s" if len(travel_days)!=1 else ""}{dest_str}</p>'
        )
    if heavy_days:
        dates = ", ".join(d["log_date"] for d in heavy_days)
        body_parts.append(
            f'<p style="margin:4px 0;font-size:14px">'
            f'Heavy meeting days: <strong>{len(heavy_days)}</strong> '
            f'<span style="color:#888;font-size:12px">({dates})</span></p>'
        )
    return _section_html("Highlights", "".join(body_parts))


def _week_avg(rows: List[dict], key: str):
    vals = [float(r[key]) for r in rows if r.get(key) is not None]
    return round(sum(vals) / len(vals), 1) if vals else None


def _non_null_count(rows: List[dict], key: str) -> int:
    return sum(1 for r in rows if r.get(key) is not None)
