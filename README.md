# Garmin Health

A personal health pipeline. Every day it pulls your **Garmin Connect** data, pairs it with your **Google Calendar**, local **weather**, and an optional **manual log**, stores everything in **Supabase** (Postgres), and asks **Claude** to spot patterns. Once a week it emails you a digest comparing this week to last.

```bash
git clone https://github.com/tungjustin07/garmin-health.git
cd garmin-health
```

---

## How it works

```
                ┌──────────────── run.py (daily) ────────────────┐
                │                                                │
 Garmin ───┐    │  1. preflight: is the Garmin token alive?      │
 Calendar ─┼──► │  2. each source: fetch(date) -> dict           │ ──► Supabase
 Weather ──┤    │  3. merge into one row, upsert daily_health_log│     daily_health_log
 Manual ───┘    │  4. re-pull Garmin for any gaps in last 7 days │
                │  5. Claude: today + 14 days history -> insight │
                └────────────────────────────────────────────────┘
                                                                        │
                ┌──────────── run_weekly.py (Mondays) ───────────┐      │
                │  read last week + prior week from Supabase ◄───┼──────┘
                │  Claude weekly analysis -> HTML email (Resend) │ ──► your inbox
                └────────────────────────────────────────────────┘
```

### One row per day

Everything is keyed by date. `daily_health_log` has one row per calendar day, and every write is an **upsert**, so re-running any date is safe: it just overwrites that day with fresh data.

### Data sources (`sources/`)

Each source is a module with a single function, `fetch(date) -> dict`. The dict keys are column names in `daily_health_log`. `run.py` calls each source listed in `sources/__init__.py` and merges the results into one row. If one source fails, the others still get saved.

| Source | What it collects | Auth |
|---|---|---|
| `garmin.py` | Sleep score and stages, HRV, resting HR, stress, body battery, training readiness and status, VO2 max, respiration, intensity minutes, workouts | Token from `setup_garmin_auth.py` |
| `calendar.py` | Meeting count and duration, travel days (from event titles, locations and timezone shifts) | OAuth token from `setup_gcal_auth.py` |
| `weather.py` | Temperature, humidity, barometric pressure trend ([Open-Meteo](https://open-meteo.com/)) | None needed |
| `manual_log.py` | Mood, alcohol, caffeine cutoff, sick flag, read from the `daily_manual_log` table | Supabase key |

**Adding a source:** create `sources/myapp.py` with `def fetch(target_date: date) -> dict`, add `"myapp"` to `SOURCES` in `sources/__init__.py`, and add any new columns to the database.

### Handling Garmin's quirks

Your watch doesn't always sync to Garmin by the time the job runs, and Garmin tokens expire. The pipeline handles both:

- **Late sync:** if sleep data is missing, `garmin.fetch` retries (`GARMIN_SYNC_RETRIES` times, `GARMIN_SYNC_WAIT_MIN` apart). Every run also re-pulls any day in the last 7 with no sleep score, so a late sync gets filled in on the next run. If sleep is still missing by the evening run, you get an email reminding you to open Garmin Connect on your phone.
- **Dead token:** a quick auth check runs first. If the token is dead, the run stops and emails you that it's time to re-run `setup_garmin_auth.py`. This avoids a misleading "no data" result.
- **Stable IP:** Garmin tends to invalidate tokens when requests come from changing IP addresses, like GitHub Actions runners. That's why scheduled runs live on your own Mac via launchd (see [Scheduling](#scheduling)).

### Claude insights (`claude_analyze.py`)

- **Daily:** sends today's row plus 14 days of history (as CSV) to Claude and asks for a short narrative and tags. The result is saved back to that day's row.
- **Weekly:** sends this week's and last week's rows and asks for a comparison. `email_digest.py` then renders it as an HTML and plain-text email with sections for sleep, recovery, movement, meetings and highlights, and sends it via [Resend](https://resend.com/).

Set the model with `CLAUDE_MODEL`.

### File map

```
run.py                  Daily orchestrator (fetch -> store -> backfill -> insights)
run_weekly.py           Weekly digest orchestrator
sources/                One module per data source (see table above)
supabase_store.py       All database reads/writes
claude_analyze.py       Prompts + calls to Claude (daily and weekly)
email_digest.py         Email rendering and sending
setup_garmin_auth.py    One-time Garmin login -> token file
setup_gcal_auth.py      One-time Google OAuth -> token file
backfill.py             Fetch a date range of Garmin data (simple, one day at a time)
scripts/
  backfill_garmin_history.py     Faster resumable history import (one login, many days)
  backfill_body_battery_morning.py  Fills the body_battery_morning column for past days
  analyze_workout_sleep.py       Standalone "does training hurt my sleep?" HTML report
  health_digest.sh               Wrapper that launchd calls (morning/evening/weekly)
  install_launchd.sh             Installs the three scheduled jobs on macOS
  launchd/*.plist                Job definitions (paths filled in by the installer)
schema.sql, migrations/  Database tables
grafana-dashboard.json   Optional Grafana dashboard over daily_health_log
```

---

## Setup

### Prerequisites

- Python 3.13+
- A Garmin watch and Garmin Connect account
- A [Supabase](https://supabase.com/) project (free tier is fine)
- An [Anthropic API key](https://console.anthropic.com/)
- A [Resend](https://resend.com/) account with a verified sending domain (for email)
- Optional: a Google Cloud project with the Calendar API enabled

### 1. Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

A `.venv` in the project folder is recommended. The launchd wrapper uses it automatically, so Homebrew Python upgrades can't break your installed packages.

### 2. Create the database

In the Supabase dashboard, open **SQL Editor** and run `schema.sql`, then each file in `migrations/` in order.

### 3. Configure `.env`

```bash
cp .env.example .env
```

Fill in the values. `.env` is gitignored, so never commit it.

| Variable | Purpose |
|---|---|
| `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` | Project URL and **service role** key (Settings → API) |
| `ANTHROPIC_API_KEY`, `CLAUDE_MODEL` | Claude access and model choice |
| `RESEND_API_KEY`, `EMAIL_FROM`, `EMAIL_TO` | Email delivery |
| `USER_LAT`, `USER_LNG`, `USER_TIMEZONE` | Your location and timezone (weather, day boundaries) |
| `GARMIN_EMAIL`, `GARMIN_PASSWORD` | Used only by `setup_garmin_auth.py` |
| `GARMIN_TOKENSTORE` | Where Garmin tokens live (default `~/.garmin_tokens`) |
| `GCAL_TOKEN_FILE` | Where the Google token lives |
| `GRAFANA_DASHBOARD_URL` | Optional link shown in emails |

### 4. Log in to Garmin (one time)

```bash
python setup_garmin_auth.py
```

This saves tokens to `~/.garmin_tokens/`. Re-run it whenever you get an "auth expired" email.

### 5. Connect Google Calendar (optional, one time)

Enable the Calendar API in Google Cloud, create an OAuth client of type **Desktop app**, download its JSON, then:

```bash
python setup_gcal_auth.py --credentials ~/Downloads/client_secret.json
```

To skip the calendar, pass `--skip-sources calendar` to `run.py`.

### 6. Try it

```bash
python run.py --dry-run                 # fetch yesterday, print everything, write nothing
python run.py --no-email                # fetch yesterday and save to Supabase
python run.py --date 2026-04-01         # a specific day
python run_weekly.py --dry-run          # print last week's digest instead of emailing it
```

Other flags: `--skip-insights` (no Claude call), `--no-backfill` (skip the 7-day gap check), `--backfill-only` (only re-pull missing Garmin days).

### 7. Import your history (optional)

```bash
python scripts/backfill_garmin_history.py --start 2022-01-01
```

Safe to stop and re-run: days already imported are skipped. Once you have data, try the training vs sleep report:

```bash
python scripts/analyze_workout_sleep.py --start 2022-01-01
```

This pairs each day's training with the *following* night's sleep. It reports correlations, dose-response tables, recovery time after hard days, and what distinguishes restless nights.

---

## Scheduling

**Recommended: launchd on a Mac that stays on.**

```bash
./scripts/install_launchd.sh
```

This installs three jobs that call `scripts/health_digest.sh`:

| Job | When | What it does |
|---|---|---|
| morning | Daily 9:30 | Fetches yesterday, saves it, retries if Garmin hasn't synced |
| evening | Daily 15:30 | Re-pulls any still-missing Garmin days; emails you if sleep is still missing |
| weekly | Monday 8:00 | Fetches Sunday, then sends the weekly digest email |

Times are local and set in `scripts/launchd/*.plist`. Re-run the installer after editing them. Logs go to `~/Library/Logs/health-digest/`.

**Alternative: GitHub Actions.** `.github/workflows/` has manual-trigger workflows for the digest and backfill. Add your `.env` values plus `GARMIN_TOKEN_JSON` and `GCAL_TOKEN_JSON` (contents of the token files) as repository secrets. Expect Garmin to expire the token more often when running from Actions.

---

## Database

| Table | Contents |
|---|---|
| `daily_health_log` | One row per day: every metric, plus Claude's insights |
| `daily_manual_log` | Your own daily entries (mood, alcohol, caffeine, sick). Write to it however you like: an iOS Shortcut, a form, or SQL |

## Security

- Keep `.env` and the token files private. They're gitignored.
- The code uses the Supabase **service role** key, which bypasses row-level security. Keep it server-side only.
- Keep **row-level security enabled** on all tables, and don't grant the public (`anon`) role access to your health data. If you create views over the tables, add `security_invoker = true` so they respect RLS.
- Forks don't receive your GitHub Actions secrets.
