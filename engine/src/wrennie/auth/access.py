"""Access that was taken away stays taken away when an older backup is restored.

A backup holds the station's people, share links and keys as they were when it was made. Restored
as it is, it would let someone back in who has been removed since, open a share link that was turned
off, and sign in a phone that was signed out because it was lost. So whatever the station has taken
away since is taken out of the backup's database before that takes the station's place:

* people who were removed (with their keys and phones), and people whose account is turned off;
* share links and keys that were revoked;
* browsers that were signed out.

Only for a backup of this very station: with another station's (or on a new memory card) everyone in
the backup comes back, as they should. What is noted here is carried into the restored database too
(``GONE``), so that restoring one older backup after another brings nobody back either.
"""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

GONE = "access.taken_away"  # (in ``meta``) what was taken away that a restored database says nothing of

log = logging.getLogger("wrennie.backup")

Person = tuple[int, int]  # a person's number, and when they were added (a number can be used again)


@dataclass
class Access:
    """Who and what has access to a station, and what no longer has."""

    first: tuple | None = None  # the first thing that was ever noted there: no two stations share one
    people: dict[Person, sqlite3.Row] = field(default_factory=dict)
    removed: dict[int, int] = field(default_factory=dict)  # a person's number, and when they were removed
    links: set[str] = field(default_factory=set)  # revoked
    tokens: set[str] = field(default_factory=set)  # revoked
    sessions: set[str] = field(default_factory=set)  # signed in

    def admins(self) -> list[Person]:
        return [p for p, row in self.people.items() if row["role"] == "admin" and not row["disabled"]]


def _read(con: sqlite3.Connection) -> Access:
    con.row_factory = sqlite3.Row
    out = Access()
    first = con.execute("SELECT id, at_utc_ms, action FROM audit_log ORDER BY id LIMIT 1").fetchone()
    out.first = tuple(first) if first else None
    for row in con.execute("SELECT * FROM users"):
        out.people[(row["id"], row["created_utc_ms"])] = row
    for at, said in con.execute("SELECT at_utc_ms, detail FROM audit_log WHERE action = 'person_removed'"):
        with contextlib.suppress(ValueError, TypeError, AttributeError):
            number = int(json.loads(said).get("person"))
            out.removed[number] = max(at, out.removed.get(number, 0))
    out.links = {
        r[0] for r in con.execute("SELECT token_hash FROM share_links WHERE revoked_utc_ms IS NOT NULL")
    }
    out.tokens = {
        r[0] for r in con.execute("SELECT token_hash FROM api_tokens WHERE revoked_utc_ms IS NOT NULL")
    }
    out.sessions = {r[0] for r in con.execute("SELECT token_hash FROM sessions")}
    noted = con.execute("SELECT value FROM meta WHERE key = ?", (GONE,)).fetchone()
    with contextlib.suppress(ValueError, TypeError, AttributeError, KeyError):
        before = json.loads(noted[0]) if noted else {}
        for number, at in before.get("people", []):
            out.removed[number] = max(at, out.removed.get(number, 0))
        out.links |= set(before.get("links", []))
        out.tokens |= set(before.get("tokens", []))
    return out


def keep_taken_away(now: Path, restored: Path) -> dict[str, int] | None:
    """Take out of the database ``restored``, which is about to take the place of ``now``, whatever
    access was taken away since it was made. Returns how much of each. None where there is nothing to
    go by: another station's backup, or a database that can't be read. (That never stops a restore,
    which may be what mends the station.)"""
    if not now.is_file() or not restored.is_file():
        return None
    try:
        with contextlib.closing(sqlite3.connect(f"{now.resolve().as_uri()}?mode=ro", uri=True)) as con:
            here = _read(con)
        with contextlib.closing(sqlite3.connect(restored, isolation_level=None)) as con:
            con.execute("PRAGMA foreign_keys=ON")
            con.execute("BEGIN IMMEDIATE")
            done = _apply(con, here)
            con.execute("ROLLBACK" if done is None else "COMMIT")
    except (sqlite3.Error, OSError) as exc:
        log.warning("whose access was taken away since the backup couldn't be told: %s", exc)
        return None
    if done and any(done.values()):
        log.info("access that was taken away since the backup stays taken away: %s", done)
    return done


def _apply(con: sqlite3.Connection, here: Access) -> dict[str, int] | None:
    there = _read(con)
    same = here.people.keys() & there.people.keys() or (here.first is not None and here.first == there.first)
    if not same:
        return None
    gone = [p for p in there.people if p not in here.people and here.removed.get(p[0], 0) > p[1]]
    off = [
        p
        for p, row in there.people.items()
        if p in here.people and here.people[p]["disabled"] and not row["disabled"]
    ]
    # Where nobody the backup knows as an admin is one any more, whoever is one now has to be able to
    # sign in after it.
    none_left = there.admins() and not set(there.admins()) - {*gone, *off}
    if none_left and not _bring(con, here, there, gone):
        log.warning("the backup's admins were removed since, and are kept: there would be none")
        return None
    con.executemany("DELETE FROM users WHERE id = ?", [(p[0],) for p in gone])
    con.executemany("UPDATE users SET disabled = 1 WHERE id = ?", [(p[0],) for p in off])
    done = {"people": len(gone), "turned_off": len(off)}
    for table, revoked in (("share_links", here.links), ("api_tokens", here.tokens)):
        done[table] = 0
        for hashed in revoked:
            done[table] += con.execute(
                f"UPDATE {table} SET revoked_utc_ms = strftime('%s', 'now') * 1000 "
                "WHERE token_hash = ? AND revoked_utc_ms IS NULL",
                (hashed,),
            ).rowcount
    con.execute(
        "DELETE FROM sessions WHERE share_link_id IN (SELECT id FROM share_links WHERE revoked_utc_ms IS NOT NULL)"
    )
    con.executemany(
        "DELETE FROM sessions WHERE token_hash = ?", [(s,) for s in there.sessions - here.sessions]
    )
    removed = {
        n: max(here.removed.get(n, 0), there.removed.get(n, 0)) for n in {*here.removed, *there.removed}
    }
    noted = {
        "people": sorted(removed.items()),
        "links": sorted(here.links | there.links),
        "tokens": sorted(here.tokens | there.tokens),
    }
    con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (GONE, json.dumps(noted)))
    return done


def _bring(con: sqlite3.Connection, here: Access, there: Access, gone: list[Person]) -> bool:
    """Make the station's present admins admins in the restored database. Whether there is one then."""
    con.executemany("DELETE FROM users WHERE id = ?", [(p[0],) for p in gone])
    brought = 0
    for person in here.admins():
        row = here.people[person]
        if person in there.people:
            con.execute("UPDATE users SET role = 'admin', disabled = 0 WHERE id = ?", (person[0],))
            brought += 1
            continue
        taken = con.execute("SELECT 1 FROM users WHERE id = ?", (person[0],)).fetchone()
        try:
            con.execute(
                "INSERT INTO users (id, name, display_name, role, password_hash, created_utc_ms, "
                "password_changed_utc_ms) VALUES (?, ?, ?, 'admin', ?, ?, ?)",
                (
                    None if taken else person[0],
                    row["name"],
                    row["display_name"],
                    row["password_hash"],
                    row["created_utc_ms"],
                    row["password_changed_utc_ms"],
                ),
            )
            brought += 1
        except sqlite3.IntegrityError:  # (someone else signs in by that name there)
            continue
    return brought > 0
