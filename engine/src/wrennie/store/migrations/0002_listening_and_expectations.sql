-- How long each source actually listened, per local hour. Insights divide by this, so a power cut
-- or a restart never looks like a quiet day or a late arrival. Imported history has no rows here;
-- for those days listening time is estimated from the detections (see insights/context.py, Effort).
CREATE TABLE listening_hourly (
  local_date TEXT NOT NULL,
  local_hour INTEGER NOT NULL CHECK (local_hour BETWEEN 0 AND 23),
  source_id INTEGER NOT NULL REFERENCES sources(id),
  seconds REAL NOT NULL CHECK (seconds >= 0 AND seconds <= 3600),
  PRIMARY KEY (local_date, local_hour, source_id)
) WITHOUT ROWID;

-- What BirdNET's location model expects at this station, for each of its 48 weeks. Filled when the
-- engine starts with a location set, so "expected but not heard yet" works without the model later.
CREATE TABLE expected_species (
  week INTEGER NOT NULL CHECK (week BETWEEN 1 AND 48),
  sci_name TEXT NOT NULL,
  common_name TEXT NOT NULL,
  probability REAL NOT NULL,
  PRIMARY KEY (week, sci_name)
) WITHOUT ROWID;
