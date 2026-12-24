-- The sound check listens with BirdNET alone (wrennie/soundcheck.py): what its second listener,
-- Perch 2, had measured in one trial version goes, as its files do (models/install.py: RETIRED).
ALTER TABLE sound_checks DROP COLUMN perch_bird;
ALTER TABLE sound_checks DROP COLUMN perch_other;
ALTER TABLE sound_checks DROP COLUMN perch_filed;
ALTER TABLE sound_checks DROP COLUMN perch_top;
ALTER TABLE sound_checks DROP COLUMN perch_utc_ms;
