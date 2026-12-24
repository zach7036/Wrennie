-- Wrennie schema, version 1.
-- Times are UTC milliseconds; tz_offset_min records the local offset at that moment.

CREATE TABLE meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE species (
  id INTEGER PRIMARY KEY,
  sci_name TEXT NOT NULL UNIQUE,
  common_name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'bird' CHECK (kind IN ('bird', 'other'))
);

CREATE TABLE species_names (
  species_id INTEGER NOT NULL REFERENCES species(id) ON DELETE CASCADE,
  locale TEXT NOT NULL,
  name TEXT NOT NULL,
  PRIMARY KEY (species_id, locale)
) WITHOUT ROWID;

CREATE TABLE sources (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL,
  config TEXT NOT NULL DEFAULT '{}',
  created_utc_ms INTEGER NOT NULL
);

CREATE TABLE models (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  version TEXT NOT NULL,
  sha256 TEXT NOT NULL DEFAULT '',
  params TEXT NOT NULL DEFAULT '{}',
  UNIQUE (name, version, sha256, params)
);

CREATE TABLE events (
  id INTEGER PRIMARY KEY,
  species_id INTEGER NOT NULL REFERENCES species(id),
  source_id INTEGER NOT NULL REFERENCES sources(id),
  model_id INTEGER NOT NULL REFERENCES models(id),
  start_utc_ms INTEGER NOT NULL,
  end_utc_ms INTEGER NOT NULL,
  tz_offset_min INTEGER NOT NULL,
  local_date TEXT NOT NULL,
  local_hour INTEGER NOT NULL CHECK (local_hour BETWEEN 0 AND 23),
  max_conf REAL NOT NULL,
  mean_conf REAL NOT NULL,
  hits INTEGER NOT NULL,
  best_offset_ms INTEGER NOT NULL DEFAULT 0,
  second_conf REAL,
  auto_status TEXT NOT NULL CHECK (auto_status IN ('confirmed', 'unconfirmed')),
  status TEXT NOT NULL CHECK (status IN ('confirmed', 'unconfirmed', 'verified', 'rejected')),
  flags TEXT NOT NULL DEFAULT '',
  origin TEXT NOT NULL DEFAULT 'live' CHECK (origin IN ('live', 'file', 'import', 'demo')),
  legacy_ref TEXT
);
CREATE INDEX events_species_time ON events (species_id, start_utc_ms);
CREATE INDEX events_date_species ON events (local_date, species_id);
CREATE INDEX events_time ON events (start_utc_ms);
CREATE INDEX events_unconfirmed ON events (start_utc_ms) WHERE status = 'unconfirmed';
-- Reviewed events are a small share of all events; this keeps per-species review counts instant.
CREATE INDEX events_reviewed ON events (species_id, status) WHERE status IN ('verified', 'rejected');
CREATE UNIQUE INDEX events_legacy ON events (legacy_ref) WHERE legacy_ref IS NOT NULL;

-- Links each BirdNET-Pi detection (by its file name) to the event it was merged into.
CREATE TABLE legacy_detections (
  file_name TEXT PRIMARY KEY,
  event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE
) WITHOUT ROWID;
CREATE INDEX legacy_detections_event ON legacy_detections (event_id);

CREATE TABLE clips (
  id INTEGER PRIMARY KEY,
  event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  path TEXT NOT NULL UNIQUE,
  external INTEGER NOT NULL DEFAULT 0,
  codec TEXT NOT NULL,
  sample_rate INTEGER NOT NULL,
  duration_ms INTEGER NOT NULL,
  bytes INTEGER NOT NULL,
  start_offset_ms INTEGER NOT NULL DEFAULT 0,
  pinned INTEGER NOT NULL DEFAULT 0,
  created_utc_ms INTEGER NOT NULL
);
CREATE INDEX clips_event ON clips (event_id);

CREATE TABLE reviews (
  id INTEGER PRIMARY KEY,
  event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  verdict TEXT NOT NULL CHECK (verdict IN ('yes', 'no', 'unsure')),
  species_id INTEGER REFERENCES species(id),
  request_id TEXT UNIQUE,
  source TEXT NOT NULL DEFAULT 'app',
  created_utc_ms INTEGER NOT NULL,
  undone_utc_ms INTEGER
);
CREATE INDEX reviews_event ON reviews (event_id);

CREATE TABLE species_prefs (
  species_id INTEGER PRIMARY KEY REFERENCES species(id) ON DELETE CASCADE,
  favorite INTEGER NOT NULL DEFAULT 0,
  alerts TEXT NOT NULL DEFAULT 'unusual' CHECK (alerts IN ('unusual', 'every', 'first_of_day', 'never')),
  rule TEXT NOT NULL DEFAULT 'auto' CHECK (rule IN ('auto', 'always', 'never')),
  threshold_offset REAL NOT NULL DEFAULT 0,
  updated_utc_ms INTEGER NOT NULL
);

CREATE TABLE notes (
  id INTEGER PRIMARY KEY,
  species_id INTEGER REFERENCES species(id) ON DELETE SET NULL,
  event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
  local_date TEXT,
  body TEXT NOT NULL,
  created_utc_ms INTEGER NOT NULL
);
CREATE INDEX notes_species ON notes (species_id);

-- Rollups keep every statistics page fast however long the station has been listening.
-- They count only events whose status is 'confirmed' or 'verified'.
CREATE TABLE daily_species (
  local_date TEXT NOT NULL,
  species_id INTEGER NOT NULL REFERENCES species(id),
  events INTEGER NOT NULL,
  first_utc_ms INTEGER NOT NULL,
  last_utc_ms INTEGER NOT NULL,
  max_conf REAL NOT NULL,
  PRIMARY KEY (local_date, species_id)
) WITHOUT ROWID;
CREATE INDEX daily_species_species ON daily_species (species_id, local_date);

CREATE TABLE hourly_species (
  local_date TEXT NOT NULL,
  local_hour INTEGER NOT NULL,
  species_id INTEGER NOT NULL REFERENCES species(id),
  events INTEGER NOT NULL,
  PRIMARY KEY (local_date, local_hour, species_id)
) WITHOUT ROWID;

CREATE TABLE weather_hourly (
  local_date TEXT NOT NULL,
  local_hour INTEGER NOT NULL,
  temp_c REAL,
  condition_code INTEGER,
  is_day INTEGER,
  wind_ms REAL,
  wind_dir INTEGER,
  source TEXT NOT NULL DEFAULT 'open-meteo',
  PRIMARY KEY (local_date, local_hour)
) WITHOUT ROWID;

CREATE TABLE outbox (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt_utc_ms INTEGER NOT NULL,
  last_error TEXT,
  created_utc_ms INTEGER NOT NULL
);
CREATE INDEX outbox_due ON outbox (status, next_attempt_utc_ms);
