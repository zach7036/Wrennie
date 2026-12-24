-- Each person's own choices for how the app looks and reads: theme, units, 12- or 24-hour clock,
-- how numbers are written, and so on (JSON; see settings.Preferences). Whatever someone hasn't
-- chosen follows the station's (settings.appearance), so this table only holds what differs.
CREATE TABLE user_prefs (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  prefs TEXT NOT NULL DEFAULT '{}',
  updated_utc_ms INTEGER NOT NULL
);
