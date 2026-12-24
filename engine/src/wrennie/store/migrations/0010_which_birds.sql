-- Which birds count, sounds that aren't birds, and recordings deleted on their own.

-- A bird's rule gains "only" (it is on the list of birds to listen for, when the station listens
-- only for some), and its own threshold becomes a plain score to count it from (the old
-- threshold_offset was never used).
CREATE TABLE species_prefs_new (
  species_id INTEGER PRIMARY KEY REFERENCES species(id) ON DELETE CASCADE,
  favorite INTEGER NOT NULL DEFAULT 0,
  alerts TEXT NOT NULL DEFAULT 'unusual' CHECK (alerts IN ('unusual', 'every', 'first_of_day', 'never')),
  -- auto: as the station decides; always: counted even when the location filter says it isn't
  -- expected; never: not counted at all; only: one of the birds the station listens only for
  rule TEXT NOT NULL DEFAULT 'auto' CHECK (rule IN ('auto', 'always', 'never', 'only')),
  -- Count this bird from this score instead of the station's (NULL: the station's)
  min_conf REAL CHECK (min_conf IS NULL OR (min_conf >= 0.05 AND min_conf <= 0.99)),
  updated_utc_ms INTEGER NOT NULL
);
INSERT INTO species_prefs_new (species_id, favorite, alerts, rule, min_conf, updated_utc_ms)
  SELECT species_id, favorite, alerts, rule, NULL, updated_utc_ms FROM species_prefs;
DROP TABLE species_prefs;
ALTER TABLE species_prefs_new RENAME TO species_prefs;
CREATE INDEX species_prefs_rule ON species_prefs (rule) WHERE rule != 'auto';

-- Sounds that aren't birds (a dog, an engine, a siren), when the station is asked to note them.
-- Kept apart from `events` so nothing that counts birds can ever include them; no recording is kept.
CREATE TABLE other_sounds (
  id INTEGER PRIMARY KEY,
  label TEXT NOT NULL,                  -- BirdNET's name for the sound: Dog, Engine, Siren...
  source_id INTEGER NOT NULL REFERENCES sources(id),
  start_utc_ms INTEGER NOT NULL,
  end_utc_ms INTEGER NOT NULL,
  local_date TEXT NOT NULL,
  local_hour INTEGER NOT NULL CHECK (local_hour BETWEEN 0 AND 23),
  max_conf REAL NOT NULL,
  hits INTEGER NOT NULL
);
CREATE INDEX other_sounds_day ON other_sounds (local_date, label);
CREATE INDEX other_sounds_time ON other_sounds (start_utc_ms);

-- Recordings deleted on their own (the detection stays): kept for thirty days like deleted
-- detections, their files in <data>/trash/, and put back if asked. One that belongs to a
-- BirdNET-Pi (external) is only unlinked; its file is never moved.
CREATE TABLE deleted_recordings (
  id INTEGER PRIMARY KEY,
  event_id INTEGER NOT NULL,            -- the detection it belongs to (which is still there)
  species_id INTEGER NOT NULL,
  deleted_utc_ms INTEGER NOT NULL,      -- recordings deleted together share this, and come back together
  deleted_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  path TEXT NOT NULL,
  external INTEGER NOT NULL DEFAULT 0,
  codec TEXT NOT NULL,
  sample_rate INTEGER NOT NULL,
  duration_ms INTEGER NOT NULL,
  bytes INTEGER NOT NULL,
  start_offset_ms INTEGER NOT NULL,
  pinned INTEGER NOT NULL DEFAULT 0,
  created_utc_ms INTEGER NOT NULL
);
CREATE INDEX deleted_recordings_when ON deleted_recordings (deleted_utc_ms, species_id);
CREATE INDEX deleted_recordings_event ON deleted_recordings (event_id);
