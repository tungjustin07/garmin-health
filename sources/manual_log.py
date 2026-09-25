"""
Manual daily log source.
Reads from the daily_manual_log table, written by the Apple Shortcut.
Returns empty dict if no entry for the date — pipeline continues fine.
"""

import logging
import os
from datetime import date

from dotenv import load_dotenv
from supabase import create_client

load_dotenv()
log = logging.getLogger("sources.manual_log")


def fetch(target_date: date) -> dict:
    """
    Returns manual log fields for target_date, or empty dict if not logged yet.
    Keys match daily_health_log columns.
    """
    try:
        client = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])
        result = (
            client.table("daily_manual_log")
            .select("mood_score, alcohol_units, caffeine_cutoff, sick")
            .eq("log_date", str(target_date))
            .limit(1)
            .execute()
        )
        if result.data:
            row = result.data[0]
            log.info(f"Manual log: mood={row.get('mood_score')} "
                     f"alcohol={row.get('alcohol_units')} "
                     f"caffeine={row.get('caffeine_cutoff')} "
                     f"sick={row.get('sick')}")
            return row
        log.info(f"No manual log entry for {target_date} — skipping")
        return {}
    except Exception as e:
        log.warning(f"Manual log fetch failed: {e}")
        return {}
