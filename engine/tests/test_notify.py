"""Alerts: what counts as news, queuing each alert once, sending them kindly (together, never in
quiet hours, a limited number an hour, tried again, paused when a target keeps failing), and each
channel's details. Every channel talks to a stand-in; nothing leaves the machine."""

from __future__ import annotations

import io
import json
import smtplib
import urllib.error
import urllib.parse

import numpy as np
import pytest
import soundfile as sf

from tests.conftest import signed_in
from wrennie import fmt
from wrennie.api import create_app
from wrennie.config import SecretStore
from wrennie.models.base import ModelInfo
from wrennie.notify import channels, compose, delivery
from wrennie.notify.channels import ChannelError
from wrennie.notify.news import arrival, away_since, classify, wanted
from wrennie.notify.targets import TargetRejected, Targets
from wrennie.settings import Appearance, DataDir, Location, Settings
from wrennie.store import Repository, connect, migrate
from wrennie.timeutil import local_stamp, local_to_utc_ms, zone

TZ = zone("America/Chicago")
TODAY = "2026-09-28"  # a Monday


def at(date: str, hhmm: str) -> int:
    return local_to_utc_ms(date, hhmm + ":00", TZ)


NOW = at(TODAY, "08:41")


def day(offset: int) -> str:
    import datetime as dt

    return (dt.date.fromisoformat(TODAY) + dt.timedelta(days=offset)).isoformat()


class Station:
    def __init__(self, tmp_path) -> None:
        self.data = DataDir(tmp_path / "oak")
        self.data.save(
            Settings(
                station_name="Oak Hill",
                location=Location(latitude=38.6271, longitude=-90.1994, timezone="America/Chicago"),
            )
        )
        self.con = connect(self.data.db_path)
        migrate(self.con)
        self.repo = Repository(self.con)
        self.source = self.repo.ensure_source("Yard", "alsa")
        self.model = self.repo.ensure_model(ModelInfo("test", "1", 48000, 3.0))

    def heard(
        self, sci, common, ms, *, origin="live", status="confirmed", conf=0.93, hits=2, flags=""
    ) -> int:
        sid = self.repo.ensure_species(sci, common)
        if status == "verified":  # as a review leaves it: counted by the station, then confirmed by a person
            event = self.heard(sci, common, ms, origin=origin, status="confirmed", conf=conf)
            self.con.execute("UPDATE events SET status = 'verified' WHERE id = ?", (event,))
            return event
        return self.repo.insert_event(
            species_id=sid,
            source_id=self.source,
            model_id=self.model,
            start_ms=ms,
            end_ms=ms + 3000,
            stamp=local_stamp(ms, TZ),
            max_conf=conf,
            mean_conf=conf,
            hits=hits,
            status=status,
            flags=flags,
            origin=origin,
        )

    def targets(self) -> Targets:
        return Targets(self.con, SecretStore(self.data.root))


@pytest.fixture
def station(tmp_path) -> Station:
    s = Station(tmp_path)
    for d in range(-60, 0):  # a cardinal every day: two months of station days
        s.heard("Cardinalis cardinalis", "Northern Cardinal", at(day(d), "07:00"), origin="import")
    s.heard("Strix varia", "Barred Owl", at(day(-40), "02:00"), origin="import")  # rarely
    s.heard("Strix varia", "Barred Owl", at(day(-5), "02:00"), origin="import")
    for d in range(-26, -19):  # a wren for a week, then away 20 days
        s.heard("Thryothorus ludovicianus", "Carolina Wren", at(day(d), "07:30"), origin="import")
    s.heard("Turdus migratorius", "American Robin", at("2025-12-20", "08:00"), origin="import")  # last year
    return s


def test_a_first_song_of_the_year_is_not_news_of_its_own():
    import datetime as dt

    new_year = dt.date(2027, 1, 1)
    # Each January nearly every bird sings its first of the year: that alone says nothing.
    assert arrival("2026-12-31", new_year) == (None, 1)
    assert arrival("2026-12-20", new_year) == (None, 12)
    # A bird that has been away is back, in January as in any month and whichever year it left in.
    assert arrival("2026-12-10", new_year) == ("back", 22)
    assert arrival("2026-10-02", dt.date(2027, 4, 20)) == ("back", 200)
    assert arrival(None, new_year) == ("first_ever", None)


def test_a_bird_isnt_back_when_it_was_the_station_that_was_away(station):
    """Two weeks without power: every bird would be back from them. A bird that was away longer than
    the station listened for is."""
    import datetime as dt

    s = station
    today = dt.date.fromisoformat(TODAY)
    # (It listened every day so far: fourteen days are fourteen days.)
    assert away_since(s.con, today, 14) == day(-13)
    s.con.execute("DELETE FROM daily_species WHERE local_date > ?", (day(-15),))
    assert away_since(s.con, today, 14) == day(-27)
    cardinal = classify(s.con, s.heard("Cardinalis cardinalis", "Northern Cardinal", at(TODAY, "06:40")))
    assert (cardinal.kind, cardinal.days_away) == ("first_of_day", 15)
    # The wren left five days before the station did: too few to say it was the wren that was away.
    wren = classify(s.con, s.heard("Thryothorus ludovicianus", "Carolina Wren", at(TODAY, "06:30")))
    assert (wren.kind, wren.days_away) == ("first_of_day", 20)
    # One that had gone long before is.
    assert arrival(day(-28), today, 14, away_since(s.con, today, 14)) == ("back", 28)
    # Where Wrennie kept count of its listening, that says it: a day of ten minutes isn't one, and a
    # day it listened through and heard nothing is.
    for d in range(-14, 0):
        for hour in range(24):
            s.con.execute(
                "INSERT INTO listening_hourly VALUES (?, ?, ?, ?)",
                (day(d), hour, s.source, 600 if d < -7 and hour == 5 else 3600 if d >= -7 else 0),
            )
    assert away_since(s.con, today, 14) == day(-20)
    # A station that hasn't listened that long has no bird to welcome back.
    s.con.execute("DELETE FROM daily_species")
    assert away_since(s.con, today, 14) == ""


def test_what_counts_as_news(station):
    s = station
    kinds = {
        "warbler": classify(s.con, s.heard("Setophaga petechia", "Yellow Warbler", at(TODAY, "06:10"))).kind,
        "robin": classify(s.con, s.heard("Turdus migratorius", "American Robin", at(TODAY, "06:20"))).kind,
        "wren": classify(
            s.con, s.heard("Thryothorus ludovicianus", "Carolina Wren", at(TODAY, "06:30"))
        ).kind,
        "owl": classify(s.con, s.heard("Strix varia", "Barred Owl", at(TODAY, "05:00"))).kind,
        "cardinal": classify(
            s.con, s.heard("Cardinalis cardinalis", "Northern Cardinal", at(TODAY, "06:40"))
        ).kind,
        "again": classify(
            s.con, s.heard("Cardinalis cardinalis", "Northern Cardinal", at(TODAY, "06:50"))
        ).kind,
    }
    assert kinds == {
        "warbler": "first_ever",
        # Heard once before, last year: back, and rare here, which says more (and is what the
        # Today page says of it).
        "robin": "rare",
        "wren": "back",  # a week of it, then twenty days away
        "owl": "rare",
        "cardinal": "first_of_day",
        "again": "repeat",
    }
    faint = s.heard("Setophaga petechia", "Yellow Warbler", at(TODAY, "07:00"), status="unconfirmed")
    assert classify(s.con, faint) is None  # only counted birds are news


def test_who_hears_about_what():
    from wrennie.notify.news import News

    def news(kind, first=True):
        return News(kind, 1, 1, "x", "X", 0, TODAY, 0.9, None, first)

    assert wanted("unusual", "unusual", news("first_ever"))
    assert not wanted("unusual", "unusual", news("first_of_day"))
    assert wanted("firsts", "unusual", news("first_of_day")) and not wanted(
        "firsts", "unusual", news("repeat", False)
    )
    assert wanted("everything", "unusual", news("repeat", False))
    assert wanted("unusual", "every", news("repeat", False))  # the bird's own setting asks for every visit
    assert wanted("unusual", "first_of_day", news("first_of_day"))
    assert not wanted("everything", "never", news("first_ever"))  # a bird set to "never" never alerts


def test_alerts_are_queued_once_and_only_for_live_birds(station):
    s = station
    t = s.targets()
    unusual = t.add("webhook", "Phone", now_ms=NOW, secret={"url": "https://hooks.example/a"})
    firsts = t.add("webhook", "Firsts", now_ms=NOW, level="firsts", secret={"url": "https://hooks.example/b"})
    everything = t.add(
        "webhook", "All", now_ms=NOW, level="everything", secret={"url": "https://hooks.example/c"}
    )
    targets = t.all()
    location = s.data.load().location
    assert delivery.follow(s.con, targets, NOW, TZ, location) == 0  # the first time: history never alerts

    s.heard("Setophaga petechia", "Yellow Warbler", at(TODAY, "06:10"))
    s.heard("Cardinalis cardinalis", "Northern Cardinal", at(TODAY, "06:40"))
    s.heard("Cardinalis cardinalis", "Northern Cardinal", at(TODAY, "06:50"))  # within 30 minutes
    s.heard("Cardinalis cardinalis", "Northern Cardinal", at(TODAY, "07:30"))
    s.heard("Setophaga ruticilla", "American Redstart", at(TODAY, "07:40"), origin="import")  # history: never
    delivery.follow(s.con, targets, NOW, TZ, location)
    delivery.follow(s.con, targets, NOW, TZ, location)  # again: nothing twice

    def queued(target_id):
        return [
            (r[0], r[1])
            for r in s.con.execute(
                "SELECT json_extract(payload, '$.common_name'), json_extract(payload, '$.kind') FROM outbox "
                "WHERE target_id = ? ORDER BY id",
                (target_id,),
            )
        ]

    assert queued(unusual) == [("Yellow Warbler", "first_ever")]
    assert queued(firsts) == [("Yellow Warbler", "first_ever"), ("Northern Cardinal", "first_of_day")]
    assert queued(everything) == [
        ("Yellow Warbler", "first_ever"),
        ("Northern Cardinal", "first_of_day"),
        ("Northern Cardinal", "repeat"),  # 07:30: more than 30 minutes after 06:40
    ]


def test_a_bird_after_one_deleted_for_good_is_told_of_all_the_same(station):
    """Alerts go by the number of the last detection they looked at, and SQLite gives the number of a
    row that is gone to the next one: the birds after a clearing out would have come in silence."""
    s = station
    s.targets().add("webhook", "Kitchen", now_ms=NOW, level="everything", secret={"url": "https://x.example"})

    def follow() -> int:
        return delivery.follow(s.con, s.targets().all(), NOW, TZ, s.data.load().location)

    follow()
    old = [s.heard(f"Avis {n}", f"Bird {n}", at(TODAY, f"05:0{n}")) for n in range(3)]
    assert follow() == 3
    s.repo.move_to_deleted(old, user_id=None, now_ms=NOW)
    s.repo.purge_deleted(event_ids=old)
    new = [s.heard(f"Avis {n}", f"Bird {n}", at(TODAY, f"05:4{n}")) for n in (4, 5, 6)]
    assert min(new) > max(old) and follow() == 3
    # Nor after a second clearing out, of everything that waits in Recently deleted.
    s.repo.move_to_deleted(new, user_id=None, now_ms=NOW)
    s.repo.purge_deleted(before_ms=NOW + 1)
    assert s.heard("Avis 7", "Bird 7", at(TODAY, "05:57")) > max(new) and follow() == 1


def test_alerts_that_got_further_than_the_detections_come_again(station):
    """A station that an earlier version gave the same numbers out twice: its alerts had got further than
    any detection it has. The birds after a start with this version are told of."""
    from wrennie.runtime import open_store

    s = station
    s.targets().add("webhook", "Kitchen", now_ms=NOW, level="everything", secret={"url": "https://x.example"})
    told = s.heard("Avis 1", "Bird 1", at(TODAY, "05:01")) + 32
    s.repo.set_meta("notify.cursor", str(told))
    con, _ = open_store(s.data, starting=True)
    con.close()
    assert s.heard("Avis 2", "Bird 2", at(TODAY, "05:02")) == told + 1
    assert delivery.follow(s.con, s.targets().all(), NOW, TZ, s.data.load().location) == 1


def test_a_bird_set_to_never_stays_quiet(station):
    s = station
    t = s.targets()
    t.add("webhook", "Phone", now_ms=NOW, secret={"url": "https://hooks.example/a"})
    location = s.data.load().location
    delivery.follow(s.con, t.all(), NOW, TZ, location)
    warbler = s.repo.ensure_species("Setophaga petechia", "Yellow Warbler")
    s.con.execute(
        "INSERT INTO species_prefs (species_id, alerts, updated_utc_ms) VALUES (?, 'never', 0)", (warbler,)
    )
    s.heard("Setophaga petechia", "Yellow Warbler", at(TODAY, "06:10"))
    assert delivery.follow(s.con, t.all(), NOW, TZ, location) == 0


class Recorder:
    def __init__(self, fail: int = 0) -> None:
        self.sent: list[tuple[str, str, object]] = []
        self.fail = fail

    def __call__(self, target, kind, payload, outbox_id) -> None:
        if self.fail:
            self.fail -= 1
            raise ChannelError("The webhook didn't answer in time.")
        self.sent.append((target.name, kind, payload))


def _queue_two(s: Station, **target_options) -> int:
    t = s.targets()
    target = t.add(
        "webhook", "Phone", now_ms=NOW, secret={"url": "https://hooks.example/a"}, **target_options
    )
    delivery.follow(s.con, t.all(), NOW, TZ, s.data.load().location)
    s.heard("Setophaga petechia", "Yellow Warbler", at(TODAY, "06:10"))
    s.heard("Strix varia", "Barred Owl", at(TODAY, "06:12"))
    delivery.follow(s.con, t.all(), NOW, TZ, s.data.load().location)
    return target


def test_a_burst_goes_as_one_message(station):
    s = station
    _queue_two(s)
    send = Recorder()
    counts = delivery.deliver(s.con, s.targets().all(), NOW, TZ, send)
    assert counts["sent"] == 2 and len(send.sent) == 1
    name, kind, items = send.sent[0]
    message = compose.news_message(items, "Oak Hill", TZ)
    assert message["title"] == "Yellow Warbler is new here, and 1 more"
    assert "A rare visitor: Barred Owl" in message["body"]
    assert delivery.deliver(s.con, s.targets().all(), NOW + 1000, TZ, send)["sent"] == 0  # nothing twice


def test_quiet_hours_hold_alerts_until_morning(station):
    s = station
    _queue_two(s, quiet_from="22:00", quiet_to="06:30")
    send = Recorder()
    late = at(TODAY, "23:15")
    assert delivery.deliver(s.con, s.targets().all(), late, TZ, send)["waiting"] == 2 and not send.sent
    assert not delivery.deliver(s.con, s.targets().all(), at(day(1), "06:00"), TZ, send)["sent"]
    assert delivery.deliver(s.con, s.targets().all(), at(day(1), "06:31"), TZ, send)["sent"] == 2


def test_failures_back_off_then_pause_the_target(station):
    s = station
    target_id = _queue_two(s)
    send = Recorder(fail=100)
    now = NOW
    delivery.deliver(s.con, s.targets().all(), now, TZ, send)
    attempts, next_ms, error = s.con.execute(
        "SELECT max(attempts), min(next_attempt_utc_ms), max(last_error) FROM outbox WHERE target_id = ?",
        (target_id,),
    ).fetchone()
    assert attempts == 1 and next_ms == now + 30_000 and "in time" in error
    now += 60_000
    delivery.deliver(s.con, s.targets().all(), now, TZ, send)
    assert (
        s.con.execute("SELECT min(next_attempt_utc_ms) FROM outbox").fetchone()[0] == now + 120_000
    )  # longer
    # a target that has failed for an hour is paused for longer, and says why
    s.con.execute(
        "UPDATE notify_targets SET failures = ? WHERE id = ?", (delivery.PAUSE_AFTER - 1, target_id)
    )
    now += 3_600_000
    delivery.deliver(s.con, s.targets().all(), now, TZ, send)
    target = s.targets().get(target_id)
    assert target.failures == delivery.PAUSE_AFTER and target.paused_until_utc_ms == now + delivery.PAUSE_MS
    assert "in time" in target.last_error
    tried = len(send.sent) + send.fail
    delivery.deliver(s.con, s.targets().all(), now + 3_600_000, TZ, send)
    assert len(send.sent) + send.fail == tried  # nothing is tried while it's paused
    # alerts give up after a day
    delivery.deliver(s.con, s.targets().all(), NOW + delivery.EXPIRES_MS + 1, TZ, send)
    assert {r[0] for r in s.con.execute("SELECT status FROM outbox WHERE target_id = ?", (target_id,))} == {
        "expired"
    }
    # turning the target back on starts afresh
    s.targets().update(target_id, {"enabled": True})
    assert s.targets().get(target_id).paused_until_utc_ms is None


def _dawn(s, target_id, start, minutes, send, *, every_ms=10_000):
    """The alerts' job as it runs, every ten seconds, with a new bird every minute."""
    for step in range(minutes * 60_000 // every_ms):
        now = start + step * every_ms
        if now % 60_000 == 0:
            s.heard(f"Avis n{now}", f"Bird {now}", now)
        delivery.follow(s.con, s.targets().all(), now, TZ, Location())
        delivery.deliver(s.con, s.targets().all(), now, TZ, send)
    return now


def test_a_short_outage_costs_minutes_not_hours(station):
    s = station
    target_id = _queue_two(s)
    down = Recorder(fail=10_000)
    now = _dawn(s, target_id, NOW, 12, down)
    target = s.targets().get(target_id)
    assert target.failures >= delivery.HOLD_AFTER and target.failing_since_utc_ms == NOW
    assert target.paused_until_utc_ms - now <= delivery.HOLD_MAX_MS
    assert 10_000 - down.fail < 20, "a target that is down isn't tried every ten seconds"
    # The internet is back: within minutes everything that waited has gone, in one or two messages.
    up = Recorder()
    _dawn(s, target_id, now + 10_000, 6, up)
    assert s.con.execute("SELECT count(*) FROM outbox WHERE status = 'pending'").fetchone()[0] == 0
    target = s.targets().get(target_id)
    assert (target.failures, target.failing_since_utc_ms, target.paused_until_utc_ms) == (0, None, None)


def test_an_outage_of_an_hour_pauses_the_target(station):
    s = station
    target_id = _queue_two(s)
    now = _dawn(s, target_id, NOW, 75, Recorder(fail=10_000), every_ms=30_000)
    target = s.targets().get(target_id)
    assert target.paused_until_utc_ms - now > 5 * 3_600_000


def test_a_recording_that_isnt_there_yet_is_no_fault_of_birdweathers(station):
    s = station
    target_id = _queue_two(s)

    def send(*_):
        raise channels.NotYet("The recording isn't there yet.")

    for i in range(12):
        s.con.execute("UPDATE outbox SET next_attempt_utc_ms = 0")
        delivery.deliver(s.con, s.targets().all(), NOW + i, TZ, send)
    target = s.targets().get(target_id)
    assert target.failures == 0 and target.paused_until_utc_ms is None


def test_a_bird_answered_no_overnight_is_not_announced(station):
    s = station
    t = s.targets()
    t.add(
        "webhook",
        "Phone",
        now_ms=NOW,
        quiet_from="22:00",
        quiet_to="06:30",
        secret={"url": "https://h.example/a"},
    )
    delivery.follow(s.con, t.all(), NOW, TZ, Location())
    late = at(TODAY, "23:10")
    owl = s.heard("Strix varia", "Barred Owl", late)
    moved = s.heard("Asio otus", "Long-eared Owl", late + 1000)
    gone = s.heard("Tyto alba", "Barn Owl", late + 2000)
    kept = s.heard("Megascops asio", "Eastern Screech-Owl", late + 3000)
    assert delivery.follow(s.con, t.all(), late + 60_000, TZ, Location()) == 4
    send = Recorder()
    assert delivery.deliver(s.con, t.all(), late + 60_000, TZ, send)["waiting"] == 4
    s.con.execute("UPDATE events SET status = 'rejected' WHERE id = ?", (owl,))
    s.con.execute(
        "UPDATE events SET species_id = (SELECT species_id FROM events WHERE id = ?) WHERE id = ?",
        (kept, moved),
    )
    s.con.execute("DELETE FROM events WHERE id = ?", (gone,))
    counts = delivery.deliver(s.con, t.all(), at(day(1), "06:31"), TZ, send)
    assert counts["sent"] == 1 and [i["common_name"] for i in send.sent[0][2]] == ["Eastern Screech-Owl"]
    assert s.con.execute("SELECT count(*) FROM outbox WHERE status = 'skipped'").fetchone()[0] == 3


def test_an_unfinished_send_is_tried_again(station):
    s = station
    _queue_two(s)
    s.con.execute("UPDATE outbox SET status = 'sending', lease_until_utc_ms = ?", (NOW - 1,))
    send = Recorder()
    assert delivery.deliver(s.con, s.targets().all(), NOW, TZ, send)["sent"] == 2


def test_no_more_than_twenty_an_hour(station):
    s = station
    target_id = _queue_two(s)
    for i in range(delivery.PER_HOUR):
        delivery.enqueue(s.con, target_id, "summary", f"old:{i}", {"title": "x"}, NOW - 60_000)
    s.con.execute(
        "UPDATE outbox SET status = 'sent', sent_utc_ms = ? WHERE kind = 'summary'", (NOW - 60_000,)
    )
    send = Recorder()
    assert delivery.deliver(s.con, s.targets().all(), NOW, TZ, send)["waiting"] == 2 and not send.sent


def test_a_busy_dawn_is_one_message_of_the_twenty(station):
    s = station
    target_id = _queue_two(s)
    for i in range(24):
        s.heard(f"Avis d{i}", f"Bird {i}", NOW + i * 1000)
    delivery.follow(s.con, s.targets().all(), NOW + 60_000, TZ, Location())
    send = Recorder()
    assert delivery.deliver(s.con, s.targets().all(), NOW + 60_000, TZ, send)["sent"] == 26
    assert len(send.sent) == 1
    # Nineteen more messages may go this hour, whatever birds they carry; the twentieth waits.
    for i in range(delivery.PER_HOUR):
        s.heard(f"Avis e{i}", f"Later {i}", NOW + (i + 2) * 60_000)
        delivery.follow(s.con, s.targets().all(), NOW + (i + 2) * 60_000, TZ, Location())
        delivery.deliver(s.con, s.targets().all(), NOW + (i + 2) * 60_000, TZ, send)
    assert len(send.sent) == delivery.PER_HOUR
    assert (
        s.con.execute(
            "SELECT count(*) FROM outbox WHERE target_id = ? AND status = 'pending'", (target_id,)
        ).fetchone()[0]
        == 1
    )


def test_the_days_summary(station):
    s = station
    s.heard("Setophaga petechia", "Yellow Warbler", at(TODAY, "06:10"))
    s.heard("Cardinalis cardinalis", "Northern Cardinal", at(TODAY, "05:58"))
    summary = compose.daily_summary(s.con, "Oak Hill", TZ, TODAY)
    assert summary["title"] == "Oak Hill on Monday"
    assert "New here: Yellow Warbler." in summary["body"]
    # The time is filled in when the alert goes out, the station's way (wrennie/fmt.py).
    assert "First song: Northern Cardinal at {{t|05:58}}." in summary["body"]
    # A call in the small hours from a bird of the day isn't the day's first song (as on Today).
    for clock in ("01:05", "09:00", "11:00", "14:00"):
        s.heard("Setophaga petechia", "Yellow Warbler", at(TODAY, clock))
    summary = compose.daily_summary(s.con, "Oak Hill", TZ, TODAY)
    assert "First song: Northern Cardinal at {{t|05:58}}." in summary["body"]
    assert "at 5:58 AM." in fmt.fill(summary["body"], fmt.station_formats(s.data.load()))
    t = s.targets()
    t.add("webhook", "Phone", now_ms=NOW, daily_summary=True, secret={"url": "https://hooks.example/a"})
    assert delivery.summaries(s.con, t.all(), NOW, TZ, "Oak Hill") == 1
    assert delivery.summaries(s.con, t.all(), NOW, TZ, "Oak Hill") == 0  # once a day


def test_an_evening_the_station_was_off_for_keeps_its_own_summary(station):
    """It is on again the next morning: the summary that comes is of the day it was for, and the new
    day's is still to come."""
    s = station
    s.heard("Setophaga petechia", "Yellow Warbler", at(TODAY, "06:10"))
    s.heard("Cardinalis cardinalis", "Northern Cardinal", at(day(-1), "05:58"))
    t = s.targets()
    t.add("webhook", "Phone", now_ms=NOW, daily_summary=True, secret={"url": "https://hooks.example/a"})

    def queue(clock):
        delivery.queue_summaries(s.data, now_ms=at(TODAY, clock), at=(20, 30))
        return [
            json.loads(r[0])
            for r in s.con.execute("SELECT payload FROM outbox WHERE kind = 'summary' ORDER BY id")
        ]

    (late,) = queue("07:15")
    assert late["title"] == "Oak Hill on Sunday" and late["path"] == f"/journal/{day(-1)}"
    assert "Yellow Warbler" not in late["body"]
    assert len(queue("20:29")) == 1  # (it has been sent)
    assert [m["title"] for m in queue("20:30")] == ["Oak Hill on Sunday", "Oak Hill on Monday"]
    assert len(queue("23:59")) == 2


def test_alerts_read_the_stations_way(station):
    """Oak Hill is in the US, so its alerts say 6:10 AM; a station that chose a 24-hour clock says 06:10."""
    s = station
    _queue_two(s)
    sent = []

    def opener(request, timeout=15):
        sent.append(json.loads(request.data))
        return FakeResponse(b"ok")

    targets = s.targets().all()
    send = delivery.sender(s.data, "Oak Hill", TZ, opener=opener)
    assert delivery.deliver(s.con, targets, NOW, TZ, send)["sent"] == 2
    assert "Yellow Warbler is new here · 6:10 AM" in sent[0]["body"] and "{{" not in json.dumps(sent[0])

    s.data.save(s.data.load().model_copy(update={"appearance": Appearance(clock="24")}))
    s.heard("Corvus brachyrhynchos", "American Crow", at(TODAY, "08:40"))
    delivery.follow(s.con, targets, NOW, TZ, s.data.load().location)
    send = delivery.sender(s.data, "Oak Hill", TZ, opener=opener)
    assert delivery.deliver(s.con, targets, NOW + 31 * 60_000, TZ, send)["sent"] == 1
    assert "Heard at Oak Hill at 08:40" in sent[1]["body"]


# -- channels ------------------------------------------------------------------------------------


def test_webhook_signature_vector():
    # Computed independently: printf '1790000000.{"title":"Hello"}' | openssl dgst -sha256 -hmac s3cret-key
    assert channels.signature("s3cret-key", "1790000000", b'{"title":"Hello"}') == (
        "sha256=38677b733086390ff7105b2edfde4485445d20ba5d8d70696e9533283276e00b"
    )


class FakeResponse(io.BytesIO):
    status = 200


def test_webhook_signs_what_it_sends(station):
    s = station
    t = s.targets()
    target = t.get(t.add("webhook", "Hook", now_ms=NOW, secret={"url": "https://hooks.example/a"}))
    seen = []

    def opener(request, timeout=15):
        seen.append(request)
        return FakeResponse(b"ok")

    channels.webhook(target, compose.test_message("Oak Hill"), station="Oak Hill", opener=opener)
    request = seen[0]
    body = request.data
    assert json.loads(body)["station"] == "Oak Hill"
    stamp = request.get_header("X-wrennie-timestamp")
    assert request.get_header("X-wrennie-signature") == channels.signature(
        target.secret["signing_key"], stamp, body
    )

    def down(request, timeout=15):
        raise urllib.error.URLError("[Errno 11001] getaddrinfo failed")

    with pytest.raises(ChannelError, match="couldn't be found"):
        channels.webhook(target, compose.test_message("Oak Hill"), station="Oak Hill", opener=down)


class Post:
    """A mail server that takes everything, or answers as it was told to."""

    def __init__(self, trouble: Exception | None = None):
        self.trouble, self.asked, self.login_as, self.mail, self.closed = trouble, None, None, None, False

    def __call__(self, host, port):
        self.asked = (host, port)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True

    def login(self, name, password):
        self.login_as = (name, password)
        if self.trouble:
            raise self.trouble

    def send_message(self, mail):
        self.mail = mail


GMAIL = {"address": "ann@gmail.com", "host": "smtp.gmail.com", "port": 465}


def test_email_from_someones_own_account(station, tmp_path):
    s = station
    t = s.targets()
    password = {"password": "abcdefghijklmnop"}
    for config, secret, why in (
        ({**GMAIL, "address": "ann"}, password, "whole email address"),
        ({**GMAIL, "address": "ann@gmail.com\nBcc: x@y.z"}, password, "whole email address"),
        ({**GMAIL, "to": "bob@"}, password, "whole email address"),
        ({**GMAIL, "host": "smtp.gmail.com/x"}, password, "mail server's address"),
        ({**GMAIL, "port": 0}, password, "port"),
        (GMAIL, {}, "app password"),
    ):
        with pytest.raises(TargetRejected, match=why):
            t.add("email", "Email", now_ms=NOW, config=config, secret=secret)
    mine = t.get(t.add("email", "ann@gmail.com", now_ms=NOW, config=GMAIL, secret=password))
    assert "abcdefghijklmnop" not in json.dumps(mine.public()) and mine.public()["password_set"] is True

    post, picture = Post(), tmp_path / "large.webp"
    picture.write_bytes(b"webp")
    message = {
        "title": "Blue Jay\nis new here",
        "body": "Heard at 8:41.",
        "url": "http://oak.local/detections/4",
    }
    channels.email(mine, message, station="Oak Hill", picture=picture, mailer=post)
    mail = post.mail
    assert post.asked == ("smtp.gmail.com", 465) and post.login_as == ("ann@gmail.com", "abcdefghijklmnop")
    assert mail["To"] == "ann@gmail.com" and mail["From"] == "Oak Hill <ann@gmail.com>"
    assert mail["Subject"] == "Blue Jay is new here" and mail["Message-ID"].endswith("@gmail.com>")
    text, image = mail.iter_parts()
    assert text.get_content().split() == ["Heard", "at", "8:41.", "http://oak.local/detections/4"]
    assert image.get_content_type() == "image/webp" and image.get_filename() == "bird.webp"

    # To somebody else, and through a server that wants a name of its own.
    other = t.get(
        t.add(
            "email",
            "Bob",
            now_ms=NOW,
            config={**GMAIL, "to": "bob@outlook.com", "username": "ann", "port": 587},
            secret=password,
        )
    )
    channels.email(other, compose.test_message("Oak Hill"), station="Oak Hill", mailer=post)
    assert post.mail["To"] == "bob@outlook.com" and post.login_as[0] == "ann" and post.asked[1] == 587

    # What went wrong, in words that say what to do, and never the password.
    refused = smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")
    for trouble, why in (
        (refused, "Gmail didn't accept the password. Use an app password"),
        (smtplib.SMTPRecipientsRefused({"bob@": (550, b"no such user")}), "couldn't send to that address"),
        (smtplib.SMTPDataError(552, b"too big"), r"wouldn't take the message \(552\)"),
        (smtplib.SMTPNotSupportedError("STARTTLS"), "secure connection"),
        (smtplib.SMTPServerDisconnected("gone"), "closed the connection"),
        (TimeoutError("timed out"), "Gmail didn't answer in time"),
    ):
        with pytest.raises(ChannelError, match=why) as said:
            channels.email(mine, message, station="Oak Hill", mailer=Post(trouble))
        assert "abcdefghijklmnop" not in str(said.value)


def test_a_place_is_kept_only_once_its_test_has_gone(station):
    s = station
    app = create_app(s.data, clock=lambda: NOW)
    admin = signed_in(app, s.data)
    refused = Post(smtplib.SMTPAuthenticationError(535, b"no"))
    app.state.wrennie.notify_channels = {"mailer": refused}
    ask = {
        "kind": "email",
        "name": "ann@gmail.com",
        "config": GMAIL,
        "secret": {"password": "wrong"},
        "test": True,
    }
    no = admin.post("/api/v2/notify/targets", json=ask)
    assert no.status_code == 422 and "app password" in no.json()["detail"]
    assert admin.get("/api/v2/notify/targets").json()["items"] == []
    assert SecretStore(s.data.root).load().get("targets", {}) == {}  # nor is the password kept
    app.state.wrennie.notify_channels = {"mailer": Post()}
    yes = admin.post("/api/v2/notify/targets", json=ask)
    assert yes.status_code == 200 and yes.json()["target"]["last_sent_utc_ms"] == NOW
    listing = admin.get("/api/v2/notify/targets").json()
    assert [t["name"] for t in listing["items"]] == ["ann@gmail.com"] and listing["available"][
        "phone"
    ] is True


def test_alerts_and_the_days_summary_reach_a_phone_and_an_inbox(station):
    s = station
    t = s.targets()
    phone = {"endpoint": "https://web.push.apple.com/abc", "p256dh": "k" * 87, "auth": "a" * 22}
    t.add("phone", "My iPhone", now_ms=NOW, daily_summary=True, secret={"push": phone})
    t.add("email", "Email", now_ms=NOW, daily_summary=True, config=GMAIL, secret={"password": "x"})
    delivery.follow(s.con, t.all(), NOW, TZ, Location())
    s.heard("Cyanocitta cristata", "Blue Jay", NOW)
    assert delivery.follow(s.con, t.all(), NOW, TZ, Location()) == 2
    assert delivery.summaries(s.con, t.all(), NOW, TZ, "Oak Hill") == 2
    pushed, post = [], Post()

    def webpush(subscription_info, data, **_):
        pushed.append(json.loads(data)["title"])

    send = delivery.sender(s.data, "Oak Hill", TZ, webpush=webpush, mailer=post)
    assert delivery.deliver(s.con, t.all(), NOW, TZ, send)["sent"] == 4
    assert len(pushed) == 2 and any("Blue Jay" in title for title in pushed)
    assert post.mail is not None and post.closed


def test_apprise_and_mqtt(station):
    s = station
    t = s.targets()
    phone = t.get(t.add("apprise", "Phone", now_ms=NOW, secret={"urls": "ntfy://oak-hill-birds"}))

    class Notifier:
        def __init__(self, ok=True):
            self.urls, self.ok, self.sent = [], ok, []

        def add(self, url):
            self.urls.append(url)
            return True

        def notify(self, title, body):
            self.sent.append((title, body))
            return self.ok

    notifier = Notifier()
    channels.apprise(phone, compose.test_message("Oak Hill"), station="Oak Hill", notifier=notifier)
    assert notifier.urls == ["ntfy://oak-hill-birds"] and notifier.sent[0][0] == "Hello from Oak Hill"
    with pytest.raises(ChannelError, match="didn't accept"):
        channels.apprise(
            phone, compose.test_message("Oak Hill"), station="Oak Hill", notifier=Notifier(ok=False)
        )

    ha = t.get(
        t.add(
            "mqtt",
            "Home Assistant",
            now_ms=NOW,
            config={"host": "homeassistant.local", "port": 1883, "username": "wrennie", "discovery": True},
            secret={"password": "pw"},
        )
    )

    class Published:
        def wait_for_publish(self, timeout=None):
            return None

        def is_published(self):
            return True

    class Client:
        def __init__(self):
            self.calls = []

        def username_pw_set(self, user, password):
            self.calls.append(("login", user, password))

        def connect(self, host, port, keepalive=60):
            self.calls.append(("connect", host, port))

        def loop_start(self):
            pass

        def loop_stop(self):
            pass

        def disconnect(self):
            self.calls.append(("disconnect",))

        def publish(self, topic, payload, qos=0, retain=False):
            self.calls.append(("publish", topic, retain))
            return Published()

    client = Client()
    channels.mqtt(ha, compose.test_message("Oak Hill"), station="Oak Hill", client_factory=lambda: client)
    assert ("connect", "homeassistant.local", 1883) in client.calls and (
        "login",
        "wrennie",
        "pw",
    ) in client.calls
    topics = [c[1] for c in client.calls if c[0] == "publish"]
    assert topics == ["homeassistant/sensor/wrennie_oak_hill/last_bird/config", "wrennie/oak_hill/detection"]
    assert client.calls[-1] == ("disconnect",)
    with pytest.raises(TargetRejected, match="broker"):
        t.add("mqtt", "Nowhere", now_ms=NOW, config={})


def test_birdweather_sends_the_recording_once(station, tmp_path):
    s = station
    t = s.targets()
    target = t.get(t.add("birdweather", "BirdWeather", now_ms=NOW, secret={"token": "abcdef1234567890"}))
    event = s.heard("Setophaga petechia", "Yellow Warbler", at(TODAY, "06:10"))
    s.data.clips.mkdir(parents=True, exist_ok=True)
    sf.write(
        s.data.clips / f"{event}.wav", (0.1 * np.sin(np.arange(48000 * 6) / 20)).astype(np.float32), 48000
    )
    s.repo.add_clip(
        event,
        f"{event}.wav",
        codec="wav",
        sample_rate=48000,
        duration_ms=6000,
        size_bytes=1,
        start_offset_ms=-1500,
    )
    upload = delivery._upload(s.con, event, TZ, 38.6271, -90.1994)
    assert upload["start_s"] == 1.5 and upload["end_s"] == 4.5 and upload["lat"] == 38.63
    asked = []

    def opener(request, timeout=30):
        asked.append((request.full_url, request.get_header("Content-type"), request.data))
        if "/soundscapes" in request.full_url:
            return FakeResponse(json.dumps({"success": True, "soundscape": {"id": 42}}).encode())
        return FakeResponse(b"{}")

    remembered = []
    channels.birdweather(
        target, upload, clip=s.data.clips / f"{event}.wav", remember=remembered.append, opener=opener
    )
    assert remembered == [42]
    assert asked[0][1] == "audio/flac" and asked[0][2][:4] == b"fLaC"
    detection = json.loads(asked[1][2])
    assert detection["soundscapeId"] == 42 and detection["scientificName"] == "Setophaga petechia"
    # a retry after the recording went sends only the detection
    asked.clear()
    channels.birdweather(
        target,
        {**upload, "soundscape_id": 42},
        clip=s.data.clips / f"{event}.wav",
        remember=remembered.append,
        opener=opener,
    )
    assert len(asked) == 1 and asked[0][0].endswith("/detections")


# -- the app -------------------------------------------------------------------------------------


def test_targets_in_the_app(station):
    s = station
    app = create_app(s.data, clock=lambda: NOW)
    admin, member = signed_in(app, s.data), signed_in(app, s.data, "member")
    assert member.get("/api/v2/notify/targets").status_code == 403
    made = admin.post(
        "/api/v2/notify/targets",
        json={"kind": "webhook", "name": "Home", "secret": {"url": "https://hooks.example/s3cret-path"}},
    )
    assert made.status_code == 200 and made.json()["signing_key"]
    target_id = made.json()["target"]["id"]
    listing = admin.get("/api/v2/notify/targets")
    assert "s3cret-path" not in listing.text and listing.json()["items"][0]["url_set"] is True
    bad = admin.post("/api/v2/notify/targets", json={"kind": "webhook", "secret": {"url": "ftp://x"}})
    assert bad.status_code == 422 and "http" in bad.json()["detail"]

    seen = []
    app.state.wrennie.notify_channels = {
        "opener": lambda request, timeout=15: seen.append(request) or FakeResponse(b"")
    }
    s.con.execute("UPDATE notify_targets SET failures = 10, paused_until_utc_ms = ?", (NOW + 3_600_000,))
    tested = admin.post(f"/api/v2/notify/targets/{target_id}/test").json()
    assert tested["ok"] and seen and json.loads(seen[0].data)["title"] == "Hello from Oak Hill"
    after = admin.get("/api/v2/notify/targets").json()["items"][0]
    assert (
        after["last_sent_utc_ms"] == NOW and after["paused_until_utc_ms"] is None
    )  # a working test un-pauses it
    changed = admin.patch(
        f"/api/v2/notify/targets/{target_id}",
        json={"level": "firsts", "quiet_from": "22:00", "quiet_to": "06:00"},
    )
    assert changed.json()["target"]["level"] == "firsts" and changed.json()["target"]["quiet_to"] == "06:00"
    assert admin.patch(f"/api/v2/notify/targets/{target_id}", json={"quiet_from": "late"}).status_code == 422
    assert admin.get("/api/v2/notify/recent").status_code == 200
    assert admin.delete(f"/api/v2/notify/targets/{target_id}").json() == {"removed": target_id}
    assert SecretStore(s.data.root).target(target_id) == {}


def test_a_new_place_starts_with_the_settings_the_others_share(station):
    s = station
    app = create_app(s.data, clock=lambda: NOW)
    admin = signed_in(app, s.data)

    def add(kind: str = "email", **more) -> dict:
        config = {"address": "ann@gmail.com", "host": "smtp.gmail.com"} if kind == "email" else {}
        secret = {"password": "x"} if kind == "email" else {"url": "https://hooks.example/x"}
        body = {"kind": kind, "name": f"No. {len(s.targets().all())}", "config": config, "secret": secret}
        made = admin.post("/api/v2/notify/targets", json={**body, **more})
        assert made.status_code == 200, made.text
        return made.json()["target"]

    def change(target: dict, **to) -> None:
        assert admin.patch(f"/api/v2/notify/targets/{target['id']}", json=to).status_code == 200

    own = {"address": "ann@gmail.com", "host": "smtp.gmail.com"}
    first = add()  # the first one: Wrennie's own settings
    assert (first["level"], first["quiet_from"], first["config"]) == ("unusual", None, own)

    # The next has what was set for it: every place gets the same until someone gives one its own.
    ours = {"gap_minutes": 60, "photo": True, "possible": True, "title": "Heard: {bird}"}
    change(first, level="everything", quiet_from="21:00", quiet_to="07:00", weekly_report=True, config=ours)
    second = add()
    assert (second["level"], second["quiet_from"], second["quiet_to"]) == ("everything", "21:00", "07:00")
    assert second["weekly_report"] and not second["daily_summary"] and second["config"] == {**own, **ours}
    # What is chosen as it is added wins, and so does each setting left out.
    third = add(level="firsts", quiet_from=None, config={**own, "gap_minutes": 5})
    assert (third["level"], third["quiet_from"], third["config"]["gap_minutes"]) == ("firsts", None, 5)
    assert third["weekly_report"] and third["config"]["title"] == "Heard: {bird}"
    # Where they differ, it is Wrennie's own again.
    fourth = add()
    assert (fourth["level"], fourth["quiet_from"]) == ("unusual", None)
    assert fourth["config"] == {**own, "photo": True, "possible": True, "title": "Heard: {bird}"}

    # A program that reads what it is sent keeps its wording to itself, and gets nobody else's.
    for t in s.targets().all():
        s.targets().remove(t.id)
    hook = add("webhook", config={"title": "{scientific}", "one_per_bird": True, "gap_minutes": 0})
    phone = s.targets().shared("phone")
    assert phone == {"level": "unusual", "quiet_from": None, "quiet_to": None, "config": {"gap_minutes": 0}}
    # One that hears of no birds, only the report, isn't gone by: a new phone would never say a word.
    change(hook, level="reports", weekly_report=True)
    assert s.targets().shared("phone") == {} == s.targets().shared("birdweather")


# -- Web Push ------------------------------------------------------------------------------------


def test_push_to_browsers(station, monkeypatch):
    from wrennie.notify import push

    monkeypatch.setattr(push, "NEW_WAITS_S", (0,))

    s = station
    push.subscribe(s.con, None, "https://push.example/a", "p256dh-a", "auth-a", NOW)
    push.subscribe(s.con, None, "https://push.example/gone", "p256dh-b", "auth-b", NOW)
    push.subscribe(
        s.con, None, "https://push.example/a", "p256dh-a2", "auth-a2", NOW
    )  # the same browser again
    assert s.con.execute("SELECT count(*) FROM push_subscriptions").fetchone()[0] == 2

    class Gone(Exception):
        response = type("R", (), {"status_code": 410})()

    sent = []

    def webpush(subscription_info, data, vapid_private_key, vapid_claims, ttl, timeout, headers):
        assert timeout == push.TIMEOUT_S  # one push service that never answers can't hold up the rest
        if subscription_info["endpoint"].endswith("gone"):
            raise Gone("unsubscribed")
        sent.append((subscription_info["keys"]["p256dh"], json.loads(data)["title"], vapid_claims["sub"]))

    pytest.importorskip("cryptography")  # the station's own VAPID keys
    reached = push.send(
        s.con, SecretStore(s.data.root), compose.test_message("Oak Hill"), now_ms=NOW, webpush=webpush
    )
    assert reached == 1 and sent == [("p256dh-a2", "Hello from Oak Hill", push.CONTACT)]
    assert (
        s.con.execute("SELECT count(*) FROM push_subscriptions").fetchone()[0] == 1
    )  # the ended one is forgotten
    keys = SecretStore(s.data.root).load()["vapid"]
    assert (
        keys["private"].startswith("-----BEGIN PRIVATE KEY") and len(keys["public"]) == 87
    )  # 65 bytes, base64url
    assert push.keys(SecretStore(s.data.root)) == keys  # made once, kept


class PushService:
    """A push service on this computer, and a browser with an address there. What reaches it is
    unlocked with that browser's own keys and checked against the station's public key, as the real
    ones do: with a stand-in for the sender, nobody noticed that it couldn't read the station's key."""

    def __init__(self, *status: int) -> None:
        import http.server
        import threading

        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        self.private, self.auth, self.got = ec.generate_private_key(ec.SECP256R1()), b"0123456789abcdef", []
        point = self.private.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        self.keys = {"p256dh": self._text(point), "auth": self._text(self.auth)}
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                headers = {k.lower(): v for k, v in self.headers.items()}
                outer.got.append((headers, self.rfile.read(int(self.headers["Content-Length"]))))
                answers = status or (201,)  # one after the other, and then the last
                self.send_response(answers[min(len(outer.got), len(answers)) - 1])
                self.end_headers()

            def log_message(self, *_):
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.endpoint = f"http://127.0.0.1:{self.server.server_port}/send/abc"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @staticmethod
    def _text(raw: bytes) -> str:
        import base64

        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    def read(self, public_key: str) -> dict:
        """The last alert, unlocked; its signature has to be the station's."""
        import http_ece
        import py_vapid

        headers, body = self.got[-1]
        assert headers["authorization"].startswith("vapid t=")
        token, key = (part.split("=", 1)[1] for part in headers["authorization"][6:].split(","))
        assert key == public_key  # the one the browser was given when it was asked
        assert py_vapid.Vapid01.verify(key, f"vapid {token}")
        return json.loads(http_ece.decrypt(body, private_key=self.private, auth_secret=self.auth))


@pytest.fixture
def push_service(monkeypatch):
    pytest.importorskip("pywebpush")
    monkeypatch.setattr("wrennie.notify.push.NEW_WAITS_S", (0, 0))
    made = []

    def make(*status: int) -> PushService:
        made.append(PushService(*status))
        return made[-1]

    yield make
    for service in made:
        service.server.shutdown()
        service.server.server_close()


def test_an_alert_really_reaches_a_browser(station, push_service):
    from wrennie.notify import push

    s, service = station, push_service()
    secrets = SecretStore(s.data.root)
    push.subscribe(s.con, None, service.endpoint, service.keys["p256dh"], service.keys["auth"], NOW)
    assert push.send(s.con, secrets, compose.test_message("Oak Hill"), now_ms=NOW) == 1
    assert service.read(push.keys(secrets)["public"])["title"] == "Hello from Oak Hill"
    assert service.got[0][0]["urgency"] == "high" and int(service.got[0][0]["ttl"]) == push.KEPT_S

    # A service that says no, and one that isn't there: said in plain words, with no address in them.
    s.con.execute("DELETE FROM push_subscriptions")
    refusing = push_service(403)
    push.subscribe(s.con, None, refusing.endpoint, service.keys["p256dh"], service.keys["auth"], NOW)
    with pytest.raises(ChannelError) as told:
        push.send(s.con, secrets, compose.test_message("Oak Hill"), now_ms=NOW)
    assert str(told.value) == "The browser's alert service didn't take the alert (403)."
    refusing.server.shutdown()
    refusing.server.server_close()
    with pytest.raises(ChannelError, match="^The browser's alert service couldn't be reached. Check"):
        push.send(s.con, secrets, compose.test_message("Oak Hill"), now_ms=NOW)
    assert push._why(ValueError("x"), "https://web.push.apple.com/abc") == (
        "The station couldn't prepare the alert. Check its logs for details."
    )
    assert push._why(OSError("x"), "https://web.push.apple.com/abc").startswith("Apple's alert service")
    assert push._why(OSError("x"), "https://fcm.googleapis.com/abc").startswith("Google's alert service")


def test_a_browser_its_service_doesnt_know_yet_is_not_forgotten(station, push_service):
    from wrennie.notify import push

    s, service = station, push_service(410, 404, 201, 410)
    told = (service.endpoint, service.keys["p256dh"], service.keys["auth"])
    secrets, message = SecretStore(s.data.root), compose.test_message("Oak Hill")
    push.subscribe(s.con, None, *told, NOW)
    assert push.send(s.con, secrets, message, now_ms=NOW + 1000) == 1 and len(service.got) == 3
    # A phone the same; and one that has been a place for a while is believed at once.
    slow = push_service(410, 201)
    phone = {"endpoint": slow.endpoint, **service.keys}
    push.to_phone(secrets, phone, message, new=True)
    assert len(slow.got) == 2
    with pytest.raises(push.NoOne):
        push.send(s.con, secrets, message, now_ms=NOW + push.NEW_MS)
    assert len(service.got) == 4 and push.devices(s.con) == 0


def test_a_phone_that_said_yes_is_a_place_of_its_own(station, push_service, monkeypatch):
    from fastapi.testclient import TestClient

    from wrennie.notify import push
    from wrennie.notify import targets as places

    s, service = station, push_service()
    t = s.targets()
    real = {"endpoint": "https://web.push.apple.com/QGuQyavXutnMH", **service.keys}
    for wrong in (
        None,
        {"endpoint": real["endpoint"]},
        "https://web.push.apple.com/x",
        {**real, "endpoint": "http://web.push.apple.com/x"},
        {**real, "auth": "a b"},
        {**real, "more": "x"},
    ):
        with pytest.raises(TargetRejected, match="Start again"):
            t.add("phone", "My iPhone", now_ms=NOW, secret={"push": wrong})

    # (The stand-in for the push service is at a plain address on this computer.)
    monkeypatch.setitem(places._PUSH, "endpoint", r"https?://\S+")
    monkeypatch.setattr("wrennie.system.home_url", lambda served: "http://192.168.1.20:8390")
    app = create_app(s.data, clock=lambda: NOW)
    admin, phone = signed_in(app, s.data), TestClient(app)  # nobody is signed in on the phone
    assert admin.get("/api/v2/notify/targets").json()["available"]["phone"] is True
    assert phone.post("/api/v2/notify/phone").status_code == 401
    public = push.keys(SecretStore(s.data.root))["public"]

    def begin() -> str:
        begun = admin.post("/api/v2/notify/phone").json()
        assert (begun["key"], begun["home"]) == (public, "http://192.168.1.20:8390")
        return f"/api/v2/notify/phone/{begun['code']}"

    # Asked for again before a phone has used it, it is the same code: the page waits for the right one.
    here = begin()
    assert begin() == here
    waiting = {"state": "waiting", "message": None, "target_id": None}
    assert admin.get(here).json() == waiting and phone.get(here).status_code == 401
    answer = {"name": "iPhone", "push": {**real, "endpoint": service.endpoint}}
    assert phone.post(here[:-1] + "0", json=answer).status_code == 404  # another code
    assert phone.post(here, json={"push": {"endpoint": "x"}}).status_code == 422
    assert admin.get(here).json()["state"] == "failed" and t.all() == []
    assert begin() == here and admin.get(here).json() == waiting

    # It may try again. The test it gets says it worked, on both screens.
    assert phone.post(here, json=answer).json() == {"station": "Oak Hill"}
    assert service.read(public)["title"] == "Hello from Oak Hill"
    (made,) = admin.get("/api/v2/notify/targets").json()["items"]
    assert (made["name"], made["push_set"], made["level"]) == ("My iPhone", True, "unusual")
    assert service.keys["auth"] not in json.dumps(made) and "secret" not in made
    assert admin.get(here).json() == {"state": "done", "message": None, "target_id": made["id"]}

    # The code is good for that phone alone. Set up again with another, it is still one phone.
    other = push_service()
    second = {"name": "iPhone", "push": {**real, "endpoint": other.endpoint}}
    assert phone.post(here, json=second).status_code == 404
    assert phone.post(begin(), json=answer).status_code == 200
    assert len(service.got) == 2 and len(t.all()) == 1
    assert phone.post(begin(), json=second | {"name": "<b>"}).status_code == 200
    assert phone.post(
        begin(), json=second | {"push": {**real, "endpoint": push_service().endpoint}}
    ).is_success
    assert [p.name for p in t.all()] == ["My iPhone", "My phone", "My iPhone 2"]
    for more in t.all()[1:]:
        t.remove(more.id)

    # A bird that is news goes to it, with where a press on the alert leads.
    delivery.follow(s.con, t.all(), NOW, TZ, Location())
    s.heard("Setophaga petechia", "Yellow Warbler", NOW + 1000)
    delivery.follow(s.con, t.all(), NOW + 2000, TZ, Location())
    sent = delivery.deliver(s.con, t.all(), NOW + 2000, TZ, delivery.sender(s.data, "Oak Hill", TZ))
    told = service.read(public)
    assert sent["sent"] == 1 and "Yellow Warbler" in told["title"] and told["path"].startswith("/")
    assert "url" not in told  # (the station has no address for away from home)
    message = {**compose.test_message("Oak Hill"), "url": "https://oak.example/detections/4"}
    push.to_phone(SecretStore(s.data.root), {**real, "endpoint": service.endpoint}, message)
    assert service.read(public)["url"] == "https://oak.example/detections/4"

    # One whose alerts were turned off in the phone says what to do, and isn't kept when it is new.
    gone = push_service(410)
    here = begin()
    refused = phone.post(here, json={"name": "iPhone", "push": {**real, "endpoint": gone.endpoint}})
    assert refused.status_code == 422 and "set it up again" in refused.json()["detail"]
    assert admin.get(here).json()["message"] == refused.json()["detail"] and len(t.all()) == 1
    # And one that a trial version set up through another app.
    with pytest.raises(ChannelError, match="Remove this one, then set it up again"):
        push.to_phone(SecretStore(s.data.root), None, compose.test_message("Oak Hill"))


def test_a_phones_code_is_good_for_an_hour_or_while_it_is_on_a_screen():
    from wrennie.notify.phones import KEPT_S, MOST, Codes

    now = [0.0]
    codes = Codes(lambda: now[0])
    left, watched = codes.new(2), codes.new(1)
    assert len(left) == 16 and left != watched and codes.get("a" * 16) is None
    now[0] = KEPT_S - 1
    assert codes.get(left) and codes.get(watched, watched=True)
    now[0] = KEPT_S + 1
    assert codes.get(left) is None and codes.get(watched).user_id == 1
    for user in range(MOST):
        codes.new(100 + user)
    assert codes.get(watched) is None  # (only so many are out at a time)


def test_a_disabled_accounts_phone_gets_nothing(station):
    from wrennie.notify import push

    pytest.importorskip("cryptography")
    s = station
    for user_id, name in ((1, "owner"), (2, "guest")):
        s.con.execute(
            "INSERT INTO users (id, name, display_name, role, password_hash, created_utc_ms, password_changed_utc_ms) "
            "VALUES (?1, ?2, ?2, 'member', 'x', ?3, ?3)",
            (user_id, name, NOW),
        )
        push.subscribe(s.con, user_id, f"https://push.example/{name}", "k", "a", NOW)
    got = []

    def webpush(subscription_info, **_):
        got.append(subscription_info["endpoint"].rsplit("/", 1)[1])

    def send() -> int:
        message = compose.test_message("Oak Hill")
        return push.send(s.con, SecretStore(s.data.root), message, now_ms=NOW, webpush=webpush)

    assert send() == 2 and got == ["owner", "guest"]
    s.con.execute("UPDATE users SET disabled = 1 WHERE id = 2")
    got.clear()
    assert send() == 1 and got == ["owner"]
    s.con.execute("UPDATE users SET disabled = 0 WHERE id = 2")  # enabled again: its phone hears again
    assert send() == 2


def test_no_phone_to_tell_is_no_failure_and_a_new_one_hears_at_once(station):
    s = station
    app = create_app(s.data, clock=lambda: NOW)
    admin = signed_in(app, s.data)
    phone = {"endpoint": "https://push.example/phone", "keys": {"p256dh": "k", "auth": "a"}}
    made = admin.post("/api/v2/push/subscriptions", json=phone).json()["target"]
    admin.post("/api/v2/push/unsubscribe", json={"endpoint": phone["endpoint"]})
    delivery.follow(s.con, s.targets().all(), NOW, TZ, Location())
    send = delivery.sender(s.data, "Oak Hill", TZ, webpush=lambda **_: None)
    for i in range(12):
        s.heard(f"Avis p{i}", f"Bird {i}", NOW + i * 60_000)
        delivery.follow(s.con, s.targets().all(), NOW + i * 60_000, TZ, Location())
        delivery.deliver(s.con, s.targets().all(), NOW + i * 60_000, TZ, send)
    target = s.targets().get(made["id"])
    assert target.failures == 0 and target.paused_until_utc_ms is None
    assert "alerts turned on" in target.last_error
    # One that was failing (or paused) has a phone again: it starts afresh.
    s.con.execute("UPDATE notify_targets SET failures = 12, paused_until_utc_ms = ?", (NOW + 9 * 3_600_000,))
    again = admin.post("/api/v2/push/subscriptions", json=phone).json()["target"]
    assert (again["failures"], again["paused_until_utc_ms"], again["last_error"]) == (0, None, None)


def test_subscribing_a_browser_in_the_app(station, monkeypatch):
    from wrennie.notify import push

    s = station
    app = create_app(s.data, clock=lambda: NOW)
    member = signed_in(app, s.data, "member")
    monkeypatch.setattr(push, "available", lambda: False)
    assert member.get("/api/v2/push").json() == {"available": False, "public_key": None}
    bad = member.post(
        "/api/v2/push/subscriptions", json={"endpoint": "http://insecure.example/x", "keys": {}}
    )
    assert bad.status_code == 422
    made = member.post(
        "/api/v2/push/subscriptions",
        json={"endpoint": "https://push.example/phone", "keys": {"p256dh": "k", "auth": "a"}},
    )
    assert made.status_code == 200 and made.json()["target"]["kind"] == "push"
    again = member.post(
        "/api/v2/push/subscriptions",
        json={"endpoint": "https://push.example/laptop", "keys": {"p256dh": "k2", "auth": "a2"}},
    )
    assert again.json()["target"]["id"] == made.json()["target"]["id"]  # one "Pop-ups" target
    assert again.json()["target"]["level"] == "unusual"
    # A browser at a plain http address can't ask itself whether it gets alerts: the station says.
    here = {"endpoint": "https://push.example/laptop"}
    assert member.post("/api/v2/push/here", json=here).json() == {"on": True}
    assert member.post("/api/v2/push/here", json={"endpoint": "https://push.example/other"}).json() == {
        "on": False
    }
    admin = signed_in(app, s.data)
    assert admin.get("/api/v2/notify/targets").json()["devices"] == 2
    assert member.post(
        "/api/v2/push/unsubscribe", json={"endpoint": "https://push.example/phone"}
    ).json() == {"removed": True}
    # Pop-ups that every browser was taken off of are new again: they get what the other places share.
    pops = made.json()["target"]["id"]
    s.targets().update(pops, {"level": "firsts", "config": {"title": "Old words"}})
    member.post("/api/v2/push/unsubscribe", json={"endpoint": "https://push.example/laptop"})
    s.targets().add(
        "webhook", "Home", now_ms=NOW, level="everything", secret={"url": "https://hooks.example/x"}
    )
    back = member.post(
        "/api/v2/push/subscriptions",
        json={"endpoint": "https://push.example/desk", "keys": {"p256dh": "k", "auth": "a"}},
    )
    now = back.json()["target"]
    assert (now["id"], now["level"], now["config"]) == (pops, "everything", {})
    # Nor does one that turns alerts on stay silent because the last one there had bird alerts off.
    for others in ("everything", None):
        s.targets().update(pops, {"level": "reports"})
        if others is None:
            s.con.execute("DELETE FROM notify_targets WHERE kind = 'webhook'")
        member.post("/api/v2/push/unsubscribe", json={"endpoint": "https://push.example/desk"})
        back = member.post(
            "/api/v2/push/subscriptions",
            json={"endpoint": "https://push.example/desk", "keys": {"p256dh": "k", "auth": "a"}},
        )
        assert back.json()["target"]["level"] == (others or "unusual")
