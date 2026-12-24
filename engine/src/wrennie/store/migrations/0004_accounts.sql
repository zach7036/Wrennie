-- The people who use the station, and how they're signed in (wrennie/auth).

CREATE TABLE users (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,  -- what they sign in with
  display_name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('admin', 'member', 'viewer')),
  password_hash TEXT NOT NULL,
  created_utc_ms INTEGER NOT NULL,
  password_changed_utc_ms INTEGER NOT NULL,
  disabled INTEGER NOT NULL DEFAULT 0
);

-- Links that let anyone who has one look at the station without an account.
CREATE TABLE share_links (
  id INTEGER PRIMARY KEY,
  token_hash TEXT NOT NULL UNIQUE,  -- only the SHA-256 of the link's secret is kept
  label TEXT NOT NULL,
  can_listen INTEGER NOT NULL DEFAULT 0,  -- may its visitors hear the live microphone
  created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_utc_ms INTEGER NOT NULL,
  expires_utc_ms INTEGER,
  revoked_utc_ms INTEGER
);

-- A signed-in browser, or a share link's visitor. Only the SHA-256 of the cookie's token is kept.
CREATE TABLE sessions (
  id INTEGER PRIMARY KEY,
  token_hash TEXT NOT NULL UNIQUE,
  user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
  share_link_id INTEGER REFERENCES share_links(id) ON DELETE CASCADE,
  csrf TEXT NOT NULL,
  created_utc_ms INTEGER NOT NULL,
  last_used_utc_ms INTEGER NOT NULL,
  expires_utc_ms INTEGER NOT NULL,
  label TEXT NOT NULL DEFAULT '',  -- the browser, for "where you're signed in"
  CHECK ((user_id IS NULL) != (share_link_id IS NULL))
);
CREATE INDEX sessions_user ON sessions (user_id);
CREATE INDEX sessions_share_link ON sessions (share_link_id);

-- Tokens for other programs (Home Assistant, scripts). Only the SHA-256 is kept.
CREATE TABLE api_tokens (
  id INTEGER PRIMARY KEY,
  token_hash TEXT NOT NULL UNIQUE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  label TEXT NOT NULL,
  scope TEXT NOT NULL CHECK (scope IN ('read', 'write')),
  created_utc_ms INTEGER NOT NULL,
  last_used_utc_ms INTEGER,
  revoked_utc_ms INTEGER
);
CREATE INDEX api_tokens_user ON api_tokens (user_id);

-- What happened, for the station's admins: sign-ins, people, links, tokens and settings.
CREATE TABLE audit_log (
  id INTEGER PRIMARY KEY,
  at_utc_ms INTEGER NOT NULL,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  action TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '{}',
  address TEXT
);
CREATE INDEX audit_log_time ON audit_log (at_utc_ms);
