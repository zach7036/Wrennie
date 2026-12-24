-- Alerts, as BirdNET-Pi's owners had them: a place that gets only the summary and the week's report
-- (no alerts about birds), and a bird told about only when it's news, whatever the place hears.

-- A bird's alerts gain "news" (only when it's news: new, back, rare or unusual), as BirdNET-Pi's
-- "rare only" was. "unusual" stays what it always was: the bird follows each place's own choice.
CREATE TABLE species_prefs_new (
  species_id INTEGER PRIMARY KEY REFERENCES species(id) ON DELETE CASCADE,
  favorite INTEGER NOT NULL DEFAULT 0,
  alerts TEXT NOT NULL DEFAULT 'unusual'
    CHECK (alerts IN ('unusual', 'news', 'every', 'first_of_day', 'first_ever', 'never')),
  alert_listed INTEGER NOT NULL DEFAULT 0,
  rule TEXT NOT NULL DEFAULT 'auto' CHECK (rule IN ('auto', 'always', 'never', 'only')),
  min_conf REAL CHECK (min_conf IS NULL OR (min_conf >= 0.05 AND min_conf <= 0.99)),
  updated_utc_ms INTEGER NOT NULL
);
INSERT INTO species_prefs_new (species_id, favorite, alerts, alert_listed, rule, min_conf, updated_utc_ms)
  SELECT species_id, favorite, alerts, alert_listed, rule, min_conf, updated_utc_ms FROM species_prefs;
DROP TABLE species_prefs;
ALTER TABLE species_prefs_new RENAME TO species_prefs;
CREATE INDEX species_prefs_rule ON species_prefs (rule) WHERE rule != 'auto';
CREATE INDEX species_prefs_listed ON species_prefs (alert_listed) WHERE alert_listed = 1;

-- A target's level gains "reports": no alerts about birds (a bird's own choice still counts), only
-- the summary and the report it asks for. The outbox is set aside and put back, as in 0011.
CREATE TABLE outbox_kept AS SELECT * FROM outbox;
CREATE TABLE notify_targets_new (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('webhook', 'apprise', 'mqtt', 'birdweather', 'push', 'monitor')),
  name TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  -- reports: no birds, only the summary and report; unusual: new, rare and returning birds;
  -- firsts: also each bird's first of the day; everything: every visit (a bird at most once in a
  -- while: the target's own gap)
  level TEXT NOT NULL DEFAULT 'unusual' CHECK (level IN ('reports', 'unusual', 'firsts', 'everything')),
  daily_summary INTEGER NOT NULL DEFAULT 0,
  weekly_report INTEGER NOT NULL DEFAULT 0,
  quiet_from TEXT,  -- 'HH:MM' in the station's time; alerts wait until quiet_to, then go together
  quiet_to TEXT,
  config TEXT NOT NULL DEFAULT '{}',  -- JSON: what isn't secret (an MQTT topic, the message's wording)
  failures INTEGER NOT NULL DEFAULT 0,  -- sends in a row that failed
  paused_until_utc_ms INTEGER,
  last_error TEXT,
  last_sent_utc_ms INTEGER,
  created_utc_ms INTEGER NOT NULL
);
-- (Quiet hours that start when they end were "none" in BirdNET-Pi, and are none here.)
INSERT INTO notify_targets_new SELECT id, kind, name, enabled, level, daily_summary, weekly_report,
  CASE WHEN quiet_from = quiet_to THEN NULL ELSE quiet_from END,
  CASE WHEN quiet_from = quiet_to THEN NULL ELSE quiet_to END,
  config, failures, paused_until_utc_ms, last_error, last_sent_utc_ms, created_utc_ms FROM notify_targets;
DROP TABLE notify_targets;
ALTER TABLE notify_targets_new RENAME TO notify_targets;
INSERT INTO outbox SELECT * FROM outbox_kept WHERE id NOT IN (SELECT id FROM outbox);
DROP TABLE outbox_kept;
