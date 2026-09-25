#!/usr/bin/env python3
"""
Backfill daily_health_log.body_battery_morning for existing rows.

Morning body battery = peak Body Battery in the 2h after wake (see
migrations/005_body_battery_morning.sql). For each candidate date this
re-fetches the Body Battery time series + sleep-end from Garmin and writes the
computed value via the SAME helper the daily sync uses
(sources.garmin.extract_morning_battery), so history and going-forward data
are computed identically.

Auth reuses sources.garmin.get_client() — the local token store the daily
launchd sync already refreshes. That path restores the saved session and hits
data endpoints directly; it never calls get_full_name(), so it avoids the
"Failed to retrieve social profile" failure that breaks a full re-login.

Idempotent: only touches rows where body_battery_morning IS NULL (unless
--force). Never inserts rows. Body Battery data only exists from ~2026-03
onward for this account, so --start defaults there; older rows simply have no
data to fetch.

Usage:
    python scripts/backfill_body_battery_morning.py --dry-run     # compute + print, no writes
    python scripts/backfill_body_battery_morning.py               # write missing values
    python scripts/backfill_body_battery_morning.py --start 2026-03-01 --end 2026-06-09
    python scripts/backfill_body_battery_morning.py --force       # recompute even if already set
    python scripts/backfill_body_battery_morning.py --scan-all    # also probe rows with no recorded body battery
"""

import argparse
import logging
import os
import sys
import time
from datetime import date, timedelta

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from dotenv import load_dotenv

load_dotenv(os.path.join(REPO_ROOT, ".env"), override=True)

from supabase import create_client

from sources.garmin import get_client, extract_morning_battery

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("backfill_bb_morning")

TZ = os.getenv("USER_TIMEZONE")


def candidate_rows(db, start: date, end: date, force: bool, scan_all: bool) -> list[dict]:
    """Existing rows in [start, end] that still need body_battery_morning.

    By default we only probe days that already recorded body_battery_high — if
    the all-day peak is null there was no Body Battery series that day, so the
    morning value would be null too and the Garmin call would be wasted.
    --scan-all lifts that filter."""
    q = (
        db.table("daily_health_log")
        .select("log_date,body_battery_high,body_battery_morning")
        .gte("log_date", str(start))
        .lte("log_date", str(end))
        .order("log_date")
    )
    if not scan_all:
        q = q.not_.is_("body_battery_high", "null")
    rows = q.execute().data or []
    return [r for r in rows if force or r.get("body_battery_morning") is None]


def main():
    ap = argparse.ArgumentParser(description="Backfill body_battery_morning")
    ap.add_argument("--start", default="2026-03-01",
                    help="Start date YYYY-MM-DD (default 2026-03-01; no Body Battery data exists earlier)")
    ap.add_argument("--end", help="End date YYYY-MM-DD (default: yesterday)")
    ap.add_argument("--force", action="store_true", help="Recompute even if body_battery_morning already set")
    ap.add_argument("--scan-all", action="store_true", help="Probe every row in range, not just days with body_battery_high")
    ap.add_argument("--delay", type=float, default=1.5, help="Seconds between Garmin calls (default 1.5)")
    ap.add_argument("--dry-run", action="store_true", help="Compute + log, but do not write to DB")
    args = ap.parse_args()

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end) if args.end else date.today() - timedelta(days=1)
    if start > end:
        log.error("--start must be <= --end")
        sys.exit(1)

    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])
    rows = candidate_rows(db, start, end, args.force, args.scan_all)

    prefix = "DRY RUN — " if args.dry_run else ""
    log.info(f"{prefix}{len(rows)} candidate dates in {start} → {end} (delay={args.delay}s)")
    if not rows:
        log.info("Nothing to backfill.")
        return

    client = get_client()  # local token store; raises GarminAuthExpired if dead
    log.info("Garmin auth OK")

    updated = no_data = failed = 0
    for i, row in enumerate(rows, 1):
        d = row["log_date"]
        high = row.get("body_battery_high")
        try:
            body_bat = client.get_body_battery(d, d)
            time.sleep(args.delay)
            sleep = client.get_sleep_data(d)
            sleep_end = bool(((sleep or {}).get("dailySleepDTO") or {}).get("sleepEndTimestampGMT"))
            val = extract_morning_battery(body_bat, sleep, TZ)
        except Exception as e:
            log.warning(f"[{i}/{len(rows)}] {d}  FETCH FAILED: {e}")
            failed += 1
            time.sleep(args.delay)
            continue

        if val is None:
            log.info(f"[{i}/{len(rows)}] {d}  morning=(no data)  high={high}  sleep_end={'y' if sleep_end else 'n'}")
            no_data += 1
        elif args.dry_run:
            log.info(f"[{i}/{len(rows)}] {d}  morning={val}  high={high}  sleep_end={'y' if sleep_end else 'n'}  [dry-run]")
            updated += 1
        else:
            db.table("daily_health_log").update({"body_battery_morning": val}).eq("log_date", d).execute()
            log.info(f"[{i}/{len(rows)}] {d}  morning={val}  high={high}  ✓")
            updated += 1
        time.sleep(args.delay)

    tail = "  (DRY RUN — nothing written)" if args.dry_run else ""
    log.info(f"\nDone. updated={updated}  no_data={no_data}  failed={failed}{tail}")
    if failed:
        log.warning(f"{failed} dates failed — re-run to retry (idempotent; skips already-set rows)")


if __name__ == "__main__":
    main()
