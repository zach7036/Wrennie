"""Review: the birds it asks about, what became of each answer, the birds set aside, the answers
given, and the spot checks.

Review asks about a bird, not a detection, and only of two kinds (``questions``): one that waits for
a yes, because it was only possible here when it was heard and isn't on the list yet
(``wrennie.likely``), and one new to the list, which counts already and is offered once to be
confirmed. Each is asked with its clearest recording; "not in this one" drops that recording and the
next clearest is played, three at most. Said no to each, the bird is dropped: nothing of it counts,
and it is asked about again only when a clearly better recording has come, a month later at the
soonest. Birds that are unlikely here are never asked about: they are listed apart (``set_aside``).

Spot checks are counted detections picked at random, a few from each day, for an owner who wants to
know how often the station is right. Review otherwise asks about the doubtful ones, so the share of
its answers that are "yes" says how the doubtful ones turn out, not how often the station is right.
A random pick of what the station counted can say that, and ``spot_accuracy`` works it out with each
day weighted by how much it had.
"""

from __future__ import annotations

import datetime as dt
import random
import sqlite3
from typing import TYPE_CHECKING

from ..likely import POSSIBLE, UNLIKELY, chance_on
from .queries import (
    _LISTENABLE,
    ANSWERED,
    BIRDNETPI_WORD,
    CALM_DAYS,
    CONFIRMED,
    CONFIRMED_BIRDS,
    COUNTED_ALREADY,
    PENDING_DAYS,
    STANDING,
    UNDECIDED,
    VISIT_GAP_MS,
    Evidence,
    _first_listening_date,
    event_dict,
    of_100,
    sound_alike,
    strong_sql,
    yes_sql,
)

if TYPE_CHECKING:
    from .repo import Repository

TRIES = 3  # recordings of a bird that are played before it is dropped
AGAIN_AFTER_DAYS = 30  # a dropped bird is asked about again this much later, at the soonest
BETTER_BY = 0.05  # ... and only with a recording this much surer, or as sure and twice as long
SPOT_ASK_DAYS = 14  # a spot check nobody got to in two weeks is let go
SPOT_PER_SESSION = 5  # at most this many in one sitting
DAY_MS = 86_400_000
_UNANSWERED = "NOT EXISTS (SELECT 1 FROM reviews r WHERE r.event_id = e.id AND r.undone_utc_ms IS NULL)"
_WAITS = f"status = 'unconfirmed' AND instr(flags, '{POSSIBLE}') > 0"  # (as events_possible has it)
_ASIDE = f"status = 'unconfirmed' AND instr(flags, '{UNLIKELY}') > 0"  # (as events_aside has it)


def _select(source: str = "events e", more: str = "") -> str:
    """Detections as ``queries.event_dict`` reads them, from ``source`` (which names ``e``)."""
    return (
        f"SELECT e.*, s.sci_name, s.common_name, c.id AS clip_id, c.codec, c.duration_ms, c.pinned{more} "
        f"FROM {source} CROSS JOIN species s ON s.id = e.species_id "
        "LEFT JOIN clips c ON c.id = (SELECT id FROM clips WHERE event_id = e.id ORDER BY pinned DESC, id LIMIT 1)"
    )


# -- the questions ---------------------------------------------------------------------------------


def _settled(con: sqlite3.Connection) -> set[int]:
    """Birds there is nothing to ask about: their owner has said yes or never, or couldn't tell."""
    out = {
        r[0]
        for r in con.execute("SELECT species_id FROM species_verdicts WHERE verdict IN ('here', 'not_here')")
    }
    out |= {r[0] for r in con.execute(CONFIRMED_BIRDS)}
    out |= {
        r[0]
        for r in con.execute(
            "SELECT DISTINCT e.species_id FROM reviews r JOIN events e ON e.id = r.event_id "
            f"WHERE r.verdict = 'unsure' AND {STANDING}"
        )
    }
    return out


def noes(con: sqlite3.Connection, species_id: int) -> int:
    """How many recordings of this bird someone has listened to here and said aren't it (moved to
    another bird, and "not a wild bird", included)."""
    return con.execute(
        "SELECT count(*) FROM (SELECT DISTINCT r.event_id FROM reviews r JOIN events e ON e.id = r.event_id "
        f"WHERE coalesce(e.original_species_id, e.species_id) = ? AND r.verdict = 'no' AND {STANDING} "
        "AND r.source NOT LIKE 'import%')",
        (species_id,),
    ).fetchone()[0]


def to_play(
    con: sqlite3.Connection,
    species_id: int,
    evidence: Evidence,
    limit: int = TRIES,
    *,
    likely_enough: bool = True,
) -> list[sqlite3.Row]:
    """A bird's clearest detections that can be listened to and nobody has answered: the clearest of
    each day first, then the next clearest. Those heard when it was unlikely here are left out
    (they are set aside) unless ``likely_enough`` is False."""
    rows = con.execute(
        _select()
        + f""" WHERE e.id IN (
            SELECT e2.id FROM events e2 INDEXED BY events_species_conf
            WHERE e2.species_id = ? AND e2.original_species_id IS NULL AND e2.status != 'rejected'
              AND {strong_sql("e2")} {f"AND instr(e2.flags, '{UNLIKELY}') = 0" if likely_enough else ""}
              AND EXISTS (SELECT 1 FROM clips c2 WHERE c2.event_id = e2.id)
              AND NOT EXISTS (SELECT 1 FROM reviews r WHERE r.event_id = e2.id AND r.undone_utc_ms IS NULL)
            ORDER BY e2.max_conf DESC, e2.id DESC LIMIT 60)
        ORDER BY e.max_conf DESC, e.id DESC""",
        (species_id, *evidence.clear),
    ).fetchall()
    days: set[str] = set()
    a_day, more = [], []
    for r in rows:
        (more if r["local_date"] in days else a_day).append(r)
        days.add(r["local_date"])
    return (a_day + more)[:limit]


def waiting(con: sqlite3.Connection, evidence: Evidence) -> list[sqlite3.Row]:
    """Every bird that waits for a yes: heard clearly when it was only possible here, not on the list
    and not settled. With on how many days that was, the first and last, and whether any of it came
    over from a BirdNET-Pi. Latest heard first."""
    settled = _settled(con) | {r[0] for r in con.execute("SELECT species_id FROM review_birds")}
    rows = con.execute(
        "SELECT e.species_id, s.sci_name, s.common_name, count(*) AS detections, "
        "count(DISTINCT e.local_date) AS days, min(e.local_date) AS first_date, max(e.local_date) AS last_date, "
        "max(e.start_utc_ms) AS last_ms, max(e.origin = 'import') AS imported "
        "FROM events e INDEXED BY events_possible JOIN species s ON s.id = e.species_id "
        f"WHERE e.{_WAITS.replace('instr(flags', 'instr(e.flags')} AND {strong_sql('e')} "
        "GROUP BY e.species_id ORDER BY last_ms DESC",
        evidence.clear,
    ).fetchall()
    return [r for r in rows if r["species_id"] not in settled]


def _new(con: sqlite3.Connection, today: dt.date) -> list[int]:
    """Birds new to the list in the last ``PENDING_DAYS`` days and not settled, once the station's
    first weeks, when every bird is new, are behind it. Not ones that came over from a BirdNET-Pi."""
    started = _first_listening_date(con)
    if started is None:
        return []
    first = max(
        today - dt.timedelta(days=PENDING_DAYS), dt.date.fromisoformat(started) + dt.timedelta(days=CALM_DAYS)
    )
    settled = _settled(con) | {r[0] for r in con.execute("SELECT species_id FROM review_birds")}
    joined = con.execute(
        "SELECT species_id, max(last_utc_ms) AS last_ms FROM daily_species GROUP BY species_id "
        "HAVING min(local_date) >= ? ORDER BY last_ms DESC",
        (first.isoformat(),),
    ).fetchall()
    return [
        sid
        for sid, _ in joined
        if sid not in settled
        and con.execute(
            "SELECT 1 FROM events WHERE species_id = ? AND origin = 'import' LIMIT 1", (sid,)
        ).fetchone()
        is None
    ]


def _better(con: sqlite3.Connection, evidence: Evidence, now_ms: int) -> dict[int, int]:
    """Dropped birds a clearly better recording has come of since, a month or more later: each with
    the detection it is."""
    out = {}
    for row in con.execute(
        "SELECT species_id, best_conf, best_hits, at_utc_ms FROM review_birds WHERE outcome = 'dropped' "
        "AND at_utc_ms <= ?",
        (now_ms - AGAIN_AFTER_DAYS * DAY_MS,),
    ).fetchall():
        better = con.execute(
            "SELECT e.id FROM events e INDEXED BY events_species_conf WHERE e.species_id = ? AND e.status = 'unconfirmed' "
            f"AND e.start_utc_ms > ? AND instr(e.flags, '{UNLIKELY}') = 0 AND {strong_sql('e')} "
            f"AND (e.max_conf >= ? OR (e.max_conf >= ? AND e.hits >= ?)) AND {_LISTENABLE} AND {_UNANSWERED} "
            "ORDER BY e.max_conf DESC, e.id DESC LIMIT 1",
            (
                row["species_id"],
                row["at_utc_ms"],
                *evidence.clear,
                row["best_conf"] + BETTER_BY,
                row["best_conf"],
                2 * max(1, row["best_hits"]),
            ),
        ).fetchone()
        if better is not None:
            out[row["species_id"]] = better[0]
    return out


def questions(con: sqlite3.Connection, today: dt.date, now_ms: int, evidence: Evidence) -> list[dict]:
    """The birds Review asks about as things stand: the ones that wait for a yes, then the ones new
    to the list, then dropped ones a better recording has come of. Each is ``species_id``, ``kind``
    ("waiting", "new" or "again") and how many recordings can be played of it (``left``)."""
    since = (today - dt.timedelta(days=PENDING_DAYS)).isoformat()
    out = []
    for kind, birds in (
        ("waiting", [r["species_id"] for r in waiting(con, evidence) if r["last_date"] >= since]),
        ("new", _new(con, today)),
    ):
        for species_id in birds:
            said = noes(con, species_id)
            left = len(to_play(con, species_id, evidence, max(0, TRIES - said))) if said < TRIES else 0
            if left:
                out.append({"species_id": species_id, "kind": kind, "left": left, "said": said})
    out += [
        {"species_id": species_id, "kind": "again", "left": 1, "said": 0, "event_id": event_id}
        for species_id, event_id in _better(con, evidence, now_ms).items()
    ]
    return out


def ask(con: sqlite3.Connection, question: dict, evidence: Evidence) -> dict:
    """A question as Review puts it: the detection to play (its bird's clearest), with how the bird
    has been heard, how likely it was here that week, and the bird it may be mixed up with."""
    species_id = question["species_id"]
    if question["kind"] == "again":
        rows = con.execute(_select() + " WHERE e.id = ?", (question["event_id"],)).fetchall()
    else:
        rows = to_play(con, species_id, evidence, TRIES - question["said"])
    item = {**event_dict(rows[0]), "learns": rows[0]["origin"] != "import"}
    heard = con.execute(
        "SELECT count(DISTINCT local_date) AS days, min(local_date) AS first_date, max(local_date) AS last_date "
        f"FROM events INDEXED BY events_species_time WHERE species_id = ? AND original_species_id IS NULL "
        f"AND status != 'rejected' AND instr(flags, '{UNLIKELY}') = 0 AND {strong_sql()}",
        (species_id, *evidence.clear),
    ).fetchone()
    chance = chance_on(con, item["sci_name"], dt.date.fromisoformat(item["local_date"]))
    return item | {
        "kind": question["kind"],
        "counts": question["kind"] == "new",
        "heard_days": heard["days"],
        "first_date": heard["first_date"],
        "last_date": heard["last_date"],
        # Which of the recordings worth playing this is ("2 of 3").
        "recording": {"n": question["said"] + 1, "of": question["said"] + question["left"]},
        "likely_then": None if chance is None else of_100(chance),
        "like": sound_alike(con, species_id),
    }


def count(con: sqlite3.Connection, today: dt.date, now_ms: int, evidence: Evidence) -> int:
    """How many birds Review asks about: the number beside its name."""
    return len(questions(con, today, now_ms, evidence))


def without_recording(con: sqlite3.Connection, evidence: Evidence, asked: set[int]) -> list[dict]:
    """The other birds that wait for a yes: nothing lately to play of them (a BirdNET-Pi's history,
    mostly). Their owner may know they have the bird, and can say so."""
    rows = [r for r in waiting(con, evidence) if r["species_id"] not in asked]
    said_no = dict(
        con.execute(
            f"SELECT species_id, count(*) FROM events WHERE {ANSWERED} AND status = 'rejected' "
            f"AND instr(flags, 'not_wild') = 0 AND instr(flags, '{COUNTED_ALREADY}') = 0 GROUP BY species_id"
        ).fetchall()
    )
    return [
        {
            "species_id": r["species_id"],
            "sci_name": r["sci_name"],
            "common_name": r["common_name"],
            "days": r["days"],
            "last_date": r["last_date"],
            "imported": bool(r["imported"]),
            "said_no": said_no.get(r["species_id"], 0),
        }
        for r in sorted(rows, key=lambda r: (-r["days"], r["common_name"]))
    ]


def set_aside(con: sqlite3.Connection, today: dt.date, evidence: Evidence) -> list[dict]:
    """Birds heard clearly in the last ``PENDING_DAYS`` days that were unlikely here when they were:
    not counted, and not asked about. With the clearest detection, how likely the bird was then, and
    the clearest that can be played. Latest first."""
    since = (today - dt.timedelta(days=PENDING_DAYS)).isoformat()
    never = {r[0] for r in con.execute("SELECT species_id FROM species_verdicts WHERE verdict = 'not_here'")}
    birds: dict[int, dict] = {}
    for r in con.execute(
        "SELECT e.id, e.species_id, s.sci_name, s.common_name, e.local_date, e.start_utc_ms, e.max_conf, "
        f"{_LISTENABLE} AS playable FROM events e INDEXED BY events_aside JOIN species s ON s.id = e.species_id "
        f"WHERE e.{_ASIDE.replace('instr(flags', 'instr(e.flags')} AND e.start_utc_ms >= ? AND e.local_date >= ? "
        f"AND {strong_sql('e')} ORDER BY e.start_utc_ms DESC",
        (_noon_ms(today) - (PENDING_DAYS + 2) * DAY_MS, since, *evidence.clear),
    ):
        if r["species_id"] in never:
            continue
        bird = birds.setdefault(
            r["species_id"],
            {
                "species_id": r["species_id"],
                "sci_name": r["sci_name"],
                "common_name": r["common_name"],
                "detections": 0,
                "last_date": r["local_date"],
                "event_id": r["id"],  # the latest: what "It was here" says yes to
                "play": None,
                "likely_then": 0,
            },
        )
        bird["detections"] += 1
        bird["first_date"] = r["local_date"]
        if r["playable"] and (bird["play"] is None or r["max_conf"] > bird["play"][1]):
            bird["play"] = (r["id"], r["max_conf"])
        chance = chance_on(con, r["sci_name"], dt.date.fromisoformat(r["local_date"])) or 0.0
        bird["likely_then"] = max(bird["likely_then"], of_100(chance))
    for bird in birds.values():
        bird["play"] = bird["play"][0] if bird["play"] else None
    return list(birds.values())


def _noon_ms(day: dt.date) -> int:
    return round(dt.datetime.combine(day, dt.time(12), dt.UTC).timestamp() * 1000)


def dropped(con: sqlite3.Connection) -> list[dict]:
    """Birds nothing counts of since their owner said no to each recording Review played them: with
    how many that was, when, and the answer that did it (``review_id``: taken back, the bird is
    asked about again)."""
    return [
        dict(r)
        for r in con.execute(
            "SELECT b.species_id, s.sci_name, s.common_name, b.nos, b.at_utc_ms, b.review_id FROM review_birds b "
            "JOIN species s ON s.id = b.species_id WHERE b.outcome = 'dropped' ORDER BY b.at_utc_ms DESC"
        )
    ]


def aside_on(con: sqlite3.Connection, local_date: str, evidence: Evidence) -> list[dict]:
    """The birds set aside on one day, for the Journal: each with how often it was heard."""
    return [
        dict(r)
        for r in con.execute(
            "SELECT e.species_id, s.sci_name, s.common_name, count(*) AS detections FROM events e "
            "INDEXED BY events_date_species JOIN species s ON s.id = e.species_id "
            f"WHERE e.local_date = ? AND e.status = 'unconfirmed' AND instr(e.flags, '{UNLIKELY}') > 0 "
            f"AND {strong_sql('e')} GROUP BY e.species_id ORDER BY detections DESC, s.common_name",
            (local_date, *evidence.clear),
        )
    ]


def after_answer(
    repo: Repository,
    species_id: int,
    question: dict,
    verdict: str,
    *,
    review_id: int,
    evidence: Evidence,
    user_id: int | None,
    now_ms: int,
) -> str:
    """What an answer to Review's question about a bird came to: "confirmed" (a yes), "unsure"
    (nothing changes, and the bird isn't asked about again), "next" (a no to this recording: the
    next clearest is played) or "dropped" (a no, and none is left to play: nothing of the bird
    counts until someone says yes to it). Only a bird nobody has said yes to is ever dropped."""
    con = repo.con
    if verdict != "no":
        return "confirmed" if verdict == "yes" else "unsure"
    yes = con.execute(
        "SELECT 1 FROM species_verdicts WHERE species_id = ? AND verdict = 'here' UNION ALL "
        f"SELECT 1 FROM events WHERE species_id = ? AND {CONFIRMED} LIMIT 1",
        (species_id, species_id),
    ).fetchone()
    if yes is not None:
        return "confirmed"
    said = noes(con, species_id)
    if question["kind"] != "again" and said < TRIES and to_play(con, species_id, evidence, 1):
        return "next"
    repo.settle_question(species_id, "dropped", review_id=review_id, user_id=user_id, now_ms=now_ms)
    return "dropped"


# -- a whole visit ---------------------------------------------------------------------------------


def visit_members(con: sqlite3.Connection, event_id: int, gap_ms: int = VISIT_GAP_MS) -> list[sqlite3.Row]:
    """The visit around a detection, for answering it as one: this bird's detections with no gap
    longer than ``gap_ms`` between them that no person has decided yet (the detection itself
    always among them). Oldest first."""
    ev = con.execute("SELECT species_id, start_utc_ms FROM events WHERE id = ?", (event_id,)).fetchone()
    if ev is None:
        return []
    reach = max(3_600_000, 6 * gap_ms)
    rows = con.execute(
        "SELECT e.id, e.start_utc_ms, e.end_utc_ms, e.status, "
        f"(e.id = ? OR {UNDECIDED}) AS open FROM events e "
        "WHERE e.species_id = ? AND e.start_utc_ms BETWEEN ? AND ? ORDER BY e.start_utc_ms, e.id",
        (event_id, ev["species_id"], ev["start_utc_ms"] - reach, ev["start_utc_ms"] + reach),
    ).fetchall()
    index = next(i for i, r in enumerate(rows) if r["id"] == event_id)
    lo = hi = index
    while lo > 0 and rows[lo]["start_utc_ms"] - rows[lo - 1]["end_utc_ms"] <= gap_ms:
        lo -= 1
    while hi < len(rows) - 1 and rows[hi + 1]["start_utc_ms"] - rows[hi]["end_utc_ms"] <= gap_ms:
        hi += 1
    return [r for r in rows[lo : hi + 1] if r["open"]]


def visit_summary(
    con: sqlite3.Connection, event_id: int, gap_ms: int = VISIT_GAP_MS, now_ms: int | None = None
) -> dict | None:
    """What answering for the whole visit would cover; None when the detection is alone in it.
    ``ongoing`` says the bird may still be there: what it does next isn't covered."""
    members = visit_members(con, event_id, gap_ms)
    if len(members) < 2:
        return None
    end = max(r["end_utc_ms"] for r in members)
    return {
        "detections": len(members),
        "start_utc_ms": members[0]["start_utc_ms"],
        "end_utc_ms": end,
        "ongoing": now_ms is not None and now_ms - end <= gap_ms,
    }


# -- the answers given -----------------------------------------------------------------------------

SAID = ("yes", "no", "unsure", "different", "not_wild", "not_bird", "other_bird")


def answers(
    con: sqlite3.Connection,
    *,
    said: str | None = None,
    species_id: int | None = None,
    day: str | None = None,
    before_id: int | None = None,
    limit: int = 50,
) -> dict:
    """The answers that stand, newest first by when they were given: one row for each detection
    someone answered, and one for a whole visit answered together (with how many detections it
    covered). (By when they were given, not by the order they were written down in: answers brought
    from BirdNET-Pi Enhanced are written in the order of their detections and keep the time each
    was given there, so the two orders differ. Read in the order written, a day's answers came in
    several stretches with other days between them, and the page that lays them out day by day
    stopped at its second "Answered on" the same day.)
    ``before_id`` is the last answer of the page before. ``said`` narrows
    them: "yes", "no" (it wasn't that bird, whatever it was), "different" (it was another bird, by
    name), "not_bird", "other_bird" (one nobody named), "not_wild" or "unsure". ``species_id`` is the bird the model named, or the one a person named. ``day`` keeps
    to detections heard on that day, and adds the birds a person confirmed on it (``confirmed``)."""
    where = [
        STANDING,
        # A visit answered together shows once, as the detection that was listened to (while that
        # answer stands: if it was answered again on its own, the others show for themselves).
        "(r.source != 'visit' OR NOT EXISTS (SELECT 1 FROM reviews lead WHERE lead.batch = r.batch "
        "AND lead.source != 'visit' AND lead.undone_utc_ms IS NULL AND lead.id = (SELECT max(id) FROM reviews "
        "WHERE event_id = lead.event_id AND undone_utc_ms IS NULL)))",
    ]
    args: list = []
    if said == "different":
        where.append("r.verdict = 'no' AND r.species_id IS NOT NULL")
    elif said in ("not_wild", "not_bird", "other_bird"):
        where.append("r.verdict = 'no' AND r.reason = ?")
        args.append(said)
    elif said == "no":
        where.append("r.verdict = 'no' AND r.species_id IS NULL AND r.reason IS NOT 'not_wild'")
    elif said in ("yes", "unsure"):
        where.append("r.verdict = ?")
        args.append(said)
    if species_id is not None:
        where.append("(e.species_id = ? OR e.original_species_id = ?)")
        args += [species_id, species_id]
    if day is not None:
        where.append("e.local_date = ?")
        args.append(day)
    if before_id is not None:
        last = con.execute("SELECT created_utc_ms FROM reviews WHERE id = ?", (before_id,)).fetchone()
        if last is None:
            where.append("r.id < ?")
            args.append(before_id)
        else:
            where.append("(r.created_utc_ms < ? OR (r.created_utc_ms = ? AND r.id < ?))")
            args += [last[0], last[0], before_id]
    rows = con.execute(
        "SELECT e.*, s.sci_name, s.common_name, c.id AS clip_id, c.codec, c.duration_ms, c.pinned, "
        "r.id AS review_id, r.verdict, r.reason, r.species_id AS named_id, r.source, r.batch, "
        "r.created_utc_ms AS answered_utc_ms, u.display_name AS answered_by, o.common_name AS heard_as "
        "FROM reviews r CROSS JOIN events e ON e.id = r.event_id CROSS JOIN species s ON s.id = e.species_id "
        "LEFT JOIN clips c ON c.id = (SELECT id FROM clips WHERE event_id = e.id ORDER BY pinned DESC, id LIMIT 1) "
        "LEFT JOIN users u ON u.id = r.user_id LEFT JOIN species o ON o.id = e.original_species_id "
        f"WHERE {' AND '.join(where)} ORDER BY r.created_utc_ms DESC, r.id DESC LIMIT ?",
        (*args, limit + 1),
    ).fetchall()
    items = []
    for r in rows[:limit]:
        item = event_dict(r)
        together = 1
        if r["batch"] and r["source"] != "visit":
            together = con.execute(
                "SELECT count(*) FROM reviews r WHERE r.batch = ? AND " + STANDING, (r["batch"],)
            ).fetchone()[0]
        item["answer"] = {
            "review_id": r["review_id"],
            "said": _said(r),
            "answered_utc_ms": r["answered_utc_ms"],
            "answered_by": r["answered_by"],
            "from_birdnet_pi": r["source"].startswith("import"),
            "detections": max(1, together),  # more than one: a whole visit answered together
            # The bird the model named, when a person said it was another (the row's bird is theirs).
            "heard_as": r["heard_as"] if r["original_species_id"] else None,
        }
        items.append(item)
    people = con.execute("SELECT count(DISTINCT user_id) FROM reviews WHERE user_id IS NOT NULL").fetchone()[
        0
    ]
    out = {"items": items, "more": len(rows) > limit, "several_people": people > 1}
    if day is not None:
        # The birds someone confirmed that day (read from the day's own detections).
        out["confirmed"] = [
            {
                "species_id": r["species_id"],
                "sci_name": r["sci_name"],
                "common_name": r["common_name"],
                "detections": r["n"],
            }
            for r in con.execute(
                "SELECT e.species_id, s.sci_name, s.common_name, count(*) AS n FROM events e "
                f"JOIN species s ON s.id = e.species_id WHERE e.local_date = ? AND {yes_sql('e')} "
                "GROUP BY e.species_id ORDER BY s.common_name COLLATE NOCASE",
                (day,),
            )
        ]
    return out


def answered_birds(con: sqlite3.Connection) -> list[dict]:
    """The answers that stand, one line for each bird: how many of its recordings were said to be it
    (``yes``; one a person moved to it from another bird is that too), not to be it (``no``) or
    couldn't be told (``unsure``), with their owner's word on the bird itself (``verdict``) and what
    it all comes to (``said``: "yes", "no", "never" or "unsure"). Latest answered first."""
    birds: dict[int, dict] = {}

    def line(species_id: int, when: int, day: str | None = None) -> dict:
        bird = birds.setdefault(
            species_id,
            {"yes": 0, "no": 0, "unsure": 0, "verdict": None, "latest": None, "answered_utc_ms": 0},
        )
        bird["answered_utc_ms"] = max(bird["answered_utc_ms"], when)
        if day and (bird["latest"] is None or day > bird["latest"]):
            bird["latest"] = day
        return bird

    for r in con.execute(
        "SELECT r.verdict, r.species_id AS named, coalesce(e.original_species_id, e.species_id) AS heard_as, "
        "e.species_id AS counted_as, max(r.created_utc_ms) AS at, max(e.local_date) AS day, count(*) AS n "
        f"FROM reviews r JOIN events e ON e.id = r.event_id WHERE {STANDING} "
        "GROUP BY r.verdict, named, heard_as, counted_as"
    ):
        if r["verdict"] == "no":
            line(r["heard_as"], r["at"], r["day"])["no"] += r["n"]
            if r["named"] is not None and r["named"] != r["heard_as"]:
                line(r["named"], r["at"], r["day"])["yes"] += r["n"]
        else:
            line(r["counted_as"], r["at"], r["day"])[r["verdict"]] += r["n"]
    for sid, verdict, at in con.execute(
        "SELECT species_id, verdict, updated_utc_ms FROM species_verdicts WHERE verdict != 'unsure'"
    ):
        line(sid, at)["verdict"] = verdict
    names = {r["id"]: r for r in con.execute("SELECT id, sci_name, common_name FROM species")}
    gone = {r[0] for r in con.execute("SELECT species_id FROM review_birds WHERE outcome = 'dropped'")}
    out = []
    for sid, bird in birds.items():
        said = (
            "never"
            if bird["verdict"] == "not_here"
            else "yes"
            if bird["yes"] or bird["verdict"] == "here"
            else "no"
            if bird["no"]
            else "unsure"
        )
        out.append(
            {
                "species_id": sid,
                "sci_name": names[sid]["sci_name"],
                "common_name": names[sid]["common_name"],
                **bird,
                "said": said,
                "dropped": sid in gone,
            }
        )
    return sorted(out, key=lambda b: (-b["answered_utc_ms"], b["common_name"]))


def _said(r: sqlite3.Row) -> str:
    if r["verdict"] != "no":
        return r["verdict"]
    if r["named_id"] is not None:
        return "different"
    return r["reason"] or "no"


# -- spot checks -----------------------------------------------------------------------------------


def pick_spot_checks(
    con: sqlite3.Connection, local_date: str, per_day: int, *, now_ms: int, rng: random.Random | None = None
) -> int:
    """Pick a day's spot checks, once: ``per_day`` of the detections the station counted that day
    on its own (not on a BirdNET-Pi's word: those say nothing of how often the station is right),
    that can be listened to and nobody has answered, each as likely as any other. Returns how many
    were picked (0 when the day had its picks already)."""
    if per_day <= 0:
        return 0
    if con.execute("SELECT 1 FROM spot_checks WHERE local_date = ? LIMIT 1", (local_date,)).fetchone():
        return 0
    pool = [
        r[0]
        for r in con.execute(
            "SELECT e.id FROM events e WHERE e.local_date = ? AND e.status = 'confirmed' "
            f"AND instr(e.flags, '{BIRDNETPI_WORD}') = 0 AND {_LISTENABLE} AND {_UNANSWERED} ORDER BY e.id",
            (local_date,),
        )
    ]
    picks = (rng or random.SystemRandom()).sample(pool, min(per_day, len(pool)))
    con.executemany(
        "INSERT INTO spot_checks (event_id, local_date, day_total, picked_utc_ms) VALUES (?, ?, ?, ?)",
        [(event_id, local_date, len(pool), now_ms) for event_id in picks],
    )
    return len(picks)


_SPOT = "spot_checks k CROSS JOIN events e ON e.id = k.event_id"


def _spot_open(today: dt.date) -> tuple[str, tuple]:
    """``WHERE`` for the spot checks still to answer: picked in the last ``SPOT_ASK_DAYS`` days
    (older ones are let go), still counted on the station's own word."""
    where = f"k.local_date >= ? AND e.status = 'confirmed' AND {_LISTENABLE} AND {_UNANSWERED}"
    return where, ((today - dt.timedelta(days=SPOT_ASK_DAYS)).isoformat(),)


def spot_waiting(con: sqlite3.Connection, today: dt.date, limit: int = SPOT_PER_SESSION) -> list[dict]:
    """Spot checks nobody has answered yet, newest day first."""
    where, args = _spot_open(today)
    rows = con.execute(
        _select(_SPOT) + f" WHERE {where} ORDER BY k.local_date DESC, e.id LIMIT ?", (*args, limit)
    ).fetchall()
    out = []
    for r in rows:
        item = event_dict(r)
        item["kind"] = "spot"
        item["learns"] = r["origin"] != "import"
        out.append(item)
    return out


def spot_count(con: sqlite3.Connection, today: dt.date) -> int:
    """How many spot checks are waiting."""
    where, args = _spot_open(today)
    return con.execute(f"SELECT count(*) FROM {_SPOT} WHERE {where}", args).fetchone()[0]


def spot_samples(con: sqlite3.Connection) -> list[dict]:
    """Every spot check with what came of it: ``right`` True (confirmed), False (it wasn't that
    bird, or was another) or None (not answered, "not sure", or not a wild bird: none of which
    says whether the model named the bird rightly)."""
    out = []
    for r in con.execute(
        "SELECT k.local_date, k.day_total, e.status, e.max_conf, e.original_species_id, e.flags, "
        "coalesce(e.original_species_id, e.species_id) AS species_id "
        "FROM spot_checks k JOIN events e ON e.id = k.event_id ORDER BY k.local_date, e.id"
    ):
        right: bool | None = None
        if r["original_species_id"] is not None:
            right = False
        elif r["status"] == "verified":
            right = True
        elif r["status"] == "rejected" and "not_wild" not in (r["flags"] or "").split(","):
            right = False
        out.append(
            {
                "local_date": r["local_date"],
                "day_total": r["day_total"],
                "species_id": r["species_id"],
                "max_conf": r["max_conf"],
                "right": right,
            }
        )
    return out
