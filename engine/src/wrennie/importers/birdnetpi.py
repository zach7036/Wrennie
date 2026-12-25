"""Import a BirdNET-Pi (or BirdNET-Pi Enhanced) station's history.

The old database is read from a copy (``copy_live``: a BirdNET-Pi that's still running gives up on
a detection, recording and all, when its database stays locked for long) and never changed.
BirdNET-Pi stores one row per 3-second chunk; consecutive chunks of the same bird within
``gap_seconds`` merge into one Wrennie event, and every row stays linked to its event through
``legacy_detections``, with when it began, its score and its recording, so reviews, notes and pins
land in the right place and the history can be judged again by another rule later.

A recording someone answered for on BirdNET-Pi, or whose bird a person named there, makes an event
of its own: the answer was about that recording, not the chunks around it. Every recording
BirdNET-Pi still has of an event comes with it, the clearest first. Re-running the import skips what
is already there (an event is known by any of its recordings), adds what has arrived since to the
event it belongs to, and leaves alone what was changed here since: a bird's favourite and alerts
come over the first time (where the station hadn't chosen for itself), and after that only for
birds new to the station.

What BirdNET-Pi counted counts here: every visit that comes over is counted as it was there,
unless a person said no to it (there or here) or has said its bird is never here. Scores are
first put on Wrennie's scale (BirdNET-Pi's "sensitivity" bends them; see
``slope_from_birdnetpi_sensitivity``), and each event is looked at by the station's own rule (two
chunks at ``min_conf`` or better, or one at ``single_hit_conf``): one that wouldn't have counted
by it is marked as counting on BirdNET-Pi's word (``store.queries.BIRDNETPI_WORD``). The mark
takes nothing from the count, and nothing takes the count away later but a person's word. It
keeps such an event from making its bird known here, so what Wrennie hears from then on is held
to Wrennie's rule.

One thing is judged afresh, where the station knows which birds are likely at its place: a bird that
was unlikely there in the week it was heard is set aside, and one only possible that never counted
when it was likely waits for its owner's yes (``wrennie.likely``).

Every import settles everything that ever came over the same way (``_Run.settle_history``), so
history brought in by an earlier version, which left the weaker events waiting, is put right by
bringing it in again. ``rejudge`` (for tests and the command line) judges the history by Wrennie's
rule alone instead: the weaker events wait as "unconfirmed", counting nowhere until someone
confirms them, and a bird known here counts on one clear detection.

A station moved by the installer is read twice: its history first, while BirdNET-Pi goes on
listening, and once Wrennie has taken over, what BirdNET-Pi heard in between (``catch_up``). That
second reading takes minutes' worth of detections, beside a station that listens and writes: it
reads the days since the last one brought in, and settles and counts again only the birds it
brings. What Wrennie heard itself in those minutes, and counted, is not brought in again.

A second pass applies what the whole history says of each bird, as the live engine does (see
``detect.events.settle``): nothing counts of a bird its owner has said is never here. A recording
marked wrong on the old station is a no to that recording alone, as it was there: whether its
bird is never here is its owner's to say.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import time
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import alike, likely
from ..clips import ClipStore
from ..jobs.runner import poke
from ..models import birdnet3
from ..models.base import HUMAN_CLASSES, NON_BIRD_CLASSES, ModelInfo, slope_from_birdnetpi_sensitivity
from ..store import Repository
from ..store.library import LINKED_ROWS
from ..store.queries import BIRDNETPI_WORD, STANDING, species_standing
from ..store.repo import INSIGHTS_BASIS
from ..sun import sun_times
from ..timeutil import from_utc_ms, local_stamp, to_utc_ms

CHUNK_MS = 3000
PERCH_CHUNK_MS = 5000  # Perch listens five seconds at a time
LEGACY_MODEL = ModelInfo(name="birdnet-pi", version="imported", sample_rate=48000, window_seconds=3.0)
NOTIFY_TO_ALERTS = {
    "default": "unusual",
    "never": "never",
    "every_visit": "every",
    "first_daily": "first_of_day",
    "first_lifetime": "first_ever",
    "rare_only": "news",
}
PREFS_CAME = "import.birdnetpi.prefs"  # (meta) birds' preferences have been brought over once
# (meta) What has come over with BirdNET-Pi's history besides the detections themselves, in numbers
# and added up over every time it was brought in: for telling its owner what came (``came``).
CAME = "import.birdnetpi.came"
CAME_WITH = ("reviews", "named", "favorites", "notes", "pinned", "weather_hours", "weather_own_hours")
# The recordings BirdNET-Pi may have kept that the app can play, by their ending, as the codec Wrennie
# knows each by. (Its sox writes whatever form it was set to; its ".ogg" is Vorbis.)
PLAYABLE = {
    ".mp3": "mp3",
    ".wav": "wav",
    ".wavpcm": "wav",
    ".flac": "flac",
    ".ogg": "vorbis",
    ".vorbis": "vorbis",
    ".opus": "opus",
}
# Sounds that aren't birds: BirdNET's (2.4's and V3.0's), and its first model's (Human, Non-Bird).
NOT_BIRDS = NON_BIRD_CLASSES | {"Human", "Non-Bird"}
VOICES = HUMAN_CLASSES | {"Human"}
EXTRACTION_LENGTH_S = 6  # how long BirdNET-Pi cuts each recording when it isn't told
MOVED_KM = 5.0  # detections made further than this from the rest were made somewhere else
BATCH_EVENTS = 2000  # how many events are written at a time
# How far apart BirdNET-Pi and Wrennie, listening side by side for the minutes a move takes, may put
# one call (Wrennie then hears BirdNET-Pi's live stream, which comes some seconds late).
BOTH_HEARD_MS = 30_000
BOUT_MS = 30 * 60_000  # (no detection of Wrennie's is longer: how far back one may have begun)
ALONE_CACHE_KB = 64 * 1024  # what of the station's database is held in memory, written in one go
SAID_EVERY_S = 20.0  # how far along the reading is, is said no oftener than this
# Where birds' mornings start at a station whose times are right: half an hour before sunrise. One
# that starts this many hours away from it says the times were read in the wrong zone.
DAWN_START_H = -0.5
SHIFTED_H = 1.5
DAWN_BIN_MIN = 15
_TOGETHER = ("visit", "guided_bulk")  # how BirdNET-Pi records an answer given to many recordings at once
_VERDICT = {"confirmed": "yes", "false_positive": "no", "hidden": "no", "unsure": "unsure"}
_DECIDED = ("confirmed", "false_positive", "hidden")
# The marks that say how an event was settled: taken off and put on afresh whenever it is settled again.
_SETTLED = ("established", "doubted", BIRDNETPI_WORD)
_NAME = re.compile(
    r"(?P<common>.+)-(?P<pct>\d{1,3})-(?P<date>\d{4}-\d{2}-\d{2})-birdnet-(?:(?P<stream>RTSP_\d+)-)?"
)
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_OWN_WEATHER = ("Temp", "ConditionCode", "WindSpeed", "WindDirection")
SQLITE_HEADER = b"SQLite format 3\x00"
JOURNAL_HEADER = bytes.fromhex("d9d505f920a163d7")


@dataclass(frozen=True)
class EvidenceRule:
    """When an imported event counts: the live engine's rule (``settings.detection``)."""

    min_conf: float = 0.7
    min_hits: int = 2
    single_hit_conf: float = 0.85
    slope: float = 1.0


def on_wrennie_scale(conf: float, sensitivity: float | None, slope: float = 1.0) -> float:
    """A BirdNET-Pi score as Wrennie would have scored the same sound: undo the old station's
    sensitivity slope, apply Wrennie's."""
    if sensitivity is None:
        return conf
    old = slope_from_birdnetpi_sensitivity(sensitivity)
    if old == slope:
        return conf
    p = min(max(conf, 1e-6), 1 - 1e-6)
    return 1.0 / (1.0 + math.exp(-math.log(p / (1 - p)) * slope / old))


@dataclass
class ImportReport:
    detections: int = 0
    unreadable: int = 0
    events: int = 0
    # Where the events brought in stand once BirdNET-Pi's answers and the history's own word are
    # applied: counted, confirmed by a person, said no to, or waiting (of a bird said never to be
    # here; or, judged again by Wrennie's rule, too faint to count).
    confirmed: int = 0
    verified: int = 0
    rejected: int = 0
    unconfirmed: int = 0
    rescaled: int = 0
    established: int = 0
    doubted: int = 0
    already_imported: int = 0
    species: int = 0  # birds new to the station
    kinds: int = 0  # birds among the events brought in
    reviews: int = 0
    named: int = 0  # detections a person gave another bird on BirdNET-Pi
    favorites: int = 0
    muted: int = 0
    thresholds: int = 0  # birds with a score of their own there: listed in ``own_scores``, not set here
    notes: int = 0
    clips_linked: int = 0
    clips_missing: int = 0  # detections whose recording BirdNET-Pi no longer has
    recordings_left: int = 0  # recordings that stay behind: with no detection, or in a form not played here
    pinned: int = 0
    weather_hours: int = 0
    weather_own_hours: int = 0  # hours with readings of the station's own sensors
    weather_skipped: int = 0
    duplicates: int = 0  # rows BirdNET-Pi had twice
    came_since: int = 0  # (``catch_up``) detections brought in that weren't here yet
    both_heard: int = 0  # (``catch_up``) visits left out because Wrennie heard and counted them itself
    other_sounds: int = 0  # sounds that aren't birds, noted apart
    sounds_left_out: int = 0  # sounds that aren't birds, not kept (voices, or the station doesn't note them)
    orphans: int = 0  # answers, notes and preferences about detections or birds that aren't there any more
    renamed: int = 0  # detections of a bird BirdNET names otherwise now
    timezone: str = ""  # the zone BirdNET-Pi's times were read in
    dawn_shift_hours: float | None = None
    # The whole history from BirdNET-Pi: what it counted, what counts here, and how much of that
    # counts on its word alone (visits heard faintly or once, and the birds only ever heard so,
    # which Your list marks).
    birdnet_pi_counted: dict = field(default_factory=dict)
    wrennie_counts: dict = field(default_factory=dict)
    on_birdnet_pi_word: dict = field(default_factory=dict)
    own_scores: list[dict] = field(default_factory=list)
    unknown_names: list[str] = field(default_factory=list)  # birds the station's model doesn't name so
    seconds: float = 0.0
    remarks: list[str] = field(default_factory=list)  # what's worth knowing, in plain words
    warnings: list[str] = field(default_factory=list)  # what may need putting right


def _safe_common(common: str) -> str:
    """The folder name BirdNET-Pi uses for a species' clips ("/", in some languages' names, since its 2.9)."""
    return common.replace("'", "").replace("/", "_").replace(" ", "_")


_NOT_ON_WINDOWS = re.compile(r'[<>:"|?*]')


def held(name: str) -> str:
    """A recording's name as this computer can hold it. BirdNET-Pi puts the time of day in each
    (``Blue_Jay-91-2026-03-05-birdnet-09:15:32.mp3``), and Windows can't have a colon in a name."""
    return _NOT_ON_WINDOWS.sub("_", name) if os.name == "nt" else name


_NOT_IN_KEY = re.compile(r"[^\w.\-]|_")  # (\w is every letter and digit, and "_", which goes too)
_PLAIN_KEY = {n: None for n in range(128) if not (chr(n).isalnum() or chr(n) in ".-")}


def _key(name: str) -> str:
    """A recording's name with only its letters, digits, dots and dashes, for finding it whatever
    became of the colons in its time of day on the way (a copy made on Windows, say). (Asked for
    every detection of a history, a million times and more: it is done in one go, not letter by
    letter, and a name in plain letters, as nearly all are, by the quickest way there is. An accent
    written as a letter of its own, as a Mac may leave it, is put back on its letter first.)"""
    if name.isascii():
        return name.translate(_PLAIN_KEY).casefold()
    return _NOT_IN_KEY.sub("", unicodedata.normalize("NFC", name)).casefold()


# -- a copy of a database that may be in use -----------------------------------------------------------


class CopyFailed(RuntimeError):
    """Why a copy of BirdNET-Pi's database couldn't be made, in plain words."""


def copy_live(source: Path, target: Path, *, tries: int = 12, pause: float = 0.5) -> None:
    """A consistent copy of a BirdNET-Pi database that may be in use, made without holding it up.

    BirdNET-Pi gives up on writing a detection when its database stays locked for about nineteen
    seconds, and the recording goes with it, so nothing here locks it: the file is copied as it
    lies, and the copy is kept only when nothing was written to the original meanwhile (its change
    counter reads the same before and after, and no write was under way at either end), then
    checked through. Otherwise it is copied again, straight after the write that spoiled it. A
    database in WAL mode, whose readers never hold up its writer, is copied with SQLite's backup."""
    source, target = Path(source), Path(target)
    journal = source.with_name(source.name + "-journal")
    part = target.with_name(target.name + ".part")
    spoiled = 0
    try:
        for _ in range(tries):
            head = _header(source)
            if not head.startswith(SQLITE_HEADER):
                raise CopyFailed(f"{source.name} isn’t a database: choose BirdNET-Pi’s birds.db.")
            if head[18] == 2:  # WAL
                _backup(source, part)
            else:
                if _writing(journal):
                    time.sleep(pause)
                    continue
                shutil.copyfile(source, part)
                if _header(source)[24:28] != head[24:28] or _writing(journal):
                    continue  # written to meanwhile: again, while it is quiet
            if _whole(part):
                os.replace(part, target)
                return
            spoiled += 1
            if spoiled >= 2:  # the same each time: it's the original
                if _mended(part):
                    os.replace(part, target)
                    return
                raise CopyFailed("BirdNET-Pi’s database is damaged, so its history can’t be read.")
        raise CopyFailed(
            "BirdNET-Pi kept writing to its database while it was being copied. Try again in a quieter "
            "hour (at night, say)."
        )
    finally:
        part.unlink(missing_ok=True)


def _header(path: Path) -> bytes:
    with open(path, "rb") as fh:
        return fh.read(100)


def open_old(path: Path) -> sqlite3.Connection:
    """A BirdNET-Pi's database, to be read. A damaged letter in a bird's name (a card that is wearing
    out leaves such things) is replaced, instead of stopping the whole import at that line."""
    con = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    con.text_factory = lambda raw: raw.decode("utf-8", "replace")
    return con


def _writing(journal: Path) -> bool:
    """Whether a write is under way: its rollback journal is there, and live."""
    try:
        with open(journal, "rb") as fh:
            return fh.read(8) == JOURNAL_HEADER
    except OSError:
        return False


def _backup(source: Path, target: Path) -> None:
    src = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()


def _whole(path: Path) -> bool:
    """Whether a copy reads through without a fault."""
    try:
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            return con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            con.close()
    except sqlite3.DatabaseError:
        return False


def _mended(path: Path) -> bool:
    """Whether a copy reads through once it is written afresh without its indexes. (On a card that is
    wearing out it can be an index alone that is damaged, with every detection still there; the
    import can do without them.)"""
    try:
        con = sqlite3.connect(path)
        try:
            con.execute("PRAGMA writable_schema=ON")
            con.execute("DELETE FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL")
            con.commit()
        finally:
            con.close()
        con = sqlite3.connect(path)  # (which reads what is left of it as if they had never been there)
        try:
            # The room the indexes had is all that may be amiss: rows that can't be told to be whole
            # are never brought in as if they were.
            wrong = "\n".join(r[0] for r in con.execute("PRAGMA integrity_check(1000000000)")).splitlines()
            if any("never used" not in line for line in wrong if not line.startswith("***")):
                return False
            con.execute("VACUUM")
        finally:
            con.close()
    except sqlite3.DatabaseError:
        return False
    return _whole(path)


# -- what is read -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Old:
    """What BirdNET-Pi's own settings (``birdnet.conf``) say about its history, where known."""

    model: str = ""
    perch: bool = False  # its scores are Perch's, which sensitivity never bent
    chunk_ms: int = CHUNK_MS
    lead_ms: int = 1500  # how far each recording begins before its detection
    sensitivity: float | None = None


def _old_station(conf: dict[str, str] | None) -> _Old:
    conf = conf or {}
    model = (conf.get("MODEL") or "").strip()
    perch = "perch" in model.lower()
    try:
        length = int(conf.get("EXTRACTION_LENGTH") or "")
    except ValueError:
        length = EXTRACTION_LENGTH_S  # (as BirdNET-Pi takes it, left empty)
    return _Old(
        model,
        perch,
        PERCH_CHUNK_MS if perch else CHUNK_MS,
        round(max(0.0, (length - 3) / 2) * 1000),
        _number(conf.get("SENSITIVITY")),
    )


@dataclass
class _Chunk:
    file: str
    at: int  # when it began (UTC ms)
    conf: float  # its score on Wrennie's scale
    moment: str  # its date and time as BirdNET-Pi wrote them: the same moment twice counts once
    key: str = field(init=False, repr=False, compare=False)  # what its recording is found by (``_key``)

    def __post_init__(self) -> None:
        self.conf = round(self.conf, 4)  # (as it is kept, so it is judged the same when read back)
        self.key = _key(self.file)


@dataclass
class _Pending:
    sci: str  # the bird, by the name BirdNET uses now
    com: str
    source: str  # "" for BirdNET-Pi's own microphone, or the stream it came from ("RTSP_1")
    kind: str  # "heard", "answered" (a person said yes, no or hidden), "named" or "sound"
    start_ms: int
    end_ms: int
    chunks: list[_Chunk] = field(default_factory=list)
    answers: list[dict] = field(default_factory=list)  # BirdNET-Pi's answers about these recordings
    model_bird: str | None = None  # (named) the bird the model had named, where that can be told
    named_utc_ms: int | None = None


@dataclass(frozen=True)
class _Evidence:
    hits: int
    strong: int
    max_conf: float
    mean_conf: float
    best: _Chunk


def _evidence(chunks: Iterable[_Chunk], min_conf: float) -> _Evidence:
    """What a run of chunks says, each moment once (BirdNET-Pi sometimes wrote one moment twice,
    from two analyses of a recording). The clearest chunk is the earliest of the clearest."""
    by_moment: dict[str, float] = {}
    best: _Chunk | None = None
    for c in chunks:
        by_moment[c.moment] = max(by_moment.get(c.moment, c.conf), c.conf)
        if best is None or c.conf > best.conf:
            best = c
    scores = list(by_moment.values())
    return _Evidence(
        len(scores), sum(s >= min_conf for s in scores), max(scores), sum(scores) / len(scores), best
    )


def _was_clear(auto_status: str, marks: Iterable[str]) -> bool:
    """Whether an event was clear by itself, going by how it was settled before (for one whose
    chunks an earlier version didn't keep, so it can't be worked out again): it counted, or would
    have but for its bird being said never to be here, and not because its bird was known here or
    on BirdNET-Pi's word."""
    marks = set(marks)
    if marks & {"established", BIRDNETPI_WORD}:
        return False
    return auto_status == "confirmed" or "doubted" in marks


@contextmanager
def _to_itself(repo: Repository) -> Iterator[bool]:
    """The station's database to this import alone, where nobody else has it open (as when Wrennie
    is being installed: the station doesn't run yet). What is done meanwhile is one change, kept
    in a plain journal: all of it is there at the end, or none of it.

    Why: written a little at a time, as it must be while the station listens and writes too, the
    same pages of the database are written again and again (for a million detections, two
    gigabytes written to make a database of three hundred megabytes, most of it here and there
    rather than on end), which a memory card is slow at: a quarter of an hour on a Raspberry Pi 5.

    Gives False, and changes nothing, where someone else has the database open (the app, while
    the station runs), where it isn't kept in a file, or in the middle of a change."""
    con = repo.con
    took = False
    if not con.in_transaction:
        wait = con.execute("PRAGMA busy_timeout").fetchone()[0]
        con.execute("PRAGMA busy_timeout=0")  # (asked once: with someone else here the answer is no)
        try:
            took = (
                con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
                and con.execute("PRAGMA journal_mode=TRUNCATE").fetchone()[0] == "truncate"
            )
        except sqlite3.OperationalError:
            took = False
        finally:
            con.execute(f"PRAGMA busy_timeout={int(wait)}")
    if not took:
        yield False
        return
    cache = con.execute("PRAGMA cache_size").fetchone()[0]
    con.execute(f"PRAGMA cache_size=-{ALONE_CACHE_KB}")
    try:
        with repo.transaction():
            yield True
    finally:
        con.execute(f"PRAGMA cache_size={int(cache)}")
        try:
            con.execute("PRAGMA journal_mode=WAL")
        except sqlite3.OperationalError:  # (whoever opens it next puts it back: ``store.connect``)
            pass


def _only_since_last(src: sqlite3.Connection, repo: Repository, tz: ZoneInfo) -> str | None:
    """Have ``src`` show only the detections of the days since the last one brought in (that day
    included): a table of them that stands before BirdNET-Pi's own. Returns that day, or None when
    nothing was ever brought in, and everything is to be read."""
    last = repo.con.execute("SELECT max(at_utc_ms) FROM legacy_detections").fetchone()[0]
    if last is None:
        return None
    day = from_utc_ms(last, tz).date().isoformat()
    src.execute("CREATE TEMP TABLE detections AS SELECT * FROM main.detections WHERE 0")
    src.execute(
        "INSERT INTO temp.detections SELECT * FROM main.detections WHERE Date >= ? ORDER BY rowid", (day,)
    )
    return day


def catch_up(
    db_path: Path,
    repo: Repository,
    timezone: str,
    *,
    clips_root: Path | None = None,
    names: dict[str, str] | None = None,
    gap_seconds: float = 10.0,
    rule: EvidenceRule | None = None,
    conf: dict[str, str] | None = None,
    work: Path | None = None,
    lines: likely.Lines = (likely.LIKELY, likely.MOVED_FROM),
) -> ImportReport:
    """Bring in what BirdNET-Pi heard since its history was brought in, while the station runs (see
    the module's notes; the arguments are ``import_birdnetpi``'s). Its detections and their
    recordings only: what else comes with a history came with it."""
    began = time.perf_counter()
    tz = ZoneInfo(timezone)
    run = _Run(
        repo,
        tz,
        rule or EvidenceRule(),
        names or {},
        _old_station(conf),
        gap_ms=round(gap_seconds * 1000),
        adopt=None,
        other_sounds=False,
        catching_up=True,
        say=lambda _msg: None,
        step=lambda _phase, _done, _total: None,
    )
    report = run.report
    report.timezone = timezone
    src = open_old(db_path)
    try:
        tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "detections" not in tables:
            raise ValueError(f"{db_path} has no detections table; is it a BirdNET-Pi database?")
        since = _only_since_last(src, repo, tz)
        had = repo.con.execute("SELECT count(*) FROM legacy_detections").fetchone()[0]
        events_before = repo.con.execute("SELECT coalesce(max(id), 0) FROM events").fetchone()[0]
        run.read_old_station(src, tables)
        if clips_root is not None:
            run.index = _Recordings(clips_root / "By_Date", work, since=since)
        run.read_detections(src)
        report.came_since = repo.con.execute("SELECT count(*) FROM legacy_detections").fetchone()[0] - had
        # (Every bird and day this may have changed: a visit that was still going on when the
        # history was read has got longer.)
        days = repo.con.execute(
            "SELECT DISTINCT local_date, species_id FROM events WHERE origin = 'import' AND local_date >= ?",
            (since or "",),
        ).fetchall()
        report.kinds = repo.con.execute(
            "SELECT count(DISTINCT species_id) FROM events WHERE id > ? AND origin = 'import'",
            (events_before,),
        ).fetchone()[0]
        if report.came_since:
            birds = {species_id for _, species_id in days}
            evidence = {"min_hits": run.rule.min_hits, "single_hit_conf": run.rule.single_hit_conf}
            for species_id in sorted(birds):
                repo.resettle(species_id, run.rule.min_conf, **evidence)
            with repo.transaction():
                for local_date, species_id in days:
                    repo.recompute_rollups(local_date, species_id)
            likely.look_again(repo, lines, evidence, judge="history", birds=birds)
            repo.bump_meta(INSIGHTS_BASIS)
            poke(repo.con, "snapshot", round(time.time() * 1000))
    finally:
        src.close()
        if run.index is not None:
            run.index.close()
    report.seconds = round(time.perf_counter() - began, 2)
    return report


def caught_up_in_words(report: ImportReport) -> str:
    """What ``catch_up`` brought, for someone watching the installer."""
    if not report.came_since:
        return "Nothing BirdNET-Pi heard while the station moved was missing."
    of = f" of {_some(report.kinds, 'bird', 'birds')}" if report.kinds else ""
    one = report.came_since == 1
    return (
        f"{_some(report.came_since, 'detection', 'detections')}{of} that BirdNET-Pi made while the station "
        f"moved {'has' if one else 'have'} come over too."
    )


def import_birdnetpi(
    db_path: Path,
    repo: Repository,
    timezone: str,
    *,
    clips_root: Path | None = None,
    adopt: Path | None = None,
    names: dict[str, str] | None = None,
    gap_seconds: float = 10.0,
    rule: EvidenceRule | None = None,
    progress: Callable[[str], None] | None = None,
    tick: Callable[[str, int, int], None] | None = None,
    now_ms: int | None = None,
    conf: dict[str, str] | None = None,
    other_sounds: bool = False,
    zone_from: str = "",
    work: Path | None = None,
    rejudge: bool = False,
    lines: likely.Lines = (likely.LIKELY, likely.MOVED_FROM),
) -> ImportReport:
    """Bring a BirdNET-Pi station's history in. ``progress`` hears what's happening in words;
    ``tick`` hears (phase, done, total) for a progress bar: 'reading' as detections are read, then
    'extras' (preferences, notes, weather) and 'summaries'.

    What BirdNET-Pi counted counts here, marked where the station's own ``rule`` wouldn't have
    counted it. With ``rejudge`` the history is judged by that rule alone instead, and what it
    wouldn't have counted waits. ``lines`` are the station's for how likely a bird has to be
    (``wrennie.likely``), used where it knows which birds are likely at its place.

    ``timezone`` is the one BirdNET-Pi's times are read in: the zone its computer kept them in
    (``zone_from`` says where it was learned, for the report). ``conf`` is its ``birdnet.conf``,
    where that can be read (the model it ran, how its recordings were cut). With ``other_sounds``
    the station notes sounds that aren't birds, so those come too. A bird
    the station's model names otherwise than BirdNET-Pi's did comes in under its name
    (``birdnet3.renamed``), so that a station's history and what it hears from now on are one.

    ``clips_root`` is where BirdNET-Pi's recordings are (the folder holding ``By_Date``). Every
    recording of every event is linked where it lies, since a BirdNET-Pi beside the station keeps
    its own files; or, with ``adopt`` (the station's own clip folder), moved into it and kept like
    any other recording, which is how recordings from an uploaded backup come in. ``work`` is a
    folder for the list of them made on the way (the system's temporary folder otherwise)."""
    began = time.perf_counter()
    run = _Run(
        repo,
        ZoneInfo(timezone),
        rule or EvidenceRule(),
        names or {},
        _old_station(conf),
        gap_ms=round(gap_seconds * 1000),
        adopt=adopt,
        other_sounds=other_sounds,
        rejudge=rejudge,
        say=progress or (lambda _msg: None),
        step=tick or (lambda _phase, _done, _total: None),
    )
    report = run.report
    report.timezone = timezone
    src = open_old(db_path)
    try:
        tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "detections" not in tables:
            raise ValueError(f"{db_path} has no detections table; is it a BirdNET-Pi database?")
        last_species = repo.con.execute("SELECT coalesce(max(id), 0) FROM species").fetchone()[0]
        last_clip = repo.con.execute("SELECT coalesce(max(id), 0) FROM clips").fetchone()[0]
        events_before = repo.con.execute("SELECT coalesce(max(id), 0) FROM events").fetchone()[0]
        listed_before = _listed(repo.con)
        run.read_old_station(src, tables)
        if clips_root is not None:
            run.say("Looking through BirdNET-Pi's recordings")
            run.index = _Recordings(clips_root / "By_Date", work)
        with _to_itself(repo):
            run.read_detections(src)

        run.step("extras", 0, 0)
        if "species_prefs" in tables:
            again = repo.get_meta(PREFS_CAME) is not None
            if run.isolated(
                "birds’ preferences",
                lambda: run.import_prefs(src, last_species if again else None, last_clip if again else None),
            ):
                repo.set_meta(PREFS_CAME, "1")
        if "notes" in tables:
            run.isolated("notes", lambda: run.import_notes(src))
        if "weather" in tables:
            run.isolated("weather", lambda: run.import_weather(src))
        if "weather_local_observations" in tables:
            run.isolated("own weather readings", lambda: run.import_own_weather(src))
        run.settle_history()
        _apply_standing(repo, run.rule, report)
        run.say("Rebuilding daily summaries")
        run.step("summaries", 0, 0)
        if not rejudge:
            evidence = {"min_hits": run.rule.min_hits, "single_hit_conf": run.rule.single_hit_conf}
            likely.look_again(repo, lines, evidence, judge="history")
        repo.rebuild_rollups()
        report.species = repo.con.execute(  # (birds heard: not one a person said the model named wrongly)
            "SELECT count(*) FROM species WHERE id > ? AND id IN (SELECT species_id FROM events)",
            (last_species,),
        ).fetchone()[0]
        report.kinds = repo.con.execute(
            "SELECT count(DISTINCT species_id) FROM events WHERE id > ? AND origin = 'import'",
            (events_before,),
        ).fetchone()[0]
        run.finish(events_before, zone_from)
        if report.events or _listed(repo.con) - listed_before:
            # History has come over (or what came before counts now, and birds have joined the
            # list): the birds BirdNET may have named in place of another are looked for now.
            alike.refresh(repo.con, now_ms if now_ms is not None else round(time.time() * 1000))
    finally:
        src.close()
        if run.index is not None:
            run.index.close()
    report.seconds = round(time.perf_counter() - began, 2)
    _remember(repo, report)
    return report


def _remember(repo: Repository, report: ImportReport) -> None:
    try:
        had = json.loads(repo.get_meta(CAME) or "{}")
    except ValueError:
        had = {}
    if not isinstance(had, dict):
        had = {}
    now = {name: int(had.get(name) or 0) + int(getattr(report, name)) for name in CAME_WITH}
    with repo.transaction():
        repo.set_meta(CAME, json.dumps(now))


def came(con: sqlite3.Connection) -> dict | None:
    """What the station holds that came from BirdNET-Pi, for telling its owner: how many detections,
    of how many birds, over which days, and what came with them. None when nothing has."""
    visits, birds, first, last = con.execute(
        "SELECT count(*), count(DISTINCT species_id), min(local_date), max(local_date) FROM events "
        "WHERE origin = 'import' AND status != 'rejected'"
    ).fetchone()
    if not visits:
        return None
    try:
        row = con.execute("SELECT value FROM meta WHERE key = ?", (CAME,)).fetchone()
        with_them = json.loads(row[0]) if row else {}
    except ValueError:
        with_them = {}
    if not isinstance(with_them, dict):
        with_them = {}
    return {
        "detections": con.execute("SELECT count(*) FROM legacy_detections").fetchone()[0],
        "visits": visits,
        "birds": birds,
        "first": first,
        "last": last,
        **{name: int(with_them.get(name) or 0) for name in CAME_WITH},
    }


class _Run:
    """One import: what it has learned of the old station, and what it has brought in so far."""

    def __init__(
        self,
        repo: Repository,
        tz: ZoneInfo,
        rule: EvidenceRule,
        names: dict[str, str],
        old: _Old,
        *,
        gap_ms: int,
        adopt: Path | None,
        other_sounds: bool,
        rejudge: bool = False,
        catching_up: bool = False,
        say: Callable[[str], None],
        step: Callable[[str, int, int], None],
    ) -> None:
        self.repo, self.con, self.tz, self.rule, self.names, self.old = repo, repo.con, tz, rule, names, old
        self.gap_ms = gap_ms
        self.adopt = adopt
        self.notes_sounds = other_sounds
        self.rejudge = rejudge  # judge the history by the station's rule alone, not as BirdNET-Pi counted it
        self.catching_up = catching_up  # only what came since the last time, beside a station that runs
        self.say, self.step = say, step
        # BirdNET-Pi's names for birds the station's model names otherwise, and those it has none for.
        # BirdNET+ V3.0's are worked out from its makers' own taxonomy (``models/birdnet3_names.json``).
        self.renamed, self.gone = birdnet3.renamed(), birdnet3.gone()
        self.report = ImportReport()
        self.index: _Recordings | None = None
        self.found: dict[str, tuple] = {}  # where this batch's recordings are, by their keys
        self.model_id = repo.ensure_model(LEGACY_MODEL)
        self.sources: dict[str, int] = {}
        self.columns: set[str] = set()
        self.answers: dict[str, dict] = {}  # BirdNET-Pi's answers, by recording
        self.used_answers: set[str] = set()  # those about a detection still there, as it is
        # The recordings a person gave another bird: (the bird the model had named, when, its names before).
        self.renames: dict[str, tuple[str | None, int | None, list[str]]] = {}
        self.common: dict[str, str] = {}  # each bird's common name in the old database
        self.where: tuple[float, float] | None = None  # the station's place, by its detections
        self.folds: dict[int, int] = {}  # rows of the autumn's repeated hour heard the second time round
        self.sunrise: dict[str, float | None] = {}
        self.dawn = [0] * (24 * 60 // DAWN_BIN_MIN)
        self.dawn_days: set[str] = set()
        self.unknown: set[str] = set()
        self.matched: set = set()  # the events already here that this import came upon
        self.hidden = 0
        self.last_sens: float | None = None
        self.fresh = True  # nothing was ever brought in before: nothing to look up
        self.open: dict[tuple, _Pending] = {}
        self.batch: list[_Pending] = []

    # -- what the old station was -------------------------------------------------------------------

    def read_old_station(self, src: sqlite3.Connection, tables: set[str]) -> None:
        """What is worth knowing before its detections are read: its answers, the recordings a
        person gave another bird, its place and its clock."""
        self.columns = {r[1] for r in src.execute("PRAGMA table_info(detections)")}
        for sci, com in src.execute("SELECT DISTINCT Sci_Name, Com_Name FROM detections"):
            if sci and com:
                self.common.setdefault(str(sci), str(com))
        if "detection_reviews" in tables:
            got = {r[1] for r in src.execute("PRAGMA table_info(detection_reviews)")}
            pick = ", ".join(
                c if c in got else f"NULL AS {c}" for c in ("sci_name", "reviewed_via", "note", "created_at")
            )
            for r in src.execute(f"SELECT rowid AS id, file_name, status, {pick} FROM detection_reviews"):
                self.answers[str(r["file_name"])] = dict(r)
        if "review_rename_archive" in tables:
            self._read_renames(src)
        if "Sens" in self.columns:
            last = src.execute("SELECT Sens FROM detections ORDER BY rowid DESC LIMIT 1").fetchone()
            self.last_sens = _number(last[0]) if last else None
        if {"Lat", "Lon"} <= self.columns:
            self._read_place(src)
        self._read_clock(src)
        if self.old.perch:
            self.report.remarks.append(
                f"BirdNET-Pi was set to listen with {self.old.model}, whose scores its sensitivity never "
                "bent, so they were kept as they were. Anything heard before it moved to Perch may count "
                "differently here."
            )
        self.fresh = not (
            self.con.execute("SELECT 1 FROM legacy_detections LIMIT 1").fetchone()
            or self.con.execute("SELECT 1 FROM deleted_legacy LIMIT 1").fetchone()
        )
        if not self.fresh:
            self._follow_renames()

    def _read_renames(self, src: sqlite3.Connection) -> None:
        """The recordings a person gave another bird (BirdNET-Pi Enhanced keeps each change, with
        what was said of it before): for each, the bird the model had named, where that can be told."""
        back: dict[str, tuple[str, object, object]] = {}
        for r in src.execute(
            "SELECT old_file, new_file, snapshot_json, created_at FROM review_rename_archive ORDER BY rowid"
        ):
            back[str(r["new_file"])] = (str(r["old_file"]), r["snapshot_json"], r["created_at"])
        coms = {_safe_common(com): sci for sci, com in self.common.items()}
        for sci, com in self.names.items():
            coms.setdefault(_safe_common(com), sci)
        for new, (old, snapshot, when) in back.items():
            chain, first = [old], (old, snapshot)
            while first[0] in back and back[first[0]][0] not in chain:  # renamed more than once
                first = back[first[0]][:2]
                chain.append(first[0])
            sci = _answered_bird(first[1])
            if sci is None and (name := _NAME.match(first[0])):
                sci = coms.get(name["common"])
            stamp = _number(when)
            self.renames[new] = (
                self.renamed.get(sci, sci) if sci else None,
                round(stamp * 1000) if stamp else None,
                chain,
            )

    def _follow_renames(self) -> None:
        """A recording brought in before and given another bird since on BirdNET-Pi is the same
        recording: it is known here by its new name from now on."""
        for new, (_, _, chain) in self.renames.items():
            for table in ("legacy_detections", "deleted_legacy"):
                if self.con.execute(f"SELECT 1 FROM {table} WHERE file_name = ?", (new,)).fetchone():
                    continue
                for old in chain:
                    if self.con.execute(
                        f"UPDATE {table} SET file_name = ? WHERE file_name = ?", (new, old)
                    ).rowcount:
                        break

    def _read_place(self, src: sqlite3.Connection) -> None:
        """Where its detections were made: the place most of them were, and a word when some were
        made somewhere else (a station that moved)."""
        places = []
        for lat, lon, n in src.execute(
            "SELECT round(Lat, 3), round(Lon, 3), count(*) FROM detections "
            "WHERE Lat IS NOT NULL AND Lon IS NOT NULL GROUP BY 1, 2 ORDER BY 3 DESC"
        ):
            lat, lon = _number(lat), _number(lon)
            if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            if (lat, lon) in ((0.0, 0.0), (-1.0, -1.0)):  # (never set)
                continue
            places.append((lat, lon, n))
        if not places:
            return
        self.where = places[0][:2]
        away = [(n, _km(self.where, (lat, lon))) for lat, lon, n in places[1:]]
        away = [(n, km) for n, km in away if km > MOVED_KM]
        if away:
            self.report.warnings.append(
                f"{sum(n for n, _ in away):,} of BirdNET-Pi’s detections were made somewhere else, up to "
                f"{max(km for _, km in away):,.0f} km from where the rest were: the station must have "
                "moved. They are kept as if heard here."
            )

    def _read_clock(self, src: sqlite3.Connection) -> None:
        """In autumn the clock goes back and an hour comes twice: BirdNET-Pi wrote both by the clock
        alone. Its rows are in the order it heard them, so on that day those in the repeated hour
        that come after the clock went back (time jumping back) are the second time round."""
        for (date,) in src.execute("SELECT DISTINCT Date FROM detections").fetchall():
            twice = _repeated_hour(str(date), self.tz)
            if twice is None:
                continue
            latest, after = "", False
            for rowid, clock in src.execute(
                "SELECT rowid, Time FROM detections WHERE Date = ? AND Time >= ? AND Time < ? ORDER BY rowid",
                (str(date), *twice),
            ):
                clock = str(clock)
                if not after and latest and _seconds(clock) < _seconds(latest) - 60:
                    after = True
                if after:
                    self.folds[rowid] = 1
                else:
                    latest = max(latest, clock)

    # -- its detections ----------------------------------------------------------------------------------

    def read_detections(self, src: sqlite3.Connection) -> None:
        total = src.execute("SELECT count(*) FROM detections").fetchone()[0]
        self.say(f"Reading {total:,} detections")
        self.step("reading", 0, total)
        sens = "Sens" if "Sens" in self.columns else "NULL AS Sens"
        # Read bird by bird, by the names the station's model has for them: two of BirdNET-Pi's
        # birds that it counts as one are read together, as the one bird they are here.
        moved = {old: self.renamed[old] for old in sorted(self.common) if old in self.renamed}
        bird_now = (
            "CASE Sci_Name " + "WHEN ? THEN ? " * len(moved) + "ELSE Sci_Name END" if moved else "Sci_Name"
        )
        rows = src.execute(
            f"SELECT rowid AS id, Date, Time, Sci_Name, Com_Name, Confidence, {sens}, File_Name, "
            f"{bird_now} AS Bird FROM detections ORDER BY Bird, Date, Time, rowid",
            [name for pair in moved.items() for name in pair],
        )
        bird, day, group, files = None, None, [], set()
        began = said_at = time.monotonic()
        said = 0  # the tenth of the way last said
        for row in rows:
            self.report.detections += 1
            if row["Bird"] != bird or row["Date"] != day:
                self._feed(group)
                group, files = [], set()
                if row["Bird"] != bird:
                    self._close_all()
                bird, day = row["Bird"], row["Date"]
            if row["File_Name"] in files:
                self.report.duplicates += 1  # the same recording written twice
                continue
            files.add(row["File_Name"])
            heard = self._read_row(row)
            if heard is not None:
                group.append(heard)
            if len(self.batch) >= BATCH_EVENTS:
                self._write(self.batch)
                self.batch = []
                self.step("reading", self.report.detections, total)
                # How far along it is, a tenth of the way at a time (and not every few seconds, on
                # a quick computer): detections are read at an even pace, so the time left can be told.
                tenth, now = self.report.detections * 10 // total, time.monotonic()
                if said < tenth < 10 and now - said_at >= SAID_EVERY_S:
                    said, said_at = tenth, now
                    self.say(f"{tenth * 10}% read, {_left(now - began, self.report.detections, total)}")
        self._feed(group)
        self._close_all()
        self._write(self.batch)
        self.batch = []
        self.step("reading", total, total)

    def _read_row(self, row: sqlite3.Row) -> tuple | None:
        """One row as (when, its number, the chunk, the bird, its common name, how it was heard and
        the answer about it), or None when it can't be read."""
        try:
            date, clock = str(row["Date"]), str(row["Time"])
            naive = dt.datetime.fromisoformat(f"{date}T{clock}")
            at = to_utc_ms(naive.replace(tzinfo=self.tz, fold=self.folds.get(row["id"], 0)))
            raw = float(row["Confidence"])
            file = str(row["File_Name"] or "")
            sci = str(row["Sci_Name"] or "").strip()
        except (TypeError, ValueError, OverflowError):
            self.report.unreadable += 1
            return None
        if not sci or not file or not math.isfinite(raw):
            self.report.unreadable += 1
            return None
        # (A sensitivity that isn't a number bends nothing, and Perch's scores it never bent.)
        sensitivity = None if self.old.perch else _number(row["Sens"])
        name = _NAME.match(file)
        stream = (name["stream"] or "") if name else ""
        now = self.renamed.get(sci, sci)
        # (A bird counted with another now is called what BirdNET-Pi called that one.)
        com = (
            self.names.get(now)
            or (self.common.get(now) if now != sci else None)
            or str(row["Com_Name"] or now)
        )
        moment = f"{date} {clock}"
        if now in NOT_BIRDS:
            chunk = _Chunk(file, at, on_wrennie_scale(raw, sensitivity, self.rule.slope), moment)
            return at, row["id"], chunk, now, com, ("sound", stream), None
        self.report.renamed += now != sci
        if (self.names and now not in self.names) or now in self.gone:
            self.unknown.add(now)
        self._dawn(date, at)
        answer = self.answers.get(file)
        if answer is not None and str(answer.get("sci_name") or sci) != sci:
            answer = None  # said of the bird it was before it was given another: not of this one
        if answer is not None:
            self.used_answers.add(file)
        status = str(answer["status"]) if answer is not None else ""
        named = file in self.renames or (raw == 0 and name is not None and int(name["pct"]) > 0)
        if named and status not in ("false_positive", "hidden"):
            # A person named this bird (BirdNET-Pi then puts the score at 0). The model's score,
            # still in the recording's name, was for the bird it had named, where that is known.
            model_bird, when, _ = self.renames.get(file, (None, None, []))
            model_bird = model_bird if model_bird != now else None
            score = 0.0
            if model_bird and name is not None:
                score = on_wrennie_scale(int(name["pct"]) / 100, sensitivity, self.rule.slope)
            chunk = _Chunk(file, at, score, moment)
            return at, row["id"], chunk, now, com, ("named", stream, model_bird), when
        conf = on_wrennie_scale(raw, sensitivity, self.rule.slope)
        self.report.rescaled += conf != raw
        how = ("answered", stream, status) if status in _DECIDED else ("heard", stream)
        return at, row["id"], _Chunk(file, at, conf, moment), now, com, how, answer

    def _feed(self, group: list[tuple]) -> None:
        """A bird's rows of one day, in the order they were heard, into the events they make: each
        way of being heard apart (heard, answered for, named by a person, on each stream)."""
        group.sort(key=lambda g: (g[0], g[1]))
        for at, _rowid, chunk, sci, com, how, extra in group:
            key = (sci, *how)
            end = at + self.old.chunk_ms
            cur = self.open.get(key)
            if cur is None or at - cur.end_ms > self.gap_ms:
                if cur is not None:
                    self.batch.append(cur)
                cur = self.open[key] = _Pending(sci, com, how[1], how[0], at, end)
                if how[0] == "named":
                    cur.model_bird = how[2]
            cur.chunks.append(chunk)
            cur.end_ms = max(cur.end_ms, end)
            if how[0] == "named":
                if extra is not None:
                    cur.named_utc_ms = max(cur.named_utc_ms or 0, extra)
            elif extra is not None:
                cur.answers.append(extra)

    def _close_all(self) -> None:
        self.batch.extend(self.open.values())
        self.open = {}

    def _dawn(self, date: str, at: int) -> None:
        """Where in the day each bird was heard, against sunrise at the station's place: for telling
        whether BirdNET-Pi's times were read in the right zone."""
        if self.where is None:
            return
        if date not in self.sunrise:
            try:
                rise = sun_times(dt.date.fromisoformat(date), *self.where, dt.UTC).sunrise
            except ValueError:
                rise = None
            self.sunrise[date] = rise.timestamp() * 1000 if rise else None
        rise_ms = self.sunrise[date]
        if rise_ms is None:
            return
        minutes = ((at - rise_ms) / 60_000 + 720) % 1440
        self.dawn[int(minutes // DAWN_BIN_MIN) % len(self.dawn)] += 1
        self.dawn_days.add(date)

    # -- writing what was read ------------------------------------------------------------------------

    def source_id(self, stream: str) -> int:
        """Where it was heard: BirdNET-Pi's own microphone, or one of its streams, each its own (as
        a stream here is), so two of them hearing one bird don't make it twice as sure."""
        if stream not in self.sources:
            name = (
                f"BirdNET-Pi import, stream {stream.removeprefix('RTSP_')}" if stream else "BirdNET-Pi import"
            )
            self.sources[stream] = self.repo.ensure_source(name, "import", {})
        return self.sources[stream]

    def species(self, sci: str, common: str | None = None) -> int:
        return self.repo.ensure_species(sci, self.names.get(sci) or common or self.common.get(sci))

    def known_species(self, sci: str) -> int | None:
        """A bird the station knows already, without making one it doesn't."""
        row = self.con.execute("SELECT id FROM species WHERE sci_name = ?", (sci,)).fetchone()
        return int(row[0]) if row else None

    def _strong(self, evidence: _Evidence) -> bool:
        """Whether a run of chunks would have counted by the station's own rule: heard clearly
        often enough, or once very surely."""
        return evidence.strong >= self.rule.min_hits or evidence.max_conf >= self.rule.single_hit_conf

    def _judged(self, strong: bool) -> tuple[str, tuple[str, ...]]:
        """An event's status and its mark. It counts as BirdNET-Pi counted it, marked as counting
        on BirdNET-Pi's word where the station's rule wouldn't have counted it; or (``rejudge``)
        by that rule alone, the weaker ones waiting."""
        if strong:
            return "confirmed", ()
        return ("unconfirmed", ()) if self.rejudge else ("confirmed", (BIRDNETPI_WORD,))

    def _write(self, batch: list[_Pending]) -> None:
        if not batch:
            return
        with self.repo.transaction():
            known, deleted = self._where(c.file for ev in batch for c in ev.chunks)
            if self.index is not None:
                self.found = self.index.find(c.key for ev in batch for c in ev.chunks)
            for ev in batch:
                if ev.kind == "sound":
                    self._sound(ev)
                    continue
                here = {c.file: known[c.file] for c in ev.chunks if c.file in known}
                gone = {c.file: deleted[c.file] for c in ev.chunks if c.file in deleted}
                if here or gone:
                    self._again(ev, here, gone)
                elif self.catching_up and ev.kind == "heard" and self._heard_here(ev):
                    self._leave(ev)
                else:
                    self._new(ev)
            if self.index is not None:
                self.index.used(self.found)

    def _where(self, files: Iterable[str]) -> tuple[dict[str, int], dict[str, int | None]]:
        """Which of these recordings were brought in before: the events they joined, and those
        deleted here since."""
        if self.fresh:
            return {}, {}
        names = list(dict.fromkeys(files))
        known: dict[str, int] = {}
        deleted: dict[str, int | None] = {}
        for at in range(0, len(names), 400):
            some = names[at : at + 400]
            marks = ",".join("?" * len(some))
            known.update(
                self.con.execute(
                    f"SELECT file_name, event_id FROM legacy_detections WHERE file_name IN ({marks})", some
                ).fetchall()
            )
            deleted.update(
                self.con.execute(
                    f"SELECT file_name, event_id FROM deleted_legacy WHERE file_name IN ({marks})", some
                ).fetchall()
            )
        return known, deleted

    def _heard_here(self, ev: _Pending) -> bool:
        """Whether Wrennie heard this visit itself, listening beside BirdNET-Pi, and counted it (or a
        person has answered for it): it would count twice."""
        species_id = self.known_species(ev.sci)
        return species_id is not None and (
            self.con.execute(
                "SELECT 1 FROM events WHERE species_id = ? AND origin != 'import' AND status != 'unconfirmed' "
                "AND start_utc_ms BETWEEN ? AND ? AND end_utc_ms >= ? LIMIT 1",
                (
                    species_id,
                    ev.start_ms - BOUT_MS,
                    ev.end_ms + BOTH_HEARD_MS,
                    ev.start_ms - BOTH_HEARD_MS,
                ),
            ).fetchone()
            is not None
        )

    def _leave(self, ev: _Pending) -> None:
        """A visit that isn't brought in, now or when the history is brought in again: its
        detections are kept with those that were deleted here."""
        self.report.both_heard += 1
        self.con.executemany(
            "INSERT OR IGNORE INTO deleted_legacy (file_name, event_id, at_utc_ms, conf) VALUES (?, NULL, ?, ?)",
            [(c.file, c.at, round(c.conf, 4)) for c in ev.chunks],
        )

    def _new(self, ev: _Pending) -> int:
        """A new event of a pending one, with the answer about it and its recordings."""
        evidence = _evidence(ev.chunks, self.rule.min_conf)
        start = min(c.at for c in ev.chunks)
        # A bird a person named starts as the one the model had named, where that is known, and the
        # person's answer moves it, as "it's a different bird" does here.
        species_id = self.species(ev.model_bird) if ev.model_bird else self.species(ev.sci, ev.com)
        stamp = local_stamp(start, self.tz)
        status, mark = self._judged(self._strong(evidence))
        what = {
            "species_id": species_id,
            "source_id": self.source_id(ev.source),
            "model_id": self.model_id,
            "start_ms": start,
            "end_ms": max(c.at for c in ev.chunks) + self.old.chunk_ms,
            "stamp": stamp,
            "max_conf": round(evidence.max_conf, 4),
            "mean_conf": round(evidence.mean_conf, 4),
            "hits": evidence.hits,
            "best_offset_ms": evidence.best.at - start,
            "status": status,
            "flags": mark,
            "origin": "import",
        }
        try:
            event_id = self.repo.insert_event(**what, legacy_ref=min(ev.chunks, key=lambda c: c.at).file)
        except sqlite3.IntegrityError:
            # Two birds with one name in the old station's language, heard as surely at one moment:
            # BirdNET-Pi gave both the same recording. It is the first one's; this one is kept without.
            event_id = self.repo.insert_event(**what)
        self.con.executemany(
            "INSERT OR IGNORE INTO legacy_detections (file_name, event_id, at_utc_ms, conf) VALUES (?, ?, ?, ?)",
            [(c.file, event_id, c.at, round(c.conf, 4)) for c in ev.chunks],
        )
        self.report.events += 1
        self._answer(event_id, ev)
        self._link(event_id, ev.chunks, start=start, day=stamp.local_date, best=evidence.best)
        return event_id

    def _again(self, ev: _Pending, here: dict[str, int], gone: dict[str, int | None]) -> None:
        """A pending event some of whose recordings were brought in before: it is that event, with
        whatever has arrived since added to it, and BirdNET-Pi's answer given to it there."""
        self._backfill([c for c in ev.chunks if c.file in here])
        fresh = [c for c in ev.chunks if c.file not in here and c.file not in gone]
        if not here:
            # Every recording of it that was here was deleted here: what came since goes with them.
            event_id = next(iter(gone.values()))
            self.matched.add(("deleted", event_id if event_id is not None else next(iter(gone))))
            self.con.executemany(
                "INSERT OR IGNORE INTO deleted_legacy (file_name, event_id, at_utc_ms, conf) VALUES (?, ?, ?, ?)",
                [(c.file, event_id, c.at, round(c.conf, 4)) for c in fresh],
            )
            return
        # The event it is: the one most of its recordings went to (the earliest of equals).
        tally = Counter(here.values())
        target = min(tally, key=lambda e: (-tally[e], e))
        self.matched.update(tally)
        if ev.kind != "heard":
            target = self._own_event(target, [c for c in ev.chunks if here.get(c.file) == target])
        if fresh:
            self._extend(target, fresh)
        if ev.kind != "heard" or ev.answers:
            self._answer(target, ev)
        for event_id in {target, *tally}:  # (the recordings that came since, of each)
            self._link(event_id, ev.chunks)

    def _own_event(self, event_id: int, chunks: list[_Chunk]) -> int:
        """The event of these answered (or named) chunks on their own: the event itself when it is no
        more than them, or one of their own taken out of it, so the answer is about them alone. One
        someone has answered for already is left as it is, and so is one brought in by an earlier
        version that can't be taken apart (it kept no chunks)."""
        if self._decided(event_id):
            return event_id
        files = {c.file for c in chunks}
        rows = self.con.execute(
            "SELECT file_name, at_utc_ms, conf FROM legacy_detections WHERE event_id = ?", (event_id,)
        ).fetchall()
        if {r[0] for r in rows} <= files or any(r[1] is None or r[2] is None for r in rows):
            return event_id
        return self._split(event_id, files)

    def _decided(self, event_id: int) -> bool:
        return (
            self.con.execute(
                f"SELECT 1 FROM reviews r WHERE r.event_id = ? AND {STANDING} AND r.verdict != 'unsure'",
                (event_id,),
            ).fetchone()
            is not None
        )

    def _backfill(self, chunks: list[_Chunk]) -> None:
        """What an earlier version didn't keep of the chunks it brought in: when each began, its score."""
        self.con.executemany(
            "UPDATE legacy_detections SET at_utc_ms = coalesce(at_utc_ms, ?), conf = coalesce(conf, ?) "
            "WHERE file_name = ? AND (at_utc_ms IS NULL OR conf IS NULL)",
            [(c.at, round(c.conf, 4), c.file) for c in chunks],
        )

    def _split(self, event_id: int, files: set[str]) -> int:
        """Take these recordings out of an event into one of their own (the same bird, heard in the
        same place); both are worked out again from their chunks."""
        old = self.con.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        rows = self.con.execute(
            "SELECT file_name, at_utc_ms, conf FROM legacy_detections WHERE event_id = ?", (event_id,)
        ).fetchall()
        mine = [_Chunk(r[0], r[1], r[2], str(r[1])) for r in rows if r[0] in files]
        if old["legacy_ref"] in files:  # (each event is known by one of its own)
            first = min((r for r in rows if r[0] not in files), key=lambda r: r[1])
            self.con.execute("UPDATE events SET legacy_ref = ? WHERE id = ?", (first[0], event_id))
        evidence = _evidence(mine, self.rule.min_conf)
        start = min(c.at for c in mine)
        status, mark = self._judged(self._strong(evidence))
        new_id = self.repo.insert_event(
            species_id=old["species_id"],
            source_id=old["source_id"],
            model_id=old["model_id"],
            start_ms=start,
            end_ms=max(c.at for c in mine) + self.old.chunk_ms,
            stamp=local_stamp(start, self.tz),
            max_conf=round(evidence.max_conf, 4),
            mean_conf=round(evidence.mean_conf, 4),
            hits=evidence.hits,
            best_offset_ms=evidence.best.at - start,
            status=status,
            flags=mark,
            origin="import",
            legacy_ref=min(mine, key=lambda c: c.at).file,
        )
        moved = [c.file for c in mine]
        marks = ",".join("?" * len(moved))
        self.con.execute(  # (the event's own: a deleted recording's number may be another's by now)
            "UPDATE clips SET event_id = ? WHERE event_id = ? AND id IN (SELECT clip_id FROM legacy_detections "
            f"WHERE file_name IN ({marks}) AND clip_id IS NOT NULL)",
            (new_id, event_id, *moved),
        )
        self.con.execute(
            f"UPDATE legacy_detections SET event_id = ? WHERE file_name IN ({marks})", (new_id, *moved)
        )
        self.report.events += 1
        self._recompute(event_id)
        self._recompute(new_id)
        return new_id

    def _extend(self, event_id: int, chunks: list[_Chunk]) -> None:
        """Add the chunks that arrived since to an event brought in before."""
        self.con.executemany(
            "INSERT OR IGNORE INTO legacy_detections (file_name, event_id, at_utc_ms, conf) VALUES (?, ?, ?, ?)",
            [(c.file, event_id, c.at, round(c.conf, 4)) for c in chunks],
        )
        if self._recompute(event_id):
            return
        # Brought in by an earlier version, which kept no chunks: what's known of it is added to.
        ev = self.con.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        more = _evidence(chunks, self.rule.min_conf)
        hits = ev["hits"] + more.hits
        start = min(ev["start_utc_ms"], *(c.at for c in chunks))
        clearer = more.max_conf > ev["max_conf"]
        best = more.best.at if clearer else ev["start_utc_ms"] + ev["best_offset_ms"]
        self._settle(
            ev,
            start=start,
            end=max(ev["end_utc_ms"], *(c.at + self.old.chunk_ms for c in chunks)),
            max_conf=round(more.max_conf, 4) if clearer else ev["max_conf"],
            mean_conf=round((ev["mean_conf"] * ev["hits"] + more.mean_conf * more.hits) / hits, 4),
            hits=hits,
            best_offset_ms=best - start,
            strong=_was_clear(ev["auto_status"], (ev["flags"] or "").split(",")) or self._strong(more),
        )

    def _recompute(self, event_id: int) -> bool:
        """Work an event out again from its chunks, when all of them were kept (False otherwise)."""
        rows = self.con.execute(
            "SELECT file_name, at_utc_ms, conf, clip_id FROM legacy_detections WHERE event_id = ?",
            (event_id,),
        ).fetchall()
        if not rows or any(r[1] is None or r[2] is None for r in rows):
            return False
        ev = self.con.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        evidence = _evidence([_Chunk(r[0], r[1], r[2], str(r[1])) for r in rows], self.rule.min_conf)
        start = min(r[1] for r in rows)
        self._settle(
            ev,
            start=start,
            end=max(r[1] for r in rows) + self.old.chunk_ms,
            max_conf=round(evidence.max_conf, 4),
            mean_conf=round(evidence.mean_conf, 4),
            hits=evidence.hits,
            best_offset_ms=evidence.best.at - start,
            strong=self._strong(evidence),
        )
        self.con.executemany(
            "UPDATE clips SET start_offset_ms = ? WHERE id = ? AND event_id = ?",
            [(r[1] - self.old.lead_ms - start, r[3], event_id) for r in rows if r[3] is not None],
        )
        return True

    def _settle(self, ev: sqlite3.Row, *, start: int, end: int, strong: bool, **numbers) -> None:
        """Put an event's new extent and evidence in place. Its status is what its chunks say
        (``_judged``) unless a person has answered for it; what its bird's standing does to it is
        worked out at the end."""
        stamp = local_stamp(start, self.tz)
        auto, mark = self._judged(strong)
        flags = ",".join([f for f in (ev["flags"] or "").split(",") if f and f not in _SETTLED] + list(mark))
        status = ev["status"] if self._decided(ev["id"]) else auto
        self.con.execute(
            "UPDATE events SET start_utc_ms = ?, end_utc_ms = ?, tz_offset_min = ?, local_date = ?, local_hour = ?, "
            "max_conf = ?, mean_conf = ?, hits = ?, best_offset_ms = ?, auto_status = ?, status = ?, flags = ? "
            "WHERE id = ?",
            (
                start,
                end,
                stamp.offset_min,
                stamp.local_date,
                stamp.local_hour,
                numbers["max_conf"],
                numbers["mean_conf"],
                numbers["hits"],
                numbers["best_offset_ms"],
                auto,
                status,
                flags,
                ev["id"],
            ),
        )
        self.con.execute(
            "UPDATE clips SET species_id = ?, start_utc_ms = ?, local_date = ?, max_conf = ? WHERE event_id = ?",
            (ev["species_id"], start, stamp.local_date, numbers["max_conf"], ev["id"]),
        )

    # -- answers ----------------------------------------------------------------------------------------

    def _answer(self, event_id: int, ev: _Pending) -> None:
        """What a person said on BirdNET-Pi of these recordings, said here of their event. An event
        someone has answered for otherwise since (here, or by an earlier import) keeps that answer."""
        reason, species_id, created = None, None, ev.named_utc_ms
        if ev.kind == "named":
            heard_as = self.con.execute(
                "SELECT coalesce(original_species_id, species_id) FROM events WHERE id = ?", (event_id,)
            ).fetchone()[0]
            named = self.species(ev.sci, ev.com)
            if heard_as != named:  # "it's a different bird", as here: the model's bird is remembered
                verdict, source, species_id = "no", "import", named
            else:  # what the model had said is lost: a person's yes, and no check of the model
                verdict, source = "yes", "import_named"
        else:
            statuses = {str(a["status"]) for a in ev.answers}
            status = next((s for s in (*_DECIDED, "unsure") if s in statuses), None)
            if status is None:
                return
            verdict = _VERDICT[status]
            reason = "not_wild" if status == "hidden" else None
            together = all(a.get("reviewed_via") in _TOGETHER for a in ev.answers if a["status"] == status)
            source = "import_visit" if together else "import"
            times = [t for t in (self._local_ms(a.get("created_at")) for a in ev.answers) if t is not None]
            created = max(times) if times else None
        request = f"birdnetpi:{event_id}:{verdict}"
        prior = self.con.execute(
            f"SELECT r.verdict, r.request_id FROM reviews r WHERE r.event_id = ? AND {STANDING}", (event_id,)
        ).fetchone()
        if prior is not None and prior["verdict"] != "unsure" and prior["request_id"] != request:
            return
        try:
            result = self.repo.record_review(
                event_id,
                verdict,
                request_id=request,
                species_id=species_id,
                source=source,
                reason=reason,
                created_utc_ms=created,
            )
        except ValueError:
            return
        if result.replayed:
            return
        self.report.reviews += 1
        self.report.named += len(ev.chunks) if ev.kind == "named" else 0
        self.hidden += reason == "not_wild"
        row = self.con.execute(
            "SELECT species_id, local_date FROM events WHERE id = ?", (event_id,)
        ).fetchone()
        for a in ev.answers:
            if str(a.get("note") or "").strip():
                self.note(
                    f"review:{a['id']}",
                    str(a["note"]).strip(),
                    species_id=row["species_id"],
                    event_id=event_id,
                    local_date=row["local_date"],
                    created=self._local_ms(a.get("created_at")),
                )

    def _local_ms(self, text: object) -> int | None:
        """A time BirdNET-Pi wrote by its own clock ("2026-06-11 11:53:29"), read in its zone."""
        if not text:
            return None
        try:
            return to_utc_ms(dt.datetime.fromisoformat(str(text)).replace(tzinfo=self.tz))
        except (ValueError, OverflowError):
            return None

    # -- recordings -------------------------------------------------------------------------------------

    def _link(
        self,
        event_id: int,
        chunks: list[_Chunk],
        *,
        start: int | None = None,
        day: str | None = None,
        best: _Chunk | None = None,
    ) -> None:
        """Every recording BirdNET-Pi still has of these chunks, joined to their event, the clearest
        first, so it's the one that plays: linked where it lies, or (``adopt``: the station's clip
        folder) moved in under the event's number, as the station's. Of an event brought in before
        (no ``start``), what was linked before is left as it is, and nothing more joins one whose
        recording was deleted here."""
        if self.index is None:
            return
        if start is None:
            if self.con.execute(
                "SELECT 1 FROM deleted_recordings WHERE event_id = ?", (event_id,)
            ).fetchone():
                return
            start, day = self.con.execute(
                "SELECT start_utc_ms, local_date FROM events WHERE id = ?", (event_id,)
            ).fetchone()
            if not self._own_earlier(event_id):
                return
            linked = dict(
                self.con.execute(
                    "SELECT file_name, clip_id FROM legacy_detections WHERE event_id = ?", (event_id,)
                ).fetchall()
            )
            for c in chunks:  # (those linked before went with their detection then)
                if linked.get(c.file) is not None and (found := self.found.get(c.key)):
                    self.found[c.key] = (*found[:2], True)
            chunks = [c for c in chunks if c.file in linked and linked[c.file] is None]
        if not any(c.key in self.found for c in chunks):
            self.report.clips_missing += len(
                chunks
            )  # (none of them is there any more: most of a long history)
            return
        first = (
            self.con.execute("SELECT 1 FROM clips WHERE event_id = ? LIMIT 1", (event_id,)).fetchone() is None
        )
        for c in sorted(chunks, key=lambda c: (c is not best, -c.conf, c.at)):
            found = self.found.get(c.key)
            if found is None:
                self.report.clips_missing += 1
                continue
            codec = PLAYABLE.get(Path(found[0]).suffix.lower())
            if codec is None:
                continue  # (it stays behind, and is counted so)
            clip_id = self._add_clip(
                event_id, Path(found[0]), found[1], codec, c.at - self.old.lead_ms - start, day, first
            )
            if clip_id is None:
                continue
            self.found[c.key] = (*found[:2], True)
            self.con.execute(
                "UPDATE legacy_detections SET clip_id = ? WHERE file_name = ?", (clip_id, c.file)
            )
            self.report.clips_linked += 1
            first = False

    def _own_earlier(self, event_id: int) -> bool:
        """An event an earlier version brought in has one recording, of its clearest chunk, not
        marked as whose: it is that chunk's (by its name, or else as the clearest), so it isn't
        linked twice. False when that can't be told yet (not all its chunks are known)."""
        clips = self.con.execute(
            "SELECT id, path, external FROM clips WHERE event_id = ?", (event_id,)
        ).fetchall()
        rows = self.con.execute(
            "SELECT file_name, conf, at_utc_ms, clip_id FROM legacy_detections WHERE event_id = ?",
            (event_id,),
        ).fetchall()
        if len(clips) != 1 or any(r[3] is not None for r in rows):
            return True
        clip_id, path, external = clips[0]
        mine = next((r for r in rows if external and _key(r[0]) == _key(Path(path).name)), None)
        if mine is None:
            if any(r[1] is None for r in rows):
                return False
            mine = max(rows, key=lambda r: (r[1], -r[2]))
        self.con.execute("UPDATE legacy_detections SET clip_id = ? WHERE file_name = ?", (clip_id, mine[0]))
        return True

    def _add_clip(
        self, event_id: int, path: Path, size: int, codec: str, offset: int, day: str, first: bool
    ) -> int | None:
        try:
            clip_id = self.repo.add_clip(
                event_id,
                str(path),
                codec=codec,
                sample_rate=48000,
                duration_ms=0,
                size_bytes=size,
                start_offset_ms=offset,
                external=True,
            )
        except sqlite3.IntegrityError:  # (linked already, to another detection)
            return None
        if self.adopt is None:
            return clip_id
        # A recording taken in is read for its real length (the one that plays, at least). One
        # linked where it lies is not: a BirdNET-Pi's whole library would be read through, file by
        # file, off its card.
        rate, length = _heard(path) if first else (48000, 0)
        suffix = path.suffix.lower()
        stored = f"{day[:4]}/{day[5:7]}/{day[8:10]}/{event_id}{'' if first else f'-{clip_id}'}{suffix}"
        target = self.adopt / stored
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(path, target)
        except OSError:  # another disk, or a folder that can't be changed: a copy does as well
            shutil.copyfile(path, target)
            try:
                path.unlink()
            except OSError:
                pass
        self.con.execute(
            "UPDATE clips SET path = ?, external = 0, sample_rate = ?, duration_ms = ? WHERE id = ?",
            (stored, rate, length, clip_id),
        )
        return clip_id

    # -- sounds that aren't birds -----------------------------------------------------------------------

    def _sound(self, ev: _Pending) -> None:
        """A dog, an engine, a siren: never a bird. Noted apart, as the station notes them (when it
        does, and it was heard clearly); a voice never."""
        evidence = _evidence(ev.chunks, self.rule.min_conf)
        if ev.sci in VOICES or not self.notes_sounds or not self._strong(evidence):
            self.report.sounds_left_out += len(ev.chunks)
            return
        source_id = self.source_id(ev.source)
        if self.con.execute(
            "SELECT 1 FROM other_sounds WHERE start_utc_ms = ? AND label = ? AND source_id = ?",
            (ev.start_ms, ev.sci, source_id),
        ).fetchone():
            return
        self.repo.add_other_sound(
            ev.sci,
            source_id=source_id,
            start_ms=ev.start_ms,
            end_ms=ev.end_ms,
            stamp=local_stamp(ev.start_ms, self.tz),
            max_conf=round(evidence.max_conf, 4),
            hits=evidence.hits,
        )
        self.report.other_sounds += 1

    # -- what comes with the history ----------------------------------------------------------------------

    def isolated(self, what: str, work: Callable[[], None]) -> bool:
        """One of the things that come with the history: when it fails, the rest still comes, and
        the report says what didn't. True when it came."""
        try:
            with self.repo.transaction():
                work()
        except Exception as exc:  # whatever it was, the history it came with is in already
            self.report.warnings.append(f"BirdNET-Pi’s {what} couldn’t be brought in ({exc}).")
            return False
        return True

    def import_prefs(self, src: sqlite3.Connection, new_after: int | None, clips_after: int | None) -> None:
        """Each bird's favourite and alerts, and the recording crowned its best (pinned here).

        The first time, a thing comes over wherever the station still has its own default for it, so
        nothing chosen here is written over. Done again (``new_after``: the last bird the station knew
        before this import, ``clips_after``: its last recording), only birds new to the station get
        theirs, and only recordings that have just come are pinned: what was changed here since stays.
        A bird with nothing heard of it (its detections were deleted there) is passed over, and a
        score of its own (which BirdNET-Pi kept, and never used) is listed for setting by hand."""
        sensitivity = self.old.sensitivity if self.old.sensitivity is not None else self.last_sens
        for row in src.execute("SELECT * FROM species_prefs"):
            keys = row.keys()
            sci = self.renamed.get(row["sci_name"], row["sci_name"])
            species_id = self.known_species(sci)
            if species_id is None:
                self.report.orphans += 1
                continue
            if new_after is None or species_id > new_after:
                has = self.con.execute(
                    "SELECT favorite, alerts FROM species_prefs WHERE species_id = ?", (species_id,)
                ).fetchone()
                fields: dict = {}
                if row["favorite"] and not (has and has["favorite"]):
                    fields["favorite"] = 1
                    self.report.favorites += 1
                alerts = (
                    "never"
                    if row["muted"]
                    else NOTIFY_TO_ALERTS.get(row["notify_mode"] or "default", "unusual")
                )
                if alerts != "unusual" and (has is None or has["alerts"] == "unusual"):
                    fields["alerts"] = alerts
                    self.report.muted += alerts == "never"
                if fields:
                    self.repo.set_pref(species_id, **fields)
            score = _own_score(row["custom_threshold"] if "custom_threshold" in keys else None)
            if score is not None:
                here = on_wrennie_scale(score, sensitivity, self.rule.slope)
                self.report.own_scores.append(
                    {
                        "sci_name": sci,
                        "common_name": self.names.get(sci) or self.common.get(sci) or row["com_name"] or sci,
                        "birdnet_pi": score,
                        "here": round(min(0.99, max(0.05, here)), 2),
                    }
                )
                self.report.thresholds += 1
            crowned = row["crowned_clip"] if "crowned_clip" in keys else None
            if crowned:
                self.report.pinned += bool(
                    self.con.execute(
                        "UPDATE clips SET pinned = 1 WHERE pinned = 0 AND id > ? AND (id, event_id) = "
                        "(SELECT clip_id, event_id FROM legacy_detections WHERE file_name = ?)",
                        (clips_after or 0, crowned),
                    ).rowcount
                )

    def note(
        self,
        ref: str,
        body: str,
        *,
        species_id: int | None,
        event_id: int | None,
        local_date: str | None,
        created: int | None,
    ) -> None:
        """A note from BirdNET-Pi, known by its number there: brought once, never again (not even
        after it is deleted here). One an earlier version brought is known by what it says. One
        that starting over left without its detection is put on it again."""
        if here := self.con.execute("SELECT note_id FROM legacy_notes WHERE ref = ?", (ref,)).fetchone():
            if event_id is not None:
                self.con.execute(
                    "UPDATE notes SET event_id = ? WHERE id = ? AND event_id IS NULL", (event_id, here[0])
                )
            return
        same = self.con.execute(
            "SELECT id FROM notes WHERE body = ? AND species_id IS ? AND event_id IS ? AND local_date IS ? "
            "AND id NOT IN (SELECT note_id FROM legacy_notes WHERE note_id IS NOT NULL)",
            (body, species_id, event_id, local_date),
        ).fetchone()
        if same is not None:
            note_id = same[0]
        else:
            note_id = self.repo.add_note(
                body, species_id=species_id, event_id=event_id, local_date=local_date, created_utc_ms=created
            )
            self.report.notes += 1
        self.con.execute("INSERT INTO legacy_notes (ref, note_id) VALUES (?, ?)", (ref, note_id))

    def import_notes(self, src: sqlite3.Connection) -> None:
        """BirdNET-Pi's notes, on their detection, bird or day. One about a bird with nothing heard of
        it here keeps its words and its day, without the bird."""
        columns = {r[1] for r in src.execute("PRAGMA table_info(notes)")}
        pick = ", ".join(c if c in columns else f"NULL AS {c}" for c in ("date", "sci_name", "file_name"))
        for row in src.execute(f"SELECT rowid AS id, {pick}, body, created_at FROM notes"):
            if not str(row["body"] or "").strip():
                continue
            found = None
            if row["file_name"]:
                found = self.con.execute(
                    "SELECT e.id, e.species_id FROM legacy_detections l JOIN events e ON e.id = l.event_id "
                    "WHERE l.file_name = ?",
                    (row["file_name"],),
                ).fetchone()
            species_id = found[1] if found else None
            if species_id is None and row["sci_name"]:
                species_id = self.known_species(self.renamed.get(row["sci_name"], row["sci_name"]))
                self.report.orphans += species_id is None
            self.note(
                f"note:{row['id']}",
                str(row["body"]),
                species_id=species_id,
                event_id=found[0] if found else None,
                local_date=str(row["date"]) if row["date"] else None,
                created=self._local_ms(row["created_at"]),
            )

    def _is_day(self, date: str, hour: int, given: object) -> int | None:
        """Whether the sun was up at the start of an hour at the station's place. (BirdNET-Pi's rows
        from before it said so for itself say day at night.)"""
        known = int(given) if given in (0, 1) else None
        if self.where is None:
            return known
        try:
            moment = dt.datetime.fromisoformat(f"{date}T{hour:02d}:00").replace(tzinfo=self.tz)
            sun = sun_times(moment.date(), *self.where, self.tz)
        except ValueError:
            return known
        if sun.sunrise is None or sun.sunset is None:  # the sun neither rises nor sets that day
            return known
        return int(sun.sunrise <= moment < sun.sunset)

    def import_weather(self, src: sqlite3.Connection) -> None:
        """BirdNET-Pi's hourly weather (°F, mph), where the station has none of its own for the hour.
        A row that can't be read is passed over, and counted."""
        columns = {r[1] for r in src.execute("PRAGMA table_info(weather)")}
        if not {"Date", "Hour", "Temp"} <= columns:
            self.report.warnings.append(
                "BirdNET-Pi’s weather table isn’t as expected, so its weather was left out."
            )
            return
        pick = [
            c if c in columns else f"NULL AS {c}"
            for c in ("ConditionCode", "IsDay", "WindSpeed", "WindDirection")
        ]
        for row in src.execute(f"SELECT Date, Hour, Temp, {', '.join(pick)} FROM weather").fetchall():
            hour = _weather_row(row)
            if hour is None:
                self.report.weather_skipped += 1
                continue
            date, h, temp_c, code, wind_ms, wind_dir = hour
            self.report.weather_hours += self.con.execute(
                """INSERT INTO weather_hourly (local_date, local_hour, temp_c, condition_code, is_day, wind_ms, wind_dir,
                       source) VALUES (?, ?, ?, ?, ?, ?, ?, 'birdnet-pi')
                   ON CONFLICT (local_date, local_hour) DO NOTHING""",
                (date, h, temp_c, code, self._is_day(date, h, row["IsDay"]), wind_ms, wind_dir),
            ).rowcount
        if self.report.weather_skipped:
            self.report.warnings.append(
                f"{self.report.weather_skipped:,} hours of BirdNET-Pi’s weather couldn’t be read, and were "
                "left out."
            )

    def import_own_weather(self, src: sqlite3.Connection) -> None:
        """What the station's own sensors measured, through Home Assistant, as BirdNET-Pi showed it:
        each hour's latest reading of each, in place of what Open-Meteo estimated for that hour. An
        hour the station here has readings of its own for keeps them."""
        latest: dict[tuple[str, int], dict[str, float]] = {}
        for row in src.execute(
            "SELECT Date, Hour, Field, Value FROM weather_local_observations ORDER BY RunId, rowid"
        ):
            try:
                key = (dt.date.fromisoformat(str(row["Date"])).isoformat(), int(row["Hour"]))
                value = float(row["Value"])
            except (TypeError, ValueError, OverflowError):
                continue
            if 0 <= key[1] <= 23 and math.isfinite(value) and row["Field"] in _OWN_WEATHER:
                latest.setdefault(key, {})[str(row["Field"])] = value
        for (date, hour), got in latest.items():
            temp = round((got["Temp"] - 32) * 5 / 9, 2) if "Temp" in got else None
            sky = int(got["ConditionCode"]) if "ConditionCode" in got else None
            wind = round(got["WindSpeed"] * 0.44704, 2) if "WindSpeed" in got else None
            bearing = round(got["WindDirection"]) % 360 if "WindDirection" in got else None
            own = ",".join(
                f"{k}=1" for k, v in (("sky", sky), ("temp", temp), ("wind", wind)) if v is not None
            )
            here = self.con.execute(
                "SELECT own FROM weather_hourly WHERE local_date = ? AND local_hour = ?", (date, hour)
            ).fetchone()
            if not own or (here is not None and here[0]):
                continue  # (its own sensors here measured that hour)
            self.con.execute(
                """INSERT INTO weather_hourly (local_date, local_hour, temp_c, condition_code, is_day, wind_ms, wind_dir,
                       source, own, own_n) VALUES (?, ?, ?, ?, ?, ?, ?, 'home-assistant', ?, 1)
                   ON CONFLICT (local_date, local_hour) DO UPDATE SET
                     temp_c = coalesce(excluded.temp_c, temp_c),
                     condition_code = coalesce(excluded.condition_code, condition_code),
                     wind_ms = coalesce(excluded.wind_ms, wind_ms),
                     wind_dir = CASE WHEN excluded.wind_ms IS NULL THEN wind_dir ELSE excluded.wind_dir END,
                     source = 'home-assistant', own = excluded.own, own_n = 1""",
                (date, hour, temp, sky, self._is_day(date, hour, None), wind, bearing, own),
            )
            self.report.weather_own_hours += 1

    # -- the whole history, settled the same way ----------------------------------------------------------

    def settle_history(self) -> None:
        """Settle everything that ever came over from a BirdNET-Pi the same way, by this import or
        an earlier one: it counts as it did there, marked where the station's rule wouldn't have
        counted it (``_judged``). Each event is looked at by its chunks; or, where an earlier
        version didn't keep them all, by how it was settled then. One a person has answered for
        keeps the answer, and nothing counts of a bird said never to be here (held back as
        ``Repository.resettle`` holds it, to be given back when that is taken back). What else its
        bird's standing does to it comes after (``_apply_standing``)."""
        rule = self.rule
        decided = {
            r[0]
            for r in self.con.execute(
                f"SELECT r.event_id FROM reviews r WHERE {STANDING} AND r.verdict != 'unsure'"
            )
        }
        never_here = species_standing(
            self.con, min_hits=rule.min_hits, single_hit_conf=rule.single_hit_conf
        ).doubted
        changed = []
        for event_id, species_id, status, auto_was, flags_was, max_conf, whole, clear in self.con.execute(
            "SELECT e.id, e.species_id, e.status, e.auto_status, e.flags, e.max_conf, c.whole, c.clear "
            "FROM events e LEFT JOIN (SELECT event_id, min(at_utc_ms IS NOT NULL AND conf IS NOT NULL) AS whole, "
            "count(DISTINCT CASE WHEN conf >= ? THEN at_utc_ms END) AS clear "
            "FROM legacy_detections GROUP BY event_id) c ON c.event_id = e.id WHERE e.origin = 'import'",
            (rule.min_conf,),
        ):
            marks = [f for f in (flags_was or "").split(",") if f]
            if max_conf >= rule.single_hit_conf:
                strong = True
            elif whole:
                strong = clear >= rule.min_hits
            else:
                strong = _was_clear(auto_was, marks)
            auto, mark = self._judged(strong)
            marks = [f for f in marks if f not in _SETTLED] + list(mark)
            answered = event_id in decided
            if auto == "confirmed" and species_id in never_here and not answered:
                auto, marks = "unconfirmed", [*marks, "doubted"]
            now, flags = status if answered else auto, ",".join(marks)
            if (now, auto, flags) != (status, auto_was, flags_was or ""):
                changed.append((now, auto, flags, event_id))
        with self.repo.transaction():
            self.con.executemany(
                "UPDATE events SET status = ?, auto_status = ?, flags = ? WHERE id = ?", changed
            )

    # -- the report ---------------------------------------------------------------------------------------

    def finish(self, events_before: int, zone_from: str) -> None:
        """The report's counts, taken once the answers and standing are applied, and what's worth
        saying in words."""
        report = self.report
        statuses = dict(
            self.con.execute(
                "SELECT status, count(*) FROM events WHERE id > ? AND origin = 'import' GROUP BY status",
                (events_before,),
            ).fetchall()
        )
        report.confirmed = statuses.get("confirmed", 0)
        report.verified = statuses.get("verified", 0)
        report.rejected = statuses.get("rejected", 0)
        report.unconfirmed = statuses.get("unconfirmed", 0)
        report.already_imported = len(self.matched)
        report.orphans += len(self.answers) - len(self.used_answers)
        report.remarks.append(
            f"BirdNET-Pi’s times were read as {report.timezone} time"
            + (f" ({zone_from})." if zone_from else ".")
        )
        heard = self.con.execute(
            "SELECT count(*), count(DISTINCT species_id) FROM events WHERE origin = 'import' AND status != 'rejected'"
        ).fetchone()
        counts = self.con.execute(
            "SELECT count(*), count(DISTINCT species_id) FROM events WHERE origin = 'import' "
            "AND status IN ('confirmed', 'verified')"
        ).fetchone()
        on_word = self.con.execute(
            "SELECT count(*) FROM events WHERE origin = 'import' AND status = 'confirmed' "
            f"AND instr(flags, '{BIRDNETPI_WORD}') > 0"
        ).fetchone()[0]
        faint = self.con.execute(  # birds everything that counts of counts on BirdNET-Pi's word
            "SELECT count(*) FROM (SELECT e.species_id FROM events e WHERE e.status IN ('confirmed', 'verified') "
            "AND NOT EXISTS (SELECT 1 FROM species_verdicts v WHERE v.species_id = e.species_id AND v.verdict = 'here') "
            f"GROUP BY e.species_id HAVING min(e.status = 'confirmed' AND instr(e.flags, '{BIRDNETPI_WORD}') > 0))"
        ).fetchone()[0]
        aside, waits, waiting = self.con.execute(
            f"SELECT count(*) FILTER (WHERE instr(flags, '{likely.UNLIKELY}') > 0), "
            f"count(*) FILTER (WHERE instr(flags, '{likely.POSSIBLE}') > 0), "
            f"count(DISTINCT CASE WHEN instr(flags, '{likely.POSSIBLE}') > 0 THEN species_id END) "
            "FROM events WHERE origin = 'import' AND status = 'unconfirmed'"
        ).fetchone()
        report.birdnet_pi_counted = {"events": heard[0], "birds": heard[1]}
        report.wrennie_counts = {"events": counts[0], "birds": counts[1]}
        report.on_birdnet_pi_word = {"events": on_word, "birds": faint}
        if self.rejudge:
            if counts[0] < heard[0]:
                report.remarks.append(
                    f"BirdNET-Pi counted {heard[0]:,} visits of {heard[1]:,} kinds of birds. By Wrennie’s rule "
                    f"(heard clearly twice, or once very clearly) {counts[0]:,} of them count, of {counts[1]:,} "
                    "kinds. The rest are kept, waiting for a yes."
                )
        elif counts[0]:
            held = heard[0] - counts[0] - aside - waits
            said = (
                f"What BirdNET-Pi counted counts here: {_some(counts[0], 'visit', 'visits')} of "
                f"{_some(counts[1], 'kind of bird', 'kinds of birds')}."
            )
            if held:
                said += f" Not counted: {_some(held, 'visit', 'visits')} of birds you’ve said are never here."
            if waits:
                said += (
                    f" {_some(waiting, 'bird', 'birds')} less usual at your place "
                    f"{'waits' if waiting == 1 else 'wait'} in Review for your yes."
                )
            if aside:
                said += (
                    f" Set aside: {_some(aside, 'visit', 'visits')} of birds that were unlikely at your place "
                    "when they were heard."
                )
            if on_word:  # (some of it wouldn't have counted by the station's own rule)
                said += (
                    " What Wrennie hears from now on counts by its own rule: heard clearly twice, or once "
                    "very clearly."
                )
            report.remarks.append(said)
            if faint:
                report.remarks.append(
                    f"{_some(faint, 'bird was', 'birds were')} only ever heard faintly or once. "
                    f"{'It counts' if faint == 1 else 'They count'} here as on BirdNET-Pi; if you know "
                    f"{'it' if faint == 1 else 'one'} isn’t around, its own page can leave it out."
                )
        if report.unreadable:
            one = report.unreadable == 1
            report.warnings.append(
                f"{report.unreadable:,} of BirdNET-Pi’s detections couldn’t be read, and "
                f"{'was' if one else 'were'} left out: a date, time, score, bird or recording’s name is "
                "missing or damaged."
            )
        if self.hidden:
            report.remarks.append(
                f"{self.hidden:,} recordings hidden from the statistics on BirdNET-Pi came over as “not a "
                "wild bird”: out of every count, with nothing said against the bird."
            )
        if self.index is not None:
            report.recordings_left = self.index.left()
            if report.recordings_left:
                one = report.recordings_left == 1
                report.remarks.append(
                    f"{_some(report.recordings_left, 'recording stays', 'recordings stay')} behind in "
                    f"BirdNET-Pi’s folder: {'it has' if one else 'they have'} no detection to go with, or "
                    f"{'is' if one else 'are'} in a form the app can’t play."
                )
        report.unknown_names = sorted(self.unknown)
        if report.unknown_names:
            shown = ", ".join(report.unknown_names[:8]) + (
                " and others" if len(report.unknown_names) > 8 else ""
            )
            report.warnings.append(
                f"{len(report.unknown_names)} of BirdNET-Pi’s birds have names BirdNET doesn’t use now "
                f"({shown}): they are kept under those names, apart from the same birds heard from now on."
            )
        if report.renamed:
            report.remarks.append(
                f"{report.renamed:,} detections were of birds BirdNET names otherwise now: they are under "
                "the names it uses."
            )
        if report.own_scores:
            listed = ", ".join(f"{s['common_name']} {s['here']:.2f}" for s in report.own_scores[:8])
            report.warnings.append(
                f"{len(report.own_scores)} birds had a score of their own on BirdNET-Pi, which it never used. "
                f"They weren’t set here: set them on each bird’s page if you want them ({listed}, on this "
                "station’s scale)."
            )
        if report.orphans:
            report.remarks.append(
                f"{report.orphans:,} answers, notes and preferences were about detections or birds no "
                "longer in BirdNET-Pi’s history, and were passed over (a note keeps its words)."
            )
        shift = _dawn_shift(self.dawn, len(self.dawn_days))
        report.dawn_shift_hours = shift
        if shift is not None and abs(shift) >= SHIFTED_H:
            hours = round(abs(shift))
            report.warnings.append(
                f"Read as {report.timezone} time, BirdNET-Pi’s birds start singing about {hours} hours "
                f"{'before' if shift < 0 else 'after'} sunrise at its place, so its times look {hours} hours "
                f"{'early' if shift < 0 else 'late'}: its computer was probably set to another time zone. If "
                "so, start over and bring the history in again with that zone."
            )


def _listed(con: sqlite3.Connection) -> set[int]:
    """The birds that count, which Your list holds."""
    return {r[0] for r in con.execute("SELECT DISTINCT species_id FROM daily_species")}


def _some(n: int, one: str, many: str) -> str:
    """A number with its word: "1 visit", "2,300 visits"."""
    return f"{n:,} {one if n == 1 else many}"


def _listing(parts: list[str]) -> str:
    """Things said one after another: "a", "a and b", "a, b and c"."""
    return f"{', '.join(parts[:-1])} and {parts[-1]}" if len(parts) > 1 else "".join(parts)


def _took(seconds: float) -> str:
    """How long something took, as it is said: "46 seconds", "13 minutes 50 seconds"."""
    whole = max(round(seconds), 1)
    minutes, rest = divmod(whole, 60)
    parts = [_some(minutes, "minute", "minutes")] if minutes else []
    if rest or not minutes:
        parts.append(_some(rest, "second", "seconds"))
    return " ".join(parts)


def _left(elapsed: float, done: int, total: int) -> str:
    """How long the rest will take at the pace so far, said roundly: "about 4 minutes left"."""
    seconds = elapsed * (total - done) / max(done, 1)
    if seconds < 45:
        return "under a minute left"
    minutes = max(round(seconds / 60), 1)
    return f"about {'a minute' if minutes == 1 else f'{minutes} minutes'} left"


def in_words(report: ImportReport) -> list[str]:
    """What an import brought, a sentence or two to a line, for someone reading it as it ends (the
    installer shows these): how much came and how long it took, what of its recordings plays here,
    then what is worth knowing and what may need putting right, as the app says them."""
    came = [
        _some(report.reviews, "answer you gave", "answers you gave") if report.reviews else "",
        _some(report.favorites, "favorite", "favorites") if report.favorites else "",
        _some(report.notes, "note", "notes") if report.notes else "",
        _some(report.pinned, "recording you protected", "recordings you protected") if report.pinned else "",
        f"the weather of {_some(report.weather_hours, 'hour', 'hours')}" if report.weather_hours else "",
    ]
    came = [part for part in came if part]
    lines = [
        f"{_some(report.detections - report.unreadable, 'detection', 'detections')} of "
        f"{_some(report.kinds, 'bird', 'birds')} came over, in {_took(report.seconds)}"
        + (f", with {_listing(came)}" if came else "")
        + "."
    ]
    if report.already_imported:
        lines.append(
            f"{_some(report.already_imported, 'visit was', 'visits were')} here already, from the time "
            "before: nothing is there twice."
        )
    if report.clips_linked or report.clips_missing:
        said = []
        if report.clips_linked:
            said.append(
                f"{_some(report.clips_linked, 'of its recordings plays', 'of its recordings play')} in "
                "Wrennie, from where "
                f"{'it is' if report.clips_linked == 1 else 'they are'}."
            )
        if report.clips_missing:
            rest = "the other " if report.clips_linked else ""
            said.append(
                f"BirdNET-Pi no longer has the {'recording' if report.clips_missing == 1 else 'recordings'} "
                f"of {rest}{_some(report.clips_missing, 'detection', 'detections')}: "
                f"{'it is' if report.clips_missing == 1 else 'they are'} here without "
                f"{'its' if report.clips_missing == 1 else 'their'} sound."
            )
        lines.append(" ".join(said))
    return [*lines, *report.remarks, *report.warnings]


def _weather_row(row: sqlite3.Row) -> tuple | None:
    """One of BirdNET-Pi's weather hours in the station's units, or None when it can't be read."""
    try:
        date = dt.date.fromisoformat(str(row["Date"])).isoformat()
        hour = int(row["Hour"])
        temp = None if row["Temp"] is None else float(row["Temp"])
        wind = None if row["WindSpeed"] is None else float(row["WindSpeed"])
        code = None if row["ConditionCode"] is None else int(row["ConditionCode"])
        bearing = None if row["WindDirection"] is None else round(float(row["WindDirection"])) % 360
    except (TypeError, ValueError, OverflowError):
        return None
    if not 0 <= hour <= 23 or any(v is not None and not math.isfinite(v) for v in (temp, wind)):
        return None
    temp_c = None if temp is None else round((temp - 32) * 5 / 9, 2)
    return date, hour, temp_c, code, None if wind is None else round(wind * 0.44704, 2), bearing


def _dawn_shift(bins: list[int], days: int) -> float | None:
    """How many hours birds' mornings start away from where they do (half an hour before sunrise):
    where, against sunrise, they were heard rising most steeply over an hour. None without enough
    to go on."""
    if sum(bins) < 1000 or days < 3:
        return None
    n, width = len(bins), 60 // DAWN_BIN_MIN
    rise = [
        sum(bins[(k + i) % n] for i in range(width)) - sum(bins[(k - 1 - i) % n] for i in range(width))
        for k in range(n)
    ]
    at = max(range(n), key=lambda k: rise[k])
    hours = (at * DAWN_BIN_MIN - 720) / 60 - DAWN_START_H
    return round((hours + 12) % 24 - 12, 2)


def _repeated_hour(date: str, tz: ZoneInfo) -> tuple[str, str] | None:
    """The times of day that come twice on ``date``, as the clock goes back (("01:00:00",
    "02:00:00") in much of North America), or None on any other day."""
    try:
        day = dt.date.fromisoformat(date)
    except ValueError:
        return None
    twice = []
    for minutes in range(0, 24 * 60, 15):
        moment = dt.datetime.combine(day, dt.time(minutes // 60, minutes % 60))
        if moment.replace(tzinfo=tz, fold=0).utcoffset() != moment.replace(tzinfo=tz, fold=1).utcoffset():
            twice.append(minutes)
    if not twice:
        return None
    first, last = twice[0], twice[-1] + 15
    return f"{first // 60:02d}:{first % 60:02d}:00", f"{last // 60:02d}:{last % 60:02d}:00"


def _seconds(clock: str) -> int:
    try:
        h, m, s = (int(x) for x in clock.split(":")[:3])
    except ValueError:
        return 0
    return h * 3600 + m * 60 + s


def _number(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """How far apart two places are, in kilometres."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(h)))


def _answered_bird(snapshot: object) -> str | None:
    """The bird an answer kept with a renamed recording was about (Enhanced's archive of it)."""
    try:
        review = json.loads(str(snapshot))["metadata"]["review"]
        return str(review["sci_name"]) if review and review.get("sci_name") else None
    except (ValueError, TypeError, KeyError):
        return None


class _Recordings:
    """Every recording in BirdNET-Pi's ``By_Date`` folder, looked through once, day by day, so each
    detection's can be found wherever it lies: in its bird's folder, in folders nested by a name with
    a "/" in it, under a name cut short, in any form its sox could write. The list is kept in a small
    database of its own (in ``work``), not in memory: a station can have a million recordings. It is
    written on end, as the recordings are come upon, and put in order once, when all are listed (as
    are the ones that went with a detection: a list added to, never one written into): kept in
    order as it grew, the list was written many times over, here and there, which a memory card is
    slow at. Of two recordings with one name, the first come upon is the one found. Only
    plain files are listed; a day or a bird's folder that is a link (to another disk, say) is followed
    while it stays inside BirdNET-Pi's recordings or By_Date, as the station plays them
    (``ClipStore.resolve``), and nothing is followed out of them."""

    def __init__(self, base: Path, work: Path | None, *, since: str | None = None) -> None:
        """``since``: only the recordings of that day (YYYY-MM-DD) and later."""
        if work is not None:
            work.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(prefix="birdnetpi-recordings-", suffix=".db", dir=work)
        os.close(handle)
        self.path = Path(name)
        self.con = sqlite3.connect(self.path)
        self.con.execute("PRAGMA journal_mode=OFF")
        self.con.execute("PRAGMA synchronous=OFF")
        self.con.execute("CREATE TABLE found (key TEXT NOT NULL, path TEXT NOT NULL, bytes INTEGER NOT NULL)")
        self.con.execute("CREATE TABLE used (key TEXT NOT NULL)")
        try:
            self.inside = (base.parent.resolve(), base.resolve())  # where a link may lead
            days = sorted(
                p
                for p in base.iterdir()
                if _DAY.fullmatch(p.name) and p.name >= (since or "") and self._folder(p)
            )
        except OSError:
            days = []
        self._seen: set[str] = set()
        for day in days:
            self.con.executemany("INSERT INTO found (key, path, bytes) VALUES (?, ?, ?)", self._walk(day))
        self.con.execute("CREATE INDEX found_key ON found (key)")
        self.con.commit()

    def _within(self, path: str | Path) -> bool:
        """Whether a link leads inside BirdNET-Pi's recordings (never out of them)."""
        try:
            real = Path(os.path.realpath(path))
        except (OSError, ValueError):
            return False
        return any(root == real or root in real.parents for root in self.inside)

    def _folder(self, path: Path) -> bool:
        try:
            return path.is_dir() and (not _linked(path) or self._within(path))
        except OSError:
            return False

    def _walk(self, folder: Path) -> Iterator[tuple[str, str, int]]:
        for root, dirs, files in os.walk(folder, followlinks=True):
            real = os.path.realpath(root)
            if real in self._seen:  # (a folder reached twice through links: once is enough)
                dirs[:] = []
                continue
            self._seen.add(real)
            dirs[:] = [
                d for d in dirs if not _linked(os.path.join(root, d)) or self._within(os.path.join(root, d))
            ]
            for name in files:
                if name.lower().endswith(".png"):
                    continue  # (its spectrogram picture)
                path = os.path.join(root, name)
                try:
                    if _linked(path) and not self._within(path):
                        continue
                    size = os.stat(path).st_size
                except OSError:
                    continue
                yield _key(name), path, size

    def find(self, keys: Iterable[str]) -> dict[str, tuple]:
        """Where the recordings with these keys (``_key``) are: (path, bytes)."""
        keys = list(dict.fromkeys(keys))
        out: dict[str, tuple] = {}
        for at in range(0, len(keys), 400):
            some = keys[at : at + 400]
            out.update(
                (k, (p, b))
                for k, p, b in self.con.execute(  # (the last come upon first: the first is the one kept)
                    f"SELECT key, path, bytes FROM found WHERE key IN ({','.join('?' * len(some))}) "
                    "ORDER BY rowid DESC",
                    some,
                )
            )
        return out

    def used(self, found: dict[str, tuple]) -> None:
        """These went with a detection (linked, or moved in): they don't stay behind."""
        self.con.executemany(
            "INSERT INTO used (key) VALUES (?)", [(k,) for k, v in found.items() if len(v) > 2]
        )

    def left(self) -> int:
        """The recordings that stay behind: with no detection to go with, or in a form the app can't play."""
        return self.con.execute(
            "SELECT count(DISTINCT key) FROM found WHERE key NOT IN (SELECT key FROM used)"
        ).fetchone()[0]

    def close(self) -> None:
        self.con.close()
        self.path.unlink(missing_ok=True)


def _linked(path: str | Path) -> bool:
    """Whether a file or folder is a link to somewhere else (a Windows junction too)."""
    return os.path.islink(path) or bool(getattr(os.path, "isjunction", lambda _p: False)(path))


def _copy_plain(source: Path, target: Path) -> None:
    """Copy a plain file, never a link put in its place since it was looked at."""
    fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as src:
        if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
            raise OSError(f"{source.name} isn't a plain file")
        with open(target, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)


def _heard(path: Path) -> tuple[int, int]:
    """A recording's sample rate and its length in milliseconds (48 kHz and unknown when the file
    can't be read as sound)."""
    try:
        import soundfile as sf

        info = sf.info(str(path))
        return int(info.samplerate), round(info.frames * 1000 / info.samplerate)
    except Exception:
        return 48000, 0


def keep_linked(
    con: sqlite3.Connection,
    clips: Path,
    *,
    tick: Callable[[str, int, int], None] | None = None,
    spare: int = 512 * 1024**2,
    only: Iterable[int] | None = None,
) -> dict:
    """Keep copies of the recordings that play from a BirdNET-Pi's own folder, as the station's own
    from now on, so they stay when BirdNET-Pi is gone. BirdNET-Pi's files are only read. Each copy
    stands on its own: stopped half way, the rest still play from where they were, and running it
    again carries on. ``spare`` is the room always left on the disk; ``only`` keeps these
    recordings alone (by number). A detection's first recording is named after it; any others it
    has, after it and their own number."""
    wanted = None if only is None else set(only)
    rows = [
        (*row, con.execute("SELECT local_date FROM events WHERE id = ?", (row[1],)).fetchone()[0])
        for row in con.execute(LINKED_ROWS).fetchall()
        if wanted is None or row[0] in wanted
    ]
    out = {"kept": 0, "bytes": 0, "missing": 0, "no_room": 0}
    step = tick or (lambda _phase, _done, _total: None)
    step("keeping", 0, len(rows))
    clips.mkdir(parents=True, exist_ok=True)
    for n, (clip_id, event_id, path, length, day) in enumerate(rows, 1):
        try:
            # (Never a link put among BirdNET-Pi's recordings that leads out of them: what it leads
            # to would become one of the station's own recordings, for anyone to play.)
            source = ClipStore(clips).resolve(path, True)
            size = source.stat().st_size if source.is_file() else None
        except (OSError, ValueError):
            source, size = Path(path), None
        if size is None:
            out["missing"] += 1
        elif shutil.disk_usage(clips).free < size + spare:
            out["no_room"] += 1
        else:
            first = con.execute("SELECT min(id) FROM clips WHERE event_id = ?", (event_id,)).fetchone()[0]
            folder = f"{day[:4]}/{day[5:7]}/{day[8:10]}"
            stored = f"{folder}/{event_id}{source.suffix.lower()}"
            if first != clip_id or con.execute("SELECT 1 FROM clips WHERE path = ?", (stored,)).fetchone():
                stored = f"{folder}/{event_id}-{clip_id}{source.suffix.lower()}"
            target = clips / stored
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_name(target.name + ".part")
            try:
                _copy_plain(source, part)
                os.replace(part, target)
            except OSError:
                part.unlink(missing_ok=True)
                out["missing"] += 1
            else:
                rate, heard = _heard(target)
                con.execute(
                    "UPDATE clips SET path = ?, external = 0, bytes = ?, sample_rate = ?, duration_ms = ? WHERE id = ?",
                    (stored, size, rate, heard or length, clip_id),
                )
                out["kept"] += 1
                out["bytes"] += size
        if n % 25 == 0:
            step("keeping", n, len(rows))
    step("keeping", len(rows), len(rows))
    return out


def _apply_standing(repo: Repository, rule: EvidenceRule, report: ImportReport) -> None:
    """What the whole history says about each bird, applied to the imported events that no
    review has decided."""
    for (sid,) in repo.con.execute("SELECT DISTINCT species_id FROM events").fetchall():
        out = repo.resettle(  # (the import rebuilds the day counts, all at the end)
            sid, rule.min_conf, min_hits=rule.min_hits, single_hit_conf=rule.single_hit_conf, rollups=False
        )
        report.established += out["established"]
        report.doubted += out["doubted"]


def _own_score(value: object) -> float | None:
    """A bird's ``custom_threshold``, when it is a score (BirdNET-Pi kept one for each bird that was
    given one, and never used it)."""
    number = _number(value)
    return round(number, 4) if number is not None and 0 < number < 1 else None
