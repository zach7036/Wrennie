-- Which birds count is told by how likely each is here in the week it was heard (wrennie/likely.py),
-- on the scale of BirdNET's newest location model. What was worked out with the one before it is on
-- another scale: it is worked out afresh when the station starts.
DELETE FROM expected_species;
DELETE FROM meta WHERE key = 'expected.key';
-- Every bird the location model knows, whatever it gives it here: one it doesn't know is never held
-- back for being unlikely.
CREATE TABLE placed_species (sci_name TEXT PRIMARY KEY) WITHOUT ROWID;

-- What waits for a person's yes, and what is set aside, without reading the rest.
CREATE INDEX events_possible ON events (species_id, start_utc_ms)
  WHERE status = 'unconfirmed' AND instr(flags, 'less_likely') > 0;
CREATE INDEX events_aside ON events (start_utc_ms, species_id)
  WHERE status = 'unconfirmed' AND instr(flags, 'out_of_range') > 0;

-- What a person's answers in Review came to for a whole bird.
--   dropped: "not in this one" to each recording they were played: nothing of the bird counts, and
--            it is asked about again only when a clearly better recording has come
--   left:    an older bird with no recording left to play, left out of Review's list (it still
--            isn't counted, and can be confirmed at any time)
--   overruled: a yes to one of its recordings, or its owner's word on the whole bird, has taken the
--            place of one of the above, which is kept in `before`: taken back, it stands again
CREATE TABLE review_birds (
  species_id INTEGER PRIMARY KEY REFERENCES species(id) ON DELETE CASCADE,
  outcome TEXT NOT NULL CHECK (outcome IN ('dropped', 'left', 'overruled')),
  review_id INTEGER,                     -- the answer that did it: taken back, so is this
  nos INTEGER NOT NULL DEFAULT 0,        -- how many recordings were played and said no to
  best_conf REAL NOT NULL DEFAULT 0,     -- the clearest of those: a better one has to beat it
  best_hits INTEGER NOT NULL DEFAULT 0,
  before TEXT,                           -- (JSON) the row this one replaced: taken back, that stands again
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  at_utc_ms INTEGER NOT NULL
);

-- Replaced by the above: birds held because they were new (a likely one counts at once now), Your
-- list (the Birds page says of every bird whether it is confirmed), and "ask me tomorrow".
DROP TABLE held_birds;
DROP TABLE list_kept;
DROP TABLE review_snoozes;
DELETE FROM meta WHERE key IN ('list.offered_utc_ms', 'list.saved_utc_ms', 'list.later_utc_ms');
