-- History brought in from a BirdNET-Pi, kept chunk by chunk: what each of its three-second
-- detections was, so the history can be judged again by another rule without the old database, and
-- so each recording, answer and note it had stays with the right one.

-- When each began, its score (on Wrennie's scale, as the import put it), and the recording linked
-- for it here: that recording's number, kept after it is deleted, so bringing the history in again
-- doesn't bring it back. NULL in history brought in by an earlier version, until it comes again.
ALTER TABLE legacy_detections ADD COLUMN at_utc_ms INTEGER;
ALTER TABLE legacy_detections ADD COLUMN conf REAL;
ALTER TABLE legacy_detections ADD COLUMN clip_id INTEGER;
ALTER TABLE deleted_legacy ADD COLUMN at_utc_ms INTEGER;
ALTER TABLE deleted_legacy ADD COLUMN conf REAL;
ALTER TABLE deleted_legacy ADD COLUMN clip_id INTEGER;

-- Notes brought in from a BirdNET-Pi, by their number there ("note:12", or "review:40" for a note
-- given with an answer): one brought once isn't brought again, even after it is deleted here.
CREATE TABLE legacy_notes (
  ref TEXT PRIMARY KEY,
  note_id INTEGER
) WITHOUT ROWID;
