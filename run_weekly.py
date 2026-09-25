"""
Health Insights — weekly digest orchestrator.

Usage:
    python3 run_weekly.py                          # last full week (Mon–Sun)
    python3 run_weekly.py --week-of 2026-03-30     # week starting that Monday
    python3 run_weekly.py --dry-run                # print to terminal, no email
"""

import argparse
import logging
import os
import sys
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv

# Always load .env from the project directory regardless of where this is invoked from
load_dotenv(Path(__file__).parent / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("run_weekly")


def last_monday() -> date:
    today = date.today()
    # Last completed week: Monday 7 days ago through Sunday yesterday
    days_since_monday = today.weekday()  # 0=Mon
    last_mon = today - timedelta(days=days_since_monday + 7)
    return last_mon


def main():
    parser = argparse.ArgumentParser(description="Weekly health insights digest")
    parser.add_argument("--week-of", help="Monday start date YYYY-MM-DD (default: last full week)")
    parser.add_argument("--dry-run", action="store_true", help="Print digest, no email")
    args = parser.parse_args()

    week_start = date.fromisoformat(args.week_of) if args.week_of else last_monday()
    week_end   = week_start + timedelta(days=6)
    log.info(f"Weekly digest for {week_start} → {week_end} (dry_run={args.dry_run})")

    import supabase_store
    import claude_analyze
    import email_digest

    # Fetch this week + prior week for comparison
    this_week  = supabase_store.fetch_date_range(week_start, week_end)
    prior_week = supabase_store.fetch_date_range(
        week_start - timedelta(days=7),
        week_end   - timedelta(days=7),
    )

    if not this_week:
        log.warning("No data found for this week — run daily pipeline first")
        sys.exit(0)

    log.info(f"Fetched {len(this_week)} days this week, {len(prior_week)} days prior week")

    insights = claude_analyze.generate_weekly_insights(this_week, prior_week)
    email_digest.send_weekly(week_start, week_end, this_week, prior_week, insights,
                             dry_run=args.dry_run)

    log.info("Done.")


if __name__ == "__main__":
    main()
