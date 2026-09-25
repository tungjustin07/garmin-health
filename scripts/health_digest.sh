#!/usr/bin/env bash
# Wrapper invoked by launchd to run the health digest from this Mac.
# Stable home IP avoids Garmin invalidating tokens (rotating GH Actions
# runner IPs were nuking the session every 2-4 weeks).
set -euo pipefail

MODE="${1:?usage: run_local.sh <morning|evening|weekly>}"
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

# Load .env (SUPABASE_*, ANTHROPIC_API_KEY, RESEND_API_KEY, EMAIL_*, USER_LAT/LNG, GRAFANA_*, GARMIN_EMAIL/PASSWORD)
set -a
. ./.env
set +a

# Defaults that GitHub Actions used to set in its env: block.
export USER_TIMEZONE="${USER_TIMEZONE:-America/Los_Angeles}"
export GCAL_TOKEN_FILE="${GCAL_TOKEN_FILE:-$HOME/.config/health-insights/gcal_token.json}"
export GARMIN_TOKENSTORE="${GARMIN_TOKENSTORE:-$HOME/.garmin_tokens}"
export CLAUDE_MODEL="${CLAUDE_MODEL:-claude-haiku-4-5-20251001}"

# Locate Python — launchd jobs start with a sparse PATH.
# Prefer the project venv: a bare Homebrew python3 gets repointed to a new
# minor version on any `brew upgrade` (it did on 2026-09-02, from 3.13 to
# 3.14), which silently drops every pip-installed package. The venv is
# pinned to whatever interpreter built it and isn't affected by that.
PY=""
if [[ -x "$PROJECT_DIR/.venv/bin/python3" ]]; then
    PY="$PROJECT_DIR/.venv/bin/python3"
else
    for candidate in /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
        if [[ -x "$candidate" ]]; then
            PY="$candidate"
            break
        fi
    done
fi
if [[ -z "$PY" ]]; then
    echo "ERROR: no python3 found in expected locations" >&2
    exit 1
fi

case "$MODE" in
    morning)
        export ALERT_ON_NULL_SLEEP=0
        export GARMIN_SYNC_RETRIES=5
        export GARMIN_SYNC_WAIT_MIN=15
        exec "$PY" run.py --no-email
        ;;
    evening)
        export ALERT_ON_NULL_SLEEP=1
        export GARMIN_SYNC_RETRIES=5
        export GARMIN_SYNC_WAIT_MIN=15
        exec "$PY" run.py --no-email --backfill-only
        ;;
    weekly)
        # Runs Monday 08:00 covering last Mon–Sun. Sunday's row doesn't exist yet at
        # that point — the daily `morning` job that writes it also runs on Monday, but
        # not until 09:30, after this job. --backfill-only alone only re-pulls Garmin
        # for gap days, so Sunday (and the rest of the week's calendar/weather/manual
        # log) was silently absent from every weekly digest. Do a real fetch for
        # yesterday (Sunday) first so the week is complete before run_weekly.py reads it.
        export ALERT_ON_NULL_SLEEP=0
        export GARMIN_SYNC_RETRIES=5
        export GARMIN_SYNC_WAIT_MIN=15
        "$PY" run.py --no-email
        exec "$PY" run_weekly.py
        ;;
    *)
        echo "unknown mode: $MODE" >&2
        exit 2
        ;;
esac
