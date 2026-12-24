-- Telling people about birds (wrennie/notify): where alerts go, and what is waiting to go there.

-- The first outbox was never used; this one knows its target, can't send the same thing twice,
-- is leased while it's being sent, and gives up after a day.
DROP TABLE IF EXISTS outbox;

-- Where alerts and uploads go. Secrets (tokens, passwords, service addresses) live in
-- secrets.json under "targets", never here.
CREATE TABLE notify_targets (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('webhook', 'apprise', 'mqtt', 'birdweather', 'push')),
  name TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  -- unusual: new, rare and returning birds; firsts: also each bird's first of the day;
  -- everything: every visit (a bird at most once in 30 minutes)
  level TEXT NOT NULL DEFAULT 'unusual' CHECK (level IN ('unusual', 'firsts', 'everything')),
  daily_summary INTEGER NOT NULL DEFAULT 0,
  weekly_report INTEGER NOT NULL DEFAULT 0,
  quiet_from TEXT,  -- 'HH:MM' in the station's time; alerts wait until quiet_to, then go together
  quiet_to TEXT,
  config TEXT NOT NULL DEFAULT '{}',  -- JSON: what isn't secret (a webhook's address, an MQTT topic)
  failures INTEGER NOT NULL DEFAULT 0,  -- sends in a row that failed
  paused_until_utc_ms INTEGER,
  last_error TEXT,
  last_sent_utc_ms INTEGER,
  created_utc_ms INTEGER NOT NULL
);

CREATE TABLE outbox (
  id INTEGER PRIMARY KEY,
  target_id INTEGER NOT NULL REFERENCES notify_targets(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,                -- news, summary, weekly, upload, test
  dedupe_key TEXT NOT NULL UNIQUE,   -- the same alert is queued once, however often it's asked for
  species_id INTEGER,
  event_id INTEGER,
  payload TEXT NOT NULL,             -- JSON
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'sending', 'sent', 'failed', 'expired', 'skipped')),
  attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt_utc_ms INTEGER NOT NULL,
  lease_until_utc_ms INTEGER,
  expires_utc_ms INTEGER NOT NULL,
  last_error TEXT,
  created_utc_ms INTEGER NOT NULL,
  sent_utc_ms INTEGER
);
CREATE INDEX outbox_due ON outbox (status, next_attempt_utc_ms);
CREATE INDEX outbox_target ON outbox (target_id, sent_utc_ms);

-- Browsers that asked for push notifications (the installable app).
CREATE TABLE push_subscriptions (
  id INTEGER PRIMARY KEY,
  user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
  endpoint TEXT NOT NULL UNIQUE,
  p256dh TEXT NOT NULL,
  auth TEXT NOT NULL,
  created_utc_ms INTEGER NOT NULL,
  last_used_utc_ms INTEGER,
  failures INTEGER NOT NULL DEFAULT 0
);
