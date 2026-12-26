-- Alerts: two new kinds of place, "phone" (through the ntfy app) and "email" (from someone's own
-- account). The outbox is set aside and put back while the table is made again, as in 0011.
CREATE TABLE outbox_kept AS SELECT * FROM outbox;
CREATE TABLE notify_targets_new (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL
    CHECK (kind IN ('phone', 'email', 'push', 'apprise', 'mqtt', 'webhook', 'birdweather', 'monitor')),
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
  created_utc_ms INTEGER NOT NULL,
  failing_since_utc_ms INTEGER  -- the first of the failures in a row
);
INSERT INTO notify_targets_new (id, kind, name, enabled, level, daily_summary, weekly_report, quiet_from, quiet_to,
    config, failures, paused_until_utc_ms, last_error, last_sent_utc_ms, created_utc_ms, failing_since_utc_ms)
  SELECT id, kind, CASE WHEN kind = 'push' AND name = 'Browsers and phones' THEN 'Pop-ups' ELSE name END,
    enabled, level, daily_summary, weekly_report, quiet_from, quiet_to, config, failures, paused_until_utc_ms,
    last_error, last_sent_utc_ms, created_utc_ms, failing_since_utc_ms FROM notify_targets;
DROP TABLE notify_targets;
ALTER TABLE notify_targets_new RENAME TO notify_targets;
INSERT INTO outbox SELECT * FROM outbox_kept WHERE id NOT IN (SELECT id FROM outbox);
DROP TABLE outbox_kept;
