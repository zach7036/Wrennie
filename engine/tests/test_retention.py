"""Tidying old recordings: recent ones stay, the best of each bird each month stay, protected ones
always stay, detections always stay, and nothing happens until it's turned on. A limit per bird, and
what happens when the disk is nearly full (stop keeping new recordings, or make room), are separate
choices."""

from __future__ import annotations

from collections import namedtuple

import pytest

from tests.test_notify import NOW, Station, at
from wrennie import retention

GB = 1024**3


@pytest.fixture
def station(tmp_path) -> Station:
    s = Station(tmp_path)
    s.data.clips.mkdir(parents=True, exist_ok=True)
    s.clip_ids = {}
    # Five June cardinals (long past 90 days), with different scores; one a person confirmed.
    for day, conf, status in [(1, 0.71, "confirmed"), (8, 0.95, "confirmed"), (15, 0.80, "verified"),
                              (22, 0.90, "confirmed"), (29, 0.75, "confirmed")]:  # fmt: skip
        s.clip_ids[f"jun{day}"] = _clip(
            s, "Cardinalis cardinalis", "Northern Cardinal", f"2026-06-{day:02d}", conf, status
        )
    s.clip_ids["pinned"] = _clip(
        s, "Cardinalis cardinalis", "Northern Cardinal", "2026-06-05", 0.6, pinned=True
    )
    s.clip_ids["noted"] = _clip(s, "Cardinalis cardinalis", "Northern Cardinal", "2026-06-06", 0.6, note=True)
    s.clip_ids["birdnetpi"] = _clip(
        s, "Cardinalis cardinalis", "Northern Cardinal", "2026-06-07", 0.6, external=True
    )
    s.clip_ids["recent"] = _clip(s, "Cardinalis cardinalis", "Northern Cardinal", "2026-09-01", 0.5)
    return s


def _clip(
    s: Station, sci, common, date, conf, status="confirmed", *, pinned=False, note=False, external=False
) -> int:
    event = s.heard(sci, common, at(date, "07:00"), status=status, conf=conf, origin="import")
    name = f"{event}.opus"
    (s.data.clips / name).write_bytes(b"x" * 20_000)
    clip = s.repo.add_clip(
        event,
        name,
        codec="opus",
        sample_rate=48000,
        duration_ms=6000,
        size_bytes=20_000,
        pinned=pinned,
        external=external,
    )
    if note:
        s.con.execute(
            "INSERT INTO notes (species_id, event_id, body, local_date, created_utc_ms) "
            "VALUES ((SELECT species_id FROM events WHERE id = ?), ?, 'lovely', ?, 0)",
            (event, event, date),
        )
    return clip


def _turn_on(s: Station, **storage) -> None:
    settings = s.data.load()
    settings.storage.tidy = True
    for k, v in storage.items():
        setattr(settings.storage, k, v)
    s.data.save(settings)


def remaining(s: Station) -> set[str]:
    left = {r[0] for r in s.con.execute("SELECT id FROM clips")}
    return {name for name, cid in s.clip_ids.items() if cid in left}


def test_it_does_nothing_until_turned_on(station):
    s = station
    preview = retention.plan(s.con, s.data, s.data.load(), NOW)
    assert not preview["enabled"] and preview["remove_count"] == 2 and preview["remove_bytes"] == 40_000
    assert retention.tidy(s.data, now_ms=NOW) == "tidying old recordings is off"
    assert len(remaining(s)) == len(s.clip_ids)


def test_the_best_of_each_month_and_everything_protected_stay(station):
    s = station
    _turn_on(s)
    events_before = s.con.execute("SELECT count(*) FROM events").fetchone()[0]
    note = retention.tidy(s.data, now_ms=NOW)
    assert note.startswith("removed 2 old recordings")
    # the verified one, and the two clearest; plus everything protected and everything recent
    assert remaining(s) == {"jun8", "jun15", "jun22", "pinned", "noted", "birdnetpi", "recent"}
    assert s.con.execute("SELECT count(*) FROM events").fetchone()[0] == events_before  # detections stay
    files = {p.name for p in s.data.clips.iterdir()}
    assert len(files) == 7
    assert retention.tidy(s.data, now_ms=NOW) == "nothing to tidy"


def _disk(monkeypatch, free: float) -> None:
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(
        retention.shutil, "disk_usage", lambda _p: usage(10 * GB, int(10 * GB - free), int(free))
    )


def test_a_nearly_full_disk_removes_nothing_unless_asked_to(station, monkeypatch):
    s = station
    _turn_on(s, min_free_gb=2.0)  # when full: stop keeping new recordings (the default)
    _disk(monkeypatch, GB)
    what = retention.plan(s.con, s.data, s.data.load(), NOW)
    assert what["low"] and what["short"] and what["parts"]["room"]["count"] == 0
    retention.tidy(s.data, now_ms=NOW)  # tidying as usual, and no harder
    assert remaining(s) == {"jun8", "jun15", "jun22", "pinned", "noted", "birdnetpi", "recent"}
    assert retention.watch(s.data, now_ms=NOW).startswith(
        "only 1.0 GB free: new recordings aren't being kept"
    )
    assert len(remaining(s)) == 7


def test_short_of_space_it_thins_harder(station, monkeypatch):
    s = station
    for day, conf in [(1, 0.65), (2, 0.66), (3, 0.67), (4, 0.68)]:  # four May cardinals, none of its best
        s.clip_ids[f"may{day}"] = _clip(
            s, "Cardinalis cardinalis", "Northern Cardinal", f"2026-05-{day:02d}", conf
        )
    _turn_on(s, min_free_gb=2.0, when_full="thin")
    _disk(monkeypatch, GB)
    what = retention.plan(s.con, s.data, s.data.load(), NOW)
    assert what["short"]  # 1 GB free of the 2 asked for, even after thinning
    assert {k: v["count"] for k, v in what["parts"].items()} == {"old": 3, "limit": 0, "room": 2}
    note = retention.tidy(s.data, now_ms=NOW)
    assert note.startswith("removed 5 recordings") and "3 old, 2 to make room" in note
    # May is down to its one best. June keeps three: they are the cardinal's three best of all
    # time, and those stay however short of room the disk is.
    assert remaining(s) == {"may4", "jun8", "jun15", "jun22", "pinned", "noted", "birdnetpi", "recent"}


def test_each_birds_three_best_of_all_time_always_stay(station, monkeypatch):
    """The three its page plays (its clearest that count). The best by score isn't always the best
    to listen to, so the runner-up and the third stay with it: through tidying set to keep one a
    month, and through making room. Only a limit per bird, its owner's own word, keeps fewer."""
    s = station
    best = retention.always_kept(s.con)
    events = {name: s.con.execute("SELECT event_id FROM clips WHERE id = ?", (cid,)).fetchone()[0]
              for name, cid in s.clip_ids.items()}  # fmt: skip
    assert best == {events["jun8"], events["jun22"], events["jun15"]}  # 0.95, 0.90, 0.80
    _turn_on(s, keep_best=1, min_free_gb=2.0, when_full="thin")
    _disk(monkeypatch, GB)
    retention.tidy(s.data, now_ms=NOW)
    assert remaining(s) == {"jun8", "jun15", "jun22", "pinned", "noted", "birdnetpi", "recent"}
    # A detection that no longer counts gives its place to the next clearest.
    s.con.execute("UPDATE events SET status = 'rejected' WHERE id = ?", (events["jun8"],))
    now = retention.always_kept(s.con)
    assert len(now) == 3 and {events["jun22"], events["jun15"]} < now and events["jun8"] not in now
    # A limit of two for each bird is two: the pinned and the noted one, which always stay.
    settings = s.data.load()
    settings.storage.max_per_bird = 2
    s.data.save(settings)
    retention.tidy(s.data, now_ms=NOW)
    assert remaining(s) == {"pinned", "noted", "birdnetpi"}


def test_making_room_works_without_tidying_and_stops_when_there_is_room(station, monkeypatch):
    s = station
    settings = s.data.load()
    settings.storage.when_full = "thin"  # tidying itself stays off
    settings.storage.keep_best = 1
    s.data.save(settings)
    for n in range(6):  # six September wrens: recent, so tidying alone would never touch them
        s.clip_ids[f"wren{n}"] = _clip(
            s, "Thryothorus ludovicianus", "Carolina Wren", f"2026-09-{10 + n:02d}", 0.7 + n / 100
        )
    _disk(monkeypatch, 5 * GB)
    assert retention.watch(s.data, now_ms=NOW) == "5.0 GB free"  # plenty: nothing to do
    assert len(remaining(s)) == len(s.clip_ids)
    # Just short: old recordings go first (a month's best one stays, and a bird's three best of all time).
    _disk(monkeypatch, 2 * GB - 70_000 + 2 * GB // 4)
    plan = retention.plan(s.con, s.data, s.data.load(), NOW)
    assert not plan["low"]  # 2.5 GB free of the 2 asked for: nothing to make room for
    _disk(monkeypatch, 2 * GB - 10_000)
    note = retention.watch(s.data, now_ms=NOW)
    assert note.startswith("only 2.0 GB free: removed") and "to make room" in note
    left = remaining(s)
    assert {"jun8", "jun15", "jun22", "pinned", "noted", "birdnetpi", "recent"} <= left and "jun1" not in left
    # The recent wrens are thinned too, to the best one this month, as far as that was needed.
    assert "wren5" in left and "wren0" not in left
    assert s.con.execute("SELECT count(*) FROM events").fetchone()[0] == len(s.clip_ids)  # detections stay


def test_a_limit_for_each_bird_keeps_its_best(station):
    s = station
    settings = s.data.load()
    settings.storage.max_per_bird = 4  # tidying itself is off: the limit is its own choice
    s.data.save(settings)
    what = retention.plan(s.con, s.data, s.data.load(), NOW)
    # Eight of Wrennie's own cardinal recordings; the pinned and the noted one stay and count, so the
    # best two of the other six stay with them: the one a person confirmed, then the clearest.
    assert what["parts"]["limit"]["count"] == 4 and not what["enabled"]
    note = retention.tidy(s.data, now_ms=NOW)
    assert note.startswith("removed 4 recordings") and "4 over the limit per bird" in note
    assert remaining(s) == {"jun8", "jun15", "pinned", "noted", "birdnetpi"}
    assert retention.tidy(s.data, now_ms=NOW) == "nothing to tidy"


def test_tidying_in_the_app(station):
    from tests.conftest import signed_in
    from wrennie.api import create_app

    s = station
    app = create_app(s.data, clock=lambda: NOW)
    admin, member = signed_in(app, s.data), signed_in(app, s.data, "member")
    assert member.get("/api/v2/storage/tidy").status_code == 403
    preview = admin.get("/api/v2/storage/tidy").json()
    assert preview["remove_count"] == 2 and not {"clip_ids", "ids", "sizes"} & set(preview)
    assert preview["parts"]["old"] == {"count": 2, "bytes": 40_000} and preview["when_full"] == "stop"
    assert admin.post("/api/v2/storage/tidy").json()["message"].startswith("removed 2")


def test_what_changed_while_it_was_worked_out_stays(station, monkeypatch):
    """Working out what may go takes a while on a long history. A recording pinned, or written about, in
    that time stays; and so does a new bird's that has the number of one that was deleted."""
    s = station
    _turn_on(s, keep_best=1)
    for day in (9, 10, 11):
        s.clip_ids[f"jun{day}"] = _clip(
            s, "Cardinalis cardinalis", "Northern Cardinal", f"2026-06-{day:02d}", 0.5
        )
    plan = retention.plan

    def and_then(con, *args, **how):
        what = plan(con, *args, **how)
        chosen = set(what["ids"]["old"])
        s.con.execute("UPDATE clips SET pinned = 1 WHERE id = ?", (s.clip_ids["jun1"],))
        s.con.execute(
            "INSERT INTO notes (species_id, event_id, body, local_date, created_utc_ms) SELECT species_id, id, 'hm', "
            "local_date, 0 FROM events WHERE id = (SELECT event_id FROM clips WHERE id = ?)",
            (s.clip_ids["jun9"],),
        )
        s.con.execute("DELETE FROM clips WHERE id = ?", (s.clip_ids["jun29"],))
        fresh = _clip(s, "Cyanocitta cristata", "Blue Jay", "2026-09-28", 0.9)
        s.con.execute("UPDATE clips SET id = ? WHERE id = ?", (s.clip_ids["jun29"], fresh))
        assert {s.clip_ids[n] for n in ("jun1", "jun9", "jun29")} <= chosen
        return what

    monkeypatch.setattr(retention, "plan", and_then)
    before = remaining(s)
    note = retention.tidy(s.data, now_ms=NOW)
    gone = before - remaining(s)
    assert {"jun10", "jun11"} <= gone and not gone & {"jun1", "jun9", "jun29"}
    assert note == f"removed {len(gone)} old recordings (0 MB)"
    for (path,) in s.con.execute("SELECT path FROM clips WHERE external = 0"):
        assert (s.data.clips / path).is_file()
