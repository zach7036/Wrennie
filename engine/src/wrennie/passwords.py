"""Which of the station's passwords still fit once a backup takes its place.

A backup carries passwords (``secrets.json``: cameras' and streams', where alerts go, Home
Assistant's token) only when it was asked to. Restored without them, it finds the ones the station
has now, and those are kept by a microphone's name or by the number of the place an alert goes to.
Every station counts those places from 1. With another station's backup, or an old one of its own,
the first place in the backup would be sent to with whatever password the first place has now: to
somebody else's phone.

So a password stays only when the very thing it was typed in for is in the backup too:

* a place alerts go to, when it is the same place: the same number and kind, made at the same
  moment, with the same mail server or broker;
* a camera's or a stream's, when it has the same name at the same address;
* the front page's camera and Home Assistant, when they have the same address;
* what is the station's own (its push keys, the key other apps listen with), when the backup is of
  this station: one of the people in it was made at the same moment as here.

Everything else is left out, and is asked for again. The backup made of what a restore replaces has
all of them, so going back brings them back.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .config import SecretStore, split_credentials
from .settings import DataDir

# What tells one account at a mail server or a broker from another. (The rest of what a place is
# sent to with is secret itself, and goes by the place.)
SAME_ACCOUNT = ("address", "host", "port", "username")


def whole(held: object) -> dict:
    """What can be used of what a passwords file holds: the parts of it that are as Wrennie writes them."""
    parts = {n: part for n, part in held.items() if isinstance(part, dict)} if isinstance(held, dict) else {}
    for name in ("sources", "targets"):  # (one for each microphone or camera, and for each place)
        if name in parts:
            parts[name] = {n: one for n, one in parts[name].items() if isinstance(one, dict)}
    return parts


def readable(file: Path) -> bool:
    """Whether a passwords file is whole. (One that isn't breaks every page that needs a password.)"""
    try:
        held = json.loads(file.read_text(encoding="utf-8"))
    except ValueError:
        return False
    return isinstance(held, dict) and whole(held) == held


def _read(database: Path, sql: str) -> list[tuple]:
    """Rows of a database that is left alone; none when it can't answer (an old one, say)."""
    if not database.is_file():
        return []
    try:
        con = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()
    except sqlite3.DatabaseError:
        return []


def _places(database: Path) -> dict[str, tuple]:
    out = {}
    for id_, kind, made, config in _read(
        database, "SELECT id, kind, created_utc_ms, config FROM notify_targets"
    ):
        try:
            held = json.loads(config or "{}")
        except ValueError:
            held = {}
        account = tuple(held.get(k) for k in SAME_ACCOUNT) if isinstance(held, dict) else ()
        out[str(id_)] = (kind, made, account)
    return out


def _people(database: Path) -> set[tuple]:
    return set(_read(database, "SELECT id, created_utc_ms FROM users"))


def _addresses(settings: dict) -> dict:
    """Where the station's settings point: each stream by its name, and the two single ones. (Settings
    that can't be right point nowhere: a restore is what mends them.)"""
    sources = settings.get("sources")
    streams = {
        str(src.get("name")): split_credentials(str(src.get("url") or ""))[0]
        for src in (sources if isinstance(sources, list) else [])
        if isinstance(src, dict) and src.get("kind") == "stream" and src.get("url")
    }
    front, assistant = (
        part if isinstance(part := settings.get(name), dict) else {}
        for name in ("front_page", "home_assistant")
    )
    return {
        "sources": streams,
        "camera": split_credentials(str(front.get("camera_url") or ""))[0],
        "home_assistant": str(assistant.get("url") or ""),
    }


def fitting(data: DataDir, database: Path, settings: Path) -> tuple[dict | None, dict]:
    """(the passwords the station has now, the ones of them to keep) when the station is about to
    become what ``database`` and ``settings`` hold. (Settings a backup doesn't have stay as they are.)
    The first is None when their file is damaged: none of them can be kept."""
    try:
        have = SecretStore(data.root).load()
    except ValueError:
        return None, {}
    if not isinstance(have, dict):
        return None, {}
    if not have:
        return {}, {}

    def read(path: Path) -> dict:
        try:
            held = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return held if isinstance(held, dict) else {}

    now = _addresses(read(data.settings_path))
    then = _addresses(read(settings)) if settings.exists() else now
    places, places_then = _places(data.db_path), _places(database)
    ours = bool(_people(data.db_path) & _people(database))
    keep: dict = {}
    for name, held in whole(have).items():
        if name == "targets":
            stay = {i: v for i, v in held.items() if i in places and places[i] == places_then.get(i)}
        elif name == "sources":
            stay = {
                n: v
                for n, v in held.items()
                if now["sources"].get(n) and now["sources"][n] == then["sources"].get(n)
            }
        elif name in ("camera", "home_assistant"):
            stay = held if now[name] and now[name] == then[name] else None
        else:
            stay = held if ours else None
        if stay:
            keep[name] = stay
    return have, keep
