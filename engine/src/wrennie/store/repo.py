"""Writes to the store. Reads for the app live in ``queries.py``."""

from __future__ import annotations

import json
import secrets
import sqlite3
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from ..likely import POSSIBLE, UNLIKELY, week_sql
from ..models.base import NON_BIRD_CLASSES, ModelInfo
from ..timeutil import LocalStamp, now_utc_ms
from .queries import (
    BIRDNETPI_WORD,
    CONFIRMED,
    COUNTED,
    COUNTED_ALREADY,
    MIN_HITS,
    RESETTLED,
    SINGLE_HIT_CONF,
    STANDING,
    UNDER_SCORE,
    past_filter_sql,
    species_standing,
)

NEW_BIRD_PHOTO_MS = 5_000  # how soon after a bird is first heard its photo is looked for
# Work on very many detections is done some at a time, with a pause between in which whoever waits to
# write gets a turn: SQLite lets one writer in at a time, and one that is kept waiting looks again
# every tenth of a second. (All of a common bird's at once held a detection up for longer than it
# waits, on a memory card.)
STEP_ROWS = 20_000  # detections given another mark in one go
STEP_IDS = 5_000  # detections deleted, or put back, in one go
BREATH_S = 0.12

COUNTED_STATUSES = ("confirmed", "verified")
# Which rules the detections were last settled by (``Repository.reapply_standing``): when a
# version of Wrennie changes what a bird's standing does, they are settled afresh once.
STANDING_RULES = "standing.rules"
# (2: a no is about one recording; a bird that has proved itself passes the location filter. 3: one
# the location model doesn't expect counts on a person's yes alone; a new bird waits for one. 4: a
# new bird that is likely here counts at once)
STANDING_RULES_NOW = "4"
# Numbers are never given twice: Recently deleted keeps rows under the ones they had, alerts go by the
# last detection they told of, and an answer is taken back by its own. The highest each of these
# tables has had is noted in ``meta`` ("events.highest") before rows are deleted for good.
NUMBERED = ("events", "clips", "reviews")
# Two detections of one bird, on one microphone, no further apart than this are one: how a bout is
# put together as it is heard (``detect.EventBuilder``), and so how one a person moves to the bird
# is counted (``Repository._count_once``).
SAME_MOMENT_MS = 10_000
LONGEST_MS = 86_400_000  # a song goes on for hours at the most: how far back one still going may start
COUNTED_ONCE = "counted.once"  # the detections moved before that was so have been gone through
# Counters in ``meta`` that others watch for changes:
RULES_VERSION = "rules.version"  # which birds count (the listening engine reloads its rules)
SETTLING = "likely.settling."  # (and a bird's id) its marks are being changed (``Repository.remark``)
INSIGHTS_BASIS = "insights.basis"  # the station's place or its birds' names (Insights are worked out again)
_VERDICT_STATUS = {"yes": "verified", "no": "rejected"}
# Why a "no" can be, beyond "it isn't that bird". "not_wild": it is that bird's sound, but not a wild
# bird at the station (a recording, a pet, the TV): out of every count; no mark against the bird or
# BirdNET. "not_bird" (a dog, a gate, the wind) and "other_bird" (one its owner can't name) are a no
# like any other to the bird, and say besides what the recording is: the sound check learns from
# them (``wrennie.soundcheck``).
REASONS = ("not_wild", "not_bird", "other_bird")


# The columns an event and its copy in ``deleted_events`` share.
_EVENT_COLUMNS = (
    "species_id, source_id, model_id, start_utc_ms, end_utc_ms, tz_offset_min, local_date, local_hour, "
    "max_conf, mean_conf, hits, best_offset_ms, second_conf, auto_status, status, flags, origin, legacy_ref, "
    "original_species_id"
)


def _chunks(ids: list[int], size: int = 400) -> Iterator[list[int]]:
    """``ids`` a few hundred at a time, as SQLite takes them in one statement."""
    ids = list(dict.fromkeys(int(i) for i in ids))
    for start in range(0, len(ids), size):
        yield ids[start : start + size]


@dataclass(frozen=True)
class ReviewResult:
    review_id: int
    event_id: int
    status: str
    replayed: bool  # True when this request_id had already been applied
    batch: str | None = None  # what ties the answers of a whole visit together
    count: int = 1  # how many detections the answer was given to


def _highest(table: str) -> str:
    """SQL for the highest number ``table`` (one of ``NUMBERED``) has given out."""
    return (
        f"max(coalesce((SELECT max(id) FROM {table}), 0), coalesce((SELECT max(id) FROM deleted_{table}), 0), "
        f"coalesce((SELECT CAST(value AS INTEGER) FROM meta WHERE key = '{table}.highest'), 0))"
    )


def _next(table: str) -> str:
    """SQL for the number a new row of ``table`` gets."""
    return f"(SELECT {_highest(table)} + 1)"


def note_highest(con: sqlite3.Connection) -> None:
    """Remember the highest numbers given out, before rows are deleted for good: new ones carry on
    from there. Alerts may have got further than any detection there is now (an earlier version
    could give the same numbers out again): then detections carry on from where they are."""
    for table in NUMBERED:
        con.execute(
            f"INSERT OR REPLACE INTO meta (key, value) SELECT ?, CAST({_highest(table)} AS TEXT)",
            (f"{table}.highest",),
        )
    con.execute(
        "UPDATE meta SET value = (SELECT value FROM meta WHERE key = 'notify.cursor') WHERE key = 'events.highest' "
        "AND CAST(value AS INTEGER) < (SELECT CAST(value AS INTEGER) FROM meta WHERE key = 'notify.cursor')"
    )


def recording_name(folder: str, number: int, suffix: str) -> str:
    """What a new recording's file is called: ``folder``, the number of what it is a recording of, and
    letters no other file has. The number alone isn't enough: after an older backup is restored, or
    another station's, the same number can be another bird's, and its recording may still be there."""
    return f"{folder}/{number}-{secrets.token_hex(4)}{suffix}"


class Repository:
    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con
        self._species: dict[str, int] = {}
        self._depth = 0

    # -- transactions ---------------------------------------------------------------

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """A write transaction. Nested use joins the outer transaction."""
        if self._depth:
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
            return
        self.con.execute("BEGIN IMMEDIATE")
        self._depth = 1
        try:
            yield
            self.con.execute("COMMIT")
        except BaseException:
            self._species.clear()  # (a bird first met in it is gone again, and its number with it)
            if self.con.in_transaction:  # (a full disk ends it by itself: there is nothing to undo then)
                self.con.execute("ROLLBACK")
            raise
        finally:
            self._depth = 0

    def breathe(self) -> None:
        """Between two steps of a long piece of work: let another writer in. (Not inside a transaction,
        where nobody could be.)"""
        if not self._depth:
            time.sleep(BREATH_S)

    def in_steps(self, event_ids: Iterable[int], size: int = STEP_IDS) -> Iterator[list[int]]:
        """Detections a few thousand at a time, oldest number first, with a breath between."""
        ids = sorted({int(i) for i in event_ids})
        for start in range(0, len(ids), size):
            if start:
                self.breathe()
            yield ids[start : start + size]

    # -- reference data ---------------------------------------------------------------

    def ensure_species(self, sci_name: str, common_name: str | None = None) -> int:
        cached = self._species.get(sci_name)
        if cached is not None:
            return cached
        row = self.con.execute("SELECT id FROM species WHERE sci_name = ?", (sci_name,)).fetchone()
        if row is None:
            kind = "other" if sci_name in NON_BIRD_CLASSES else "bird"
            cur = self.con.execute(
                "INSERT INTO species (sci_name, common_name, kind) VALUES (?, ?, ?)",
                (sci_name, common_name or sci_name, kind),
            )
            species_id = int(cur.lastrowid)
            if kind == "bird":
                # A bird never heard here before: its photo is looked for in a few seconds, not at
                # the job's next round. (Many at once, as when a history comes over, ask once.)
                from ..jobs.runner import poke  # (here, not at the top: the jobs read the store)

                poke(self.con, "photos", now_utc_ms() + NEW_BIRD_PHOTO_MS)
        else:
            species_id = int(row["id"])
            if common_name:
                self.con.execute(
                    "UPDATE species SET common_name = ? WHERE id = ? AND common_name = sci_name",
                    (common_name, species_id),
                )
        self._species[sci_name] = species_id
        return species_id

    def ensure_source(self, name: str, kind: str, config: dict | None = None) -> int:
        row = self.con.execute("SELECT id FROM sources WHERE name = ?", (name,)).fetchone()
        if row is not None:
            return int(row["id"])
        cur = self.con.execute(
            "INSERT INTO sources (name, kind, config, created_utc_ms) VALUES (?, ?, ?, ?)",
            (name, kind, json.dumps(config or {}, sort_keys=True), now_utc_ms()),
        )
        return int(cur.lastrowid)

    def ensure_model(self, info: ModelInfo) -> int:
        params = json.dumps(info.params, sort_keys=True, default=str)
        key = (info.name, info.version, info.sha256 or "", params)
        row = self.con.execute(
            "SELECT id FROM models WHERE name = ? AND version = ? AND sha256 = ? AND params = ?", key
        ).fetchone()
        if row is not None:
            return int(row["id"])
        return int(
            self.con.execute(
                "INSERT INTO models (name, version, sha256, params) VALUES (?, ?, ?, ?)", key
            ).lastrowid
        )

    # -- events -------------------------------------------------------------------------

    def insert_event(
        self,
        *,
        species_id: int,
        source_id: int,
        model_id: int,
        start_ms: int,
        end_ms: int,
        stamp: LocalStamp,
        max_conf: float,
        mean_conf: float,
        hits: int,
        best_offset_ms: int = 0,
        status: str = "confirmed",
        flags: tuple[str, ...] | str = (),
        origin: str = "live",
        legacy_ref: str | None = None,
    ) -> int:
        flag_text = flags if isinstance(flags, str) else ",".join(flags)
        with self.transaction():
            # A detection never takes the number of one waiting in Recently deleted (SQLite would
            # hand out the newest number again once its row is gone), so putting that one back, its
            # recording's file and the alerts already sent about it can't be confused with this one.
            # Nor of one deleted for good (NUMBERED): alerts go by the number they had got to, and
            # would take this one for a bird they had told of.
            cur = self.con.execute(
                f"""INSERT INTO events (id, species_id, source_id, model_id, start_utc_ms, end_utc_ms, tz_offset_min,
                       local_date, local_hour, max_conf, mean_conf, hits, best_offset_ms, auto_status, status,
                       flags, origin, legacy_ref)
                   VALUES ({_next("events")}, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    species_id,
                    source_id,
                    model_id,
                    start_ms,
                    end_ms,
                    stamp.offset_min,
                    stamp.local_date,
                    stamp.local_hour,
                    max_conf,
                    mean_conf,
                    hits,
                    best_offset_ms,
                    status,
                    status,
                    flag_text,
                    origin,
                    legacy_ref,
                ),
            )
            event_id = int(cur.lastrowid)
            if status in COUNTED_STATUSES:
                self._count(stamp.local_date, stamp.local_hour, species_id, start_ms, max_conf)
                if origin != "import" and self._moved_near(species_id, start_ms, end_ms):
                    # (Another detection was moved to the bird while it was still singing.)
                    self._recount(self._count_once(species_id))
        return event_id

    def _count(
        self, local_date: str, local_hour: int, species_id: int, start_ms: int, max_conf: float
    ) -> None:
        self.con.execute(
            """INSERT INTO daily_species (local_date, species_id, events, first_utc_ms, last_utc_ms, max_conf)
               VALUES (?, ?, 1, ?, ?, ?)
               ON CONFLICT (local_date, species_id) DO UPDATE SET
                 events = events + 1,
                 first_utc_ms = min(first_utc_ms, excluded.first_utc_ms),
                 last_utc_ms = max(last_utc_ms, excluded.last_utc_ms),
                 max_conf = max(max_conf, excluded.max_conf)""",
            (local_date, species_id, start_ms, start_ms, max_conf),
        )
        self.con.execute(
            """INSERT INTO hourly_species (local_date, local_hour, species_id, events) VALUES (?, ?, ?, 1)
               ON CONFLICT (local_date, local_hour, species_id) DO UPDATE SET events = events + 1""",
            (local_date, local_hour, species_id),
        )

    def add_clip(
        self,
        event_id: int,
        path: str,
        *,
        codec: str,
        sample_rate: int,
        duration_ms: int,
        size_bytes: int,
        start_offset_ms: int = 0,
        external: bool = False,
        pinned: bool = False,
    ) -> int:
        cur = self.con.execute(
            f"""INSERT INTO clips (id, event_id, path, external, codec, sample_rate, duration_ms, bytes,
                   start_offset_ms, pinned, created_utc_ms)
                   VALUES ({_next("clips")}, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event_id,
                path,
                int(external),
                codec,
                sample_rate,
                duration_ms,
                size_bytes,
                start_offset_ms,
                int(pinned),
                now_utc_ms(),
            ),
        )
        return int(cur.lastrowid)

    def set_status(self, event_id: int, status: str) -> None:
        with self.transaction():
            row = self.con.execute(
                "SELECT local_date, species_id, status FROM events WHERE id = ?", (event_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"no event {event_id}")
            if row["status"] == status:
                return
            self.con.execute("UPDATE events SET status = ? WHERE id = ?", (status, event_id))
            self.recompute_rollups(row["local_date"], row["species_id"])

    # -- reviews ----------------------------------------------------------------------

    def record_review(
        self,
        event_id: int,
        verdict: str,
        *,
        request_id: str | None = None,
        species_id: int | None = None,
        source: str = "app",
        reason: str | None = None,
        user_id: int | None = None,
        batch: str | None = None,
        touched: set[tuple[str, int]] | None = None,
        created_utc_ms: int | None = None,
    ) -> ReviewResult:
        """Record a human verdict. Replaying the same ``request_id`` returns the first result.

        ``reason`` says why a "no" (see ``REASONS``); ``user_id`` who answered; ``batch`` ties the
        answers of a whole visit together. With ``touched``, the day counts are left to the caller
        (see ``_recount``), which is told which days and birds changed. ``created_utc_ms`` is when
        the answer was given, for one given before it came here (on a BirdNET-Pi); otherwise now.
        """
        if verdict not in ("yes", "no", "unsure"):
            raise ValueError(f"unknown verdict {verdict!r}")
        if reason is not None and (reason not in REASONS or verdict != "no" or species_id is not None):
            raise ValueError("a reason goes with a plain no")
        with self.transaction():
            if request_id is not None:
                prior = self.con.execute(
                    "SELECT r.id, r.event_id, r.verdict, r.batch, "
                    f"CASE WHEN instr(e.flags, '{COUNTED_ALREADY}') > 0 THEN 'verified' ELSE e.status END AS status "
                    "FROM reviews r "
                    "JOIN events e ON e.id = r.event_id WHERE r.request_id = ?",
                    (request_id,),
                ).fetchone()
                if prior is not None:
                    if prior["event_id"] != event_id or prior["verdict"] != verdict:
                        raise ValueError("request_id was already used for a different review")
                    count = 1
                    if prior["batch"]:
                        count = self.con.execute(
                            "SELECT count(*) FROM reviews WHERE batch = ?", (prior["batch"],)
                        ).fetchone()[0]
                    return ReviewResult(prior["id"], event_id, prior["status"], True, prior["batch"], count)
            if self.con.execute("SELECT 1 FROM events WHERE id = ?", (event_id,)).fetchone() is None:
                raise KeyError(f"no event {event_id}")
            when = created_utc_ms or now_utc_ms()
            cur = self.con.execute(
                "INSERT INTO reviews (id, event_id, verdict, species_id, request_id, source, created_utc_ms, reason, "
                f"batch, user_id) VALUES ({_next('reviews')}, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (event_id, verdict, species_id, request_id, source, when, reason, batch, user_id),
            )
            status = self._apply_reviews(event_id, touched)
            if status == "verified":
                # A person heard the bird: "never here", said of it before, gives way to that, and
                # so does having been dropped in Review.
                self.con.execute(
                    "DELETE FROM species_verdicts WHERE verdict = 'not_here' AND species_id = "
                    "(SELECT species_id FROM events WHERE id = ?)",
                    (event_id,),
                )
                heard = self.con.execute("SELECT species_id FROM events WHERE id = ?", (event_id,)).fetchone()
                if heard is not None:
                    self._overrule_question(heard[0], user_id=user_id, now_ms=when)
        return ReviewResult(int(cur.lastrowid), event_id, status, False, batch)

    def review_visit(
        self,
        lead_id: int,
        event_ids: list[int],
        verdict: str,
        *,
        request_id: str | None = None,
        species_id: int | None = None,
        reason: str | None = None,
        user_id: int | None = None,
    ) -> ReviewResult:
        """One answer for a whole visit: the detection someone listened to (``lead_id``) and the
        others of the visit (``event_ids``) get the same answer, as one batch that is taken back
        together. The days it touches are counted once each, however many detections there are.

        Only the one listened to is an answer of its own (source "app"); the rest are marked as
        following it ("visit"), so one listen never counts as many checks of the model."""
        others = [i for i in dict.fromkeys(int(i) for i in event_ids) if i != lead_id]
        batch = secrets.token_hex(8) if others else None
        touched: set[tuple[str, int]] = set()
        with self.transaction():
            lead = self.record_review(
                lead_id,
                verdict,
                request_id=request_id,
                species_id=species_id,
                reason=reason,
                user_id=user_id,
                batch=batch,
                touched=touched,
            )
            if lead.replayed:
                return lead
            for event_id in others:
                self.record_review(
                    event_id,
                    verdict,
                    species_id=species_id,
                    reason=reason,
                    user_id=user_id,
                    batch=batch,
                    source="visit",
                    touched=touched,
                )
            self._recount(touched)
        return ReviewResult(lead.review_id, lead_id, lead.status, False, batch, 1 + len(others))

    def undo_review(self, review_id: int) -> str:
        """Undo a review; the event falls back to the previous verdict or the engine's own status.
        An answer given for a whole visit is taken back from the whole visit."""
        with self.transaction():
            row = self.con.execute(
                "SELECT event_id, undone_utc_ms, batch FROM reviews WHERE id = ?", (review_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"no review {review_id}")
            together = [(review_id, row["event_id"])]
            if row["batch"]:
                together += [
                    (r["id"], r["event_id"])
                    for r in self.con.execute(
                        "SELECT id, event_id FROM reviews WHERE batch = ? AND id != ?",
                        (row["batch"], review_id),
                    )
                ]
            touched: set[tuple[str, int]] = set()
            now = now_utc_ms()
            status = ""
            for rid, event_id in together:
                self.con.execute(
                    "UPDATE reviews SET undone_utc_ms = ? WHERE id = ? AND undone_utc_ms IS NULL", (now, rid)
                )
                self._take_back_question("review_id = ?", (rid,))
                applied = self._apply_reviews(event_id, touched)
                self._restore_questions(event_id)
                if rid == review_id:
                    status = applied
            self._recount(touched)
            return status

    def take_back(self, review_id: int) -> int:
        """Take an answer back for good: the detection is left with no answer at all, however often
        it was answered before, and is the station's to settle again (where ``undo_review`` steps
        back to the answer before). The answer to a visit, taken back by the detection that was
        listened to, is taken back from every detection it still stands for. Returns how many
        detections were opened again."""
        with self.transaction():
            row = self.con.execute(
                "SELECT event_id, batch, source FROM reviews WHERE id = ?", (review_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"no review {review_id}")
            events = [row["event_id"]]
            if row["batch"] and row["source"] != "visit":
                events += [
                    r["event_id"]
                    for r in self.con.execute(
                        f"SELECT r.event_id FROM reviews r WHERE r.batch = ? AND r.event_id != ? AND {STANDING}",
                        (row["batch"], row["event_id"]),
                    )
                ]
            touched: set[tuple[str, int]] = set()
            now = now_utc_ms()
            for event_id in events:
                self._take_back_question(
                    "review_id IN (SELECT id FROM reviews WHERE event_id = ? AND undone_utc_ms IS NULL)",
                    (event_id,),
                )
                self.con.execute(
                    "UPDATE reviews SET undone_utc_ms = ? WHERE event_id = ? AND undone_utc_ms IS NULL",
                    (now, event_id),
                )
                self._apply_reviews(event_id, touched)
                self._restore_questions(event_id)
            self._recount(touched)
        return len(events)

    def _apply_reviews(self, event_id: int, touched: set[tuple[str, int]] | None = None) -> str:
        """Make the event say what its latest answer says. A "no" that names another bird moves the
        detection to that bird, as one a person identified, and remembers what the model said
        (``original_species_id``); undoing it, or a later answer, moves it back. A "no" because it
        wasn't a wild bird is marked so (the ``not_wild`` flag), which keeps it from counting
        against the bird. With ``touched``, the day counts are left to the caller. Returns what the
        answer makes of it: "verified" too for one moved to a bird that is counted at that moment
        already, which leaves the counts (``_count_once``)."""
        # The latest answer nobody took back stands; "not sure" leaves it to the engine again.
        latest = self.con.execute(
            "SELECT verdict, species_id, reason FROM reviews WHERE event_id = ? AND undone_utc_ms IS NULL "
            "ORDER BY id DESC LIMIT 1",
            (event_id,),
        ).fetchone()
        if latest is not None and latest["verdict"] == "unsure":
            latest = None
        ev = self.con.execute(
            "SELECT auto_status, status, local_date, species_id, original_species_id, flags FROM events "
            "WHERE id = ?",
            (event_id,),
        ).fetchone()
        heard_as = ev["original_species_id"] or ev["species_id"]  # the model's own answer
        corrected = (
            latest is not None and latest["verdict"] == "no" and latest["species_id"] not in (None, heard_as)
        )
        species = latest["species_id"] if corrected else heard_as
        if corrected:
            status = "verified"
        else:
            status = _VERDICT_STATUS[latest["verdict"]] if latest else ev["auto_status"]
        not_wild = status == "rejected" and latest["reason"] == "not_wild"
        flags = [f for f in (ev["flags"] or "").split(",") if f and f not in ("not_wild", COUNTED_ALREADY)]
        flags = ",".join([*flags, "not_wild"] if not_wild else flags)
        if species != ev["species_id"] or status != ev["status"] or flags != (ev["flags"] or ""):
            self.con.execute(
                "UPDATE events SET species_id = ?, original_species_id = ?, status = ?, flags = ? WHERE id = ?",
                (species, heard_as if corrected else None, status, flags, event_id),
            )
            changed = {(ev["local_date"], ev["species_id"]), (ev["local_date"], species)}
            for sid in {ev["species_id"], species}:
                changed |= self._count_once(sid)
            if touched is not None:
                touched |= changed
            else:
                for local_date, sid in changed:
                    self.recompute_rollups(local_date, sid)
        return status

    def _moved_near(self, species_id: int, start_ms: int, end_ms: int) -> bool:
        """Whether a detection someone moved to this bird is at this moment."""
        found = self.con.execute(
            "SELECT 1 FROM events INDEXED BY events_species_time WHERE species_id = ? AND start_utc_ms BETWEEN ? AND ? "
            "AND end_utc_ms >= ? AND original_species_id IS NOT NULL LIMIT 1",
            (species_id, start_ms - LONGEST_MS, end_ms + SAME_MOMENT_MS, start_ms - SAME_MOMENT_MS),
        )
        return found.fetchone() is not None

    def _count_once(self, species_id: int) -> set[tuple[str, int]]:
        """See to it that what people moved to this bird counts once. Several birds are heard at one
        moment, and a detection that turns out to be another of them than the model said is often
        beside that bird's own: had the model named it rightly, the two would have been one
        (``SAME_MOMENT_MS``). Then the bird's own counts, and the one moved to it is marked
        ``counted_already`` and left out; of several moved to it at one moment, the first counts.
        One whose neighbour no longer counts (answered no, taken back, deleted) counts again. What
        was moved on a BirdNET-Pi stays as it was counted there. Returns the days it changed."""
        moved = self.con.execute(
            "SELECT e.id, e.source_id, e.start_utc_ms, e.end_utc_ms, e.local_date, e.status, e.flags "
            "FROM events e INDEXED BY events_original CROSS JOIN reviews r ON r.event_id = e.id "
            f"WHERE e.original_species_id IS NOT NULL AND e.species_id = ? AND {STANDING} "
            "AND r.source NOT LIKE 'import%' ORDER BY e.source_id, e.start_utc_ms, e.id",
            (species_id,),
        ).fetchall()
        together: list[list[sqlite3.Row]] = []  # those of one moment
        until = 0
        for r in moved:
            near = together and together[-1][0]["source_id"] == r["source_id"]
            if near and r["start_utc_ms"] - until <= SAME_MOMENT_MS:
                together[-1].append(r)
                until = max(until, r["end_utc_ms"])
            else:
                together.append([r])
                until = r["end_utc_ms"]
        touched: set[tuple[str, int]] = set()
        for rows in together:
            first, last = rows[0]["start_utc_ms"], max(r["end_utc_ms"] for r in rows)
            own = self.con.execute(
                "SELECT 1 FROM events INDEXED BY events_species_time WHERE species_id = ? "
                f"AND start_utc_ms BETWEEN ? AND ? AND end_utc_ms >= ? AND source_id = ? AND status IN {COUNTED} "
                f"AND id NOT IN ({','.join('?' * len(rows))}) LIMIT 1",
                (
                    species_id,
                    first - LONGEST_MS,
                    last + SAME_MOMENT_MS,
                    first - SAME_MOMENT_MS,
                    rows[0]["source_id"],
                    *(r["id"] for r in rows),
                ),
            ).fetchone()
            for n, r in enumerate(rows):
                again = own is not None or n > 0
                flags = [f for f in (r["flags"] or "").split(",") if f and f != COUNTED_ALREADY]
                now = ("rejected" if again else "verified", ",".join(flags + [COUNTED_ALREADY] * again))
                if now != (r["status"], r["flags"] or ""):
                    self.con.execute("UPDATE events SET status = ?, flags = ? WHERE id = ?", (*now, r["id"]))
                    touched.add((r["local_date"], species_id))
        return touched

    def count_once(self) -> int:
        """The same for every bird, once, for what was moved before a moved detection was counted so.
        Returns how many days' counts it changed."""
        if self.get_meta(COUNTED_ONCE):
            return 0
        with self.transaction():
            touched: set[tuple[str, int]] = set()
            for (species_id,) in self.con.execute(
                "SELECT DISTINCT species_id FROM events WHERE original_species_id IS NOT NULL"
            ).fetchall():
                touched |= self._count_once(species_id)
            self._recount(touched)
            self.set_meta(COUNTED_ONCE, "1")
            if touched:
                self.bump_meta(INSIGHTS_BASIS)
        return len(touched)

    def settle_question(
        self,
        species_id: int,
        outcome: str,
        *,
        review_id: int | None = None,
        user_id: int | None = None,
        now_ms: int,
    ) -> None:
        """What the answers in Review came to for a whole bird (``review_birds``): "dropped" (said
        no to each recording played) or "left" (nothing left to play, and left out)."""
        with self.transaction():
            nos, conf, hits = self.con.execute(
                "SELECT count(*), coalesce(max(max_conf), 0), coalesce(max(hits), 0) FROM events "
                "WHERE coalesce(original_species_id, species_id) = ? "
                "AND (status = 'rejected' OR original_species_id IS NOT NULL)",
                (species_id,),
            ).fetchone()
            row = self._question(species_id)
            self.con.execute(
                "INSERT OR REPLACE INTO review_birds (species_id, outcome, review_id, nos, best_conf, "
                "best_hits, before, user_id, at_utc_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    species_id,
                    outcome,
                    review_id,
                    nos,
                    conf,
                    hits,
                    json.dumps(dict(row)) if row else None,
                    user_id,
                    now_ms,
                ),
            )

    def list_again(self, species_id: int) -> None:
        """Take "Leave it out" back: the bird is in Review's list again."""
        with self.transaction():
            self._take_back_question("species_id = ? AND outcome = 'left'", (species_id,))

    def _question(self, species_id: int) -> sqlite3.Row | None:
        return self.con.execute(
            "SELECT outcome, review_id, nos, best_conf, best_hits, before, user_id, at_utc_ms FROM review_birds "
            "WHERE species_id = ?",
            (species_id,),
        ).fetchone()

    def _overrule_question(self, species_id: int, *, user_id: int | None, now_ms: int) -> None:
        """A yes to one of its recordings, or the owner's word on the whole bird (yes or never), takes
        the place of what the answers in Review had come to for it (dropped, or left out). That is
        kept, not forgotten: an Undo has to give back exactly what was there (``_restore_question``)."""
        row = self._question(species_id)
        if row is None or row["outcome"] == "overruled":
            return
        self.con.execute(
            "UPDATE review_birds SET outcome = 'overruled', review_id = NULL, before = ?, user_id = ?, "
            "at_utc_ms = ? WHERE species_id = ?",
            (json.dumps(dict(row)), user_id, now_ms, species_id),
        )

    def _restore_question(self, species_id: int) -> None:
        """What was overruled stands again, once nothing overrules it: no yes to a recording of the
        bird, and no word from its owner on the bird itself."""
        row = self.con.execute(
            "SELECT before FROM review_birds WHERE species_id = ? AND outcome = 'overruled'", (species_id,)
        ).fetchone()
        if row is None:
            return
        if self.con.execute(
            "SELECT 1 FROM species_verdicts WHERE species_id = ? AND verdict IN ('here', 'not_here') UNION ALL "
            f"SELECT 1 FROM events WHERE species_id = ? AND {CONFIRMED} LIMIT 1",
            (species_id, species_id),
        ).fetchone():
            return
        self._take_back_question("species_id = ? AND outcome = 'overruled'", (species_id,))

    def _restore_questions(self, event_id: int) -> None:
        """After an answer to this detection was taken back: see ``_restore_question``."""
        row = self.con.execute(
            "SELECT species_id, original_species_id FROM events WHERE id = ?", (event_id,)
        ).fetchone()
        for species_id in {*(row or ())} - {None}:
            self._restore_question(species_id)

    def _take_back_question(self, where: str, args: tuple) -> None:
        """An answer that settled a bird's question is taken back: what it had come to before that
        answer stands again, if anything."""
        for species_id, before in self.con.execute(
            f"SELECT species_id, before FROM review_birds WHERE {where}", args
        ).fetchall():
            self.con.execute("DELETE FROM review_birds WHERE species_id = ?", (species_id,))
            if before:
                was = {"species_id": species_id, **json.loads(before)}
                self.con.execute(
                    f"INSERT INTO review_birds ({', '.join(was)}) VALUES ({', '.join('?' * len(was))})",
                    tuple(was.values()),
                )

    # -- recordings -------------------------------------------------------------------

    def pin_clips(self, event_ids: list[int], pinned: bool) -> int:
        """Pin (or unpin) these detections' recordings: a pinned one is never tidied away, and leads
        its bird's best recordings. Returns how many recordings changed."""
        changed = 0
        with self.transaction():
            for chunk in _chunks(event_ids):
                marks = ",".join("?" * len(chunk))
                changed += self.con.execute(
                    f"UPDATE clips SET pinned = ? WHERE event_id IN ({marks}) AND pinned != ?",
                    (int(pinned), *chunk, int(pinned)),
                ).rowcount
        return changed

    def pin_recordings(self, clip_ids: list[int], pinned: bool) -> int:
        """Pin (or unpin) these very recordings, of a detection that has several. Returns how many
        changed."""
        changed = 0
        with self.transaction():
            for chunk in _chunks(clip_ids):
                marks = ",".join("?" * len(chunk))
                changed += self.con.execute(
                    f"UPDATE clips SET pinned = ? WHERE id IN ({marks}) AND pinned != ?",
                    (int(pinned), *chunk, int(pinned)),
                ).rowcount
        return changed

    # -- deleting, with thirty days to change your mind ----------------------------------

    def move_to_deleted(self, event_ids: list[int], *, user_id: int | None, now_ms: int) -> dict:
        """Take these detections out of ``events`` and keep them, with their recordings, reviews
        and links, in the ``deleted_*`` tables. Counts are redone for the birds and days they
        touched. Returns ``{"events": n, "species": {...}, "clips": [(path, external), ...]}``; moving
        the recordings' files is the caller's job (``wrennie.recordings``)."""
        cols = _EVENT_COLUMNS
        out: dict = {"events": 0, "species": set(), "clips": []}
        touched: set[tuple[str, int]] = set()
        with self.transaction():
            for chunk in _chunks(event_ids):
                marks = ",".join("?" * len(chunk))
                rows = self.con.execute(
                    f"SELECT id, local_date, species_id, original_species_id FROM events WHERE id IN ({marks})",
                    chunk,
                ).fetchall()
                if not rows:
                    continue
                found = [r["id"] for r in rows]
                marks = ",".join("?" * len(found))
                for r in rows:
                    touched.add((r["local_date"], r["species_id"]))
                    out["species"].add(r["species_id"])
                    if r["original_species_id"]:
                        out["species"].add(r["original_species_id"])
                self.con.execute(
                    f"INSERT INTO deleted_events (id, deleted_utc_ms, deleted_by, {cols}) "
                    f"SELECT id, ?, ?, {cols} FROM events WHERE id IN ({marks})",
                    (now_ms, user_id, *found),
                )
                renumbered = self._keep_deleted(
                    "clips",
                    "event_id, path, external, codec, sample_rate, duration_ms, bytes, start_offset_ms, pinned, "
                    "created_utc_ms",
                    found,
                )
                self._keep_deleted(
                    "reviews",
                    "event_id, verdict, species_id, request_id, source, created_utc_ms, undone_utc_ms, reason, batch, "
                    "user_id",
                    found,
                )
                self.con.execute(
                    "INSERT OR REPLACE INTO deleted_note_links (note_id, event_id) "
                    f"SELECT id, event_id FROM notes WHERE event_id IN ({marks})",
                    found,
                )
                self.con.execute(
                    "INSERT OR REPLACE INTO deleted_legacy (file_name, event_id, at_utc_ms, conf, clip_id) "
                    "SELECT file_name, event_id, at_utc_ms, conf, clip_id FROM legacy_detections "
                    f"WHERE event_id IN ({marks})",
                    found,
                )
                self.con.executemany(
                    f"UPDATE deleted_legacy SET clip_id = ? WHERE clip_id = ? AND event_id IN ({marks})",
                    [(new, number, *found) for number, new in renumbered.items()],
                )
                self.con.execute(
                    "INSERT OR IGNORE INTO deleted_legacy (file_name, event_id) "
                    f"SELECT legacy_ref, id FROM events WHERE id IN ({marks}) AND legacy_ref IS NOT NULL",
                    found,
                )
                out["clips"] += [
                    (r["path"], bool(r["external"]))
                    for r in self.con.execute(
                        f"SELECT path, external FROM clips WHERE event_id IN ({marks})", found
                    )
                ]
                # Alerts about them: nothing more goes out, and a later detection that happens to
                # get the same number isn't mistaken for one already told about.
                self.con.execute(
                    f"UPDATE outbox SET status = 'skipped' WHERE event_id IN ({marks}) "
                    "AND status IN ('pending', 'sending')",
                    found,
                )
                self.con.execute(
                    "UPDATE outbox SET dedupe_key = dedupe_key || ':deleted:' || id, event_id = NULL "
                    f"WHERE event_id IN ({marks})",
                    found,
                )
                self.con.execute(f"DELETE FROM events WHERE id IN ({marks})", found)
                out["events"] += len(found)
            for species_id in out["species"]:
                touched |= self._count_once(species_id)
            self._recount(touched)
            if out["events"]:
                self.bump_meta(INSIGHTS_BASIS)
        return out

    def _keep_deleted(self, table: str, columns: str, event_ids: list[int]) -> dict[int, int]:
        """Copy what these detections have in ``table`` (their recordings or answers) to Recently
        deleted, under the same numbers. An earlier version could give a number out again while the
        first to have it was still there: that row gets a new one. Returns ``{number: new one}``."""
        marks = ",".join("?" * len(event_ids))
        taken = [
            r[0]
            for r in self.con.execute(
                f"SELECT id FROM {table} WHERE event_id IN ({marks}) AND id IN (SELECT id FROM deleted_{table})",
                event_ids,
            )
        ]
        renumbered = {}
        for number in taken:
            renumbered[number] = self.con.execute(
                f"INSERT INTO deleted_{table} (id, {columns}) SELECT {_next(table)}, {columns} FROM {table} WHERE id = ?",
                (number,),
            ).lastrowid
        self.con.execute(
            f"INSERT INTO deleted_{table} (id, {columns}) SELECT id, {columns} FROM {table} "
            f"WHERE event_id IN ({marks}) AND id NOT IN ({','.join('?' * len(taken))})",
            (*event_ids, *taken),
        )
        return renumbered

    def restore_deleted(self, event_ids: list[int]) -> dict:
        """Put deleted detections back as they were. One whose number has been taken since gets a
        new one (and is marked so it isn't announced as news). Returns ``{"events": n, "species":
        {...}, "clips": [(old path, new path or None, external), ...], "ids": {old: new}}``."""
        cols = _EVENT_COLUMNS
        out: dict = {"events": 0, "species": set(), "clips": [], "ids": {}}
        touched: set[tuple[str, int]] = set()
        with self.transaction():
            for chunk in _chunks(event_ids):
                marks = ",".join("?" * len(chunk))
                for row in self.con.execute(
                    f"SELECT * FROM deleted_events WHERE id IN ({marks}) ORDER BY id", chunk
                ).fetchall():
                    old = row["id"]
                    taken = self.con.execute("SELECT 1 FROM events WHERE id = ?", (old,)).fetchone()
                    if taken is None:
                        self.con.execute(
                            f"INSERT INTO events (id, {cols}) SELECT id, {cols} FROM deleted_events WHERE id = ?",
                            (old,),
                        )
                        new = old
                    else:
                        flags = ",".join(f for f in (row["flags"], "restored") if f)
                        new = int(
                            self.con.execute(
                                f"INSERT INTO events (id, {cols}) SELECT {_next('events')}, {cols} "
                                "FROM deleted_events WHERE id = ?",
                                (old,),
                            ).lastrowid
                        )
                        self.con.execute("UPDATE events SET flags = ? WHERE id = ?", (flags, new))
                    out["ids"][old] = new
                    renumbered: dict[int, int] = {}  # each recording's number then, and now
                    for clip in self.con.execute(
                        "SELECT * FROM deleted_clips WHERE event_id = ? ORDER BY id", (old,)
                    ).fetchall():
                        path = clip["path"]
                        moved = None
                        if new != old and not clip["external"]:
                            # Its file is named after the event: give it a name with the new number.
                            folder, _, name = path.rpartition("/")
                            suffix = name[name.rfind(".") :] if "." in name else ""
                            moved = recording_name(folder, new, suffix).lstrip("/")
                        renumbered[clip["id"]] = self.con.execute(
                            "INSERT INTO clips (id, event_id, path, external, codec, sample_rate, duration_ms, bytes, "
                            f"start_offset_ms, pinned, created_utc_ms) VALUES ({_next('clips')}, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                new,
                                moved or path,
                                clip["external"],
                                clip["codec"],
                                clip["sample_rate"],
                                clip["duration_ms"],
                                clip["bytes"],
                                clip["start_offset_ms"],
                                clip["pinned"],
                                clip["created_utc_ms"],
                            ),
                        ).lastrowid
                        out["clips"].append((path, moved, bool(clip["external"])))
                    self.con.execute(
                        "INSERT INTO reviews (id, event_id, verdict, species_id, request_id, source, created_utc_ms, "
                        f"undone_utc_ms, reason, batch, user_id) SELECT {_next('reviews')} + row_number() OVER (ORDER BY "
                        "d.id) - 1, ?, verdict, species_id, request_id, source, created_utc_ms, undone_utc_ms, reason, "
                        "batch, (SELECT id FROM users WHERE id = d.user_id) FROM deleted_reviews d WHERE d.event_id = ?",
                        (new, old),
                    )
                    self.con.execute(
                        "UPDATE notes SET event_id = ? WHERE event_id IS NULL AND id IN "
                        "(SELECT note_id FROM deleted_note_links WHERE event_id = ?)",
                        (new, old),
                    )
                    self.con.execute(
                        "INSERT OR IGNORE INTO legacy_detections (file_name, event_id, at_utc_ms, conf, clip_id) "
                        "SELECT file_name, ?, at_utc_ms, conf, clip_id FROM deleted_legacy WHERE event_id = ?",
                        (new, old),
                    )
                    linked = self.con.execute(
                        "SELECT file_name, clip_id FROM legacy_detections WHERE event_id = ? AND clip_id IS NOT NULL",
                        (new,),
                    ).fetchall()
                    self.con.executemany(
                        "UPDATE legacy_detections SET clip_id = ? WHERE file_name = ?",
                        [
                            (renumbered[clip], name)
                            for name, clip in linked
                            if renumbered.get(clip, clip) != clip
                        ],
                    )
                    self.con.execute("DELETE FROM deleted_legacy WHERE event_id = ?", (old,))
                    self.con.execute("DELETE FROM deleted_events WHERE id = ?", (old,))
                    touched.add((row["local_date"], row["species_id"]))
                    out["species"].add(row["species_id"])
                    if row["original_species_id"]:
                        out["species"].add(row["original_species_id"])
                    out["events"] += 1
            for species_id in out["species"]:
                touched |= self._count_once(species_id)
            self._recount(touched)
            if out["events"]:
                self.bump_meta(INSIGHTS_BASIS)
        return out

    def purge_deleted(self, *, before_ms: int | None = None, event_ids: list[int] | None = None) -> dict:
        """Forget deleted detections for good: those deleted before ``before_ms``, or these ones.
        Returns ``{"events": n, "clips": [(path, external), ...]}`` (the files are the caller's to
        remove). What came from a BirdNET-Pi stays listed in ``deleted_legacy``, so importing its
        history again doesn't bring it back."""
        out: dict = {"events": 0, "clips": []}
        with self.transaction():
            if event_ids is None:
                event_ids = [
                    r[0]
                    for r in self.con.execute(
                        "SELECT id FROM deleted_events WHERE deleted_utc_ms < ?", (before_ms or 0,)
                    )
                ]
            if event_ids:
                note_highest(self.con)
            for chunk in _chunks(event_ids):
                marks = ",".join("?" * len(chunk))
                out["clips"] += [
                    (r["path"], bool(r["external"]))
                    for r in self.con.execute(
                        f"SELECT path, external FROM deleted_clips WHERE event_id IN ({marks})", chunk
                    )
                ]
                out["events"] += self.con.execute(
                    f"DELETE FROM deleted_events WHERE id IN ({marks})", chunk
                ).rowcount
        return out

    # -- recordings deleted on their own (the detection stays) -----------------------------

    def move_recordings_to_deleted(
        self,
        event_ids: list[int] | None = None,
        *,
        species_id: int | None = None,
        keep_pinned: bool = False,
        user_id: int | None,
        now_ms: int,
    ) -> dict:
        """Take recordings out of ``clips`` and keep them in ``deleted_recordings``: those of these
        detections, or every recording of one bird (``keep_pinned`` leaves its pinned ones). The
        detections stay as they are. Returns ``{"recordings": n, "bytes": n, "clips": [(path,
        external), ...]}``; moving the files is the caller's job (``wrennie.recordings``)."""
        out: dict = {"recordings": 0, "bytes": 0, "clips": []}
        if species_id is not None:
            picks = [("c.species_id = ?" + (" AND c.pinned = 0" if keep_pinned else ""), [species_id])]
        else:
            picks = [
                (f"c.event_id IN ({','.join('?' * len(chunk))})", chunk) for chunk in _chunks(event_ids or [])
            ]
        with self.transaction():
            for where, args in picks:
                rows = self.con.execute(
                    f"SELECT c.path, c.external, c.bytes FROM clips c WHERE {where}", args
                ).fetchall()
                if not rows:
                    continue
                self.con.execute(
                    "INSERT INTO deleted_recordings (event_id, species_id, deleted_utc_ms, deleted_by, path, external, "
                    "codec, sample_rate, duration_ms, bytes, start_offset_ms, pinned, created_utc_ms) "
                    "SELECT c.event_id, coalesce(c.species_id, (SELECT species_id FROM events WHERE id = c.event_id)), "
                    "?, ?, c.path, c.external, c.codec, c.sample_rate, c.duration_ms, c.bytes, c.start_offset_ms, "
                    f"c.pinned, c.created_utc_ms FROM clips c WHERE {where}",
                    (now_ms, user_id, *args),
                )
                self.con.execute(f"DELETE FROM clips AS c WHERE {where}", args)
                out["recordings"] += len(rows)
                out["bytes"] += sum(r["bytes"] for r in rows if not r["external"])
                out["clips"] += [(r["path"], bool(r["external"])) for r in rows]
            if out["recordings"]:
                self.bump_meta(INSIGHTS_BASIS)
        return out

    @staticmethod
    def _which_recordings(
        before_ms: int | None, deleted_utc_ms: int | None, species_id: int | None
    ) -> tuple[str, list]:
        where, args = [], []
        if before_ms is not None:
            where.append("deleted_utc_ms < ?")
            args.append(before_ms)
        if deleted_utc_ms is not None:
            where.append("deleted_utc_ms = ?")
            args.append(deleted_utc_ms)
        if species_id is not None:
            where.append("species_id = ?")
            args.append(species_id)
        return (" WHERE " + " AND ".join(where)) if where else "", args

    def restore_recordings(self, *, deleted_utc_ms: int | None = None, species_id: int | None = None) -> dict:
        """Put back recordings deleted on their own: those deleted at ``deleted_utc_ms`` (of one bird,
        with ``species_id``), or all of them. A recording whose detection has been deleted since
        joins it in Recently deleted; one whose detection is gone for good can't come back. Returns
        ``{"recordings": n, "clips": [(path, external, "back" | "waiting" | "gone" | "kept"), ...]}``."""
        where, args = self._which_recordings(None, deleted_utc_ms, species_id)
        columns = (
            "path, external, codec, sample_rate, duration_ms, bytes, start_offset_ms, pinned, created_utc_ms"
        )
        out: dict = {"recordings": 0, "clips": []}
        with self.transaction():
            for row in self.con.execute(
                f"SELECT * FROM deleted_recordings{where} ORDER BY id", args
            ).fetchall():
                values = (row["event_id"], *(row[c.strip()] for c in columns.split(",")))
                marks = ",".join("?" * len(values))
                if self.con.execute("SELECT 1 FROM events WHERE id = ?", (row["event_id"],)).fetchone():
                    added = self.con.execute(
                        f"INSERT OR IGNORE INTO clips (id, event_id, {columns}) VALUES ({_next('clips')}, {marks})",
                        values,
                    ).rowcount
                    # (a recording already there under that name is left alone, and so is its file)
                    fate = "back" if added else "kept"
                    out["recordings"] += added
                elif self.con.execute(
                    "SELECT 1 FROM deleted_events WHERE id = ?", (row["event_id"],)
                ).fetchone():
                    self.con.execute(
                        f"INSERT INTO deleted_clips (id, event_id, {columns}) VALUES ({_next('clips')}, {marks})",
                        values,
                    )
                    fate = "waiting"
                else:
                    fate = "gone"
                out["clips"].append((row["path"], bool(row["external"]), fate))
                self.con.execute("DELETE FROM deleted_recordings WHERE id = ?", (row["id"],))
            if out["recordings"]:
                self.bump_meta(INSIGHTS_BASIS)
        return out

    def purge_recordings(
        self,
        *,
        before_ms: int | None = None,
        deleted_utc_ms: int | None = None,
        species_id: int | None = None,
    ) -> dict:
        """Forget recordings deleted on their own, for good: those deleted before ``before_ms``, or
        at ``deleted_utc_ms`` (of one bird, with ``species_id``). Returns ``{"recordings": n,
        "clips": [(path, external), ...]}`` (the files are the caller's to remove)."""
        where, args = self._which_recordings(before_ms, deleted_utc_ms, species_id)
        with self.transaction():
            clips = [
                (r["path"], bool(r["external"]))
                for r in self.con.execute(f"SELECT path, external FROM deleted_recordings{where}", args)
            ]
            self.con.execute(f"DELETE FROM deleted_recordings{where}", args)
        return {"recordings": len(clips), "clips": clips}

    # -- sounds that aren't birds ------------------------------------------------------------

    def add_other_sound(
        self,
        label: str,
        *,
        source_id: int,
        start_ms: int,
        end_ms: int,
        stamp: LocalStamp,
        max_conf: float,
        hits: int,
    ) -> int:
        """Note a sound that isn't a bird (a dog, an engine, a siren), apart from the detections."""
        cur = self.con.execute(
            "INSERT INTO other_sounds (label, source_id, start_utc_ms, end_utc_ms, local_date, local_hour, max_conf, "
            "hits) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (label, source_id, start_ms, end_ms, stamp.local_date, stamp.local_hour, max_conf, hits),
        )
        return int(cur.lastrowid)

    def prune_other_sounds(self, before_ms: int) -> int:
        """Forget other sounds noted before ``before_ms``."""
        return self.con.execute("DELETE FROM other_sounds WHERE start_utc_ms < ?", (before_ms,)).rowcount

    def sound_recordings_in_hour(
        self, label: str, local_date: str, local_hour: int
    ) -> list[tuple[int, float, str]]:
        """The recordings kept of one kind of sound in one hour: (its number, how clear, its file),
        the faintest first."""
        return [
            (row[0], row[1], row[2])
            for row in self.con.execute(
                "SELECT id, max_conf, clip_path FROM other_sounds WHERE local_date = ? AND label = ? "
                "AND local_hour = ? AND clip_path IS NOT NULL ORDER BY max_conf, id DESC",
                (local_date, label, local_hour),
            )
        ]

    def set_sound_recording(
        self, sound_id: int, path: str, *, codec: str, duration_ms: int, size_bytes: int
    ) -> None:
        self.con.execute(
            "UPDATE other_sounds SET clip_path = ?, clip_codec = ?, clip_ms = ?, clip_bytes = ? WHERE id = ?",
            (path, codec, duration_ms, size_bytes, sound_id),
        )

    def drop_sound_recordings(
        self, *, before_ms: int | None = None, sound_id: int | None = None
    ) -> list[str]:
        """Forget the recordings of sounds noted before ``before_ms`` (or of one sound, or of every
        sound with neither): the notes stay. Returns their files, for whoever deletes them."""
        where = "clip_path IS NOT NULL"
        args: list[int] = []
        if before_ms is not None:
            where += " AND start_utc_ms < ?"
            args.append(before_ms)
        if sound_id is not None:
            where += " AND id = ?"
            args.append(sound_id)
        paths = [
            row[0] for row in self.con.execute(f"SELECT clip_path FROM other_sounds WHERE {where}", args)
        ]
        if paths:
            self.con.execute(
                "UPDATE other_sounds SET clip_path = NULL, clip_codec = NULL, clip_ms = NULL, clip_bytes = NULL "
                f"WHERE {where}",
                args,
            )
        return paths

    def _recount(self, touched: set[tuple[str, int]]) -> None:
        """Redo the day and hour counts for these (day, bird) pairs; a bird with many of them is
        counted afresh in one go."""
        by_species: dict[int, list[str]] = {}
        for local_date, species_id in touched:
            by_species.setdefault(species_id, []).append(local_date)
        for species_id, dates in by_species.items():
            if len(dates) > 60:
                self._recompute_species(species_id)
            else:
                for local_date in dates:
                    self.recompute_rollups(local_date, species_id)

    # -- a bird's standing ------------------------------------------------------------

    def set_verdict(
        self,
        species_id: int,
        verdict: str | None,
        *,
        user_id: int | None,
        now_ms: int,
        min_conf: float = 0.7,
        min_hits: int = MIN_HITS,
        single_hit_conf: float = SINGLE_HIT_CONF,
    ) -> dict[str, int]:
        """The owner's word on a whole species ("here", "not_here" or "unsure"; None takes it back),
        applied at once to its history: its detections are counted or held back to match."""
        if verdict not in ("here", "not_here", "unsure", None):
            raise ValueError(f"unknown verdict {verdict!r}")
        with self.transaction():
            if verdict is None:
                self.con.execute("DELETE FROM species_verdicts WHERE species_id = ?", (species_id,))
            else:
                self.con.execute(
                    "INSERT INTO species_verdicts (species_id, verdict, user_id, updated_utc_ms) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT (species_id) DO UPDATE SET verdict = excluded.verdict, user_id = excluded.user_id, "
                    "updated_utc_ms = excluded.updated_utc_ms",
                    (species_id, verdict, user_id, now_ms),
                )
            if verdict in ("here", "not_here"):  # the owner's word on the bird settles it, while it stands
                self._overrule_question(species_id, user_id=user_id, now_ms=now_ms)
            else:
                self._restore_question(species_id)
        return self.resettle(species_id, min_conf, min_hits=min_hits, single_hit_conf=single_hit_conf)

    def resettle(
        self,
        species_id: int,
        min_conf: float = 0.7,
        *,
        min_hits: int = MIN_HITS,
        single_hit_conf: float = SINGLE_HIT_CONF,
        rollups: bool = True,
    ) -> dict[str, int]:
        """Re-apply a bird's standing to its events that no review has decided.

        Runs after an import and whenever the bird's standing may have changed (an answer, its
        owner's word on it, another day heard clearly). Nothing counts of a bird said never to be
        here (or dropped in Review), and all of it is given back when that is taken back. What was
        heard when the bird was only possible here counts once it is on the list, and what was
        heard when it was unlikely counts near a time its owner said yes to it (``wrennie.likely``);
        when neither holds any more, it waits again. A bird known here counts on one detection, and
        once it no longer is (its only yes undone, "here" taken back) those wait again. See
        ``detect.events.settle``, which does the same for a detection as it arrives.

        A bird's own score to count from holds for what it hears from then on. Where its owner has
        it hold for what was heard before as well (``score_past``), what scored under it is held
        back here (``UNDER_SCORE``), and given back exactly as it was once the score is lowered or
        that is taken back. Not what came over from a BirdNET-Pi: another model scored that.
        """
        evidence = {"min_hits": min_hits, "single_hit_conf": single_hit_conf}
        own = self.con.execute(
            "SELECT min_conf, score_past FROM species_prefs WHERE species_id = ?", (species_id,)
        ).fetchone()
        floor = None  # what the station's own detections must have scored, whenever they were heard
        if own is not None and own["min_conf"] is not None:
            min_conf = own["min_conf"]  # the bird's own score to count from, where it has one
            floor = min_conf if own["score_past"] else None
        # Detections no person has decided: no answer stands, or the one that does is "not sure".
        undecided = (
            "species_id = ? AND NOT EXISTS (SELECT 1 FROM reviews r WHERE r.event_id = events.id "
            f"AND {STANDING} AND r.verdict != 'unsure')"
        )
        add = "flags = CASE WHEN flags = '' THEN '{0}' ELSE flags || ',{0}' END"
        drop = "flags = trim(replace(',' || flags || ',', ',{0},', ','), ',')"
        counts = "auto_status = 'confirmed', status = 'confirmed'"
        waits = "auto_status = 'unconfirmed', status = 'unconfirmed'"
        unlikely, possible = f"instr(flags, '{UNLIKELY}') > 0", f"instr(flags, '{POSSIBLE}') > 0"
        strong = f"(hits >= ? OR max_conf >= ? OR instr(flags, '{BIRDNETPI_WORD}') > 0)"
        free = f"instr(flags, '{UNDER_SCORE}') = 0"  # not held back for its score
        out = dict.fromkeys(RESETTLED, 0)

        def hold_under() -> int:
            """Hold back what scored under the bird's own score, where that holds for the past."""
            if floor is None:
                return 0
            return self.con.execute(
                f"UPDATE events SET {waits}, flags = CASE WHEN NOT {free} THEN flags "
                f"WHEN flags = '' THEN '{UNDER_SCORE}' ELSE flags || ',{UNDER_SCORE}' END "
                f"WHERE {undecided} AND auto_status = 'confirmed' AND original_species_id IS NULL "
                "AND origin != 'import' AND max_conf < ?",
                (species_id, floor),
            ).rowcount

        with self.transaction():
            if own is not None:  # (first: what doesn't count for its score doesn't vouch for its bird)
                out["given_back"] = self.con.execute(
                    "UPDATE events SET auto_status = 'confirmed', "
                    "status = CASE WHEN status = 'unconfirmed' THEN 'confirmed' ELSE status END, "
                    f"{drop.format(UNDER_SCORE)} WHERE species_id = ? AND original_species_id IS NULL "
                    f"AND NOT {free} AND (? IS NULL OR max_conf >= ?)",
                    (species_id, floor, floor),
                ).rowcount
                out["under"] = hold_under()
            standing = species_standing(self.con, species_id, **evidence)
            if species_id in standing.doubted:
                out["doubted"] = self.con.execute(
                    f"UPDATE events SET {waits}, {add.format('doubted')} "
                    f"WHERE {undecided} AND auto_status = 'confirmed'",
                    (species_id,),
                ).rowcount
            else:
                out["restored"] = self.con.execute(
                    f"UPDATE events SET {counts}, {drop.format('doubted')} "
                    f"WHERE {undecided} AND instr(flags, 'doubted') > 0",
                    (species_id,),
                ).rowcount
                if out["restored"]:  # detections given back count toward its standing again
                    out["under"] += hold_under()
                    standing = species_standing(self.con, species_id, **evidence)
                known = species_id in standing.established
                # Whether a detection of a bird that wasn't likely here that week is let past: of an
                # unlikely one by its owner's word, around the time of year it was given
                # (``queries.past_filter_sql``); of a possible one by being on the list.
                listed = int(species_id in standing.listed)
                past = (
                    f"(CASE WHEN {unlikely} THEN {past_filter_sql(self.con, species_id)} "
                    f"WHEN {possible} THEN {listed} ELSE 1 END)"
                )
                out["established"] += self.con.execute(
                    f"UPDATE events SET {counts} WHERE {undecided} AND auto_status = 'unconfirmed' "
                    f"AND ({unlikely} OR {possible}) AND {free} AND {strong} AND {past}",
                    (species_id, min_hits, single_hit_conf),
                ).rowcount
                out["withdrawn"] += self.con.execute(
                    f"UPDATE events SET {waits}, {drop.format('established')} "
                    f"WHERE {undecided} AND auto_status = 'confirmed' AND NOT {past}",
                    (species_id,),
                ).rowcount
                if not known and out["established"]:  # what counts now may make it known here
                    known = species_id in species_standing(self.con, species_id, **evidence).established
                if known:
                    out["established"] += self.con.execute(
                        f"UPDATE events SET {counts}, {add.format('established')} "
                        f"WHERE {undecided} AND auto_status = 'unconfirmed' AND {free} AND max_conf >= ? AND {past}",
                        (species_id, min_conf),
                    ).rowcount
                else:
                    out["withdrawn"] += self.con.execute(
                        f"UPDATE events SET {waits}, {drop.format('established')} "
                        f"WHERE {undecided} AND {free} AND instr(flags, 'established') > 0",
                        (species_id,),
                    ).rowcount
                out["under"] += hold_under()  # (what the steps above gave back, and scored under it)
            moved = self._count_once(species_id)
            if rollups and any(out.values()):
                self._recompute_species(species_id)
            elif rollups:
                self._recount(moved)
        return out

    def remark(
        self,
        species_id: int,
        moves: list[tuple[int, str, str, bool]],
        min_conf: float = 0.7,
        *,
        min_hits: int = MIN_HITS,
        single_hit_conf: float = SINGLE_HIT_CONF,
    ) -> dict[str, int]:
        """Change the marks on a bird's detections that say how likely it was here when it was heard
        (``moves``: the BirdNET week, the flags they have, the flags they get, and whether they came
        over from a BirdNET-Pi), and settle them by what they are now. One that only its mark held
        back is clear by itself once that is gone. A bird with very many is gone through some
        thousands at a time; stopped half-way, the marks it has are right and the rest are done when
        it is looked at again. Until its days are counted up afresh at the end, the bird is noted as
        owed that (``unsettled``): with its marks all in place, nothing else would tell."""
        owed = f"{SETTLING}{species_id}"
        self.con.execute(
            "CREATE TEMP TABLE IF NOT EXISTS remarks (week INTEGER, flags TEXT, imported INTEGER, now TEXT, "
            "free INTEGER, PRIMARY KEY (week, flags, imported)) WITHOUT ROWID"
        )
        self.con.execute("DELETE FROM remarks")
        self.con.executemany(
            "INSERT INTO remarks (week, flags, imported, now, free) VALUES (?, ?, ?, ?, ?)",
            [
                (w, flags, int(imported), now, int(not (UNLIKELY in now or POSSIBLE in now)))
                for w, flags, now, imported in moves
            ],
        )
        clear = f"(m.free AND (hits >= ? OR max_conf >= ? OR instr(events.flags, '{BIRDNETPI_WORD}') > 0))"
        starts = moves and [
            r[0]
            for r in self.con.execute(
                "SELECT start_utc_ms FROM (SELECT start_utc_ms, row_number() OVER (ORDER BY start_utc_ms) AS n "
                "FROM events WHERE species_id = ?) WHERE (n - 1) % ? = 0",
                (species_id, STEP_ROWS),
            )
        ]
        with self.transaction():
            self.set_meta(owed, "1")
        for k, start in enumerate(starts):
            until = starts[k + 1] if k + 1 < len(starts) else 1 << 62
            if k:
                self.breathe()
            with self.transaction():
                self.con.execute(
                    "UPDATE events SET flags = m.now, "
                    f"auto_status = CASE WHEN {clear} THEN 'confirmed' ELSE auto_status END, "
                    f"status = CASE WHEN status = 'unconfirmed' AND {clear} THEN 'confirmed' ELSE status END "
                    "FROM remarks m WHERE species_id = ? AND start_utc_ms >= ? AND start_utc_ms < ? "
                    f"AND m.week = {week_sql('local_date')} AND m.flags = events.flags "
                    "AND m.imported = (origin = 'import')",
                    (*(min_hits, single_hit_conf) * 2, species_id, start, until),
                )
        with self.transaction():
            done = self.resettle(
                species_id, min_conf, min_hits=min_hits, single_hit_conf=single_hit_conf, rollups=False
            )
            self._recompute_species(species_id)
            self.con.execute("DELETE FROM meta WHERE key = ?", (owed,))
        return done

    def unsettled(self) -> set[int]:
        """The birds ``remark`` was stopped in the middle of, so their days aren't counted up yet."""
        keys = self.con.execute("SELECT key FROM meta WHERE key GLOB ?", (SETTLING + "*",)).fetchall()
        return {int(k[0].removeprefix(SETTLING)) for k in keys}

    def give_history(self, species_id: int, sci_name: str, common_name: str | None) -> bool:
        """Make the history brought over for one bird another's (``wrennie.likely.lives_here``): the
        whole bird, renamed, when the station has heard nothing of either itself; otherwise its
        imported detections and what was said of it. True when anything moved."""
        self._species.clear()  # (a bird renamed below isn't the old name's any more)
        with self.transaction():
            other = self.con.execute("SELECT id FROM species WHERE sci_name = ?", (sci_name,)).fetchone()
            heard = self.con.execute(
                "SELECT 1 FROM events WHERE species_id = ? AND origin != 'import' LIMIT 1", (species_id,)
            ).fetchone()
            if other is None and heard is None:
                self.con.execute(
                    "UPDATE species SET sci_name = ?, common_name = coalesce(?, common_name) WHERE id = ?",
                    (sci_name, common_name, species_id),
                )
                self.con.execute("DELETE FROM photos WHERE species_id = ?", (species_id,))
                self.con.execute("DELETE FROM about WHERE species_id = ?", (species_id,))
                self.con.execute("DELETE FROM species_names WHERE species_id = ?", (species_id,))
                self.bump_meta(INSIGHTS_BASIS)
                return True
            target = other["id"] if other else self.ensure_species(sci_name, common_name)
            moved = self.con.execute(
                "UPDATE events SET species_id = ? WHERE species_id = ? AND origin = 'import'",
                (target, species_id),
            ).rowcount
            for table in ("events", "deleted_events"):
                self.con.execute(
                    f"UPDATE {table} SET original_species_id = ? WHERE original_species_id = ? "
                    "AND origin = 'import'",
                    (target, species_id),
                )
            self.con.execute(
                "UPDATE deleted_events SET species_id = ? WHERE species_id = ? AND origin = 'import'",
                (target, species_id),
            )
            self.con.execute(
                "UPDATE reviews SET species_id = ? WHERE species_id = ? AND source LIKE 'import%'",
                (target, species_id),
            )
            self.con.execute("UPDATE notes SET species_id = ? WHERE species_id = ?", (target, species_id))
            for table in ("species_prefs", "species_verdicts"):  # (what was said of the other stands)
                self.con.execute(
                    f"UPDATE OR IGNORE {table} SET species_id = ? WHERE species_id = ?", (target, species_id)
                )
            if moved:
                self._count_once(species_id)
                self._count_once(target)
                self._recompute_species(species_id)
                self._recompute_species(target)
                self.bump_meta(INSIGHTS_BASIS)
        return bool(moved)

    def reapply_standing(
        self, min_conf: float = 0.7, *, min_hits: int = MIN_HITS, single_hit_conf: float = SINGLE_HIT_CONF
    ) -> int:
        """Settle afresh the detections that an earlier version of Wrennie counted, or held back, by
        rules that have since changed, once: a bird at a time, so that others can write in between.
        Returns how many birds were looked at."""
        if self.get_meta(STANDING_RULES) == STANDING_RULES_NOW:
            return 0
        birds = [
            r[0]
            for r in self.con.execute(
                "SELECT DISTINCT species_id FROM events WHERE instr(flags, 'doubted') > 0 "
                f"OR instr(flags, '{UNLIKELY}') > 0"
            )
        ]
        for k, species_id in enumerate(birds):
            if k:
                self.breathe()
            self.resettle(species_id, min_conf, min_hits=min_hits, single_hit_conf=single_hit_conf)
        with self.transaction():
            self.set_meta(STANDING_RULES, STANDING_RULES_NOW)
            if birds:
                self.bump_meta(INSIGHTS_BASIS)
        return len(birds)

    def _recompute_species(self, species_id: int) -> None:
        with self.transaction():
            self.con.execute("DELETE FROM daily_species WHERE species_id = ?", (species_id,))
            self.con.execute("DELETE FROM hourly_species WHERE species_id = ?", (species_id,))
            self.con.execute(
                """INSERT INTO daily_species (local_date, species_id, events, first_utc_ms, last_utc_ms, max_conf)
                   SELECT local_date, species_id, count(*), min(start_utc_ms), max(start_utc_ms), max(max_conf)
                   FROM events WHERE species_id = ? AND status IN ('confirmed', 'verified')
                   GROUP BY local_date, species_id""",
                (species_id,),
            )
            self.con.execute(
                """INSERT INTO hourly_species (local_date, local_hour, species_id, events)
                   SELECT local_date, local_hour, species_id, count(*)
                   FROM events WHERE species_id = ? AND status IN ('confirmed', 'verified')
                   GROUP BY local_date, local_hour, species_id""",
                (species_id,),
            )

    # -- rollups ----------------------------------------------------------------------

    def recompute_rollups(self, local_date: str, species_id: int) -> None:
        with self.transaction():
            self.con.execute(
                "DELETE FROM daily_species WHERE local_date = ? AND species_id = ?", (local_date, species_id)
            )
            self.con.execute(
                "DELETE FROM hourly_species WHERE local_date = ? AND species_id = ?", (local_date, species_id)
            )
            self.con.execute(
                """INSERT INTO daily_species (local_date, species_id, events, first_utc_ms, last_utc_ms, max_conf)
                   SELECT local_date, species_id, count(*), min(start_utc_ms), max(start_utc_ms), max(max_conf)
                   FROM events WHERE local_date = ? AND species_id = ? AND status IN ('confirmed', 'verified')
                   GROUP BY local_date, species_id""",
                (local_date, species_id),
            )
            self.con.execute(
                """INSERT INTO hourly_species (local_date, local_hour, species_id, events)
                   SELECT local_date, local_hour, species_id, count(*)
                   FROM events WHERE local_date = ? AND species_id = ? AND status IN ('confirmed', 'verified')
                   GROUP BY local_date, local_hour, species_id""",
                (local_date, species_id),
            )

    def rebuild_rollups(self) -> None:
        with self.transaction():
            self.con.execute("DELETE FROM daily_species")
            self.con.execute("DELETE FROM hourly_species")
            self.con.execute(
                """INSERT INTO daily_species (local_date, species_id, events, first_utc_ms, last_utc_ms, max_conf)
                   SELECT local_date, species_id, count(*), min(start_utc_ms), max(start_utc_ms), max(max_conf)
                   FROM events WHERE status IN ('confirmed', 'verified') GROUP BY local_date, species_id"""
            )
            self.con.execute(
                """INSERT INTO hourly_species (local_date, local_hour, species_id, events)
                   SELECT local_date, local_hour, species_id, count(*)
                   FROM events WHERE status IN ('confirmed', 'verified')
                   GROUP BY local_date, local_hour, species_id"""
            )

    # -- preferences, notes, metadata -------------------------------------------------

    def set_pref(self, species_id: int, **fields: object) -> None:
        """Set some of a bird's preferences: ``favorite``, ``alerts``, ``alert_listed`` (on the list
        of birds to hear about), ``rule`` (auto, always, never or only), ``min_conf`` (its own
        score to count from; None gives it back the station's) and ``score_past`` (that score holds
        for what was heard before it was set too: ``resettle`` sees to that)."""
        allowed = {"favorite", "alerts", "alert_listed", "rule", "min_conf", "score_past"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"unknown preference(s): {sorted(unknown)}")
        with self.transaction():
            self.con.execute(
                "INSERT INTO species_prefs (species_id, updated_utc_ms) VALUES (?, ?) "
                "ON CONFLICT (species_id) DO NOTHING",
                (species_id, now_utc_ms()),
            )
            for key, value in fields.items():
                self.con.execute(
                    f"UPDATE species_prefs SET {key} = ?, updated_utc_ms = ? WHERE species_id = ?",
                    (value, now_utc_ms(), species_id),
                )
            if fields.keys() & {"rule", "min_conf"}:
                self.bump_meta(RULES_VERSION)  # the listening engine takes it up within seconds

    def add_note(
        self,
        body: str,
        *,
        species_id: int | None = None,
        event_id: int | None = None,
        local_date: str | None = None,
        created_utc_ms: int | None = None,
    ) -> int:
        cur = self.con.execute(
            "INSERT INTO notes (species_id, event_id, local_date, body, created_utc_ms) VALUES (?, ?, ?, ?, ?)",
            (species_id, event_id, local_date, body, created_utc_ms or now_utc_ms()),
        )
        return int(cur.lastrowid)

    # -- listening time and expectations ------------------------------------------------

    def add_listening(self, rows: list[tuple[str, int, int, float]]) -> None:
        """Add (local_date, local_hour, source_id, seconds) to the listening log, capped at an hour."""
        self.con.executemany(
            """INSERT INTO listening_hourly (local_date, local_hour, source_id, seconds) VALUES (?, ?, ?, min(3600, ?))
               ON CONFLICT (local_date, local_hour, source_id)
               DO UPDATE SET seconds = min(3600, seconds + excluded.seconds)""",
            rows,
        )

    def replace_expected(
        self,
        rows: list[tuple[int, str, str, float]],
        known: Iterable[str] | None = None,
    ) -> None:
        """Replace how likely each bird is here: (week, sci_name, common_name, probability), and the
        birds the location model knows at all (``known``; unless given, the ones with a row). Which
        birds are within reach of the station has to be worked out again (``replace_near``): until
        then none is left unheard."""
        with self.transaction():
            self.con.execute("DELETE FROM expected_species")
            self.con.execute("DELETE FROM placed_species")
            self.con.execute("DELETE FROM near_species")
            self.con.executemany(
                "INSERT INTO expected_species (week, sci_name, common_name, probability) VALUES (?, ?, ?, ?)",
                rows,
            )
            self.con.executemany(
                "INSERT INTO placed_species (sci_name) VALUES (?)",
                [(sci,) for sci in sorted({r[1] for r in rows} if known is None else set(known))],
            )

    def replace_near(self, near: Iterable[str]) -> int:
        """Replace which birds the location model expects within reach of the station (``near``, and
        the ones it gives a number at the station itself). Returns how many they are."""
        with self.transaction():
            self.con.execute("DELETE FROM near_species")
            self.con.executemany(
                "INSERT OR IGNORE INTO near_species (sci_name) VALUES (?)", [(s,) for s in near]
            )
            self.con.execute(
                "INSERT OR IGNORE INTO near_species (sci_name) SELECT DISTINCT sci_name FROM expected_species"
            )
            return self.con.execute("SELECT count(*) FROM near_species").fetchone()[0]

    def set_meta(self, key: str, value: str) -> None:
        self.con.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = "
            "excluded.value",
            (key, value),
        )

    def bump_meta(self, key: str) -> None:
        """Count one more change under ``key``, for whoever watches it."""
        self.con.execute(
            "INSERT INTO meta (key, value) VALUES (?, '1') ON CONFLICT (key) DO UPDATE SET value = "
            "CAST(value AS INTEGER) + 1",
            (key,),
        )

    def rename_species(self, names: dict[str, str]) -> int:
        """Give every bird its name from ``names`` (scientific name to common name), for a change of
        language: birds heard long ago are renamed too, not only those heard from now on."""
        changed = 0
        with self.transaction():
            for sci_name, common_name in self.con.execute(
                "SELECT sci_name, common_name FROM species"
            ).fetchall():
                new = names.get(sci_name)
                if new and new != common_name:
                    self.con.execute("UPDATE species SET common_name = ? WHERE sci_name = ?", (new, sci_name))
                    changed += 1
            if changed:
                self.bump_meta(INSIGHTS_BASIS)
        return changed

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        row = self.con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default
