"""Insights worked out ahead of time and kept in the database.

``wrennie snapshot`` (run by the job runner every 15 minutes, 30 seconds after a review, and just after
midnight) works out every topic, the front page, each bird's first song and the listening days, and
stores them in one short transaction. The API serves them as stored, so Insights open at once, and
each page says when its numbers were worked out.

A bird "Listen for next" names that the station has never heard is given a row of its own as the
snapshot is stored (``known_before_heard``), so that it has a page and a photo before its first
detection.

Each snapshot records the data it was worked out from (``data_version``). While a runner is keeping
them fresh, a page is served as stored even if newer detections have come in since; without one (a
test, or a station whose runner has stopped), a page whose data has changed is worked out again on
the spot and kept. A page for a new day, or one stored by another version of Wrennie (whose pages may
be laid out differently), is always worked out afresh.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass

from .. import __version__
from ..settings import DataDir, Settings
from ..store.queries import Evidence
from ..timeutil import from_utc_ms, now_utc_ms, zone
from .context import Ctx
from .front import TOPICS, front
from .rhythm import first_songs

GENERATION_KEY = "snapshot.generation"
STALE_MS = 30 * 60_000  # two missed runs: the page says it's catching up
SHAPE = 8  # bump when a stored page's layout changes, so no page is served in an older layout
LAYOUT = f"{__version__}.{SHAPE}/"


@dataclass(frozen=True)
class Snapshot:
    key: str
    generation: int
    computed_utc_ms: int
    local_date: str
    data_version: str
    body: dict


def data_version(con: sqlite3.Connection) -> str:
    """Changes whenever a detection, a review, an answer about a whole bird, the location model's
    expectations or the weather do, when the station's place or its birds' names change
    (``insights.basis``), and with the page layout (``LAYOUT``)."""
    row = con.execute(
        "SELECT (SELECT coalesce(max(id), 0) FROM events), "
        "(SELECT count(*) FROM reviews WHERE undone_utc_ms IS NULL), "
        "(SELECT count(*) || '.' || coalesce(max(updated_utc_ms), 0) FROM species_verdicts), "
        "(SELECT count(*) FROM expected_species), (SELECT count(*) FROM weather_hourly), "
        "coalesce((SELECT value FROM meta WHERE key = 'insights.basis'), '0')"
    ).fetchone()
    return LAYOUT + ":".join(str(v) for v in row)


def same_layout(version: str) -> bool:
    """Whether a page stored with ``version`` is laid out as this version of Wrennie expects."""
    return version.startswith(LAYOUT)


def context(con: sqlite3.Connection, settings: Settings, now_ms: int) -> Ctx:
    loc = settings.location
    return Ctx(
        con, zone(loc.timezone), now_ms, loc.latitude, loc.longitude, settings.counting, Evidence.of(settings)
    )


def topic(ctx: Ctx, name: str, **kw) -> dict:
    """One topic's results, stamped with when they were worked out."""
    return {**TOPICS[name][2](ctx, **kw), "computed_utc_ms": ctx.now_ms}


def front_page(ctx: Ctx, results: dict[str, dict]) -> dict:
    return {**front(ctx, results), "computed_utc_ms": ctx.now_ms}


def effort(ctx: Ctx) -> dict:
    """Listening days in all and by year, as Insights count them (a bird's page uses these)."""
    days = ctx.listening_days
    return {"listening_days": len(days), "by_year": dict(Counter(d[:4] for d in days))}


def night(ctx: Ctx) -> dict:
    """The birds heard mostly at night over the last year (the Birds page and each bird's page)."""
    from ..store.queries import night_species

    return {"ids": sorted(night_species(ctx.con, ctx.today))}


def compute(con: sqlite3.Connection, settings: Settings, now_ms: int) -> dict[str, dict]:
    """Everything a snapshot holds, by key."""
    ctx = context(con, settings, now_ms)
    results = {name: topic(ctx, name) for name in TOPICS}
    out = {f"topic:{name}": body for name, body in results.items()}
    out["front"] = front_page(ctx, results)
    out["first_songs"] = {str(sid): song for sid, song in first_songs(ctx).items()}
    out["effort"] = effort(ctx)
    out["night_species"] = night(ctx)
    return out


def _dumps(body: dict) -> str:
    return json.dumps(body, separators=(",", ":"), ensure_ascii=False)


_UPSERT = (
    "INSERT INTO insights_snapshots (key, generation, computed_utc_ms, local_date, data_version, body) "
    "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (key) DO UPDATE SET generation = excluded.generation, "
    "computed_utc_ms = excluded.computed_utc_ms, local_date = excluded.local_date, "
    "data_version = excluded.data_version, body = excluded.body"
)


def generation(con: sqlite3.Connection) -> int:
    row = con.execute("SELECT value FROM meta WHERE key = ?", (GENERATION_KEY,)).fetchone()
    return int(row[0]) if row else 0


def write(
    con: sqlite3.Connection, bodies: dict[str, dict], computed_ms: int, local_date: str, version: str
) -> int:
    """Store a whole snapshot in one transaction and return its generation."""
    con.execute("BEGIN IMMEDIATE")
    try:
        gen = generation(con) + 1
        con.executemany(
            _UPSERT,
            [(key, gen, computed_ms, local_date, version, _dumps(body)) for key, body in bodies.items()],
        )
        con.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (GENERATION_KEY, str(gen)),
        )
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return gen


def write_one(
    con: sqlite3.Connection, key: str, body: dict, computed_ms: int, local_date: str, version: str
) -> None:
    """Keep one page worked out on the spot, under the current generation."""
    con.execute(_UPSERT, (key, generation(con), computed_ms, local_date, version, _dumps(body)))


def read(con: sqlite3.Connection, key: str) -> Snapshot | None:
    row = con.execute(
        "SELECT key, generation, computed_utc_ms, local_date, data_version, body FROM insights_snapshots WHERE key = ?",
        (key,),
    ).fetchone()
    if row is None:
        return None
    return Snapshot(row[0], row[1], row[2], row[3], row[4], json.loads(row[5]))


def known_before_heard(con: sqlite3.Connection, bodies: dict[str, dict], now_ms: int) -> int:
    """Give each bird "Listen for next" names a row if the station has none for it: a bird it has
    never heard. The row has no detections, so the bird is on no list and in no count; it lets the
    bird have a page of its own and a photo (the photos job is asked to fetch them). The stored
    page carries the new ids. Returns how many rows were made."""
    from ..jobs.runner import poke
    from ..store import Repository

    items = bodies.get("topic:migration", {}).get("next", {}).get("items", [])
    unknown = [item for item in items if item.get("species_id") is None]
    if not unknown:
        return 0
    repo = Repository(con)
    for item in unknown:
        item["species_id"] = repo.ensure_species(item["sci_name"], item["common_name"])
    poke(con, "photos", now_ms + 1_000)
    return len(unknown)


def run(data: DataDir, now_ms: int | None = None) -> dict:
    """Work out and store a snapshot for the station in ``data`` (what ``wrennie snapshot`` does)."""
    from ..store import connect

    settings = data.load()
    now_ms = now_ms or now_utc_ms()
    local_date = from_utc_ms(now_ms, zone(settings.location.timezone)).date().isoformat()
    con = connect(data.db_path)
    try:
        version = data_version(con)  # before working out, so anything newer shows as newer
        started = time.perf_counter()
        bodies = compute(con, settings, now_ms)
        known_before_heard(con, bodies, now_ms)
        worked = time.perf_counter() - started
        gen = write(con, bodies, now_ms, local_date, version)
        stored = time.perf_counter() - started - worked
    finally:
        con.close()
    return {
        "generation": gen,
        "seconds": round(worked, 2),
        "store_ms": round(stored * 1000, 1),
        "keys": len(bodies),
    }
