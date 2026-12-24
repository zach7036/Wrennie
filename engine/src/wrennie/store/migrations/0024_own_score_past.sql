-- A bird's own score to count from holds for what is heard from then on. With this set, it holds for
-- what the station had heard of the bird before as well (``Repository.resettle``): what scored under
-- it is marked ``under_score`` and left out of the counts, and nothing is deleted.
ALTER TABLE species_prefs ADD COLUMN score_past INTEGER NOT NULL DEFAULT 0 CHECK (score_past IN (0, 1));
