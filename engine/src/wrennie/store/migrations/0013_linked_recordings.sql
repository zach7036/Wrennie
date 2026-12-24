-- Recordings that play from a BirdNET-Pi's own folder (linked where they lie when its history is
-- brought in beside it) are few or none at most stations. Counting them, and walking them to keep
-- copies, reads this small index instead of every recording the station has.
CREATE INDEX clips_linked ON clips (id, bytes) WHERE external = 1;
