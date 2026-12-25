"""Background jobs: the runner's lease, schedule, pokes and clock jumps, and Insights snapshots."""

from __future__ import annotations

import datetime as dt
import json
import threading
import time

import pytest

from tests.conftest import signed_in
from wrennie import jobs
from wrennie.api import create_app
from wrennie.cli import main
from wrennie.demo import seed_demo
from wrennie.insights import snapshots
from wrennie.jobs.runner import FIRST_RUN_DELAY_MS, LEASE_KEY, LEASE_MS, Job, Runner
from wrennie.settings import DataDir
from wrennie.store import connect, migrate
from wrennie.timeutil import to_utc_ms, zone

TZ = zone("America/Chicago")
NOW = to_utc_ms(dt.datetime(2026, 9, 28, 8, 41, tzinfo=TZ))


class Clocks:
    """A wall clock and a monotonic clock that tests move by hand."""

    def __init__(self, wall_ms: int) -> None:
        self.wall = wall_ms
        self.mono = 1000.0

    def advance(self, seconds: float) -> None:
        self.wall += round(seconds * 1000)
        self.mono += seconds


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "jobs.db"
    con = connect(path)
    migrate(con)
    con.close()
    return path


def runner(db, jobs_, clocks, **kw):
    return Runner(db, jobs_, tz=lambda: TZ, clock=lambda: clocks.wall, monotonic=lambda: clocks.mono, **kw)


def test_only_one_process_runs_jobs(db):
    clocks = Clocks(NOW)
    first, second = runner(db, [], clocks), runner(db, [], clocks)
    con = connect(db)
    assert first.acquire(con) and not second.acquire(con)
    assert first.acquire(con)  # renewing its own lease
    assert jobs.active(con, clocks.wall)
    clocks.advance(LEASE_MS / 1000 + 1)  # the first stopped renewing: the second takes over
    assert not jobs.active(con, clocks.wall) and second.acquire(con) and not first.acquire(con)
    second.release(con)
    assert not jobs.active(con, clocks.wall) and first.acquire(con)
    con.close()


def test_a_lease_from_before_the_clock_was_set_back_is_ignored(db):
    clocks = Clocks(NOW)
    con = connect(db)
    con.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?)",
        (LEASE_KEY, json.dumps({"owner": "elsewhere", "expires_utc_ms": NOW + 86_400_000})),
    )
    assert not jobs.active(con, clocks.wall) and runner(db, [], clocks).acquire(con)
    con.close()


def test_the_schedule_keeps_across_restarts_and_catches_up_once(db):
    clocks = Clocks(NOW)
    ran = []
    job = Job("tidy", lambda: ran.append(clocks.wall) or "done", every_s=900)
    daily = Job("backup", lambda: "saved", daily_at=(3, 30))
    con = connect(db)
    r = runner(db, [job, daily], clocks)
    r.load(con, clocks.wall)
    assert r._next["tidy"] == NOW + FIRST_RUN_DELAY_MS  # never run: shortly after starting
    backup_at = dt.datetime.fromtimestamp(r._next["backup"] / 1000, TZ)
    assert (backup_at.date(), backup_at.hour, backup_at.minute) == (dt.date(2026, 9, 29), 3, 30)
    clocks.advance(20)
    assert r.due("jobs", clocks.wall) == [job]
    assert r.run_job(con, job) == "ok" and len(ran) == 1
    state = dict(con.execute("SELECT * FROM job_state WHERE name = 'tidy'").fetchone())
    assert (
        state["runs"] == 1
        and state["last_status"] == "ok"
        and state["next_run_utc_ms"] == clocks.wall + 900_000
    )
    # Off for three hours, then back: the missed run happens once, then the schedule resumes.
    clocks.advance(3 * 3600)
    again = runner(db, [job, daily], clocks)
    again.load(con, clocks.wall)
    assert again.due("jobs", clocks.wall) == [job]
    again.run_job(con, job)
    assert again.due("jobs", clocks.wall) == [] and len(ran) == 2
    con.close()


def test_a_job_put_off_by_a_clock_that_was_ahead_isnt_left_waiting(db):
    clocks = Clocks(NOW + 4 * 365 * 86_400_000)  # the clock says 2030
    todo = [Job("backup", lambda: "ok", daily_at=(3, 15)), Job("space", lambda: "ok", every_s=300)]
    con = connect(db)
    r = runner(db, todo, clocks)
    r.load(con, clocks.wall)
    for job in todo:
        r.run_job(con, job)
    clocks.wall = NOW  # switched off, and the clock is right the next time
    r = runner(db, todo, clocks)
    r.load(con, clocks.wall)
    backup_at = dt.datetime.fromtimestamp(r._next["backup"] / 1000, TZ)
    assert (backup_at.date(), backup_at.hour, backup_at.minute) == (dt.date(2026, 9, 29), 3, 15)
    assert r._next["space"] == NOW + 300_000
    con.close()


def test_a_failing_job_is_recorded_and_tried_again_later(db):
    clocks = Clocks(NOW)

    def broken():
        raise RuntimeError("the disk is full")

    job = Job("backup", broken, every_s=60)
    con = connect(db)
    r = runner(db, [job], clocks)
    r.load(con, clocks.wall)
    assert r.run_job(con, job) == "failed"
    state = dict(con.execute("SELECT * FROM job_state").fetchone())
    assert (
        state["last_status"] == "failed"
        and state["last_message"] == "the disk is full"
        and state["failures"] == 1
    )
    assert state["next_run_utc_ms"] == clocks.wall + 60_000
    con.close()


def test_a_burst_of_pokes_runs_a_job_once_soon(db):
    clocks = Clocks(NOW)
    job = Job("snapshot", lambda: "ok", every_s=900)
    con = connect(db)
    r = runner(db, [job], clocks)
    r.load(con, clocks.wall)
    r.run_job(con, job)  # just ran: next in 15 minutes
    jobs.poke(con, "snapshot", clocks.wall + 30_000)
    jobs.poke(con, "snapshot", clocks.wall + 45_000)  # a second review a moment later
    r.take_pokes(con)
    assert r._next["snapshot"] == clocks.wall + 30_000
    assert con.execute("SELECT count(*) FROM meta WHERE key LIKE 'jobs.poke.%'").fetchone()[0] == 0
    con.close()


def test_a_poke_left_while_its_job_runs_is_kept_for_after(db):
    """An answer given while the snapshot is being worked out asks for another one: the threads all
    look for pokes, and one that isn't running the job used to take it, and the end of the run to
    write over it."""
    clocks = Clocks(NOW)
    con = connect(db)

    def work():
        jobs.poke(con, "snapshot", clocks.wall + 1_000)
        r.take_pokes(con)  # another thread's round
        return "ok"

    job = Job("snapshot", work, every_s=900)
    r = runner(db, [job], clocks)
    r.load(con, clocks.wall)
    r.run_job(con, job)
    r.take_pokes(con)
    assert r._next["snapshot"] == clocks.wall + 1_000
    con.close()


def test_the_schedule_is_read_once_for_all_the_threads(db, monkeypatch):
    read, ran = [], {"jobs": threading.Event(), "outbox": threading.Event()}
    real = Runner.load
    monkeypatch.setattr(Runner, "load", lambda self, con, now: (read.append(now), real(self, con, now)))
    todo = [Job(kind, lambda kind=kind: ran[kind].set(), every_s=900, thread=kind) for kind in ran]
    con = connect(db)
    for job in todo:
        jobs.poke(con, job.name, 0)
    con.close()
    r = Runner(db, todo, tz=lambda: TZ, tick_s=0.05)
    r.start()
    try:
        assert all(done.wait(10) for done in ran.values())
        time.sleep(0.2)
    finally:
        r.stop()
    assert len(read) == 1


def test_a_clock_jump_replans_the_schedule(db):
    clocks = Clocks(NOW)
    job = Job("snapshot", lambda: "ok", every_s=900)
    daily = Job("upkeep", lambda: "ok", daily_at=(3, 30))
    con = connect(db)
    r = runner(db, [job, daily], clocks)
    r.load(con, clocks.wall)
    assert not r.check_clock(clocks.wall)
    clocks.advance(5)
    assert not r.check_clock(clocks.wall)  # ordinary time passing
    clocks.wall += 6 * 3600 * 1000  # the network set the clock six hours ahead
    clocks.mono += 5
    assert r.check_clock(clocks.wall)
    assert r._next["snapshot"] == clocks.wall + FIRST_RUN_DELAY_MS
    upkeep = dt.datetime.fromtimestamp(r._next["upkeep"] / 1000, TZ)
    assert (upkeep.hour, upkeep.minute) == (3, 30) and r._next["upkeep"] > clocks.wall
    con.close()


def test_the_runner_runs_jobs_on_its_threads(db):
    done = threading.Event()
    job = Job("tidy", lambda: done.set() or "done", every_s=900)
    r = Runner(db, [job], tz=lambda: TZ, tick_s=0.05)
    con = connect(db)
    con.execute(
        "INSERT INTO job_state (name, next_run_utc_ms) VALUES ('tidy', ?)", (int(time.time() * 1000) - 1000,)
    )  # overdue
    r.start()
    try:
        assert done.wait(5)
    finally:
        r.stop()
    assert not jobs.active(con, int(time.time() * 1000))  # the lease is let go on stop
    con.close()


# -- Insights snapshots --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def station(tmp_path_factory):
    data = DataDir(tmp_path_factory.mktemp("snap"))
    seed_demo(data, days=30, now_ms=NOW)
    return data


def test_a_snapshot_holds_every_page(station):
    done = snapshots.run(station, now_ms=NOW)
    assert done["keys"] == 10 and done["generation"] >= 1
    con = connect(station.db_path)
    keys = {r[0] for r in con.execute("SELECT key FROM insights_snapshots")}
    assert {"front", "first_songs", "effort", "topic:migration", "topic:station"} <= keys
    front = snapshots.read(con, "front")
    assert front.computed_utc_ms == NOW and front.local_date == "2026-09-28" and front.body["tiles"]
    con.close()


def _another_detection(con, offset_ms):
    """A copy of the newest detection a little later: new data since the snapshot."""
    con.execute(
        "INSERT INTO events (species_id, source_id, model_id, start_utc_ms, end_utc_ms, tz_offset_min, local_date, "
        "local_hour, max_conf, mean_conf, hits, auto_status, status, origin) SELECT species_id, source_id, model_id, "
        "start_utc_ms + ?, end_utc_ms + ?, tz_offset_min, local_date, local_hour, max_conf, mean_conf, hits, "
        "auto_status, status, origin FROM events WHERE id = (SELECT max(id) FROM events)",
        (offset_ms, offset_ms),
    )


def test_pages_come_from_the_snapshot_while_a_runner_keeps_it(station):
    client = signed_in(create_app(station, clock=lambda: NOW + 60_000), station)
    snapshots.run(station, now_ms=NOW)
    con = connect(station.db_path)
    # A new detection since: with no runner to refresh it, the page is worked out again...
    _another_detection(con, 1000)
    fresh = client.get("/api/v2/insights/records").json()
    assert fresh["computed_utc_ms"] == NOW + 60_000 and fresh["stale"] is False
    # ...while a runner holds the lease, the stored page is served until the next snapshot.
    snapshots.run(station, now_ms=NOW)
    lease = json.dumps({"owner": "elsewhere", "expires_utc_ms": NOW + 90_000})
    con.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (LEASE_KEY, lease))
    _another_detection(con, 2000)
    stored = client.get("/api/v2/insights/records").json()
    assert stored["computed_utc_ms"] == NOW and stored["stale"] is False
    # ...but never a page stored by another version of Wrennie, which may be laid out differently.
    con.execute(
        "UPDATE insights_snapshots SET data_version = replace(data_version, ?, '0.0.1.1/')",
        (snapshots.LAYOUT,),
    )
    assert client.get("/api/v2/insights/records").json()["computed_utc_ms"] == NOW + 60_000
    con.execute("DELETE FROM meta WHERE key = ?", (LEASE_KEY,))
    # A new day is always worked out afresh.
    tomorrow = (
        signed_in(create_app(station, clock=lambda: NOW + 86_400_000), station).get("/api/v2/insights").json()
    )
    assert tomorrow["today"] == "2026-09-29" and tomorrow["computed_utc_ms"] == NOW + 86_400_000
    con.close()


def test_a_review_asks_for_a_fresh_snapshot(station):
    client = signed_in(create_app(station, clock=lambda: NOW), station)
    item = client.get("/api/v2/review/queue").json()["items"][0]
    client.post("/api/v2/reviews", json={"event_id": item["id"], "verdict": "yes"})
    con = connect(station.db_path)
    due = con.execute("SELECT value FROM meta WHERE key = 'jobs.poke.snapshot'").fetchone()
    assert due is not None and int(due[0]) == NOW + jobs.REVIEW_DELAY_MS
    con.close()


def test_the_snapshot_job_and_command(station, capsys):
    note = jobs.default_jobs(station, in_process=True)[0].run()
    assert note.startswith("Insights worked out in")
    assert main(["snapshot", "--data", str(station.root), "--json"]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["keys"] == 10


def test_health_reports_the_jobs(station):
    con = connect(station.db_path)
    con.execute(
        "INSERT OR REPLACE INTO job_state (name, next_run_utc_ms, last_run_utc_ms, last_status, last_message, runs) "
        "VALUES ('snapshot', ?, ?, 'ok', 'Insights worked out in 1.2 s', 3)",
        (NOW + 900_000, NOW),
    )
    con.close()
    body = signed_in(create_app(station, clock=lambda: NOW), station).get("/api/v2/health").json()
    snap = next(j for j in body["jobs"]["items"] if j["name"] == "snapshot")
    assert snap["last_status"] == "ok" and snap["runs"] == 3 and body["jobs"]["running"] is False
