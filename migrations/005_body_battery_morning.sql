-- 005_body_battery_morning.sql
-- Adds daily_health_log.body_battery_morning: the peak Body Battery in the ~2h
-- after wake (the value Garmin Connect shows as your morning capacity, typically
-- 60–95 on good nights). Distinct from body_battery_high, which is the all-day
-- peak. Used as the low-capacity alert signal (body_battery_morning < 60),
-- replacing the bedtime body_battery_start check.
--
-- Additive + nullable + idempotent: safe to re-run. Already applied to the
-- Supabase project; kept here so schema.sql provenance
-- is complete. Populate history with scripts/backfill_body_battery_morning.py;
-- the daily sync fills it going forward (sources/garmin.extract_morning_battery).

ALTER TABLE daily_health_log
    ADD COLUMN IF NOT EXISTS body_battery_morning SMALLINT;
