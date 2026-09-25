-- 006_sleep_notes.sql
-- Adds daily_health_log.sleep_notes: free-text notes for the night.
-- Populated from two sources:
--   1. Garmin Connect "sleep notes" field (dailySleepDTO.sleepNotes), when the
--      user adds a note via the Garmin Connect app.
--   2. Email reply ingest (ingest_email_notes.py): the user replies to the
--      morning digest email; the script strips quoted text and upserts the note.
--
-- Additive + nullable + idempotent: safe to re-run.

ALTER TABLE daily_health_log
    ADD COLUMN IF NOT EXISTS sleep_notes TEXT;
