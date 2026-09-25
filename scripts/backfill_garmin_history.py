#!/usr/bin/env python3
"""
Single-pass historical backfill of Garmin daily data into daily_health_log.

Reuses sources.garmin._fetch_once (with ONE shared authenticated client) +
supabase_store.upsert_health_log — the same fetch/parse/store path as the daily
sync, so historical rows are identical in shape to live ones. The upsert only
writes Garmin-derived columns, so existing calendar/meeting fields are preserved.

Idempotent & resumable: skips dates that already have Garmin data (sleep_score
or steps non-null) unless --force, and stops cleanly if the session dies — just
re-run to resume. Safe after an interruption or rate-limit.

Verified Garmin coverage for this account: activity/steps from ~2018, sleep from
~2022, body battery from ~2026. Earlier dates return empty and are no-ops.

Usage:
    python scripts/backfill_garmin_history.py --dry-run --start 2018-06-12 --end 2018-06-18
    python scripts/backfill_garmin_history.py                 # 2018-01-01 -> yesterday
    python scripts/backfill_garmin_history.py --start 2022-01-01 --delay 2
    python scripts/backfill_garmin_history.py --force --start 2026-05-01   # repair a range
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

import sources.garmin as garmin
import supabase_store

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("backfill_history")
logging.getLogger("httpx").setLevel(logging.WARNING)  # quiet per-request HTTP logs


def populated_dates(db, start: date, end: date) -> set:
    """Dates in [start, end] that already have Garmin data — skipped unless --force."""
    seen, page = set(), 0
    while True:
        rows = (
            db.table("daily_health_log")
            .select("log_date,sleep_score,steps")
            .gte("log_date", str(start))
            .lte("log_date", str(end))
            .order("log_date")
            .range(page * 1000, page * 1000 + 999)
            .execute()
            .data
            or []
        )
        for r in rows:
            if r.get("sleep_score") is not None or r.get("steps") is not None:
                seen.add(r["log_date"])
        if len(rows) < 1000:
            break
        page += 1
    return seen


def main():
    ap = argparse.ArgumentParser(description="Historical Garmin backfill (single-pass, resumable)")
    ap.add_argument("--start", default="2018-01-01", help="Start date YYYY-MM-DD (default 2018-01-01)")
    ap.add_argument("--end", help="End date YYYY-MM-DD (default: yesterday)")
    ap.add_argument("--force", action="store_true", help="Re-fetch even if a date is already populated")
    ap.add_argument("--delay", type=float, default=1.5, help="Seconds between dates (default 1.5)")
    ap.add_argument("--dry-run", action="store_true", help="Fetch + log field counts; no DB writes")
    args = ap.parse_args()

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end) if args.end else date.today() - timedelta(days=1)
    if start > end:
        log.error("--start must be <= --end")
        sys.exit(1)

    db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])
    skip = set() if args.force else populated_dates(db, start, end)

    all_dates = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    todo = [d for d in all_dates if str(d) not in skip]

    log.info(f"{'DRY RUN — ' if args.dry_run else ''}{len(todo)} dates to fetch "
             f"({start} → {end}; skipping {len(skip)} already populated; delay={args.delay}s)")
    if not todo:
        log.info("Nothing to do.")
        return

    client = garmin.get_client()  # ONE shared session for the whole run
    log.info("Garmin auth OK")

    wrote = empty = failed = 0
    auth_dead = False
    for i, d in enumerate(todo, 1):
        # Whole per-date body is retried — a transient network timeout (Garmin OR
        # Supabase) skips/retries the date instead of crashing the run.
        for attempt in range(3):
            try:
                rec = garmin._fetch_once(d, client=client)
                real = bool(rec.get("steps") or rec.get("sleep_score") or rec.get("resting_hr"))
                fields = sum(1 for k, v in rec.items()
                             if v not in (None, [], 0, 0.0) and k != "garmin_synced_at")
                if not real:
                    log.info(f"[{i}/{len(todo)}] {d}  (no Garmin data)")
                    empty += 1
                elif args.dry_run:
                    log.info(f"[{i}/{len(todo)}] {d}  {fields} fields  "
                             f"steps={rec.get('steps')} sleep={rec.get('sleep_score')}  [dry-run]")
                    wrote += 1
                else:
                    rec["log_date"] = str(d)
                    supabase_store.upsert_health_log(rec)
                    log.info(f"[{i}/{len(todo)}] {d}  {fields} fields  "
                             f"steps={rec.get('steps')} sleep={rec.get('sleep_score')}  ✓")
                    wrote += 1
                break  # date handled
            except garmin.GarminAuthExpired as e:
                log.error(f"AUTH DIED at {d}: {e}")
                log.error("Stopping. Re-run to resume — already-written dates are skipped.")
                auth_dead = True
                break
            except Exception as e:
                if attempt < 2:
                    log.warning(f"[{i}/{len(todo)}] {d}  transient error (try {attempt+1}/3): {e} — retrying")
                    time.sleep(3 * (attempt + 1))
                    continue
                log.warning(f"[{i}/{len(todo)}] {d}  FAILED after 3 tries: {e}")
                failed += 1
        if auth_dead:
            break
        if i % 100 == 0:
            log.info(f"  … progress {i}/{len(todo)}  (wrote={wrote} empty={empty} failed={failed})")
        time.sleep(args.delay)

    tail = "  (DRY RUN — nothing written)" if args.dry_run else ""
    log.info(f"\nDone. wrote={wrote}  empty={empty}  failed={failed}{tail}")
    if failed:
        log.warning(f"{failed} dates failed — re-run to retry (idempotent).")


if __name__ == "__main__":
    main()
