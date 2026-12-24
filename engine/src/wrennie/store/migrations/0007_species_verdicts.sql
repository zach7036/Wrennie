-- "Is this bird here?" answered for a whole species, not one recording (Review's "Birds waiting
-- for your word", and each bird's page). It works without any recording to listen to: an owner
-- who knows a bird lives here can say so, and one who knows it doesn't can say that.
--   here: counts on one clear detection, and any doubt from recordings marked wrong is lifted
--   not_here: its detections wait for a yes, however sure the model is
--   unsure: no effect; the recordings decide
CREATE TABLE species_verdicts (
  species_id INTEGER PRIMARY KEY REFERENCES species(id) ON DELETE CASCADE,
  verdict TEXT NOT NULL CHECK (verdict IN ('here', 'not_here', 'unsure')),
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  updated_utc_ms INTEGER NOT NULL
);
