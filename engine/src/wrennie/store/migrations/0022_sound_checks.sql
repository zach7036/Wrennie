-- The sound check (wrennie/soundcheck.py): what a detection's own recording sounds like when it is
-- listened to again, by itself, for anything that isn't a bird. One row for each detection checked.
-- What was measured is kept, not only what was made of it, so the rules can be worked out afresh
-- without playing a single recording again. Nothing here changes what counts.

CREATE TABLE sound_checks (
  event_id INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
  checked_utc_ms INTEGER NOT NULL,
  at_ms INTEGER NOT NULL DEFAULT 0,      -- where in the recording its bird is clearest
  -- BirdNET, there: the bird it was filed as, and the surest thing that is not a bird
  bird REAL,                             -- NULL: the recording wouldn't play, so nothing was measured
  other TEXT,                            -- as the model names it ("Canis familiaris", "Engine")
  other_score REAL,
  birds TEXT NOT NULL DEFAULT '[]',      -- its best few birds over the whole recording: [[name, score], ...]
  print BLOB,                            -- its own description of the sound, for telling alike sounds
                                         -- (kept a month, and for as long as someone's answer stands)
  -- Perch 2, on the five seconds around it (NULL: not listened to yet)
  perch_bird REAL,                       -- the share of what it heard that it gives to birds
  perch_other REAL,                      -- ...and to everyday sounds and mammals
  perch_filed REAL,                      -- ...and to the bird it was filed as
  perch_top TEXT,                        -- its surest: [[name, "bird" | "sound" | "", share], ...]
  perch_utc_ms INTEGER,
  -- What it comes to, by the rules of the day
  label INTEGER NOT NULL DEFAULT 0 CHECK (label IN (0, 1)),  -- 1: it might not be a bird
  why TEXT NOT NULL DEFAULT '{}'         -- which of the three said so, and what it sounds like
);
CREATE INDEX sound_checks_label ON sound_checks (event_id) WHERE label = 1;
-- Wrennie's own detections, for finding the ones not checked yet: a station that moved here can
-- have hundreds of times as many that came with its history.
CREATE INDEX events_own ON events (start_utc_ms) WHERE origin IN ('live', 'file');

-- A detection that goes takes its row with it, however it goes: starting the station over empties
-- its tables with the database's own checks off, and the next detection would be given the same
-- number.
CREATE TRIGGER sound_checks_event_gone AFTER DELETE ON events
BEGIN
  DELETE FROM sound_checks WHERE event_id = OLD.id;
END;
