-- The same recordings played to both BirdNET models (wrennie/compare.py): what the old one (V2.4,
-- the model the app this station moved from listened with) and the new one (V3.0) each made of a
-- recording, and what its owner said on listening to it. Only scores are kept: whether the two
-- "agree" is worked out when it is asked, for whatever score counts as naming a bird.

CREATE TABLE model_compare (
  id INTEGER PRIMARY KEY,
  clip_id INTEGER NOT NULL UNIQUE REFERENCES clips(id) ON DELETE CASCADE,
  event_id INTEGER NOT NULL,             -- the detection the recording belongs to
  species_id INTEGER NOT NULL,           -- the bird it was filed under when it was scored
  source TEXT NOT NULL CHECK (source IN ('old', 'new')),  -- who recorded it: the old app, or Wrennie
  old_sci TEXT,                          -- V2.4's best bird over the recording (under V3.0's name for it)
  old_score REAL,
  new_sci TEXT,                          -- V3.0's best bird
  new_score REAL,
  old_for REAL,                          -- V2.4's best score for the bird it is filed under (NULL: it has no such bird)
  new_for REAL,                          -- V3.0's
  old_top TEXT NOT NULL DEFAULT '[]',    -- V2.4's best few, as JSON: [[scientific name, score], ...]
  new_top TEXT NOT NULL DEFAULT '[]',
  -- What its owner said on listening: which model was right
  verdict TEXT CHECK (verdict IN ('old', 'new', 'both', 'neither', 'unsure')),
  verdict_utc_ms INTEGER,
  scored_utc_ms INTEGER NOT NULL
);
CREATE INDEX model_compare_source ON model_compare (source);
CREATE INDEX model_compare_species ON model_compare (species_id);

-- A recording that goes takes its row with it, however it goes: starting the station over empties
-- its tables with the database's own checks off, and the next recording would be given the same
-- number.
CREATE TRIGGER model_compare_recording_gone AFTER DELETE ON clips
BEGIN
  DELETE FROM model_compare WHERE clip_id = OLD.id;
END;
