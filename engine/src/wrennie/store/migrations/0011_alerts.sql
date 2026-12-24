-- Alerts: which birds anyone is told about, an uptime monitor, and weather from the station's own
-- sensors.

-- A bird's alerts gain "first_ever" (tell me only the first time it is ever heard), and a bird can
-- be on the list of birds to hear about, for stations that hear about only some.
CREATE TABLE species_prefs_new (
  species_id INTEGER PRIMARY KEY REFERENCES species(id) ON DELETE CASCADE,
  favorite INTEGER NOT NULL DEFAULT 0,
  alerts TEXT NOT NULL DEFAULT 'unusual'
    CHECK (alerts IN ('unusual', 'every', 'first_of_day', 'first_ever', 'never')),
  alert_listed INTEGER NOT NULL DEFAULT 0,
  rule TEXT NOT NULL DEFAULT 'auto' CHECK (rule IN ('auto', 'always', 'never', 'only')),
  min_conf REAL CHECK (min_conf IS NULL OR (min_conf >= 0.05 AND min_conf <= 0.99)),
  updated_utc_ms INTEGER NOT NULL
);
INSERT INTO species_prefs_new (species_id, favorite, alerts, alert_listed, rule, min_conf, updated_utc_ms)
  SELECT species_id, favorite, alerts, 0, rule, min_conf, updated_utc_ms FROM species_prefs;
DROP TABLE species_prefs;
ALTER TABLE species_prefs_new RENAME TO species_prefs;
CREATE INDEX species_prefs_rule ON species_prefs (rule) WHERE rule != 'auto';
CREATE INDEX species_prefs_listed ON species_prefs (alert_listed) WHERE alert_listed = 1;

-- A new kind of target: "monitor", an address pinged every few minutes while the station is
-- listening well (Uptime Kuma, healthchecks.io), so its silence says the station has stopped.
-- The outbox refers to targets and would be emptied along with the old table, so it is set aside
-- and put back: what was sent, what is waiting, and the keys that stop an alert going twice.
CREATE TABLE outbox_kept AS SELECT * FROM outbox;
CREATE TABLE notify_targets_new (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('webhook', 'apprise', 'mqtt', 'birdweather', 'push', 'monitor')),
  name TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  -- unusual: new, rare and returning birds; firsts: also each bird's first of the day;
  -- everything: every visit (a bird at most once in a while: the target's own gap)
  level TEXT NOT NULL DEFAULT 'unusual' CHECK (level IN ('unusual', 'firsts', 'everything')),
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
INSERT INTO notify_targets_new SELECT id, kind, name, enabled, level, daily_summary, weekly_report, quiet_from,
  quiet_to, config, failures, paused_until_utc_ms, last_error, last_sent_utc_ms, created_utc_ms FROM notify_targets;
DROP TABLE notify_targets;
ALTER TABLE notify_targets_new RENAME TO notify_targets;
INSERT INTO outbox SELECT * FROM outbox_kept WHERE id NOT IN (SELECT id FROM outbox);
DROP TABLE outbox_kept;

-- Weather can come from the station's own sensors (through Home Assistant) as well as from
-- Open-Meteo. What its own sensors gave in an hour stays, whatever Open-Meteo says later:
-- `own` lists those fields with the readings each has had ('sky=6,temp=6,wind=2'), and `own_n`
-- counts the hour's readings.
ALTER TABLE weather_hourly ADD COLUMN own TEXT NOT NULL DEFAULT '';
ALTER TABLE weather_hourly ADD COLUMN own_n INTEGER NOT NULL DEFAULT 0;
