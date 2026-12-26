import datetime as dt
import sqlite3

import pytest

from wrennie.models.base import ModelInfo
from wrennie.store import connect, migrate, schema_version
from wrennie.store import db as dbmod
from wrennie.timeutil import local_stamp, local_to_utc_ms, zone

TZ = zone("America/Chicago")
LATEST = len(dbmod.available_migrations())
NEXT = f"{LATEST + 1:04d}"


def _event(repo, sci="Cardinalis cardinalis", when=("2026-09-28", "06:30:00"), status="confirmed", conf=0.9):
    species_id = repo.ensure_species(sci, "Northern Cardinal" if sci.startswith("Cardinalis") else None)
    source_id = repo.ensure_source("mic", "alsa")
    model_id = repo.ensure_model(ModelInfo("fake", "1", 48000, 3.0))
    start = local_to_utc_ms(*when, TZ)
    return repo.insert_event(
        species_id=species_id,
        source_id=source_id,
        model_id=model_id,
        start_ms=start,
        end_ms=start + 6000,
        stamp=local_stamp(start, TZ),
        max_conf=conf,
        mean_conf=conf,
        hits=3,
        status=status,
    )


def _daily(repo, date="2026-09-28"):
    return {
        r["species_id"]: r["events"]
        for r in repo.con.execute(
            "SELECT species_id, events FROM daily_species WHERE local_date = ?", (date,)
        )
    }


def test_fresh_database_is_migrated_in_wal_mode(tmp_path):
    con = connect(tmp_path / "wrennie.db")
    assert migrate(con) == (0, LATEST)
    assert migrate(con) == (LATEST, LATEST)
    assert schema_version(con) == LATEST
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert con.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_upgrade_backs_up_first(tmp_path, monkeypatch):
    con = connect(tmp_path / "wrennie.db")
    migrate(con)
    real = dbmod.available_migrations()
    monkeypatch.setattr(
        dbmod,
        "available_migrations",
        lambda: real + [(LATEST + 1, f"{NEXT}_extra.sql", "CREATE TABLE extra (x INTEGER);")],
    )
    assert dbmod.migrate(con, backup_dir=tmp_path / "backups") == (LATEST, LATEST + 1)
    backups = list((tmp_path / "backups").glob(f"wrennie-v{LATEST}-*.db"))
    assert len(backups) == 1


def test_failed_migration_leaves_the_last_good_version(tmp_path, monkeypatch):
    con = connect(tmp_path / "wrennie.db")
    migrate(con)
    real = dbmod.available_migrations()
    monkeypatch.setattr(
        dbmod,
        "available_migrations",
        lambda: real + [(LATEST + 1, f"{NEXT}_bad.sql", "CREATE TABLE ok (x); THIS IS NOT SQL;")],
    )
    with pytest.raises(RuntimeError, match=f"{NEXT}_bad.sql"):
        dbmod.migrate(con)
    assert schema_version(con) == LATEST
    assert con.execute("SELECT 1 FROM sqlite_master WHERE name = 'ok'").fetchone() is None


def test_rollups_count_only_confirmed_and_verified(repo):
    _event(repo)
    _event(repo, when=("2026-09-28", "07:10:00"))
    _event(repo, when=("2026-09-28", "07:20:00"), status="unconfirmed", conf=0.72)
    (sid,) = _daily(repo)
    assert _daily(repo) == {sid: 2}
    hourly = dict(repo.con.execute("SELECT local_hour, events FROM hourly_species").fetchall())
    assert hourly == {6: 1, 7: 1}


def test_reviews_move_events_in_and_out_of_the_counts(repo):
    confirmed = _event(repo)
    weak = _event(repo, when=("2026-09-28", "08:00:00"), status="unconfirmed", conf=0.7)
    sid = repo.ensure_species("Cardinalis cardinalis")
    assert repo.record_review(weak, "yes").status == "verified"
    assert _daily(repo)[sid] == 2
    no = repo.record_review(confirmed, "no")
    assert no.status == "rejected" and _daily(repo)[sid] == 1
    assert repo.undo_review(no.review_id) == "confirmed"
    assert _daily(repo)[sid] == 2


def test_unsure_keeps_the_engine_status(repo):
    weak = _event(repo, status="unconfirmed", conf=0.7)
    assert repo.record_review(weak, "unsure").status == "unconfirmed"


def test_request_ids_make_reviews_idempotent(repo):
    event_id = _event(repo)
    first = repo.record_review(event_id, "no", request_id="abc")
    again = repo.record_review(event_id, "no", request_id="abc")
    assert again.replayed and again.review_id == first.review_id
    assert repo.con.execute("SELECT count(*) FROM reviews").fetchone()[0] == 1
    with pytest.raises(ValueError):
        repo.record_review(event_id, "yes", request_id="abc")


def test_rebuild_matches_incremental_rollups(repo):
    for t in ("05:59:00", "06:30:00", "06:31:00", "18:00:00"):
        _event(repo, when=("2026-09-28", t))
    _event(repo, sci="Cyanocitta cristata", when=("2026-09-27", "09:00:00"))
    before = repo.con.execute("SELECT * FROM daily_species ORDER BY 1, 2").fetchall()
    repo.rebuild_rollups()
    after = repo.con.execute("SELECT * FROM daily_species ORDER BY 1, 2").fetchall()
    assert [tuple(r) for r in before] == [tuple(r) for r in after]


def test_species_names_upgrade_but_never_downgrade(repo):
    sid = repo.ensure_species("Sitta canadensis")
    repo._species.clear()
    repo.ensure_species("Sitta canadensis", "Red-breasted Nuthatch")
    repo._species.clear()
    repo.ensure_species("Sitta canadensis", "Something else")
    name = repo.con.execute("SELECT common_name FROM species WHERE id = ?", (sid,)).fetchone()[0]
    assert name == "Red-breasted Nuthatch"


def test_transactions_roll_back_together(repo):
    with pytest.raises(RuntimeError), repo.transaction():
        _event(repo)
        raise RuntimeError("boom")
    assert repo.con.execute("SELECT count(*) FROM events").fetchone()[0] == 0
    assert repo.con.execute("SELECT count(*) FROM daily_species").fetchone()[0] == 0


def test_a_version_1_station_upgrades_and_keeps_its_data(tmp_path, monkeypatch):
    real = dbmod.available_migrations()
    con = connect(tmp_path / "wrennie.db")
    monkeypatch.setattr(dbmod, "available_migrations", lambda: real[:1])
    dbmod.migrate(con)
    # A detection and its recording, written as version 1 kept them.
    con.executescript("""
        INSERT INTO species (id, sci_name, common_name) VALUES (1, 'Cardinalis cardinalis', 'Northern Cardinal');
        INSERT INTO sources (id, name, kind, created_utc_ms) VALUES (1, 'mic', 'alsa', 0);
        INSERT INTO models (id, name, version) VALUES (1, 'fake', '1');
        INSERT INTO events (id, species_id, source_id, model_id, start_utc_ms, end_utc_ms, tz_offset_min, local_date,
                            local_hour, max_conf, mean_conf, hits, auto_status, status)
        VALUES (7, 1, 1, 1, 1790594200000, 1790594206000, -300, '2026-09-28', 6, 0.9, 0.9, 3, 'confirmed', 'confirmed');
        INSERT INTO clips (event_id, path, codec, sample_rate, duration_ms, bytes, created_utc_ms)
        VALUES (7, '2026/09/28/7.opus', 'opus', 48000, 6000, 20000, 0);
        INSERT INTO species_prefs (species_id, favorite, alerts, rule, threshold_offset, updated_utc_ms)
        VALUES (1, 1, 'every', 'never', 0.1, 5);
    """)
    monkeypatch.setattr(dbmod, "available_migrations", lambda: real)
    assert dbmod.migrate(con, backup_dir=tmp_path / "backups") == (1, LATEST)
    assert con.execute("SELECT count(*) FROM events").fetchone()[0] == 1
    # Its recording now knows what it is a recording of (the Recordings library reads that).
    clip = con.execute("SELECT species_id, start_utc_ms, local_date, max_conf FROM clips").fetchone()
    assert tuple(clip) == (1, 1790594200000, "2026-09-28", 0.9)
    assert con.execute("SELECT count(*) FROM listening_hourly").fetchone()[0] == 0
    assert list((tmp_path / "backups").glob("wrennie-v1-*.db"))
    # What was chosen for the bird is kept; the offset nothing ever read gives way to a plain score.
    prefs = con.execute("SELECT * FROM species_prefs").fetchone()
    assert dict(prefs) == {
        "species_id": 1,
        "favorite": 1,
        "alerts": "every",
        "alert_listed": 0,
        "rule": "never",
        "min_conf": None,
        "score_past": 0,
        "updated_utc_ms": 5,
    }
    con.execute("UPDATE species_prefs SET rule = 'only', min_conf = 0.5")  # both new, both allowed
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE species_prefs SET min_conf = 1.5")


def test_alert_targets_and_what_was_sent_survive_the_upgrade(tmp_path, monkeypatch):
    """Version 11 rebuilds the table of targets (for a new kind); the outbox refers to it and must
    come through: what was sent, what is waiting, and the keys that stop an alert going twice."""
    real = dbmod.available_migrations()
    con = connect(tmp_path / "wrennie.db")
    monkeypatch.setattr(dbmod, "available_migrations", lambda: real[:10])
    dbmod.migrate(con)
    con.executescript("""
        INSERT INTO notify_targets (id, kind, name, level, daily_summary, quiet_from, quiet_to, config, failures,
                                    last_sent_utc_ms, created_utc_ms)
        VALUES (3, 'apprise', 'Phone', 'firsts', 1, '22:00', '06:30', '{"x": 1}', 2, 77, 5),
               (4, 'push', 'Browsers and phones', 'unusual', 0, NULL, NULL, '{}', 0, NULL, 6);
        INSERT INTO outbox (id, target_id, kind, dedupe_key, species_id, event_id, payload, status, attempts,
                            next_attempt_utc_ms, expires_utc_ms, created_utc_ms, sent_utc_ms)
        VALUES (10, 3, 'news', 'news:3:41', 9, 41, '{"kind": "first_ever"}', 'sent', 1, 100, 900, 90, 95),
               (11, 4, 'news', 'news:4:41', 9, 41, '{"kind": "first_ever"}', 'pending', 0, 100, 900, 90, NULL);
    """)
    monkeypatch.setattr(dbmod, "available_migrations", lambda: real)
    assert dbmod.migrate(con) == (10, LATEST)
    targets = [
        tuple(r)
        for r in con.execute("SELECT id, kind, name, level, quiet_from, config, failures FROM notify_targets")
    ]
    assert targets == [
        (3, "apprise", "Phone", "firsts", "22:00", '{"x": 1}', 2),
        (4, "push", "Pop-ups", "unusual", None, "{}", 0),
    ]
    sent = [
        tuple(r)
        for r in con.execute("SELECT id, target_id, dedupe_key, status, sent_utc_ms FROM outbox ORDER BY id")
    ]
    assert sent == [(10, 3, "news:3:41", "sent", 95), (11, 4, "news:4:41", "pending", None)]
    # The new kind is allowed, an unknown one still isn't, and removing a target still clears its outbox.
    con.execute("INSERT INTO notify_targets (kind, name, created_utc_ms) VALUES ('monitor', 'Uptime', 7)")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("INSERT INTO notify_targets (kind, name, created_utc_ms) VALUES ('pigeon', 'Post', 7)")
    con.execute("DELETE FROM notify_targets WHERE id = 3")
    assert [r[0] for r in con.execute("SELECT id FROM outbox")] == [11]
    assert con.execute("SELECT own, own_n FROM weather_hourly").fetchall() == []  # the new columns are there


def test_places_alerts_go_survive_the_upgrade_to_phones_and_email(tmp_path, monkeypatch):
    """Version 26 makes the table of targets again (for two new kinds), as version 11 did."""
    real = dbmod.available_migrations()
    con = connect(tmp_path / "wrennie.db")
    monkeypatch.setattr(dbmod, "available_migrations", lambda: real[:25])
    dbmod.migrate(con)
    con.executescript("""
        INSERT INTO notify_targets (id, kind, name, enabled, level, daily_summary, weekly_report, quiet_from, quiet_to,
          config, failures, paused_until_utc_ms, last_error, last_sent_utc_ms, created_utc_ms, failing_since_utc_ms)
        VALUES (3, 'apprise', 'From BirdNET-Pi', 0, 'reports', 1, 1, '22:00', '06:30', '{"x": 1}', 2, 9, 'no', 77, 5, 8),
               (4, 'push', 'Browsers and phones', 1, 'unusual', 0, 0, NULL, NULL, '{}', 0, NULL, NULL, NULL, 6, NULL);
        INSERT INTO outbox (id, target_id, kind, dedupe_key, payload, status, next_attempt_utc_ms, expires_utc_ms,
                            created_utc_ms, sent_with)
        VALUES (10, 3, 'news', 'news:3:41', '{}', 'sent', 100, 900, 90, 10),
               (11, 4, 'news', 'news:4:41', '{}', 'pending', 100, 900, 90, NULL);
    """)
    before = tuple(con.execute("SELECT * FROM notify_targets WHERE id = 3").fetchone())
    monkeypatch.setattr(dbmod, "available_migrations", lambda: real)
    assert dbmod.migrate(con) == (25, LATEST)
    assert tuple(con.execute("SELECT * FROM notify_targets WHERE id = 3").fetchone()) == before
    assert con.execute("SELECT name FROM notify_targets WHERE id = 4").fetchone()[0] == "Pop-ups"
    waiting = "SELECT id, target_id, status, sent_with FROM outbox ORDER BY id"
    assert [tuple(r) for r in con.execute(waiting)] == [(10, 3, "sent", 10), (11, 4, "pending", None)]
    for kind in ("phone", "email"):
        con.execute("INSERT INTO notify_targets (kind, name, created_utc_ms) VALUES (?, ?, 7)", (kind, kind))
    con.execute("DELETE FROM notify_targets WHERE id = 3")
    assert [r[0] for r in con.execute("SELECT id FROM outbox")] == [11]


def test_listening_time_accumulates_and_caps_at_an_hour(repo):
    source = repo.ensure_source("mic", "alsa")
    repo.add_listening([("2026-09-28", 6, source, 1800.0)])
    repo.add_listening([("2026-09-28", 6, source, 1500.0), ("2026-09-28", 7, source, 12.5)])
    repo.add_listening([("2026-09-28", 6, source, 900.0)])
    rows = dict(
        repo.con.execute(
            "SELECT local_hour, seconds FROM listening_hourly WHERE source_id = ?", (source,)
        ).fetchall()
    )
    assert rows == {6: 3600.0, 7: 12.5}


def test_species_standing_and_settle(repo):
    from wrennie.detect.events import settle
    from wrennie.store.queries import species_standing

    tz = zone("America/Chicago")
    source = repo.ensure_source("mic", "alsa", {})
    model = repo.ensure_model(ModelInfo("fake", "1", 48000, 3.0))
    ids = {}
    for name in ("Cardinalis cardinalis", "Setophaga palmarum", "Phasianus colchicus", "Sturnus vulgaris"):
        ids[name] = repo.ensure_species(name)

    def add(sci, day, status="confirmed", flags=()):
        ms = local_to_utc_ms(day, "07:00:00", tz)
        return repo.insert_event(
            species_id=ids[sci],
            source_id=source,
            model_id=model,
            start_ms=ms,
            end_ms=ms + 3000,
            stamp=local_stamp(ms, tz),
            max_conf=0.9,
            mean_conf=0.9,
            hits=2,
            status=status,
            flags=flags,
        )

    add("Cardinalis cardinalis", "2026-09-20")
    add("Cardinalis cardinalis", "2026-09-21")
    add("Setophaga palmarum", "2026-09-20")
    add("Setophaga palmarum", "2026-09-21", flags=("established",))  # doesn't make itself established
    pheasant = add("Phasianus colchicus", "2026-09-20")
    add("Phasianus colchicus", "2026-09-21")
    repo.record_review(pheasant, "no")
    cardinal, palm, wrong = (
        ids[k] for k in ("Cardinalis cardinalis", "Setophaga palmarum", "Phasianus colchicus")
    )
    # Two clear days make a bird known here. A no is about one recording: its day no longer counts
    # toward that, and the bird isn't doubted for it.
    assert species_standing(repo.con) == ({cardinal}, set(), set(), {cardinal, palm, wrong})
    repo.set_verdict(wrong, "not_here", user_id=None, now_ms=1)  # only its owner says a bird is never here
    standing = species_standing(repo.con)
    assert standing == ({cardinal}, {wrong}, set(), {cardinal, palm})
    assert settle("unconfirmed", (), cardinal, standing) == ("confirmed", ("established",))
    assert settle("confirmed", (), wrong, standing) == ("unconfirmed", ("doubted",))
    assert settle("unconfirmed", (), wrong, standing) == (
        "unconfirmed",
        (),
    )  # it wouldn't have counted anyway
    assert settle("unconfirmed", (), palm, standing) == ("unconfirmed", ())
    # The location filter holds a bird it doesn't expect, however clear and however well known:
    # being heard again lets no bird past (BirdNET can mishear the same sound day after day).
    held = ("out_of_range",)
    assert settle("unconfirmed", held, cardinal, standing, strong=True) == ("unconfirmed", held)
    for date in ("2026-09-22", "2026-09-23", "2026-09-24"):
        add("Cardinalis cardinalis", date, status="unconfirmed", flags=held)
    standing = species_standing(repo.con)
    assert standing.established == {cardinal} and standing.allowed == set()
    assert settle("unconfirmed", held, cardinal, standing, strong=True) == ("unconfirmed", held)
    assert settle("unconfirmed", held, cardinal, standing) == ("unconfirmed", held)
    # One that is only possible here counts once its bird is on the list, and waits for a yes before.
    possible, new = ("less_likely",), max(ids.values()) + 1
    assert settle("unconfirmed", possible, palm, standing, strong=True) == ("confirmed", possible)
    assert settle("unconfirmed", possible, new, standing, strong=True) == ("unconfirmed", possible)
    # And what the filter holds doesn't make a bird known here: only what counted does.
    for date in ("2026-09-22", "2026-09-23"):
        add("Sturnus vulgaris", date, status="unconfirmed", flags=held)
    assert species_standing(repo.con).established == {cardinal}
    # Its owner's yes does it. The location model knowing no season for the bird here, it holds all year.
    repo.record_review(add("Setophaga palmarum", "2026-09-24", status="unconfirmed", flags=held), "yes")
    standing = species_standing(repo.con)
    assert palm in standing.allowed and palm in standing.established
    assert settle("unconfirmed", held, palm, standing, strong=True) == ("confirmed", held)
    assert palm in species_standing(repo.con, today=dt.date(2026, 12, 15)).allowed
    # A bird the model expects in part of the year has a season, and so has the yes: it reaches a
    # month either side of its day, every year. A yes in September says nothing of December.
    repo.replace_expected([(20, "Setophaga palmarum", "Palm Warbler", 0.6)])

    def past(day: dt.date) -> bool:
        return palm in species_standing(repo.con, today=day).allowed

    assert past(dt.date(2026, 9, 24)) and past(dt.date(2026, 10, 20)) and past(dt.date(2026, 8, 28))
    assert not past(dt.date(2026, 12, 15)) and not past(dt.date(2026, 6, 1))
    assert past(dt.date(2027, 9, 10)) and not past(dt.date(2027, 12, 15))
    assert (
        palm in species_standing(repo.con, today=dt.date(2026, 12, 15)).established
    )  # (known here it stays)
    # The same for the owner's word on the whole bird: it is dated too.
    wren = repo.ensure_species("Troglodytes aedon", "House Wren")
    repo.replace_expected(
        [(20, "Setophaga palmarum", "Palm Warbler", 0.6), (20, "Troglodytes aedon", "House Wren", 0.9)]
    )
    repo.set_verdict(wren, "here", user_id=None, now_ms=local_to_utc_ms("2026-06-10", "12:00:00", tz))
    assert wren in species_standing(repo.con, today=dt.date(2026, 6, 30)).allowed
    assert wren not in species_standing(repo.con, today=dt.date(2026, 12, 15)).allowed
    # What resettling does follows each detection's own day: of two that the filter held, the one
    # near the yes counts, and the one in December waits.
    near, far = (
        add("Setophaga palmarum", date, status="unconfirmed", flags=held)
        for date in ("2026-10-01", "2026-12-14")
    )
    assert repo.resettle(palm)["established"] == 1
    status = dict(repo.con.execute("SELECT id, status FROM events WHERE id IN (?, ?)", (near, far)))
    assert status == {near: "confirmed", far: "unconfirmed"}


def test_the_pool_lends_connections_out_of_any_transaction(tmp_path):
    path = tmp_path / "pool.db"
    migrate(connect(path))
    pool = dbmod.ConnectionPool(path, size=2)
    with pool.connection() as a:
        a.execute("BEGIN")
        a.execute("INSERT INTO meta (key, value) VALUES ('left', 'open')")
    with pool.connection() as b:
        assert b is a and not b.in_transaction  # the same connection, its unfinished write undone
        assert b.execute("SELECT count(*) FROM meta WHERE key = 'left'").fetchone()[0] == 0
        with pool.connection() as c:
            assert c is not b
    pool.close()
    with pool.connection() as d:  # still works after closing, without keeping anything
        assert d.execute("SELECT 1").fetchone()[0] == 1
    assert pool._idle == []


def test_the_schema_has_the_job_and_snapshot_tables(tmp_path):
    con = connect(tmp_path / "s.db")
    migrate(con)
    names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'index')")}
    assert {
        "job_state",
        "insights_snapshots",
        "hourly_species_species",
        "events_species_conf",
        "events_faint",
    } <= names
    con.close()


def test_the_owners_word_on_a_whole_bird(repo):
    from wrennie.store.queries import species_standing

    wren = "Thryothorus ludovicianus"
    strong = _event(
        repo, sci=wren, when=("2026-09-20", "07:00:00"), conf=0.95
    )  # one clear day: not established
    lone = _event(repo, sci=wren, when=("2026-09-21", "07:00:00"), status="unconfirmed", conf=0.8)
    faint = _event(repo, sci=wren, when=("2026-09-22", "07:00:00"), status="unconfirmed", conf=0.5)
    sid = repo.con.execute("SELECT species_id FROM events WHERE id = ?", (strong,)).fetchone()[0]

    def event(event_id):
        return tuple(
            repo.con.execute("SELECT status, flags FROM events WHERE id = ?", (event_id,)).fetchone()
        )

    assert species_standing(repo.con, sid) == (set(), set(), set(), {sid})
    # Here: one clear detection is enough, but a faint one still isn't.
    assert repo.set_verdict(sid, "here", user_id=None, now_ms=1)["established"] == 1
    assert event(lone) == ("confirmed", "established") and event(faint)[0] == "unconfirmed"
    assert set(_daily(repo, "2026-09-21")) == {sid}
    # Not here: even the clear one waits.
    assert repo.set_verdict(sid, "not_here", user_id=None, now_ms=2)["doubted"] == 2
    assert event(strong) == ("unconfirmed", "doubted") and _daily(repo, "2026-09-20") == {}
    # Not sure: the recordings decide again. One clear day doesn't establish it, so the lone one waits.
    out = repo.set_verdict(sid, "unsure", user_id=None, now_ms=3)
    assert (out["restored"], out["withdrawn"]) == (2, 1)
    assert event(strong) == ("confirmed", "") and event(lone) == ("unconfirmed", "")
    assert species_standing(repo.con, sid) == (set(), set(), set(), {sid})
    # An answer about one recording still stands under "not here".
    repo.record_review(strong, "yes")
    repo.set_verdict(sid, "not_here", user_id=None, now_ms=4)
    assert event(strong)[0] == "verified" and species_standing(repo.con, sid) == (set(), {sid}, set(), set())
    # A yes given after that says the bird is here after all: the newer word stands.
    repo.record_review(lone, "yes")
    assert species_standing(repo.con, sid) == ({sid}, set(), {sid}, {sid})
    with pytest.raises(ValueError):
        repo.set_verdict(sid, "maybe", user_id=None, now_ms=5)


def test_a_verdict_counts_for_a_bird_not_heard_yet(repo):
    from wrennie.store.queries import species_standing

    owl = repo.ensure_species("Strix varia", "Barred Owl")
    repo.set_verdict(owl, "here", user_id=None, now_ms=1)
    assert species_standing(repo.con) == ({owl}, set(), {owl}, {owl})
    repo.set_verdict(owl, "not_here", user_id=None, now_ms=2)
    assert species_standing(repo.con) == (set(), {owl}, set(), set())


def test_a_change_of_language_renames_birds_heard_before(repo):
    from wrennie.insights.snapshots import data_version
    from wrennie.store.repo import INSIGHTS_BASIS

    cardinal = repo.ensure_species("Cardinalis cardinalis", "Northern Cardinal")
    repo.ensure_species("Strix varia", "Barred Owl")
    before = data_version(repo.con)
    german = {"Cardinalis cardinalis": "Rotkardinal", "Parus major": "Kohlmeise"}  # no owl in this list
    assert repo.rename_species(german) == 1
    names = dict(repo.con.execute("SELECT sci_name, common_name FROM species"))
    assert names == {"Cardinalis cardinalis": "Rotkardinal", "Strix varia": "Barred Owl"}
    assert repo.ensure_species("Cardinalis cardinalis", "Northern Cardinal") == cardinal  # the same bird
    # Insights are worked out again, since they name birds; a second, empty pass changes nothing.
    assert repo.get_meta(INSIGHTS_BASIS) == "1" and data_version(repo.con) != before
    assert repo.rename_species(german) == 0 and repo.get_meta(INSIGHTS_BASIS) == "1"


def test_changing_which_birds_count_is_noticed(repo):
    from wrennie.store.repo import RULES_VERSION

    wren = repo.ensure_species("Thryothorus ludovicianus", "Carolina Wren")
    assert repo.get_meta(RULES_VERSION) is None
    repo.set_pref(wren, favorite=1)
    assert repo.get_meta(RULES_VERSION) is None  # a favourite isn't a rule
    repo.set_pref(wren, rule="never")
    repo.set_pref(wren, rule="auto")
    assert repo.get_meta(RULES_VERSION) == "2"


def test_detections_held_back_by_an_earlier_versions_rules_are_settled_afresh_once(repo):
    from wrennie.store.repo import STANDING_RULES, STANDING_RULES_NOW

    pheasant = "Phasianus colchicus"
    wrong = _event(repo, sci=pheasant, when=("2026-09-20", "07:00:00"))
    others = [_event(repo, sci=pheasant, when=(f"2026-09-{d}", "07:00:00")) for d in (21, 22)]
    repo.record_review(wrong, "no")
    # As an earlier version left them: a no to a bird nobody had confirmed held back all of it.
    repo.con.execute(
        "UPDATE events SET auto_status = 'unconfirmed', status = 'unconfirmed', flags = 'doubted' "
        f"WHERE id IN ({','.join('?' * len(others))})",
        others,
    )
    repo.rebuild_rollups()
    assert _daily(repo, "2026-09-21") == {} and repo.get_meta(STANDING_RULES) is None

    assert repo.reapply_standing() == 1  # one bird had something held back
    rows = [tuple(r) for r in repo.con.execute("SELECT status, flags FROM events ORDER BY id")]
    assert rows == [("rejected", ""), ("confirmed", ""), ("confirmed", "")]
    assert len(_daily(repo, "2026-09-21")) == 1 and repo.get_meta(STANDING_RULES) == STANDING_RULES_NOW
    assert repo.reapply_standing() == 0  # done once: never again
