-- Recordings and detections people can act on: a library of recordings, "it's a different bird",
-- and deleting with thirty days to change your mind.

-- The model's own answer, when a person said it was a different bird. NULL: nobody changed it.
ALTER TABLE events ADD COLUMN original_species_id INTEGER REFERENCES species(id);
CREATE INDEX events_original ON events (original_species_id) WHERE original_species_id IS NOT NULL;

-- The Recordings library lists, sorts and filters recordings without walking every detection
-- (most detections of an imported history have no recording): each clip carries its event's bird,
-- time, day and confidence. Triggers keep them right however a clip or a change of bird arrives.
ALTER TABLE clips ADD COLUMN species_id INTEGER;
ALTER TABLE clips ADD COLUMN start_utc_ms INTEGER;
ALTER TABLE clips ADD COLUMN local_date TEXT;
ALTER TABLE clips ADD COLUMN max_conf REAL;
UPDATE clips SET (species_id, start_utc_ms, local_date, max_conf) =
  (SELECT species_id, start_utc_ms, local_date, max_conf FROM events WHERE events.id = clips.event_id);

CREATE TRIGGER clips_describe AFTER INSERT ON clips
BEGIN
  UPDATE clips SET (species_id, start_utc_ms, local_date, max_conf) =
    (SELECT species_id, start_utc_ms, local_date, max_conf FROM events WHERE events.id = NEW.event_id)
  WHERE id = NEW.id;
END;

CREATE TRIGGER clips_follow_bird AFTER UPDATE OF species_id ON events
BEGIN
  UPDATE clips SET species_id = NEW.species_id WHERE event_id = NEW.id;
END;

CREATE INDEX clips_time ON clips (start_utc_ms, id);
CREATE INDEX clips_species_time ON clips (species_id, start_utc_ms, id);
CREATE INDEX clips_conf ON clips (max_conf, id);
CREATE INDEX clips_species_conf ON clips (species_id, max_conf, id);
CREATE INDEX clips_day ON clips (local_date, species_id);
-- How much room each bird's recordings take (Recordings, and storage by bird): read from the index alone.
CREATE INDEX clips_species_bytes ON clips (species_id, bytes);

-- Recently deleted. A deleted detection leaves `events` altogether, so nothing that counts or lists
-- detections can include it by mistake; it waits here, with its recordings, reviews and links, and
-- can be put back for thirty days. Recordings Wrennie made are moved to <data>/trash/; ones that
-- belong to a BirdNET-Pi are only unlinked, never moved.
CREATE TABLE deleted_events (
  id INTEGER PRIMARY KEY,               -- its id as an event
  deleted_utc_ms INTEGER NOT NULL,      -- detections deleted together share this, and come back together
  deleted_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  species_id INTEGER NOT NULL REFERENCES species(id),
  source_id INTEGER NOT NULL,
  model_id INTEGER NOT NULL,
  start_utc_ms INTEGER NOT NULL,
  end_utc_ms INTEGER NOT NULL,
  tz_offset_min INTEGER NOT NULL,
  local_date TEXT NOT NULL,
  local_hour INTEGER NOT NULL,
  max_conf REAL NOT NULL,
  mean_conf REAL NOT NULL,
  hits INTEGER NOT NULL,
  best_offset_ms INTEGER NOT NULL,
  second_conf REAL,
  auto_status TEXT NOT NULL,
  status TEXT NOT NULL,
  flags TEXT NOT NULL,
  origin TEXT NOT NULL,
  legacy_ref TEXT,
  original_species_id INTEGER
);
CREATE INDEX deleted_events_when ON deleted_events (deleted_utc_ms);

CREATE TABLE deleted_clips (
  id INTEGER PRIMARY KEY,
  event_id INTEGER NOT NULL REFERENCES deleted_events(id) ON DELETE CASCADE,
  path TEXT NOT NULL,
  external INTEGER NOT NULL,
  codec TEXT NOT NULL,
  sample_rate INTEGER NOT NULL,
  duration_ms INTEGER NOT NULL,
  bytes INTEGER NOT NULL,
  start_offset_ms INTEGER NOT NULL,
  pinned INTEGER NOT NULL,
  created_utc_ms INTEGER NOT NULL
);
CREATE INDEX deleted_clips_event ON deleted_clips (event_id);

CREATE TABLE deleted_reviews (
  id INTEGER PRIMARY KEY,
  event_id INTEGER NOT NULL REFERENCES deleted_events(id) ON DELETE CASCADE,
  verdict TEXT NOT NULL,
  species_id INTEGER,
  request_id TEXT,
  source TEXT NOT NULL,
  created_utc_ms INTEGER NOT NULL,
  undone_utc_ms INTEGER
);
CREATE INDEX deleted_reviews_event ON deleted_reviews (event_id);

-- Which note was about which deleted detection (the note itself stays where it is).
CREATE TABLE deleted_note_links (
  note_id INTEGER PRIMARY KEY,
  event_id INTEGER NOT NULL REFERENCES deleted_events(id) ON DELETE CASCADE
);

-- BirdNET-Pi detections that were deleted here. They stay listed after the thirty days, so
-- bringing BirdNET-Pi's history in again doesn't bring them back.
CREATE TABLE deleted_legacy (
  file_name TEXT PRIMARY KEY,
  event_id INTEGER REFERENCES deleted_events(id) ON DELETE SET NULL
) WITHOUT ROWID;
CREATE INDEX deleted_legacy_event ON deleted_legacy (event_id);

-- Pinned recordings, newest first, without reading the rest.
CREATE INDEX clips_pinned_time ON clips (start_utc_ms, id) WHERE pinned = 1;
