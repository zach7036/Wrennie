-- A photo for each bird, fetched from Wikipedia and Wikimedia Commons with its credit (wrennie/photos.py).
-- The files live in <data>/media/photos/<species id>/; this row says where they came from.

CREATE TABLE photos (
  species_id INTEGER PRIMARY KEY REFERENCES species(id) ON DELETE CASCADE,
  -- ok: a photo is here; none: no freely licensed photo was found; drawing: the owner chose the
  -- drawing; failed: fetching went wrong (tried again later)
  status TEXT NOT NULL CHECK (status IN ('ok', 'none', 'drawing', 'failed')),
  candidate INTEGER NOT NULL DEFAULT 0,  -- which photo of the bird ("Wrong photo?" moves on)
  title TEXT,                            -- the file's name on Wikimedia Commons
  source_url TEXT,                       -- its page there, with the full credit and license
  author TEXT,
  license TEXT,
  license_url TEXT,
  width INTEGER,
  height INTEGER,
  files TEXT,                            -- JSON: {"small": "small.jpg", "large": "large.jpg"}
  version INTEGER NOT NULL DEFAULT 0,    -- changes when the picture does, so browsers fetch it again
  attempts INTEGER NOT NULL DEFAULT 0,
  checked_utc_ms INTEGER,                -- when its details were last looked up
  next_utc_ms INTEGER,                   -- when to try again (after a failure)
  error TEXT
);
