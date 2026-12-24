"""The sound check: is what BirdNET took for a bird a bird at all?

A station's false birds are mostly not one bird taken for another: they are a dog, brakes, a gate,
the wind. BirdNET is sure of them all the same, over and over (a station's owner went through a
hundred recordings by ear: all ten that were no such bird had scored 0.85 or more, and
eight of the ten had been heard in two windows or more, one in fifteen). So neither a higher score
nor "heard twice" tells them apart, and both lose real birds that call once. What does tell them
apart is listening for something else. Each recording Wrennie makes of a bird is listened to again,
two ways:

- **BirdNET itself** has a few classes that are not birds (a dog, an engine, a siren). Where it is
  surer of one of those than of the bird, it says so already.
- **The station's owner** says "No bird at all" of a recording, and sounds like it are known from then
  on: BirdNET's own description of a sound comes out alike for sounds that are alike. How alike is
  alike enough is worked out from the owner's answers, so that hardly any of the recordings they
  heard a bird in would be taken for one of those.

**It only labels, for now.** What it finds is shown beside a detection, and changes nothing that
counts. Its owner marks a sample of recordings by ear ("a bird", "not a bird"), and the page says
how many of the false ones it would have caught and how many real birds it would have lost
(``results``): that is what decides whether it is ever let to set a detection aside.

It runs in a child process at lower priority (``wrennie sound-check``), so listening and the app stay
quick. What was measured is kept (``sound_checks``), so the rules can change without playing anything
again.

(One trial version had a third listener, Google's Perch 2. A station's owner decided against it: 408 MB on every station, many of them short of room and memory, for a model that had
found nothing there yet.)
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

import numpy as np

from .likely import UNLIKELY
from .models.sounds import words
from .settings import DataDir, Settings
from .store.db import busy, patiently
from .store.queries import STANDING

log = logging.getLogger("wrennie.soundcheck")

HOP_SECONDS = 1.5  # how far apart the windows a recording is cut into are (as the station's own)
MOST_SECONDS = 30.0  # of a long recording, only this much from its start is listened to
WANTED = 150  # recordings to mark by ear before the numbers mean much
LABEL_EVERY = 60  # recordings, after which the labels are worked out again
SAVE_EVERY = 10  # how many recordings are written at a time
NOES_ALONE = 2  # "no bird at all" this often and never a yes: a bird the page asks for a real one of
BIRDS_KEPT = 6  # of BirdNET's best birds over a recording
PRINT_DAYS = 31  # how long after it was checked a sound nobody has answered keeps its description
THREADS = 2  # listening keeps the rest of the processor
# About how much memory has to be free before the model is loaded beside the one that is listening,
# in MB.
ROOM_MB = {"full": 900, "light": 600}
HOLD_BACK_MS = 24 * 3_600_000  # after a run the computer cut short, how long until it tries by itself
SAY_EVERY_S = 3.0
WAIT_S = 600.0  # how long a run waits to write while the database is taken (a card catching up)
STALE_MS = 10 * 60_000  # a run that has said nothing for this long isn't running

# In ``meta``:
RUN = "soundcheck.run"  # how far a run has got (there is one only while it runs)
FACTS = "soundcheck.facts"  # what the last runs took, and what went wrong
ASKED = "soundcheck.asked"  # someone pressed "Check now"
LABELLED = "soundcheck.labelled"  # what the labels were last worked out from

# What a "no" says about the sound itself, beside the reasons in ``store.repo.REASONS``. A plain
# "not in this one" says only that it isn't that bird, and a pet bird or one on the TV sounds like
# a bird: neither teaches anything here.
BIRD, NOISE, UNSURE = "bird", "noise", "unsure"
SAID_SQL = (
    "CASE WHEN r.verdict = 'yes' OR (r.verdict = 'no' AND (r.species_id IS NOT NULL OR r.reason = 'other_bird')) "
    "THEN 'bird' WHEN r.verdict = 'no' AND r.reason = 'not_bird' THEN 'noise' "
    "WHEN r.verdict = 'unsure' THEN 'unsure' END"
)
# The kinds of BirdNET's classes that can say "that wasn't a bird". (Not insects and frogs: they
# sing along with birds for hours, and say nothing against the bird beside them.)
THINGS = ("Mammalia", "Anthropogenic", "Geophony", "Music")
PARTS = ("birdnet", "alike")


def cut(samples: np.ndarray, rate: int, size: int) -> np.ndarray:
    """A recording as the windows a model is played: ``size`` samples each, a second and a half
    apart, from the first ``MOST_SECONDS`` of it, the last one filled out with silence."""
    samples = np.asarray(samples, dtype=np.float32).reshape(-1)[: round(MOST_SECONDS * rate)]
    hop = max(1, round(HOP_SECONDS * rate))
    starts = [s for s in range(0, max(len(samples) - size, 0) + hop, hop) if s < max(len(samples), 1)]
    windows = np.zeros((len(starts), size), dtype=np.float32)
    for k, start in enumerate(starts):
        piece = samples[start : start + size]
        windows[k, : len(piece)] = piece
    return windows


class Unavailable(Exception):
    """It can't be done here or just now, in words for the station's owner."""


BUSY = (
    "The station’s memory card or disk was too busy for ten minutes to save more. What was checked is "
    "kept, and the rest is tried again within the hour."
)


@dataclass(frozen=True)
class Rules:
    """When either of the two says "that might not be a bird". First guesses, on purpose on the
    careful side: they are to be set from recordings marked by ear."""

    birdnet_from: float = 0.5  # BirdNET's other sound scores at least this, and no less than the bird
    learn_from: int = 5  # answers of each kind before alike sounds are looked for
    learn_floor: float = 0.05  # how much nearer to a "not a bird" than to any bird, at the least
    learn_lost: float = 0.02  # the share of the birds marked by ear it may take for something else
    learn_apart_ms: int = 3_600_000  # answers this close in time don't vouch for each other


RULES = Rules()


# -- what can be done here -------------------------------------------------------------------------


def availability(settings: Settings, data: DataDir) -> tuple[bool, str | None]:
    """Whether this station can check its recordings, and if not, why (no model is loaded to tell)."""
    from .models import birdnet3, install

    det = settings.detection
    if det.model != "birdnet-3.0":
        return (
            False,
            "The sound check goes with the new BirdNET model (V3.0), which this station isn’t using.",
        )
    model_dir = data.model_dir(settings)
    for name in (birdnet3.MODEL_FILES[det.model_size], birdnet3.LABELS_FILE):
        if not (model_dir / name).is_file():
            return False, "The BirdNET model hasn’t been downloaded yet. Once it has, come back here."
    if not install.runtime_available():
        return False, "The program that runs the BirdNET model isn’t installed on this computer."
    return True, None


def short_of_memory(which: str, meminfo: str | Path = "/proc/meminfo") -> str | None:
    """Why the model can't be loaded just now, or None when there is room (or no way of telling:
    only Linux says)."""
    try:
        with open(meminfo, encoding="ascii") as fh:
            free_kb = next((int(line.split()[1]) for line in fh if line.startswith("MemAvailable:")), None)
    except (OSError, ValueError):
        return None
    need = ROOM_MB[which]
    if free_kb is None or free_kb // 1024 >= need:
        return None
    return (
        f"There isn’t enough free memory for a second copy of the BirdNET model just now: about {need:,} MB is needed and "
        f"{free_kb // 1024:,} MB is free. Listening carries on as it was, and this is tried again in an hour."
    )


# -- what BirdNET makes of a recording ---------------------------------------------------------------


@dataclass(frozen=True)
class Measured:
    at_ms: int  # where in the recording the bird is clearest
    bird: float  # BirdNET's score for it there
    other: str | None  # the surest thing there that isn't a bird
    other_score: float | None
    birds: tuple[tuple[str, float], ...]  # its best few birds over the whole recording
    print: bytes | None


class Ear:
    """BirdNET V3.0 as the check asks it: about one bird, and about everything that isn't one."""

    def __init__(self, model) -> None:
        self.model = model
        self.rate = int(model.info.sample_rate)
        self.size = int(model.info.window_samples)
        groups = np.array(model.groups)
        self.birds = np.flatnonzero(groups == "Aves")
        self.things = np.flatnonzero(np.isin(groups, THINGS))
        self._where = {name: i for i, name in enumerate(model.labels)}

    def listen(self, samples: np.ndarray, filed: str) -> Measured:
        at = self._where.get(filed)
        best: np.ndarray | None = None
        kept: tuple[float, int, np.ndarray, np.ndarray | None] | None = None
        for k, window in enumerate(cut(samples, self.rate, self.size)):
            scores, described = self.model.scores_and_print(window)
            scores = np.nan_to_num(np.asarray(scores, dtype=np.float32))
            best = scores if best is None else np.maximum(best, scores)
            # (A bird the model has no class for any more: the clearest bird of any kind.)
            here = float(scores[at] if at is not None else scores[self.birds].max())
            if kept is None or here > kept[0]:
                kept = (here, k, scores, described)
        assert best is not None and kept is not None
        here, k, scores, described = kept
        thing = self.things[int(np.argmax(scores[self.things]))] if len(self.things) else None
        top = self.birds[np.argsort(-best[self.birds], kind="stable")[:BIRDS_KEPT]]
        return Measured(
            at_ms=round(k * HOP_SECONDS * 1000),
            bird=round(here, 4),
            other=self.model.labels[thing] if thing is not None else None,
            other_score=round(float(scores[thing]), 4) if thing is not None else None,
            birds=tuple((self.model.labels[i], round(float(best[i]), 4)) for i in top),
            print=pack(described) if described is not None else None,
        )


def pack(described: np.ndarray) -> bytes | None:
    """BirdNET's description of a sound in a byte a number: only how the numbers stand to one
    another matters for telling alike sounds."""
    described = np.nan_to_num(np.asarray(described, dtype=np.float32).reshape(-1))
    most = float(np.abs(described).max()) if len(described) else 0.0
    if most <= 0:
        return None
    return np.round(described / most * 127).astype(np.int8).tobytes()


# -- the rules -----------------------------------------------------------------------------------------


@dataclass
class Row:
    """A checked detection, as the rules see it."""

    event_id: int
    start_utc_ms: int
    bird: float | None
    other: str | None
    other_score: float | None
    print: bytes | None
    said: str | None  # what its owner heard in it: BIRD, NOISE, UNSURE, or None (no answer that says)
    label: int = 0
    why: dict = field(default_factory=dict)


def birdnet_says(row: Row, rules: Rules = RULES) -> dict | None:
    """BirdNET is surer of a dog, an engine or the like than of the bird."""
    if row.bird is None or row.other is None or row.other_score is None:
        return None
    if row.other_score < max(rules.birdnet_from, row.bird):
        return None
    return {"sound": row.other, "score": round(row.other_score, 3)}


def alike(rows: list[Row], rules: Rules = RULES) -> dict[int, dict] | None:
    """The detections that sound like one its owner said wasn't a bird, and clearly less like any
    they heard a bird in: for each, which one (``to``) and by how much (``nearer``). None until
    there are enough answers of both kinds to go by.

    How much nearer is near enough is set by the birds: so that no more than ``learn_lost`` of the
    recordings its owner heard a bird in would be taken for something else. An answered recording
    is judged by the others alone, and not by any heard within the hour (the same gate, squeaking
    twice), so what comes of the answers says how it does on sounds it hasn't been told about."""
    have = [r for r in rows if r.print is not None]
    noises = np.array([i for i, r in enumerate(have) if r.said == NOISE], dtype=int)
    birds = np.array([i for i, r in enumerate(have) if r.said == BIRD], dtype=int)
    if min(len(noises), len(birds)) < rules.learn_from:
        return None
    prints = np.stack([np.frombuffer(r.print or b"", dtype=np.int8) for r in have]).astype(np.float32)
    prints /= np.maximum(np.linalg.norm(prints, axis=1, keepdims=True), 1e-6)
    prints -= prints.mean(axis=0)
    prints /= np.maximum(np.linalg.norm(prints, axis=1, keepdims=True), 1e-6)
    when = np.array([r.start_utc_ms for r in have], dtype=np.int64)
    answered = np.array([r.said in (BIRD, NOISE) for r in have])

    def nearest(to: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        likeness = prints @ prints[to].T
        close = np.abs(when[:, None] - when[to][None, :]) < rules.learn_apart_ms
        likeness[close & answered[:, None]] = -np.inf
        return likeness.max(axis=1), to[likeness.argmax(axis=1)]

    to_noise, which = nearest(noises)
    to_bird, _ = nearest(birds)
    both = np.isfinite(to_noise) & np.isfinite(to_bird)
    nearer = np.where(both, np.where(both, to_noise, 0) - np.where(both, to_bird, 0), -np.inf)

    def line(of: np.ndarray) -> float:
        """Nearer than this to a "not a bird" is near enough, going by these birds."""
        allowed = int(rules.learn_lost * len(of))
        return max(rules.learn_floor, float(np.sort(of)[::-1][allowed]) if len(of) > allowed else 0.0)

    from_here = np.full(len(have), line(nearer[birds]))
    for k, i in enumerate(birds):  # (a bird doesn't set the line it is itself judged by)
        from_here[i] = line(np.delete(nearer[birds], k))
    return {
        have[i].event_id: {"to": have[which[i]].event_id, "nearer": round(float(nearer[i]), 3)}
        for i in np.flatnonzero(nearer > from_here)
    }


def judge(rows: list[Row], rules: Rules = RULES) -> dict[int, dict]:
    """What each checked detection comes to: ``{event: {part: what it found}}``, nothing for one that
    neither has anything against."""
    likenesses = alike(rows, rules)
    out: dict[int, dict] = {}
    for row in rows:
        found = {"birdnet": birdnet_says(row, rules)}
        if likenesses is None:
            found["alike"] = None
        elif row.print is not None:
            found["alike"] = likenesses.get(row.event_id)
        else:  # (its description has been let go: what was found while it was there stands)
            found["alike"] = row.why.get("alike")
        out[row.event_id] = {part: what for part, what in found.items() if what}
    return out


def sounds_like(why: Mapping, names: Mapping[str, str]) -> str | None:
    """What a label says in words: "sounds like ..." (None: like a recording its owner marked)."""
    sound = (why.get("birdnet") or {}).get("sound")
    return words(sound, names) if sound else None


def read_json(text: str | None, empty):
    """What was kept as JSON, or ``empty`` (which says what kind it has to be) when it can't be read."""
    try:
        value = json.loads(text) if text else empty
    except ValueError:
        return empty
    return value if isinstance(value, type(empty)) else empty


def checked(con: sqlite3.Connection) -> list[Row]:
    """Every detection that has been checked, with what its owner said of it."""
    return [
        Row(
            event_id=r["event_id"],
            start_utc_ms=r["start_utc_ms"],
            bird=r["bird"],
            other=r["other"],
            other_score=r["other_score"],
            print=r["print"],
            said=r["said"],
            label=r["label"],
            why=read_json(r["why"], {}),
        )
        for r in con.execute(
            f"SELECT k.*, e.start_utc_ms, (SELECT {SAID_SQL} FROM reviews r WHERE r.event_id = k.event_id "
            # (an answer that followed another for its whole visit: nobody listened to this one)
            f"AND r.source != 'visit' AND {STANDING}) AS said "
            "FROM sound_checks k JOIN events e ON e.id = k.event_id WHERE k.bird IS NOT NULL ORDER BY k.event_id"
        )
    ]


def taught(con: sqlite3.Connection, species_id: int | None = None) -> dict[int, tuple[int, int]]:
    """What the answers have to go by, bird by bird: how many recordings someone listened to and
    heard it in, and how many BirdNET took for it that held no bird at all. Only those whose sound
    is remembered, as they are what others are held against (``alike``)."""
    where, args = ("AND e.species_id = ?", (species_id,)) if species_id is not None else ("", ())
    return {
        r[0]: (r[1], r[2])
        for r in con.execute(
            "SELECT e.species_id, sum(r.verdict = 'yes' OR r.species_id IS NOT NULL), "
            "sum(r.verdict = 'no' AND r.reason IS 'not_bird') "
            "FROM reviews r JOIN events e ON e.id = r.event_id JOIN sound_checks k ON k.event_id = e.id "
            f"WHERE k.print IS NOT NULL AND r.source != 'visit' AND {STANDING} {where} GROUP BY e.species_id",
            args,
        )
    }


def without_a_yes(con: sqlite3.Connection, limit: int = 5) -> list[dict]:
    """The birds that were only ever "no bird at all" (twice or more), with recordings left to
    listen to: a real one has nothing real to be held against, and may well get the label too. Not
    one that is never counted here. The most often wrong come first."""
    none = {
        species_id: noes for species_id, (yes, noes) in taught(con).items() if not yes and noes >= NOES_ALONE
    }
    out = []
    for species_id, noes in sorted(none.items(), key=lambda b: (-b[1], b[0])):
        bird = con.execute(
            "SELECT s.id AS species_id, s.sci_name, s.common_name FROM species s "
            "LEFT JOIN species_prefs p ON p.species_id = s.id "
            "WHERE s.id = ? AND coalesce(p.rule, 'auto') != 'never' AND EXISTS ("
            "SELECT 1 FROM sound_checks k JOIN events e ON e.id = k.event_id "
            f"WHERE e.species_id = s.id AND {_UNANSWERED} "
            "AND EXISTS (SELECT 1 FROM clips c WHERE c.event_id = e.id))",
            (species_id,),
        ).fetchone()
        if bird is not None:
            out.append({**dict(bird), "noes": noes})
            if len(out) == limit:
                break
    return out


def _basis(con: sqlite3.Connection) -> str:
    """What the labels depend on: the rules, what has been measured, and the answers that stand."""
    reviews = con.execute(
        "SELECT coalesce(max(id), 0), count(undone_utc_ms), count(*) FROM reviews"
    ).fetchone()
    checks = con.execute("SELECT count(*), coalesce(max(checked_utc_ms), 0) FROM sound_checks").fetchone()
    return json.dumps([repr(RULES), *reviews, *checks])


def relabel(con: sqlite3.Connection, *, now_ms: int, force: bool = False) -> int:
    """Work every label out again from what was measured and what has been answered. Returns how
    many changed (nothing is read when nothing it depends on has)."""
    basis = _basis(con)
    was = con.execute("SELECT value FROM meta WHERE key = ?", (LABELLED,)).fetchone()
    if was is not None and was[0] == basis and not force:
        return 0
    rows = checked(con)
    found = judge(rows)
    changed = []
    for row in rows:
        why = found[row.event_id]
        if bool(why) != bool(row.label) or why != row.why:
            changed.append((int(bool(why)), json.dumps(why), row.event_id))
    con.execute("BEGIN IMMEDIATE")
    try:
        con.executemany("UPDATE sound_checks SET label = ?, why = ? WHERE event_id = ?", changed)
        # What a sound was like is let go a month after it was checked, but for the ones someone
        # has answered: those are what later ones are held against.
        con.execute(
            "UPDATE sound_checks SET print = NULL WHERE print IS NOT NULL AND checked_utc_ms < ? "
            "AND NOT EXISTS (SELECT 1 FROM reviews r WHERE r.event_id = sound_checks.event_id AND r.undone_utc_ms IS NULL)",
            (now_ms - PRINT_DAYS * 86_400_000,),
        )
        con.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (LABELLED, basis),
        )
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    return len(changed)


def labels(con: sqlite3.Connection, event_ids: Iterable[int], names: Mapping[str, str]) -> dict[int, dict]:
    """Which of these detections might not be a bird, and what each sounds like (None: like one its
    owner said wasn't a bird). Not one that someone has answered: their word stands."""
    ids = [int(i) for i in event_ids]
    marks = ", ".join("?" * len(ids))
    return {
        r["event_id"]: {"sounds_like": sounds_like(read_json(r["why"], {}), names)}
        for r in con.execute(
            "SELECT k.event_id, k.why FROM sound_checks k JOIN events e ON e.id = k.event_id "
            f"WHERE k.label = 1 AND e.status NOT IN ('verified', 'rejected') AND k.event_id IN ({marks})",
            ids,
        )
    }


# -- how well it does --------------------------------------------------------------------------------------


def results(con: sqlite3.Connection, rules: Rules = RULES) -> dict:
    """Of the recordings its owner marked by ear: how many of the ones that weren't a bird the check
    would have set aside, and how many real birds it would have lost, for each of the two and
    both together. ``lost`` and ``missed`` are the detections themselves."""
    rows = checked(con)
    found = judge(rows, rules)
    marked = [r for r in rows if r.said in (BIRD, NOISE)]
    out: dict = {
        "marked": sum(r.said is not None for r in rows),
        "birds": sum(r.said == BIRD for r in marked),
        "noises": sum(r.said == NOISE for r in marked),
        "unsure": sum(r.said == UNSURE for r in rows),
        "learning": alike(rows, rules) is not None,
        "learn_from": rules.learn_from,
        "parts": {},
    }
    for part in (*PARTS, "together"):

        def says(row: Row, part: str = part) -> bool:
            why = found[row.event_id]
            return bool(why) if part == "together" else part in why

        out["parts"][part] = {
            "caught": sum(says(r) for r in marked if r.said == NOISE),
            "lost": sum(says(r) for r in marked if r.said == BIRD),
        }
    out["lost"] = [r.event_id for r in marked if r.said == BIRD and found[r.event_id]]
    out["missed"] = [r.event_id for r in marked if r.said == NOISE and not found[r.event_id]]
    return out


_UNANSWERED = "NOT EXISTS (SELECT 1 FROM reviews r WHERE r.event_id = k.event_id AND r.undone_utc_ms IS NULL)"
# An order that looks random and never changes, so what is marked is a fair sample of the rest.
_SHUFFLED = "(k.event_id * 2654435761) % 4294967296"


def to_mark(con: sqlite3.Connection, limit: int = 1, skip: Iterable[int] = ()) -> list[int]:
    """The next recordings to mark by ear: ones nobody has answered, picked as if by chance. The
    birds that could be here come first: one set aside as unlikely doesn't count as it is."""
    passed = {int(i) for i in skip}
    rows = con.execute(
        "SELECT k.event_id FROM sound_checks k JOIN events e ON e.id = k.event_id "
        f"WHERE k.bird IS NOT NULL AND {_UNANSWERED} "
        "AND EXISTS (SELECT 1 FROM clips c WHERE c.event_id = k.event_id) "
        f"ORDER BY instr(e.flags, '{UNLIKELY}') > 0, {_SHUFFLED} LIMIT ?",
        (limit + len(passed),),
    )
    return [r[0] for r in rows if r[0] not in passed][:limit]


def left_to_mark(con: sqlite3.Connection) -> int:
    return con.execute(
        f"SELECT count(*) FROM sound_checks k WHERE k.bird IS NOT NULL AND {_UNANSWERED} "
        "AND EXISTS (SELECT 1 FROM clips c WHERE c.event_id = k.event_id)"
    ).fetchone()[0]


def print_text(value: bytes | None) -> str:
    """A sound's description as text, for the downloaded results."""
    return base64.b64encode(value).decode("ascii") if value else ""


# -- which recordings ------------------------------------------------------------------------------------------

_WAITING = (
    "FROM events e JOIN species s ON s.id = coalesce(e.original_species_id, e.species_id) "
    "JOIN clips c ON c.id = (SELECT id FROM clips WHERE event_id = e.id ORDER BY pinned DESC, id LIMIT 1) "
    "LEFT JOIN sound_checks k ON k.event_id = e.id "
    "WHERE e.origin IN ('live', 'file') AND s.kind = 'bird' "
    "AND k.event_id IS NULL"
)


@dataclass(frozen=True)
class Recording:
    event_id: int
    sci_name: str
    path: str
    external: bool


def waiting(con: sqlite3.Connection) -> list[Recording]:
    """Wrennie's own recordings that haven't been listened to again yet, the latest first."""
    return [
        Recording(r["event_id"], r["sci_name"], r["path"], bool(r["external"]))
        for r in con.execute(
            f"SELECT e.id AS event_id, s.sci_name, c.path, c.external {_WAITING} "
            "ORDER BY e.start_utc_ms DESC, e.id DESC"
        )
    ]


def how_many_wait(con: sqlite3.Connection) -> int:
    return con.execute(f"SELECT count(*) {_WAITING}").fetchone()[0]


# -- a run ---------------------------------------------------------------------------------------------------------


def listener(settings: Settings, data: DataDir) -> Ear:
    """BirdNET, as the station listens with it, loaded for a run (``Unavailable`` when memory is short)."""
    from .models import birdnet3, install

    det, model_dir = settings.detection, data.model_dir(settings)
    if (why := short_of_memory(det.model_size)) is not None:
        raise Unavailable(why)
    return Ear(
        birdnet3.BirdNetV3(
            model_dir,
            det.model_size,
            slope=det.slope,
            num_threads=THREADS,
            sha256=install.recorded_sha256(model_dir, install.V3_AUDIO[det.model_size]),
        )
    )


def _write(con: sqlite3.Connection, sql: str, rows: list[tuple]) -> None:
    """Keep what was measured. A detection deleted meanwhile has nothing to be kept beside."""
    con.execute("BEGIN IMMEDIATE")
    try:
        for row in rows:
            with contextlib.suppress(sqlite3.IntegrityError):
                con.execute(sql, row)
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise


_KEEP = (
    "INSERT INTO sound_checks (event_id, checked_utc_ms, at_ms, bird, other, other_score, birds, print) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (event_id) DO NOTHING"
)


def _peak_mb() -> int | None:
    """The most memory this process has had so far (None where the system doesn't say)."""
    try:
        import resource
    except ImportError:
        return None
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)


def run(
    data: DataDir,
    *,
    load: Callable[[], Ear] | None = None,
    stopped: Callable[[], bool] = lambda: False,
    clock: Callable[[], int] = lambda: round(time.time() * 1000),
) -> dict:
    """Check every recording that waits, the latest first. What is done is kept as it goes. ``load``
    stands in for the real model (tests)."""
    from .audio.files import read_mono
    from .clips import ClipStore
    from .models import birdnet3
    from .runtime import open_store

    load = load or partial(listener, data.load(), data)
    con, repo = open_store(data)
    store = ClipStore(data.clips)
    report: dict = {
        "checked": 0, "unreadable": 0, "missing": 0, "labelled": 0, "stopped": False,
        "birdnet_s": None, "birdnet_mb": None,
    }  # fmt: skip
    spent = 0.0
    started = clock()
    said_at = 0.0

    def where(one: Recording) -> Path | None:
        try:
            path = store.resolve(one.path, one.external)
        except (ValueError, OSError):
            return None
        return path if path.is_file() else None

    def say(done: int, total: int, *, now: bool = False) -> None:
        nonlocal said_at
        if not now and time.monotonic() - said_at < SAY_EVERY_S:
            return
        try:
            repo.set_meta(RUN, progress(done, total, started, clock()))
        except sqlite3.OperationalError as exc:  # (only for the page: the work goes on without it)
            if not busy(exc):
                raise
        said_at = time.monotonic()

    def keep(work: Callable[[], object]) -> None:
        """Write something down, waiting as long as it takes; asked to stop, what is in hand is let
        go (it is checked again the next time)."""
        try:
            patiently(work, WAIT_S, stopped)
        except sqlite3.OperationalError as exc:
            if not busy(exc):
                raise
            if not stopped():
                raise Unavailable(BUSY) from exc

    def label() -> None:
        report["labelled"] += relabel(con, now_ms=clock())

    try:
        todo = []
        for one in waiting(con):
            if where(one) is None:
                report["missing"] += 1
            else:
                todo.append(one)
        total, rows = len(todo), []
        say(0, total, now=True)
        ear = load() if todo else None
        for n, one in enumerate(todo, start=1):
            if stopped():
                report["stopped"] = True
                break
            path = where(one)
            t0 = time.monotonic()
            try:
                samples = read_mono(path, ear.rate) if path is not None else np.zeros(0)
                if len(samples) == 0:
                    raise ValueError("no sound in it")
            except Exception as exc:  # a file that won't play is passed over, and not tried again
                log.info("could not check the recording of detection %d: %s", one.event_id, exc)
                report["unreadable"] += 1
                rows.append((one.event_id, clock(), 0, None, None, None, "[]", None))
            else:
                m = ear.listen(samples, birdnet3.now_called(one.sci_name))
                spent += time.monotonic() - t0
                report["checked"] += 1
                birds = json.dumps([list(pair) for pair in m.birds])
                rows.append((one.event_id, clock(), m.at_ms, m.bird, m.other, m.other_score, birds, m.print))
            if len(rows) >= SAVE_EVERY:
                keep(partial(_write, con, _KEEP, rows))
                rows = []
                if n % LABEL_EVERY == 0:  # (so the page has them as it goes, on a run of hours)
                    keep(label)
            say(n, total)
        if rows:
            keep(partial(_write, con, _KEEP, rows))
        keep(label)
        if report["checked"]:
            report["birdnet_s"] = round(spent / report["checked"], 2)
            report["birdnet_mb"] = _peak_mb()
        return report
    finally:
        with contextlib.suppress(sqlite3.OperationalError):  # (never in the place of what went wrong)
            con.execute("DELETE FROM meta WHERE key = ?", (RUN,))
        con.close()


def main(data: DataDir, *, as_json: bool) -> int:
    """``wrennie sound-check``: a run in this process."""
    asked = threading.Event()
    try:  # (asked to stop, it finishes the recording in hand and keeps what it has)
        signal.signal(signal.SIGTERM, lambda *_: asked.set())
    except (ValueError, OSError, AttributeError):
        pass
    if as_json:
        # Of everything on the computer, this is what may go first if memory runs out: never the
        # part that is listening.
        with contextlib.suppress(OSError):
            Path("/proc/self/oom_score_adj").write_text("800", encoding="ascii")
    parent = os.getppid()

    def stopped() -> bool:
        if asked.is_set():
            return True
        if not as_json:  # (run by hand, it runs to its end)
            return False
        if os.name == "posix" and os.getppid() != parent:  # the station it works for has gone
            return True
        try:
            return not data.load().sound_check
        except (OSError, ValueError):  # (the settings are being saved this very moment)
            return False

    ok, why = availability(data.load(), data)
    try:
        if not ok:
            raise Unavailable(why)
        try:
            report = run(data, stopped=stopped)
        except sqlite3.OperationalError as exc:
            if not busy(exc):
                raise
            raise Unavailable(BUSY) from exc
    except Unavailable as exc:
        print(json.dumps({"error": str(exc)}) if as_json else str(exc), file=None if as_json else sys.stderr)
        return 0 if as_json else 1
    print(json.dumps({"report": report}) if as_json else json.dumps(report, indent=2))
    return 0


# -- from the station -------------------------------------------------------------------------------------------------


def _lower_priority() -> None:  # pragma: no cover - runs in the child process on POSIX
    os.nice(10)


def _spawn(data: DataDir) -> dict:
    """Run the check in a child process: ``{"report": ...}``, ``{"error": why it couldn't be done just
    now}`` or ``{"failed": what went wrong}``."""
    command = [sys.executable, "-m", "wrennie", "sound-check", "--data", str(data.root), "--json"]
    kwargs: dict = {}
    if os.name == "posix":
        kwargs["preexec_fn"] = _lower_priority
    elif hasattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS"):
        kwargs["creationflags"] = subprocess.BELOW_NORMAL_PRIORITY_CLASS
    done = subprocess.run(command, capture_output=True, text=True, check=False, **kwargs)
    for line in reversed(done.stdout.strip().splitlines()):
        try:
            said = json.loads(line)
        except ValueError:
            continue
        if isinstance(said, dict) and said.keys() & {"report", "error"}:
            return said
    if done.returncode == -signal.SIGTERM:  # (the station is stopping: nothing went wrong)
        return {"report": {"stopped": True}}
    if done.returncode in (-9, 137):
        return {"failed": "The computer stopped it, most likely because memory was running out."}
    said_last = [t.strip() for t in done.stderr.splitlines() if t.strip()]
    said_last = [t for t in said_last if not t.startswith(("INFO:", "WARNING:"))]
    return {"failed": (said_last[-1] if said_last else f"It stopped (exit status {done.returncode}).")[:300]}


def facts(con: sqlite3.Connection) -> dict:
    row = con.execute("SELECT value FROM meta WHERE key = ?", (FACTS,)).fetchone()
    return read_json(row[0] if row else None, {})


TOOK = ("birdnet_s", "birdnet_mb", "at_utc_ms")  # seconds a recording, the most memory, and when


def took(of: Mapping) -> dict:
    """What the last run took, of a report or of what was kept: nothing of what went wrong."""
    return {k: of[k] for k in TOOK if of.get(k)}


def progress(done: int, total: int, started_ms: int, now_ms: int) -> str:
    """How far a run has got, as it is kept for the page."""
    return json.dumps({"done": done, "total": total, "started_utc_ms": started_ms, "updated_utc_ms": now_ms})


def running(con: sqlite3.Connection, now_ms: int) -> dict | None:
    """How far a run has got: ``done`` of ``total``, and since when. None while there is none."""
    row = con.execute("SELECT value FROM meta WHERE key = ?", (RUN,)).fetchone()
    said = read_json(row[0] if row else None, {})
    if not said or abs(now_ms - said.get("updated_utc_ms", 0)) > STALE_MS:
        return None
    return said


def tick(
    data: DataDir,
    *,
    spawn: Callable[[DataDir], dict] = _spawn,
    clock: Callable[[], int] = lambda: round(time.time() * 1000),
) -> str:
    """What the station's job does every hour, after an answer, and when asked: check what waits (in
    a child process), or only work the labels out again. Returns a line for the Station page."""
    from .models import install
    from .store import Repository, connect

    settings = data.load()
    install.clear_retired(data.model_dir(settings))  # (whether the check is on or off)
    if not settings.sound_check:
        return "the sound check is off"
    ok, why = availability(settings, data)
    if not ok:
        return str(why)
    con = connect(data.db_path)
    try:
        repo = Repository(con)
        asked = repo.get_meta(ASKED) is not None
        now, known = clock(), facts(con)
        # (After a run that went wrong, by itself it waits a day: what went wrong would again.)
        held = now - known.get("failed_utc_ms", 0) < HOLD_BACK_MS and not asked
        waits = 0 if held else how_many_wait(con)

        def take_up() -> None:
            # The run shows from here on: until it has said something itself, the page would offer
            # "Check now" again, with what went wrong the last time.
            with repo.transaction():
                con.execute("DELETE FROM meta WHERE key = ?", (ASKED,))
                if waits:
                    repo.set_meta(RUN, progress(0, waits, now, now))

        patiently(take_up, WAIT_S)
        if not waits:
            if not held and known.keys() - set(TOOK):  # all is checked: what went wrong is over
                patiently(lambda: repo.set_meta(FACTS, json.dumps(took(known))), WAIT_S)
            changed = patiently(lambda: relabel(con, now_ms=now), WAIT_S)
            left = "waiting a day after a run that was cut short" if held else "nothing new to check"
            return f"{left}; labels changed: {changed}"
        try:
            said = spawn(data)
        finally:
            patiently(lambda: con.execute("DELETE FROM meta WHERE key = ?", (RUN,)), WAIT_S)
        report = said.get("report") or {}
        kept = took(known) | took(report) | {"at_utc_ms": clock()}
        if why := said.get("error") or said.get("failed"):
            kept["error"] = why
            if said.get("failed"):
                kept["failed_utc_ms"] = clock()
        patiently(lambda: repo.set_meta(FACTS, json.dumps(kept)), WAIT_S)
        if said.get("failed"):
            raise RuntimeError(f"The sound check failed: {said['failed']}")
        if said.get("error"):
            return str(said["error"])
        return f"recordings checked: {report.get('checked', 0)}, labels changed: {report.get('labelled', 0)}"
    finally:
        con.close()
