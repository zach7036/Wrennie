-- A few words about each bird, from the opening of its Wikipedia article (wrennie/about.py): the
-- words as they were written, and where they are from, so the page that shows them can credit them.

CREATE TABLE about (
  species_id INTEGER PRIMARY KEY REFERENCES species(id) ON DELETE CASCADE,
  -- ok: the words are here; none: no article about the bird was found; failed: asking went wrong
  -- (tried again later)
  status TEXT NOT NULL CHECK (status IN ('ok', 'none', 'failed')),
  text TEXT,                             -- a sentence or two, uncut inside a sentence
  title TEXT,                            -- the article's title
  source_url TEXT,                       -- the article, for the credit
  attempts INTEGER NOT NULL DEFAULT 0,
  checked_utc_ms INTEGER,                -- when it was last looked up
  next_utc_ms INTEGER,                   -- when to try again (after a failure, or with no article)
  error TEXT
);
