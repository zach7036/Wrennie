-- A sound that isn't a bird can keep a recording too, so that whoever looks at the day's "Other
-- sounds" can hear what the station took for a dog or an engine. Only a few are kept (the clearest
-- of each kind in each hour), and only for a month: the note of the sound outlives its recording.
-- The files live under clips/sounds/, apart from the birds' own.

ALTER TABLE other_sounds ADD COLUMN clip_path TEXT;      -- under the clips folder; NULL: no recording (kept, or left)
ALTER TABLE other_sounds ADD COLUMN clip_codec TEXT;
ALTER TABLE other_sounds ADD COLUMN clip_ms INTEGER;     -- how long it is
ALTER TABLE other_sounds ADD COLUMN clip_bytes INTEGER;
CREATE INDEX other_sounds_recorded ON other_sounds (start_utc_ms) WHERE clip_path IS NOT NULL;
