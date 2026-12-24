-- Review: why a "no", who answered, answers for a whole visit, questions put off until tomorrow,
-- and spot checks of counted detections.

-- Why a "no". NULL: it isn't that bird. 'not_wild': it is that bird's sound, but not a wild bird
-- at the station (a recording, a pet, the TV): out of every count, without counting against the
-- bird or against BirdNET, which named it rightly. (The reasons there are live in the code that
-- records an answer, repo.REASONS, so another can be added without rebuilding the table.)
ALTER TABLE reviews ADD COLUMN reason TEXT;
-- Answers given together from one listen (a whole visit) share a batch and are taken back together.
-- The one the person listened to keeps source 'app'; the others it was applied to have 'visit'.
ALTER TABLE reviews ADD COLUMN batch TEXT;
-- Who answered (NULL for answers from before this, and for imported ones).
ALTER TABLE reviews ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE SET NULL;
CREATE INDEX reviews_batch ON reviews (batch) WHERE batch IS NOT NULL;
CREATE INDEX reviews_time ON reviews (created_utc_ms);

-- Deleted detections keep their answers, to come back with them.
ALTER TABLE deleted_reviews ADD COLUMN reason TEXT;
ALTER TABLE deleted_reviews ADD COLUMN batch TEXT;
ALTER TABLE deleted_reviews ADD COLUMN user_id INTEGER;

-- A question put off: Review doesn't ask about that bird again until then.
CREATE TABLE review_snoozes (
  event_id INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
  species_id INTEGER NOT NULL REFERENCES species(id) ON DELETE CASCADE,
  until_utc_ms INTEGER NOT NULL,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_utc_ms INTEGER NOT NULL
);
CREATE INDEX review_snoozes_species ON review_snoozes (species_id, until_utc_ms);

-- Spot checks: counted detections picked at random, a few from each day, for a person to listen
-- to. Review otherwise asks about the doubtful ones, so its answers can't say how often the
-- station is right; these can. `day_total` is how many detections the day's picks were drawn from,
-- which is what each one stands for when the days are put together.
CREATE TABLE spot_checks (
  event_id INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
  local_date TEXT NOT NULL,
  day_total INTEGER NOT NULL,
  picked_utc_ms INTEGER NOT NULL
);
CREATE INDEX spot_checks_date ON spot_checks (local_date);
