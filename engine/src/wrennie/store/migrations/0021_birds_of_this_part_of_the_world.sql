-- The birds BirdNET's location model expects somewhere within reach of the station in some week of
-- the year (wrennie/likely.py: NEAR_KM around it, its own place included). A bird the model knows
-- that is not among them belongs to another part of the world, and the station doesn't listen for
-- it. Filled when the station next works out its numbers; until then no bird is left unheard.
CREATE TABLE near_species (sci_name TEXT PRIMARY KEY) WITHOUT ROWID;
