"""
Bulk backfill: fetches Garmin data for a date range and upserts to Supabase.
Skips dates that already have a sleep_score populated.
Safe to interrupt and re-run — idempotent.

Usage:
    python backfill.py --start 2023-01-01              # from date to yesterday
    python backfill.py --start 2023-01-01 --end 2024-01-01
    python backfill.py --start 2023-01-01 --force      # re-fetch even if row exists
    python backfill.py --start 2023-01-01 --delay 5    # 5s between days (default: 3)
"""

import argparse
import logging
import subprocess
import sys
import time
from datetime import date, timedelta

from dotenv import load_dotenv

load_dotenv(override=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("backfill")

PYTHON = sys.executable


def already_fetched(target_date: date) -> bool:
    """Returns True if daily_health_log already has a sleep_score for this date."""
    import supabase_store
    from supabase import create_client
    import os
    client = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])
    resp = client.table("daily_health_log") \
        .select("sleep_score") \
        .eq("log_date", str(target_date)) \
        .execute()
    rows = resp.data
    return bool(rows and rows[0].get("sleep_score") is not None)


def main():
    parser = argparse.ArgumentParser(description="Bulk Garmin backfill")
    parser.add_argument("--start", required=True, help="Start date YYYY-MM-DD")
    parser.add_argument("--end",   help="End date YYYY-MM-DD (default: yesterday)")
    parser.add_argument("--force", action="store_true", help="Re-fetch even if row exists")
    parser.add_argument("--delay", type=float, default=3.0, help="Seconds between days (default: 3)")
    parser.add_argument("--skip-sources", default="weather,calendar,manual_log",
                        help="Comma-separated sources to skip (default: weather,calendar,manual_log)")
    args = parser.parse_args()

    start = date.fromisoformat(args.start)
    end   = date.fromisoformat(args.end) if args.end else date.today() - timedelta(days=1)

    if start > end:
        log.error("--start must be before --end")
        sys.exit(1)

    total   = (end - start).days + 1
    skipped = 0
    fetched = 0
    failed  = 0

    log.info(f"Backfilling {total} days: {start} → {end}  (delay={args.delay}s)")

    current = start
    while current <= end:
        if not args.force and already_fetched(current):
            log.info(f"  SKIP {current} (already has sleep_score)")
            skipped += 1
            current += timedelta(days=1)
            continue

        log.info(f"  FETCH {current}  [{fetched+1}/{total - skipped}]")
        cmd = [PYTHON, "run.py", "--date", str(current), "--skip-insights", "--no-email"]
        if args.skip_sources:
            cmd += ["--skip-sources", args.skip_sources]
        result = subprocess.run(cmd, capture_output=False)
        if result.returncode == 0:
            fetched += 1
        else:
            log.warning(f"  FAILED {current} (exit {result.returncode})")
            failed += 1

        current += timedelta(days=1)
        if current <= end:
            time.sleep(args.delay)

    log.info(f"\nDone. fetched={fetched}  skipped={skipped}  failed={failed}")
    if failed:
        log.warning(f"{failed} dates failed — re-run with same --start/--end to retry (skips already-fetched)")


if __name__ == "__main__":
    main()
