"""A detection moved to a bird that has its own at that moment is counted once."""

import datetime as dt

import pytest

from wrennie import export, likely
from wrennie.models.base import ModelInfo
from wrennie.store import library
from wrennie.store import queries as q
from wrennie.store.repo import COUNTED_ONCE
from wrennie.timeutil import local_stamp, local_to_utc_ms, zone

TZ = zone("America/Chicago")
DAY = "2026-12-20"
CARDINAL, JAY, WREN = "Cardinalis cardinalis", "Cyanocitta cristata", "Thryothorus ludovicianus"
NAMES = {CARDINAL: "Northern Cardinal", JAY: "Blue Jay", WREN: "Carolina Wren"}


def heard(repo, sci, at, *, seconds=6, status="confirmed", source="mic", origin="live", day=DAY):
    """A detection of ``sci`` at ``at`` (HH:MM:SS), ``seconds`` long."""
    start = local_to_utc_ms(day, at, TZ)
    return repo.insert_event(
        species_id=repo.ensure_species(sci, NAMES[sci]),
        source_id=repo.ensure_source(source, "alsa"),
        model_id=repo.ensure_model(ModelInfo("fake", "1", 48000, 3.0)),
        start_ms=start,
        end_ms=start + seconds * 1000,
        stamp=local_stamp(start, TZ),
        max_conf=0.9,
        mean_conf=0.8,
        hits=3,
        status=status,
        origin=origin,
    )


def moved(repo, event_id, sci, **how):
    return repo.record_review(event_id, "no", species_id=repo.ensure_species(sci, NAMES[sci]), **how)


def counts(repo, day=DAY):
    """What the day counts of each bird, by the day's and the hours' figures, which must agree with
    the detections themselves."""
    sql = (
        "SELECT s.sci_name, sum(t.events) FROM {} t JOIN species s ON s.id = t.species_id WHERE local_date = ? "
        "GROUP BY t.species_id"
    )
    daily = dict(repo.con.execute(sql.format("daily_species"), (day,)).fetchall())
    assert daily == dict(repo.con.execute(sql.format("hourly_species"), (day,)).fetchall())
    assert daily == dict(
        repo.con.execute(
            "SELECT s.sci_name, count(*) FROM events e JOIN species s ON s.id = e.species_id "
            f"WHERE local_date = ? AND status IN {q.COUNTED} GROUP BY s.sci_name",
            (day,),
        ).fetchall()
    )
    return daily


def state(repo, event_id):
    r = repo.con.execute("SELECT status, flags FROM events WHERE id = ?", (event_id,)).fetchone()
    return r["status"], [f for f in r["flags"].split(",") if f]


AGAIN = ("rejected", ["counted_already"])


def test_a_bird_with_its_own_detection_then_counts_once(repo):
    own = heard(repo, JAY, "08:10:00")
    other = heard(repo, CARDINAL, "08:10:04")
    assert counts(repo) == {JAY: 1, CARDINAL: 1}
    said = moved(repo, other, JAY)
    assert said.status == "verified"  # the answer is what it always was
    assert counts(repo) == {JAY: 1}
    assert (state(repo, own), state(repo, other)) == (("confirmed", []), AGAIN)
    # Undone, it is the cardinal it was.
    repo.undo_review(said.review_id)
    assert counts(repo) == {JAY: 1, CARDINAL: 1}
    assert state(repo, other) == ("confirmed", [])


@pytest.mark.parametrize(
    ("at", "source", "status", "together"),
    [
        ("08:10:16", "mic", "confirmed", True),  # ten seconds after its own ended: one bout still
        ("08:10:17", "mic", "confirmed", False),  # eleven: heard again
        ("08:09:44", "mic", "confirmed", True),  # and ten before it began
        ("08:09:43", "mic", "confirmed", False),
        ("08:10:02", "yard", "confirmed", False),  # another microphone counts for itself, as ever
        ("08:10:02", "mic", "unconfirmed", False),  # its own doesn't count: this one does
    ],
)
def test_what_that_moment_means(repo, at, source, status, together):
    heard(repo, JAY, "08:10:00", status=status)
    other = heard(repo, CARDINAL, at, source=source)
    moved(repo, other, JAY)
    assert (state(repo, other) == AGAIN) is together
    assert counts(repo) == {JAY: 1 if together or status == "unconfirmed" else 2}


def test_a_long_song_and_one_that_is_still_going(repo):
    heard(repo, JAY, "08:00:00", seconds=3600)
    other = heard(repo, CARDINAL, "08:40:00")
    moved(repo, other, JAY)
    assert counts(repo) == {JAY: 1}
    # The wren sings on when a detection is moved to it, and is written down once it stops.
    early = heard(repo, CARDINAL, "09:00:05")
    moved(repo, early, WREN)
    assert counts(repo) == {JAY: 1, WREN: 1}
    heard(repo, WREN, "09:00:00", seconds=90)
    assert counts(repo) == {JAY: 1, WREN: 1}
    assert state(repo, early) == AGAIN


def test_two_moved_to_a_bird_nothing_else_heard(repo):
    first, second = heard(repo, CARDINAL, "08:10:00"), heard(repo, WREN, "08:10:03")
    said = moved(repo, first, JAY)
    moved(repo, second, JAY)
    assert counts(repo) == {JAY: 1}
    assert (state(repo, first), state(repo, second)) == (("verified", []), AGAIN)
    # The first goes back to what it was: the second is what counts then.
    repo.undo_review(said.review_id)
    assert counts(repo) == {JAY: 1, CARDINAL: 1}
    assert state(repo, second) == ("verified", [])


def test_it_counts_again_when_the_birds_own_no_longer_does(repo):
    own, other = heard(repo, JAY, "08:10:00"), heard(repo, CARDINAL, "08:10:04")
    moved(repo, other, JAY)
    no = repo.record_review(own, "no")
    assert counts(repo) == {JAY: 1}
    assert state(repo, other) == ("verified", [])
    repo.undo_review(no.review_id)
    assert (counts(repo), state(repo, other)) == ({JAY: 1}, AGAIN)
    # Deleted, and put back.
    repo.move_to_deleted([own], user_id=None, now_ms=1)
    assert (counts(repo), state(repo, other)) == ({JAY: 1}, ("verified", []))
    repo.restore_deleted([own])
    assert (counts(repo), state(repo, other)) == ({JAY: 1}, AGAIN)
    repo.move_to_deleted([other], user_id=None, now_ms=2)
    assert counts(repo) == {JAY: 1}
    repo.restore_deleted([other])
    assert (counts(repo), state(repo, other)) == ({JAY: 1}, AGAIN)


def test_it_is_still_a_yes_to_the_bird(repo):
    con = repo.con
    own, other = heard(repo, JAY, "08:10:00", status="unconfirmed"), heard(repo, CARDINAL, "08:10:04")
    jay = repo.ensure_species(JAY)
    con.execute("UPDATE events SET flags = 'less_likely' WHERE id = ?", (own,))
    moved(repo, other, JAY)
    assert counts(repo) == {JAY: 1}
    # The yes puts the bird on the list, so its own detection counts, and this one no longer has to.
    repo.resettle(jay)
    assert (state(repo, own)[0], state(repo, other)) == ("confirmed", AGAIN)
    assert counts(repo) == {JAY: 1}
    for _ in range(2):  # and settled again, nothing moves
        assert not any(repo.resettle(jay).values())
        assert state(repo, other) == AGAIN
    standing = q.species_standing(con, jay, today=dt.date(2026, 12, 21))
    assert jay in standing.established and jay in standing.allowed and jay in standing.listed
    assert q._review_counts(con)[jay] == {"verified": 1}
    assert {r[0] for r in con.execute(q.CONFIRMED_BIRDS)} == {jay}
    # A checklist of what was confirmed by listening has the bird; and it is in "You said yes".
    rows = export.ebird_rows(con, TZ, location="Yard", latitude=None, longitude=None)
    assert [r[0] for r in rows] == ["Blue Jay"]
    assert library._filters(
        TZ, species_id=None, first=None, last=None, min_conf=None, pinned=False, answer="yes"
    )
    yes, no = (
        con.execute(f"SELECT id FROM events e WHERE {where}").fetchall()
        for where in (q.yes_sql("e"), "e.status = 'rejected' AND instr(e.flags, 'counted_already') = 0")
    )
    assert ([r[0] for r in yes], no) == ([other], [])


def test_what_was_moved_on_a_birdnet_pi_stays_as_it_was_counted_there(repo):
    heard(repo, JAY, "08:10:00", origin="import")
    other = heard(repo, CARDINAL, "08:10:04", origin="import")
    moved(repo, other, JAY, source="import")
    assert counts(repo) == {JAY: 2}
    assert repo.count_once() == 0
    assert counts(repo) == {JAY: 2}


def test_what_was_moved_before_is_gone_through_once(repo):
    con = repo.con
    heard(repo, JAY, "08:10:00")
    other, alone = heard(repo, CARDINAL, "08:10:04"), heard(repo, CARDINAL, "11:00:00")
    moved(repo, other, JAY)
    moved(repo, alone, JAY)
    # As test.12 left it: both count.
    con.execute("UPDATE events SET status = 'verified', flags = '' WHERE id = ?", (other,))
    repo.rebuild_rollups()
    assert counts(repo) == {JAY: 3}
    assert repo.count_once() == 1  # one day's counts changed
    assert counts(repo) == {JAY: 2}
    assert (state(repo, other), state(repo, alone)) == (AGAIN, ("verified", []))
    assert repo.get_meta(COUNTED_ONCE) == "1" and repo.count_once() == 0


def test_the_job_does_it_on_a_station_that_updates(tmp_path):
    from wrennie.settings import DataDir
    from wrennie.store import Repository, connect, migrate

    data = DataDir(tmp_path)
    con = connect(data.db_path)
    migrate(con)
    repo = Repository(con)
    heard(repo, JAY, "08:10:00")
    other = heard(repo, CARDINAL, "08:10:04")
    moved(repo, other, JAY)
    con.execute("UPDATE events SET status = 'verified', flags = '' WHERE id = ?", (other,))
    con.commit()
    repo.rebuild_rollups()
    likely.run(data)
    assert counts(repo) == {JAY: 1}


def test_a_visit_moved_together_counts_beside_what_was_there(repo):
    heard(repo, JAY, "08:10:00")
    visit = [heard(repo, CARDINAL, at) for at in ("08:10:05", "08:11:00", "08:12:00")]
    jay = repo.ensure_species(JAY)
    said = repo.review_visit(visit[0], visit, "no", species_id=jay)
    assert said.status == "verified" and said.count == 3
    assert counts(repo) == {JAY: 3}
    repo.undo_review(said.review_id)
    assert counts(repo) == {JAY: 1, CARDINAL: 3}
