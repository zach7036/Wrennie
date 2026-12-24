"""A few words about each bird, from the opening of its Wikipedia article, with their credit.

For each bird the station knows (heard here or not: see ``photos``), Wrennie asks the English
Wikipedia for the first sentences of
the bird's article (by scientific name, then by common name) and keeps them with the article's
title and address, so the page that shows them can say where they are from. Wikipedia's text is
licensed CC BY-SA 4.0: it is shown as it was written, cut only at the end of a sentence, credited
and linked, and never reworded. A page that only lists the things of that name (a disambiguation
page) is not about the bird and is passed over.

This runs with the photos job, and only while the station's ``photos`` setting is on: the same
switch that lets the station ask Wikipedia for pictures.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

from .photos import FOLLOW_ON_MS, WIKIPEDIA, Opener, _get_json  # (asked the way photos are)
from .settings import DataDir

log = logging.getLogger("wrennie.about")

SOURCE = "Wikipedia"
LICENSE = "CC BY-SA 4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
MAX_CHARS = 340  # two sentences when they fit in this; otherwise the first alone
LONGEST = 460  # a single sentence longer than this isn't "a few words": nothing is kept
PER_RUN = 12  # birds looked at each time the job runs
PAUSE_S = 1.0  # between birds, to be gentle with Wikipedia
REFRESH_MS = 180 * 86_400_000  # articles are rewritten: look again this often
NONE_RETRY_MS = 60 * 86_400_000  # a bird with no article yet is looked for again
RETRY_MS = (3_600_000, 6 * 3_600_000, 86_400_000, 7 * 86_400_000)  # after failures


@dataclass
class About:
    text: str
    title: str  # the article's title
    source_url: str  # the article


def _sentences(opener: Opener, title: str, count: int) -> dict | None:
    """The article ``title`` leads to (following redirects), with its first ``count`` sentences."""
    data = _get_json(
        opener,
        WIKIPEDIA,
        {
            "action": "query",
            "prop": "extracts|info|pageprops",
            "exintro": 1,
            "explaintext": 1,
            "exsentences": count,
            "inprop": "url",
            "ppprop": "disambiguation",
            "redirects": 1,
            "titles": title,
        },
    )
    for page in data.get("query", {}).get("pages", []):
        if page.get("missing") or "disambiguation" in page.get("pageprops", {}):
            return None
        return page
    return None


def _tidy(text: str | None) -> str:
    """One line of plain text: Wikipedia's words, with only the spacing put right (taking the
    markup out of an article can leave a gap inside a bracket or before a comma)."""
    line = re.sub(r"\s+", " ", text or "").strip()
    return re.sub(r"\s+([,;:.)])", r"\1", re.sub(r"\(\s+", "(", line))


def opening(opener: Opener, title: str) -> About | None:
    """A sentence or two from the start of the article ``title``, or None when there is no such
    article, it is a list of things by that name, or its first sentence runs on too long to be
    "a few words"."""
    page = _sentences(opener, title, 2)
    if page is None:
        return None
    text = _tidy(page.get("extract"))
    if len(text) > MAX_CHARS:
        # Two sentences are too much here: the first alone, as it was written (never cut inside).
        first = _sentences(opener, title, 1)
        text = _tidy(first.get("extract")) if first else ""
    if not text or len(text) > LONGEST or not page.get("fullurl", "").startswith("https://"):
        return None
    return About(text=text, title=page.get("title") or title, source_url=page["fullurl"])


def fetch(
    con: sqlite3.Connection,
    species_id: int,
    *,
    opener: Opener = urllib.request.urlopen,
    now_ms: int | None = None,
) -> str:
    """Find and keep a few words about one bird. Returns 'ok' or 'none'; raises (a network error)
    when Wikipedia can't be asked."""
    now = now_ms if now_ms is not None else round(time.time() * 1000)
    row = con.execute("SELECT sci_name, common_name FROM species WHERE id = ?", (species_id,)).fetchone()
    if row is None:
        raise LookupError("no such bird")
    found = None
    for title in dict.fromkeys(name for name in row if name):  # the scientific name first
        found = opening(opener, title)
        if found:
            break
    if found is None:
        con.execute(
            "INSERT INTO about (species_id, status, checked_utc_ms, next_utc_ms) VALUES (?, 'none', ?, ?) "
            "ON CONFLICT (species_id) DO UPDATE SET status = 'none', text = NULL, title = NULL, "
            "source_url = NULL, attempts = 0, checked_utc_ms = excluded.checked_utc_ms, "
            "next_utc_ms = excluded.next_utc_ms, error = NULL",
            (species_id, now, now + NONE_RETRY_MS),
        )
        return "none"
    con.execute(
        "INSERT INTO about (species_id, status, text, title, source_url, checked_utc_ms) "
        "VALUES (?, 'ok', ?, ?, ?, ?) "
        "ON CONFLICT (species_id) DO UPDATE SET status = 'ok', text = excluded.text, title = excluded.title, "
        "source_url = excluded.source_url, attempts = 0, checked_utc_ms = excluded.checked_utc_ms, "
        "next_utc_ms = NULL, error = NULL",
        (species_id, found.text, found.title, found.source_url, now),
    )
    return "ok"


def _failed(con: sqlite3.Connection, species_id: int, now: int, error: str) -> None:
    attempts = (
        con.execute("SELECT attempts FROM about WHERE species_id = ?", (species_id,)).fetchone() or [0]
    )[0]
    wait = RETRY_MS[min(attempts, len(RETRY_MS) - 1)]
    # A bird that already has its words keeps them; only the next look is put off.
    con.execute(
        "INSERT INTO about (species_id, status, attempts, next_utc_ms, error) VALUES (?, 'failed', 1, ?, ?) "
        "ON CONFLICT (species_id) DO UPDATE SET attempts = about.attempts + 1, "
        "next_utc_ms = excluded.next_utc_ms, error = excluded.error, "
        "status = CASE WHEN about.status = 'ok' THEN 'ok' ELSE 'failed' END",
        (species_id, now + wait, error[:300]),
    )


def due(con: sqlite3.Connection, now_ms: int, limit: int = PER_RUN) -> list[int]:
    """Birds whose words need looking for, or looking at again: ones never looked at first, then
    the most heard, and birds never heard here after those."""
    rows = con.execute(
        """
        SELECT s.id FROM species s
        LEFT JOIN (SELECT species_id, sum(events) AS heard FROM daily_species GROUP BY species_id) d
          ON d.species_id = s.id
        LEFT JOIN about a ON a.species_id = s.id
        WHERE s.kind = 'bird'
          AND (a.species_id IS NULL
               OR (a.next_utc_ms IS NOT NULL AND a.next_utc_ms <= ?)
               OR (a.status = 'ok' AND a.next_utc_ms IS NULL AND coalesce(a.checked_utc_ms, 0) <= ?))
        ORDER BY a.species_id IS NOT NULL, d.heard IS NULL, d.heard DESC, s.id
        LIMIT ?
        """,
        (now_ms, now_ms - REFRESH_MS, limit),
    ).fetchall()
    return [r[0] for r in rows]


def run(
    data: DataDir,
    *,
    opener: Opener = urllib.request.urlopen,
    now_ms: Callable[[], int] = lambda: round(time.time() * 1000),
    pause_s: float = PAUSE_S,
) -> str:
    """The job's second half: look up a few birds' words, and when more are waiting ask to run
    again in a few seconds. Says nothing ("") when there was nothing to do, and does nothing while
    photos are off."""
    from .jobs.runner import poke
    from .store import connect

    if not data.load().photos:
        return ""
    con = connect(data.db_path)
    counts = {"ok": 0, "none": 0, "failed": 0}
    unreachable = 0  # connection failures in a row: the station is probably offline
    try:
        batch = due(con, now_ms(), PER_RUN)
        for i, species_id in enumerate(batch):
            if unreachable >= 2:
                break  # the rest wait for the next run rather than each failing in turn
            if i:
                time.sleep(pause_s)
            try:
                counts[fetch(con, species_id, opener=opener, now_ms=now_ms())] += 1
                unreachable = 0
            except Exception as exc:  # the network, or Wikipedia saying no: try again later
                counts["failed"] += 1
                offline = isinstance(exc, OSError) and not isinstance(exc, urllib.error.HTTPError)
                unreachable = unreachable + 1 if offline else 0
                _failed(con, species_id, now_ms(), str(exc))
                log.info("words about bird %s: %s", species_id, exc)
        if unreachable < 2 and len(batch) == PER_RUN and due(con, now_ms(), 1):
            poke(con, "photos", now_ms() + FOLLOW_ON_MS)
    finally:
        con.close()
    if not any(counts.values()):
        return ""
    if unreachable >= 2 and not counts["ok"]:
        return "Wikipedia couldn’t be reached for the birds’ descriptions; trying again later"
    parts = []
    if counts["ok"]:
        parts.append(f"{counts['ok']} birds’ descriptions fetched")
    if counts["none"]:
        parts.append(f"{counts['none']} with no article to quote")
    if counts["failed"]:
        parts.append(f"{counts['failed']} descriptions to try again")
    return ", ".join(parts)


def get(con: sqlite3.Connection, species_id: int) -> dict | None:
    """What a bird's page shows: the words, and whose they are."""
    row = con.execute(
        "SELECT text, title, source_url FROM about WHERE species_id = ? AND status = 'ok' AND text IS NOT NULL",
        (species_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        "text": row[0],
        "title": row[1],
        "source": SOURCE,
        "source_url": row[2],
        "license": LICENSE,
        "license_url": LICENSE_URL,
    }
