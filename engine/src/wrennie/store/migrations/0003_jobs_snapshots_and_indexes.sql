-- Background work and speed.

-- Indexes found by scripts/bench.py: a bird's page (its hours, its best recordings) and the days a
-- bird was heard only faintly (the Birds page's possible birds, a bird's calendar).
CREATE INDEX hourly_species_species ON hourly_species (species_id, local_date);
CREATE INDEX events_species_conf ON events (species_id, max_conf);
CREATE INDEX events_faint ON events (species_id, local_date) WHERE status = 'unconfirmed';
CREATE INDEX clips_pinned ON clips (event_id) WHERE pinned = 1;

-- The job runner's schedule (wrennie/jobs): when each job last ran and runs next, so a restart
-- keeps to it, and what happened the last time.
CREATE TABLE job_state (
  name TEXT PRIMARY KEY,
  next_run_utc_ms INTEGER,
  last_run_utc_ms INTEGER,
  last_duration_ms INTEGER,
  last_status TEXT CHECK (last_status IN ('ok', 'failed', 'skipped')),
  last_message TEXT,
  runs INTEGER NOT NULL DEFAULT 0,
  failures INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID;

-- Insights worked out in the background (wrennie snapshot), so their pages open at once: one row
-- per topic, plus the front page, each bird's first song and the listening days. data_version says
-- which detections, reviews and expectations they were worked out from.
CREATE TABLE insights_snapshots (
  key TEXT PRIMARY KEY,
  generation INTEGER NOT NULL,
  computed_utc_ms INTEGER NOT NULL,
  local_date TEXT NOT NULL,
  data_version TEXT NOT NULL,
  body TEXT NOT NULL
) WITHOUT ROWID;
