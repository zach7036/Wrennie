"""Accounts, sessions, API tokens and share links, kept in the station's database.

Secrets (session cookies, API tokens, share links) are 32 random bytes; only their SHA-256 is
stored, so a copy of the database can't be used to sign in. Sessions last 30 days from their last
use.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from dataclasses import dataclass

from .passwords import burn_time, check_policy, hash_password, verify_password

ROLES = ("admin", "member", "viewer")
LEVELS = {"public": 0, "guest": 1, "viewer": 2, "member": 3, "admin": 4}
SESSION_MS = 30 * 86_400_000
EXTEND_AFTER_MS = 86_400_000  # a session in use is extended at most once a day
# Kept with a person's own choices, under a name of the app's own: the version of Wrennie they
# were last told the news of.
TOLD_OF = "_told_of"
SCORE_TIP = "_score_tip"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_secret(prefix: str) -> tuple[str, str]:
    """A fresh secret with a recognisable prefix, and its hash."""
    token = f"{prefix}_{secrets.token_urlsafe(32)}"
    return token, token_hash(token)


@dataclass(frozen=True)
class Identity:
    """Who is asking: someone signed in, a share link's visitor, a program with a token, or nobody."""

    kind: str  # "anonymous", "user", "guest" or "token"
    level: int
    user_id: int | None = None
    name: str | None = None
    display_name: str | None = None
    role: str | None = None
    session_id: int | None = None
    csrf: str | None = None
    share_link_id: int | None = None
    can_listen: bool = False
    via_cookie: bool = False
    read_only: bool = (
        False  # a program's token made for reading: it changes nothing, its owner's things included
    )
    expires_utc_ms: int | None = None
    last_used_utc_ms: int | None = None

    def at_least(self, level: str) -> bool:
        return self.level >= LEVELS[level]

    def public(self) -> dict:
        """What the app may know about itself (never the token)."""
        if self.kind == "anonymous":
            return {"kind": "anonymous", "role": None, "level": "public"}
        level = next(name for name, value in LEVELS.items() if value == self.level)
        out = {"kind": self.kind, "role": self.role, "level": level, "can_listen": self.can_listen}
        if self.user_id is not None:
            out["user"] = {"id": self.user_id, "name": self.name, "display_name": self.display_name}
        return out


ANONYMOUS = Identity("anonymous", LEVELS["public"])


class AuthStore:
    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con

    # -- people ---------------------------------------------------------------------------

    def has_users(self) -> bool:
        return self.con.execute("SELECT EXISTS (SELECT 1 FROM users)").fetchone()[0] == 1

    def add_user(self, name: str, password: str, *, role: str, display_name: str | None, now_ms: int) -> int:
        name = name.strip()
        if not name or len(name) > 60:
            raise ValueError("Names must be 1 to 60 characters long.")
        if role not in ROLES:
            raise ValueError(f"The role is one of {', '.join(ROLES)}.")
        check_policy(password, name)
        try:
            cur = self.con.execute(
                "INSERT INTO users (name, display_name, role, password_hash, created_utc_ms, password_changed_utc_ms) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (name, (display_name or name).strip()[:60], role, hash_password(password), now_ms, now_ms),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Someone already signs in as {name}.") from exc
        return int(cur.lastrowid)

    def users(self) -> list[dict]:
        return [
            dict(r)
            for r in self.con.execute(
                "SELECT id, name, display_name, role, disabled, created_utc_ms, password_changed_utc_ms FROM users "
                "ORDER BY created_utc_ms"
            )
        ]

    def user(self, user_id: int) -> dict | None:
        row = self.con.execute(
            "SELECT id, name, display_name, role, disabled FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        return dict(row) if row else None

    def admins(self) -> int:
        return self.con.execute(
            "SELECT count(*) FROM users WHERE role = 'admin' AND disabled = 0"
        ).fetchone()[0]

    def check_password(self, name: str, password: str) -> dict | None:
        """The account, when the name and password match an account that's allowed in."""
        row = self.con.execute(
            "SELECT id, name, display_name, role, password_hash, disabled FROM users WHERE name = ?",
            (name.strip(),),
        ).fetchone()
        if row is None:
            burn_time(password)
            return None
        ok, stale = verify_password(password, row["password_hash"])
        if not ok or row["disabled"]:
            return None
        if stale:
            self.con.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), row["id"])
            )
        return {k: row[k] for k in ("id", "name", "display_name", "role")}

    def set_password(self, user_id: int, password: str, *, now_ms: int) -> None:
        user = self.user(user_id)
        if user is None:
            raise KeyError(user_id)
        check_policy(password, user["name"])
        self.con.execute(
            "UPDATE users SET password_hash = ?, password_changed_utc_ms = ? WHERE id = ?",
            (hash_password(password), now_ms, user_id),
        )

    def update_user(
        self,
        user_id: int,
        *,
        role: str | None = None,
        display_name: str | None = None,
        disabled: bool | None = None,
    ) -> None:
        user = self.user(user_id)
        if user is None:
            raise KeyError(user_id)
        if role is not None and role not in ROLES:
            raise ValueError(f"The role is one of {', '.join(ROLES)}.")
        losing_admin = (
            user["role"] == "admin"
            and not user["disabled"]
            and ((role is not None and role != "admin") or disabled)
        )
        if losing_admin and self.admins() <= 1:
            raise ValueError("The station needs at least one admin.")
        if role is not None:
            self.con.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
        if display_name is not None:
            self.con.execute(
                "UPDATE users SET display_name = ? WHERE id = ?", (display_name.strip()[:60], user_id)
            )
        if disabled is not None:
            self.con.execute("UPDATE users SET disabled = ? WHERE id = ?", (int(disabled), user_id))
            if disabled:
                self.end_sessions(user_id)

    def remove_user(self, user_id: int) -> None:
        user = self.user(user_id)
        if user is None:
            raise KeyError(user_id)
        if user["role"] == "admin" and not user["disabled"] and self.admins() <= 1:
            raise ValueError("The station needs at least one admin.")
        self.con.execute("DELETE FROM users WHERE id = ?", (user_id,))

    def prefs(self, user_id: int) -> dict:
        """What this person has chosen for themselves (see ``settings.Preferences``)."""
        row = self.con.execute("SELECT prefs FROM user_prefs WHERE user_id = ?", (user_id,)).fetchone()
        try:
            return json.loads(row[0]) if row else {}
        except ValueError:
            return {}

    def set_prefs(self, user_id: int, prefs: dict, *, now_ms: int) -> None:
        # (What the app itself keeps for this person, under names that start with "_", stays.)
        kept = {key: value for key, value in self.prefs(user_id).items() if key.startswith("_")}
        self._store_prefs(user_id, {**prefs, **kept}, now_ms)

    def _store_prefs(self, user_id: int, prefs: dict, now_ms: int) -> None:
        self.con.execute(
            "INSERT INTO user_prefs (user_id, prefs, updated_utc_ms) VALUES (?, ?, ?) "
            "ON CONFLICT (user_id) DO UPDATE SET prefs = excluded.prefs, updated_utc_ms = excluded.updated_utc_ms",
            (user_id, json.dumps(prefs, sort_keys=True), now_ms),
        )

    def first_user(self) -> int | None:
        """The account the station was set up with (the oldest it still has)."""
        row = self.con.execute("SELECT id FROM users ORDER BY created_utc_ms, id LIMIT 1").fetchone()
        return row[0] if row else None

    def told_of(self, user_id: int) -> str | None:
        """The version of Wrennie this person was last told the news of (see ``whatsnew``)."""
        version = self.prefs(user_id).get(TOLD_OF)
        return version if isinstance(version, str) and version else None

    def set_told_of(self, user_id: int, version: str, *, now_ms: int) -> None:
        self._store_prefs(user_id, {**self.prefs(user_id), TOLD_OF: version}, now_ms)

    def score_tip(self, user_id: int) -> dict:
        """When this person was given the tip about a bird's own score, and the birds it named
        (see ``scoretip``). Empty: not yet."""
        told = self.prefs(user_id).get(SCORE_TIP)
        return told if isinstance(told, dict) and isinstance(told.get("at"), int) else {}

    def set_score_tip(self, user_id: int, told: dict, *, now_ms: int) -> None:
        self._store_prefs(user_id, {**self.prefs(user_id), SCORE_TIP: told}, now_ms)

    # -- sessions -----------------------------------------------------------------------------

    def start_session(
        self, *, now_ms: int, user_id: int | None = None, share_link_id: int | None = None, label: str = ""
    ) -> str:
        """A new session; returns the token for the cookie (the only time it's seen)."""
        token, hashed = new_secret("cs")
        self.con.execute(
            "INSERT INTO sessions (token_hash, user_id, share_link_id, csrf, created_utc_ms, last_used_utc_ms, "
            "expires_utc_ms, label) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                hashed,
                user_id,
                share_link_id,
                secrets.token_urlsafe(24),
                now_ms,
                now_ms,
                now_ms + SESSION_MS,
                label[:120],
            ),
        )
        return token

    def session_identity(self, token: str, now_ms: int) -> Identity | None:
        row = self.con.execute(
            """SELECT s.id, s.csrf, s.expires_utc_ms, s.last_used_utc_ms, s.user_id, s.share_link_id,
                      u.name, u.display_name, u.role, u.disabled,
                      l.can_listen, l.expires_utc_ms AS link_expires, l.revoked_utc_ms AS link_revoked
               FROM sessions s
               LEFT JOIN users u ON u.id = s.user_id
               LEFT JOIN share_links l ON l.id = s.share_link_id
               WHERE s.token_hash = ?""",
            (token_hash(token),),
        ).fetchone()
        if row is None or row["expires_utc_ms"] <= now_ms:
            return None
        common = {
            "session_id": row["id"],
            "csrf": row["csrf"],
            "via_cookie": True,
            "expires_utc_ms": row["expires_utc_ms"],
            "last_used_utc_ms": row["last_used_utc_ms"],
        }
        if row["user_id"] is not None:
            if row["disabled"]:
                return None
            return Identity(
                "user",
                LEVELS[row["role"]],
                user_id=row["user_id"],
                name=row["name"],
                display_name=row["display_name"],
                role=row["role"],
                can_listen=True,
                **common,
            )
        if row["link_revoked"] or (row["link_expires"] and row["link_expires"] <= now_ms):
            return None
        return Identity(
            "guest",
            LEVELS["guest"],
            share_link_id=row["share_link_id"],
            can_listen=bool(row["can_listen"]),
            **common,
        )

    def extend_session(self, session_id: int, now_ms: int) -> None:
        self.con.execute(
            "UPDATE sessions SET last_used_utc_ms = ?, expires_utc_ms = ? WHERE id = ?",
            (now_ms, now_ms + SESSION_MS, session_id),
        )

    def end_session(self, session_id: int) -> None:
        self.con.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    def end_sessions(self, user_id: int, *, keep: int | None = None) -> None:
        self.con.execute("DELETE FROM sessions WHERE user_id = ? AND id IS NOT ?", (user_id, keep))

    def sessions(self, user_id: int) -> list[dict]:
        return [
            dict(r)
            for r in self.con.execute(
                "SELECT id, label, created_utc_ms, last_used_utc_ms FROM sessions WHERE user_id = ? "
                "ORDER BY last_used_utc_ms DESC",
                (user_id,),
            )
        ]

    def prune(self, now_ms: int) -> int:
        return self.con.execute("DELETE FROM sessions WHERE expires_utc_ms <= ?", (now_ms,)).rowcount

    # -- API tokens -----------------------------------------------------------------------------

    def add_token(self, user_id: int, label: str, scope: str, *, now_ms: int) -> tuple[int, str]:
        if scope not in ("read", "write"):
            raise ValueError("A token can read, or read and write.")
        token, hashed = new_secret("wrennie_pat")
        cur = self.con.execute(
            "INSERT INTO api_tokens (token_hash, user_id, label, scope, created_utc_ms) VALUES (?, ?, ?, ?, ?)",
            (hashed, user_id, label.strip()[:60] or "Token", scope, now_ms),
        )
        return int(cur.lastrowid), token

    def token_identity(self, token: str, now_ms: int) -> Identity | None:
        row = self.con.execute(
            """SELECT t.id, t.scope, t.last_used_utc_ms, u.id AS user_id, u.name, u.display_name, u.role, u.disabled
               FROM api_tokens t JOIN users u ON u.id = t.user_id
               WHERE t.token_hash = ? AND t.revoked_utc_ms IS NULL""",
            (token_hash(token),),
        ).fetchone()
        if row is None or row["disabled"]:
            return None
        if not row["last_used_utc_ms"] or now_ms - row["last_used_utc_ms"] > 60_000:
            self.con.execute("UPDATE api_tokens SET last_used_utc_ms = ? WHERE id = ?", (now_ms, row["id"]))
        level = LEVELS[row["role"]] if row["scope"] == "write" else min(LEVELS[row["role"]], LEVELS["viewer"])
        return Identity(
            "token",
            level,
            user_id=row["user_id"],
            name=row["name"],
            display_name=row["display_name"],
            role=row["role"],
            can_listen=True,
            read_only=row["scope"] != "write",
        )

    def tokens(self) -> list[dict]:
        return [
            dict(r)
            for r in self.con.execute(
                "SELECT t.id, t.label, t.scope, t.created_utc_ms, t.last_used_utc_ms, u.name AS user FROM api_tokens t "
                "JOIN users u ON u.id = t.user_id WHERE t.revoked_utc_ms IS NULL ORDER BY t.created_utc_ms"
            )
        ]

    def revoke_token(self, token_id: int, *, now_ms: int) -> bool:
        return (
            self.con.execute(
                "UPDATE api_tokens SET revoked_utc_ms = ? WHERE id = ? AND revoked_utc_ms IS NULL",
                (now_ms, token_id),
            ).rowcount
            == 1
        )

    # -- share links ------------------------------------------------------------------------------

    def add_share_link(
        self, label: str, *, can_listen: bool, created_by: int | None, now_ms: int, expires_utc_ms: int | None
    ) -> tuple[int, str]:
        secret = secrets.token_urlsafe(24)
        cur = self.con.execute(
            "INSERT INTO share_links (token_hash, label, can_listen, created_by, created_utc_ms, expires_utc_ms) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                token_hash(secret),
                label.strip()[:60] or "Shared link",
                int(can_listen),
                created_by,
                now_ms,
                expires_utc_ms,
            ),
        )
        return int(cur.lastrowid), secret

    def share_link_for(self, secret: str, now_ms: int) -> dict | None:
        row = self.con.execute(
            "SELECT id, label, can_listen FROM share_links WHERE token_hash = ? AND revoked_utc_ms IS NULL "
            "AND (expires_utc_ms IS NULL OR expires_utc_ms > ?)",
            (token_hash(secret), now_ms),
        ).fetchone()
        return dict(row) if row else None

    def share_links(self) -> list[dict]:
        return [
            dict(r)
            for r in self.con.execute(
                "SELECT l.id, l.label, l.can_listen, l.created_utc_ms, l.expires_utc_ms, u.display_name AS created_by, "
                "(SELECT max(s.last_used_utc_ms) FROM sessions s WHERE s.share_link_id = l.id) AS last_used_utc_ms "
                "FROM share_links l LEFT JOIN users u ON u.id = l.created_by WHERE l.revoked_utc_ms IS NULL "
                "ORDER BY l.created_utc_ms"
            )
        ]

    def revoke_share_link(self, link_id: int, *, now_ms: int) -> bool:
        done = self.con.execute(
            "UPDATE share_links SET revoked_utc_ms = ? WHERE id = ? AND revoked_utc_ms IS NULL",
            (now_ms, link_id),
        ).rowcount
        self.con.execute("DELETE FROM sessions WHERE share_link_id = ?", (link_id,))
        return done == 1

    # -- the audit log ------------------------------------------------------------------------------

    def audit(
        self, action: str, *, now_ms: int, user_id: int | None = None, address: str | None = None, **detail
    ) -> None:
        self.con.execute(
            "INSERT INTO audit_log (at_utc_ms, user_id, action, detail, address) VALUES (?, ?, ?, ?, ?)",
            (now_ms, user_id, action, json.dumps(detail, ensure_ascii=False), address),
        )

    def audit_log(self, limit: int = 100) -> list[dict]:
        rows = self.con.execute(
            "SELECT a.id, a.at_utc_ms, a.action, a.detail, a.address, u.display_name AS who FROM audit_log a "
            "LEFT JOIN users u ON u.id = a.user_id ORDER BY a.at_utc_ms DESC, a.id DESC LIMIT ?",
            (limit,),
        )
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]
