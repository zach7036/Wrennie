-- Alerts: a target is paused for hours only once nothing has got through for an hour (so a short
-- internet outage costs minutes), and the hourly limit counts messages, not the birds in them.
ALTER TABLE notify_targets ADD COLUMN failing_since_utc_ms INTEGER;  -- the first of the failures in a row
ALTER TABLE outbox ADD COLUMN sent_with INTEGER;  -- the first row of the message this one went in

-- The page that played the same recordings to both BirdNET models went with the older model (V2.4).
DROP TRIGGER IF EXISTS model_compare_recording_gone;
DROP TABLE IF EXISTS model_compare;
DELETE FROM meta WHERE key = 'compare.run';
