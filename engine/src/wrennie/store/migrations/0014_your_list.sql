-- Your list (Review -> Your list): the birds a person looked through and let stand. It is not a
-- confirmation, and changes nothing about how a bird is counted: it says the bird has been looked
-- at, so Review doesn't ask about it and "Not checked" on the Birds page doesn't show it.
CREATE TABLE list_kept (
  species_id INTEGER PRIMARY KEY REFERENCES species(id) ON DELETE CASCADE,
  kept_utc_ms INTEGER NOT NULL,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);

-- Birds BirdNET may be naming in place of another: for a bird, the one most often named at the
-- same moment, far more often than chance would have it (wrennie/alike.py, worked out each night).
CREATE TABLE sound_alikes (
  species_id INTEGER PRIMARY KEY REFERENCES species(id) ON DELETE CASCADE,
  like_id INTEGER NOT NULL REFERENCES species(id) ON DELETE CASCADE,
  share REAL NOT NULL,     -- the part of this bird's detections with the other named within half a minute
  lift REAL NOT NULL,      -- how many times the usual that is (the same, for any detection)
  events INTEGER NOT NULL, -- how many of this bird's detections that was worked out from
  updated_utc_ms INTEGER NOT NULL
);

-- Birds held until their owner says yes: the ones new to a station that asks about everything
-- (settings.review.asks = "all"). Nothing of a held bird counts until it is confirmed; taking the
-- confirmation back holds it again.
CREATE TABLE held_birds (
  species_id INTEGER PRIMARY KEY REFERENCES species(id) ON DELETE CASCADE,
  since_utc_ms INTEGER NOT NULL
);
