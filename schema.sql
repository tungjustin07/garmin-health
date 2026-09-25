-- Health Insights Schema
-- Apply in Supabase Dashboard > SQL Editor
-- Safe to run multiple times (IF NOT EXISTS)

-- ============================================================
-- TABLE: daily_manual_log
-- Written by Apple Shortcut via Supabase REST API (anon key).
-- ============================================================
CREATE TABLE IF NOT EXISTS daily_manual_log (
    log_date       DATE PRIMARY KEY,
    mood_score     SMALLINT CHECK (mood_score BETWEEN 1 AND 10),
    alcohol_units  SMALLINT DEFAULT 0,
    caffeine_cutoff TEXT CHECK (caffeine_cutoff IN ('none', 'before_noon', 'before_3pm', 'after_3pm')),
    sick           BOOLEAN DEFAULT false,
    logged_at      TIMESTAMPTZ DEFAULT now()
);

-- ============================================================
-- TABLE: daily_health_log
-- One row per calendar day. Primary key is the date itself.
-- Idempotent upserts — safe to rerun for the same date.
-- ============================================================
CREATE TABLE IF NOT EXISTS daily_health_log (
    -- Identity
    log_date              DATE PRIMARY KEY,

    -- ── Sleep ──────────────────────────────────────────────────
    sleep_score           SMALLINT,
    sleep_start_utc       TIMESTAMPTZ,
    sleep_end_utc         TIMESTAMPTZ,
    sleep_duration_min    SMALLINT,
    deep_sleep_min        SMALLINT,
    light_sleep_min       SMALLINT,
    rem_sleep_min         SMALLINT,
    awake_min             SMALLINT,
    sleep_respiration     NUMERIC(4,1),
    avg_overnight_spo2    NUMERIC(4,1),

    -- ── HRV ────────────────────────────────────────────────────
    hrv_overnight_avg     SMALLINT,
    hrv_overnight_low     SMALLINT,
    hrv_status            TEXT,

    -- ── Stress & Recovery ──────────────────────────────────────
    stress_avg             SMALLINT,
    stress_max             SMALLINT,
    time_at_rest_min       SMALLINT,   -- from get_all_day_stress: Garmin level 1-25
    time_low_stress_min    SMALLINT,   -- level 26-50
    time_medium_stress_min SMALLINT,   -- level 51-75
    time_high_stress_min   SMALLINT,   -- level 76-100
    body_battery_start     SMALLINT,
    body_battery_end       SMALLINT,
    body_battery_high      SMALLINT,   -- daily peak (any time of day)
    body_battery_morning   SMALLINT,   -- peak in the 2h after wake; morning capacity signal (alert when < 60)
    resting_hr             SMALLINT,

    -- ── Activity ───────────────────────────────────────────────
    steps                       INTEGER,
    active_calories             INTEGER,
    total_calories              INTEGER,
    active_min_moderate         SMALLINT,
    active_min_vigorous         SMALLINT,
    floors_climbed              SMALLINT,
    weekly_intensity_total      SMALLINT,  -- rolling 7-day moderate + 2*vigorous
    weekly_intensity_moderate   SMALLINT,
    weekly_intensity_vigorous   SMALLINT,
    weekly_intensity_goal       SMALLINT,  -- user's Garmin weekly target

    -- ── Workouts ───────────────────────────────────────────────
    workout_count         SMALLINT DEFAULT 0,
    workout_types         TEXT[],
    workout_duration_min  SMALLINT,
    workout_load          NUMERIC(6,1),
    training_readiness    SMALLINT,
    workout_last_end_hour SMALLINT,
    workout_avg_hr        SMALLINT,
    workout_max_hr        SMALLINT,
    training_status       TEXT,           -- balanced, productive, peaking, etc.
    training_load_acute   NUMERIC(6,1),
    training_load_chronic NUMERIC(6,1),
    vo2_max               NUMERIC(4,1),
    avg_respiration_rate  NUMERIC(4,1),
    fitness_age           SMALLINT,

    -- ── Calendar / Meeting Load ────────────────────────────────
    meeting_count         SMALLINT DEFAULT 0,
    meeting_duration_min  SMALLINT DEFAULT 0,
    heavy_meeting_day     BOOLEAN GENERATED ALWAYS AS (meeting_duration_min >= 240) STORED,
    first_meeting_time    TIME,
    last_meeting_time     TIME,

    -- ── Travel (derived from calendar) ────────────────────────
    travel_day            BOOLEAN DEFAULT false,
    travel_destination    TEXT,
    timezone_change_hours SMALLINT,

    -- ── Weather (Open-Meteo) ───────────────────────────────────
    temp_high_f           NUMERIC(4,1),
    temp_low_f            NUMERIC(4,1),
    humidity_pct          SMALLINT,
    precip_mm             NUMERIC(5,1),
    barometric_trend      TEXT CHECK (barometric_trend IN ('rising', 'falling', 'stable')),

    -- ── Manual Log (from Apple Shortcut) ──────────────────────
    mood_score            SMALLINT,
    alcohol_units         SMALLINT,
    caffeine_cutoff       TEXT,
    sick                  BOOLEAN,

    -- ── Notes ──────────────────────────────────────────────────
    sleep_notes           TEXT,           -- from Garmin app or email reply

    -- ── Claude Insights ────────────────────────────────────────
    claude_insights       TEXT,
    claude_insight_tags   TEXT[],
    claude_model          TEXT,
    insights_generated_at TIMESTAMPTZ,

    -- ── Metadata ───────────────────────────────────────────────
    garmin_synced_at      TIMESTAMPTZ,
    calendar_synced_at    TIMESTAMPTZ,
    created_at            TIMESTAMPTZ DEFAULT now(),
    updated_at            TIMESTAMPTZ DEFAULT now()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_dhl_log_date      ON daily_health_log (log_date DESC);
CREATE INDEX IF NOT EXISTS idx_dhl_sleep_score   ON daily_health_log (sleep_score);
CREATE INDEX IF NOT EXISTS idx_dhl_hrv           ON daily_health_log (hrv_overnight_avg);
CREATE INDEX IF NOT EXISTS idx_dhl_heavy_meeting ON daily_health_log (heavy_meeting_day);
CREATE INDEX IF NOT EXISTS idx_dhl_travel        ON daily_health_log (travel_day);

-- Auto-update updated_at
CREATE OR REPLACE FUNCTION touch_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at = now(); RETURN NEW; END;
$$;

DROP TRIGGER IF EXISTS dhl_updated_at ON daily_health_log;
CREATE TRIGGER dhl_updated_at
    BEFORE UPDATE ON daily_health_log
    FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
