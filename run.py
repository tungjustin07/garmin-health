"""
Health Insights — daily orchestrator.

Usage:
    python run.py                    # yesterday's data (default)
    python run.py --date 2026-04-01  # specific date
    python run.py --dry-run          # no DB writes, prints digest to terminal
    python run.py --skip-insights    # store metrics only, skip Claude
    python run.py --no-email         # write to DB but skip email (backfills)
    python run.py --backfill-only    # only re-pull Garmin for null-sleep days, no today fetch
    python run.py --no-backfill      # skip the trailing 7-day Garmin backfill
"""

import argparse
import importlib
import logging
import os
import sys
from datetime import date, timedelta

from dotenv import load_dotenv

load_dotenv(override=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("run")

BACKFILL_DAYS = 7


def main():
    parser = argparse.ArgumentParser(description="Health insights daily digest")
    parser.add_argument("--date", help="Target date YYYY-MM-DD (default: yesterday)")
    parser.add_argument("--dry-run", action="store_true", help="No DB writes, print digest only")
    parser.add_argument("--skip-insights", action="store_true", help="Skip Claude analysis")
    parser.add_argument("--no-email", action="store_true", help="Write to DB but skip email (use for backfills)")
    parser.add_argument("--skip-sources", help="Comma-separated sources to skip, e.g. weather,calendar")
    parser.add_argument("--backfill-only", action="store_true", help="Only run Garmin gap backfill, skip today's fetch + email")
    parser.add_argument("--no-backfill", action="store_true", help="Skip the trailing 7-day Garmin gap backfill")
    args = parser.parse_args()

    skip = set(s.strip() for s in args.skip_sources.split(",")) if args.skip_sources else set()

    target_date = date.fromisoformat(args.date) if args.date else date.today() - timedelta(days=1)

    if args.backfill_only:
        log.info(f"Backfill-only mode: scanning last {BACKFILL_DAYS} days for Garmin gaps")
        if not args.dry_run:
            _backfill_garmin_gaps(target_date)
            if os.getenv("ALERT_ON_NULL_SLEEP", "0") == "1":
                import supabase_store
                if supabase_store.fetch_null_sleep_dates(target_date, target_date):
                    _alert_null_sleep(target_date)
        log.info("Done.")
        return

    log.info(f"Running health digest for {target_date} (dry_run={args.dry_run})")

    # ── 0. Preflight auth check — fail fast & loud on dead tokens ─────────────
    # The retry/backfill machinery can't recover from expired auth; a 3-second
    # ping at the top of every run beats discovering it post-hoc in the digest.
    if not args.dry_run and "garmin" not in skip:
        try:
            from sources import garmin
            garmin.ping_auth()
        except garmin.GarminAuthExpired as e:
            log.error(f"PREFLIGHT FAILED: {e}")
            if os.getenv("ALERT_ON_NULL_SLEEP", "1") == "1":
                _alert_auth_expired("Garmin", str(e))
            sys.exit(2)
        except Exception as e:
            log.warning(f"Garmin preflight ping inconclusive: {e}")

    # ── 1. Pull all data sources ──────────────────────────────────────────────
    from sources import SOURCES
    record = {"log_date": str(target_date)}

    for source_name in SOURCES:
        if source_name in skip:
            log.info(f"  – {source_name} (skipped)")
            continue
        try:
            module = importlib.import_module(f"sources.{source_name}")
            data   = module.fetch(target_date)
            record.update(data)
            log.info(f"  ✓ {source_name} ({len(data)} fields)")
        except Exception as e:
            # Auth errors from any source surface as bail-out (preflight should
            # have caught Garmin; this catches GCal etc. once they bubble too)
            if "AuthExpired" in type(e).__name__:
                log.error(f"  ✗ {source_name} AUTH DEAD: {e}")
                if not args.dry_run and os.getenv("ALERT_ON_NULL_SLEEP", "1") == "1":
                    _alert_auth_expired(source_name, str(e))
                sys.exit(2)
            log.error(f"  ✗ {source_name} failed: {e}")
            # Continue — partial data is better than no data

    # ── 2. Store metrics ──────────────────────────────────────────────────────
    if not args.dry_run:
        import supabase_store
        supabase_store.upsert_health_log(record)

    # ── 2b. Backfill Garmin gaps in the trailing window ───────────────────────
    if not args.dry_run and not args.no_backfill:
        _backfill_garmin_gaps(target_date)

    # ── 2c. Alert if today's sleep_score is still null ────────────────────────
    if not args.dry_run and not record.get("sleep_score") and os.getenv("ALERT_ON_NULL_SLEEP", "1") == "1":
        _alert_null_sleep(target_date)

    # ── 3. Generate Claude insights ───────────────────────────────────────────
    insights = {"narrative": "", "tags": [], "model": ""}

    if not args.skip_insights:
        try:
            import supabase_store
            import claude_analyze
            history  = supabase_store.fetch_recent_history(days=14)
            insights = claude_analyze.generate_insights(record, history)

            if not args.dry_run:
                supabase_store.upsert_insights(target_date, insights)
        except Exception as e:
            log.error(f"Insight generation failed: {e}")

    # ── 4. Send (or print) digest ─────────────────────────────────────────────
    if not record.get("sleep_score"):
        log.warning("No sleep score — skipping email digest")
    else:
        try:
            import email_digest
            email_digest.send(record, insights, dry_run=args.dry_run or args.no_email)
        except Exception as e:
            log.error(f"Email digest failed: {e}")

    log.info("Done.")


def _backfill_garmin_gaps(target_date: date):
    """Re-pull Garmin for any day in the trailing window where sleep_score is null.
    Called after the day's fetch so a late-syncing watch gets caught on the next run."""
    import supabase_store
    from sources import garmin

    start = target_date - timedelta(days=BACKFILL_DAYS - 1)
    null_dates = supabase_store.fetch_null_sleep_dates(start, target_date)
    if not null_dates:
        log.info("Garmin backfill: no gaps in trailing window.")
        return

    log.info(f"Backfilling {len(null_dates)} Garmin gap(s): {null_dates}")
    for d_str in null_dates:
        try:
            d = date.fromisoformat(d_str)
            data = garmin.fetch(d)
            if data.get("sleep_score") is None:
                log.info(f"  – {d_str}: still no sleep_score (Garmin still hasn't synced)")
                continue
            data["log_date"] = d_str
            supabase_store.upsert_health_log(data)
            log.info(f"  ✓ {d_str}: backfilled (sleep_score={data.get('sleep_score')})")
        except Exception as e:
            log.error(f"  ✗ {d_str}: backfill failed: {e}")


def _alert_null_sleep(target_date: date):
    """One-line Resend email when today's fetch + backfill both leave sleep_score null."""
    try:
        import resend
        resend.api_key = os.environ["RESEND_API_KEY"]
        retries = os.getenv("GARMIN_SYNC_RETRIES", "0")
        body = (
            f"⚠ Garmin sleep_score null for {target_date} after {retries} retries. "
            "Open Garmin Connect on phone to force a manual sync — "
            "next scheduled run will backfill automatically."
        )
        resend.Emails.send({
            "from":    os.environ["EMAIL_FROM"],
            "to":      [os.environ["EMAIL_TO"]],
            "subject": f"⚠ Health: Garmin sleep missing for {target_date}",
            "text":    body,
        })
        log.warning(f"Sent null-sleep alert email for {target_date}")
    except Exception as e:
        log.error(f"Failed to send null-sleep alert: {e}")


def _alert_auth_expired(source: str, detail: str):
    """Targeted alert when preflight detects a dead auth token. Distinct from the
    null-sleep alert — different fix (re-auth, not force-sync the watch)."""
    try:
        import resend
        resend.api_key = os.environ["RESEND_API_KEY"]
        body = (
            f"⚠ {source} authentication failed during preflight.\n\n"
            f"{detail}\n\n"
            f"The pipeline aborted before fetching data — no point trying to "
            f"backfill against a dead token. Re-auth and update the matching "
            f"GitHub secret to resume."
        )
        resend.Emails.send({
            "from":    os.environ["EMAIL_FROM"],
            "to":      [os.environ["EMAIL_TO"]],
            "subject": f"⚠ Health pipeline: {source} auth expired — re-auth needed",
            "text":    body,
        })
        log.error(f"Sent auth-expired alert for {source}")
    except Exception as e:
        log.error(f"Failed to send auth-expired alert: {e}")


if __name__ == "__main__":
    main()
