"""Alerts in each target's own words, who is told about which birds, possible rarities, the uptime
monitor, and weather from the station's own sensors. Everything talks to a stand-in; nothing
leaves the machine."""

from __future__ import annotations

import datetime as dt
import io
import json
import urllib.error

import pytest

from tests.conftest import signed_in
from tests.test_notify import NOW, TODAY, TZ, FakeResponse, Station, at, day
from wrennie import fmt, weather
from wrennie.api import create_app
from wrennie.config import SecretStore
from wrennie.notify import channels, compose, delivery
from wrennie.notify.channels import ChannelError
from wrennie.notify.news import classify, unusual_here, wanted
from wrennie.notify.targets import TargetRejected
from wrennie.settings import Counting, HomeAssistant, Settings
from wrennie.timeutil import birdnet_week

US = fmt.Formats(clock="12", numbers="point", temperature="f", wind="mph")
CARDINAL = ("Cardinalis cardinalis", "Northern Cardinal")
WARBLER = ("Setophaga petechia", "Yellow Warbler")
OWL = ("Strix varia", "Barred Owl")
JAY = ("Cyanocitta cristata", "Blue Jay")


@pytest.fixture
def station(tmp_path) -> Station:
    s = Station(tmp_path)
    for d in range(-60, 0):  # a cardinal every day: two months of station days
        s.heard(*CARDINAL, at(day(d), "07:00"), origin="import")
    for d in (-6, -5, -4, -3):  # a jay on four recent days: neither rare nor back
        s.heard(*JAY, at(day(d), "08:00"), origin="import")
    return s


def item(kind="first_ever", name="Fox Sparrow", sci="Passerella iliaca", hhmm="06:12", **extra) -> dict:
    return {
        "kind": kind,
        "event_id": 7,
        "species_id": 3,
        "sci_name": sci,
        "common_name": name,
        "utc_ms": at(TODAY, hhmm),
        "local_date": TODAY,
        "max_conf": 0.93,
        "days_away": None,
        "first_today": True,
        **extra,
    }


def start_following(s: Station) -> None:
    """The follower's first look only marks where history ends: alerts start from there."""
    delivery.follow(s.con, s.targets().all(), NOW, TZ, s.data.load().location)


def queued(s: Station, target_id: int) -> list[tuple[str, str]]:
    return [
        (r[0], r[1])
        for r in s.con.execute(
            "SELECT json_extract(payload, '$.common_name'), json_extract(payload, '$.kind') FROM outbox "
            "WHERE target_id = ? ORDER BY id",
            (target_id,),
        )
    ]


# -- a message in your own words -------------------------------------------------------------------


def test_a_message_in_your_own_words():
    ctx = compose.Context(
        "Oak Hill", TZ, web_address="http://wrennie.local:8390", latitude=38.63, longitude=-90.2, min_conf=0.7
    )
    one = compose.news_message(
        [item()],
        "Oak Hill",
        TZ,
        context=ctx,
        templates={
            "title": "{bird} ({scientific})",
            "body": "{reason} at {time} on {date}, {confidence_percent}% sure. {link} {listen_link} {mystery}",
        },
    )
    assert one["title"] == "Fox Sparrow (Passerella iliaca)"
    link = "http://wrennie.local:8390/detections/7"
    # What Wrennie doesn't know is left as written; the time is filled in the station's way on sending.
    assert fmt.fill(one["body"], US) == (
        f"new here at 6:12 AM on {TODAY}, 93% sure. {link} [Listen]({link}) {{mystery}}"
    )
    assert (one["url"], one["path"]) == (link, "/detections/7")

    # Nothing chosen: Wrennie's own words, as before; and no address, no link.
    plain = compose.news_message([item()], "Oak Hill", TZ)
    assert plain["title"] == "Fox Sparrow is new here" and "url" not in plain
    assert fmt.fill(plain["body"], US) == "Heard at Oak Hill at 6:12 AM: almost certainly (0.93)."
    assert compose.values(item(), compose.Context("Oak Hill", TZ))["link"] == ""

    # Several at once: a title, and a line for each bird.
    birds = [item(), item("first_of_day", "Carolina Wren", "Thryothorus ludovicianus", "06:14")]
    several = compose.news_message(
        birds,
        "Oak Hill",
        TZ,
        context=ctx,
        templates={"many_title": "{count} birds at {station}", "many_line": "- {bird}: {reason}"},
    )
    assert several["title"] == "2 birds at Oak Hill"
    assert several["body"] == "- Fox Sparrow: new here\n- Carolina Wren: first of the day"
    assert several["path"] == "/" and several["url"] == "http://wrennie.local:8390/"
    usual = compose.news_message(birds, "Oak Hill", TZ)
    assert usual["title"] == "Fox Sparrow is new here, and 1 more"
    assert fmt.fill(usual["body"], US).splitlines() == [
        "• Fox Sparrow is new here · 6:12 AM",
        "• Carolina Wren, first of the day · 6:14 AM",
    ]


def test_every_placeholder_says_something_and_birdnet_pis_carry_over():
    ctx = compose.Context("Oak Hill", TZ, latitude=38.63, longitude=-90.2, slope=0.75, hop_seconds=2.0)
    says = compose.values(item(), ctx)
    assert set(says) == compose.NAMES
    assert (says["latitude"], says["longitude"], says["week"]) == ("38.63", "-90.20", "40")
    assert (says["min_confidence"], says["sensitivity"], says["overlap"]) == ("0.70", "1.25", "1.0")
    assert compose.unknown("{bird} at {time}, {brid} {week}") == ["brid"]
    assert compose.render("{bird} costs {5} {dollars}", {"bird": "Wren"}) == "Wren costs {5} {dollars}"
    # BirdNET-Pi's own default body, and the variables it offered.
    old = "A $comname ($sciname)  was just detected with a confidence of $confidence ($reason)"
    assert compose.from_birdnet_pi(old) == (
        "A {bird} ({scientific})  was just detected with a confidence of {confidence} ({reason})"
    )
    assert compose.from_birdnet_pi(
        "$confidencepct% $friendlyurl $listenurl $image $cutoff $sens $overlap"
    ) == ("{confidence_percent}% {listen_link} {link} {photo} {min_confidence} {sensitivity} {overlap}")
    assert not compose.unknown(compose.from_birdnet_pi("$date $time $week $latitude $longitude $flickrimage"))


def test_a_targets_own_choices_are_checked(station):
    t = station.targets()
    phone = {"urls": "ntfy://oak-hill-birds"}
    with pytest.raises(TargetRejected, match="brid"):
        t.add("apprise", "Phone", now_ms=NOW, secret=phone, config={"title": "{brid} is here"})
    with pytest.raises(TargetRejected, match="too long"):
        t.add("apprise", "Phone", now_ms=NOW, secret=phone, config={"title": "x" * 201})
    with pytest.raises(TargetRejected, match="between 0 minutes and a day"):
        t.add("apprise", "Phone", now_ms=NOW, secret=phone, config={"gap_minutes": -5})
    made = t.add(
        "apprise",
        "Phone",
        now_ms=NOW,
        secret=phone,
        config={"title": "{bird}!", "gap_minutes": 10, "photo": True, "possible": True, "host": "elsewhere"},
    )
    assert t.get(made).config == {"title": "{bird}!", "gap_minutes": 10, "photo": True, "possible": True}
    # An emptied title goes back to Wrennie's own.
    assert t.update(made, {"config": {"title": " ", "gap_minutes": 60}}).config == {
        "gap_minutes": 60,
        "photo": True,
        "possible": True,
    }
    with pytest.raises(TargetRejected, match="isn’t one of the available placeholders"):
        t.update(made, {"config": {"body": "{nope}"}})


# -- who is told about which birds -----------------------------------------------------------------


def test_each_target_has_its_own_gap_between_alerts_about_a_bird(station):
    s = station
    t = s.targets()

    def add(name, **config):
        return t.add(
            "webhook",
            name,
            now_ms=NOW,
            level="everything",
            secret={"url": "https://hooks.example/x"},
            config=config,
        )

    every, usual, hourly = add("Every time", gap_minutes=0), add("Usual"), add("Seldom", gap_minutes=60)
    start_following(s)
    for hhmm in ("06:40", "06:50", "07:30"):
        s.heard(*CARDINAL, at(TODAY, hhmm))
    delivery.follow(s.con, t.all(), NOW, TZ, s.data.load().location)
    assert [kind for _, kind in queued(s, every)] == ["first_of_day", "repeat", "repeat"]
    assert [kind for _, kind in queued(s, usual)] == ["first_of_day", "repeat"]  # 07:30 is past half an hour
    assert [kind for _, kind in queued(s, hourly)] == ["first_of_day"]


def test_only_the_listed_birds_and_first_ever_only(station):
    s = station
    t = s.targets()
    phone = t.add(
        "webhook", "Phone", now_ms=NOW, level="everything", secret={"url": "https://hooks.example/a"}
    )
    start_following(s)
    cardinal = s.repo.ensure_species(*CARDINAL)
    s.repo.set_pref(cardinal, alert_listed=1)
    s.heard(*WARBLER, at(TODAY, "06:10"))  # new here, but not on the list
    s.heard(*CARDINAL, at(TODAY, "06:40"))
    location = s.data.load().location
    assert delivery.follow(s.con, t.all(), NOW, TZ, location, listed_only=True) == 1
    assert queued(s, phone) == [("Northern Cardinal", "first_of_day")]

    # "First ever only": that bird's first detection ever, and nothing after.
    owl = s.repo.ensure_species(*OWL)
    s.repo.set_pref(owl, alerts="first_ever")
    first = s.heard(*OWL, at(TODAY, "07:00"))
    again = s.heard(*OWL, at(TODAY, "07:45"))
    assert delivery.follow(s.con, t.all(), NOW, TZ, location) == 1
    assert queued(s, phone)[-1] == ("Barred Owl", "first_ever")
    assert wanted("everything", "first_ever", classify(s.con, first))
    assert not wanted("everything", "first_ever", classify(s.con, again))


def test_unusual_for_the_area_this_week(station):
    s = station
    today = dt.date.fromisoformat(TODAY)
    week = birdnet_week(today)
    assert unusual_here(s.con, JAY[0], today) is None  # nothing to judge by yet
    s.repo.replace_expected(
        [
            (week, *CARDINAL, 0.6),
            ((week + 20) % 48 + 1, *WARBLER, 0.4),  # common here in another season...
            (week, *WARBLER, 0.03),  # ...but hardly now
            (week, *OWL, 0.015),  # never likely here
        ],
        known=[CARDINAL[0], WARBLER[0], OWL[0], JAY[0]],
    )
    assert unusual_here(s.con, "Corvus ossifragus", today) is None  # a bird the model doesn't know
    assert unusual_here(s.con, CARDINAL[0], today) is False
    assert unusual_here(s.con, WARBLER[0], today) is True  # out of season
    assert unusual_here(s.con, OWL[0], today) is True  # a vagrant: unlikely in every week
    assert unusual_here(s.con, JAY[0], today) is True  # not expected here at all
    news = classify(s.con, s.heard(*JAY, at(TODAY, "06:30")))
    assert news.kind == "unusual_here" and news.unusual and wanted("unusual", "unusual", news)
    assert compose.headline(news.as_dict()) == "Unusual here this week: Blue Jay"
    assert compose.reason(news.as_dict()) == "unusual for your area this week"


def test_possible_rarities_for_those_who_ask(station):
    s = station
    t = s.targets()
    asks = t.add(
        "webhook", "Asks", now_ms=NOW, secret={"url": "https://hooks.example/a"}, config={"possible": True}
    )
    quiet = t.add("webhook", "Doesn’t", now_ms=NOW, secret={"url": "https://hooks.example/b"})
    start_following(s)
    location = s.data.load().location

    def waits(sci, common, hhmm, *, hits=3, conf=0.9, clip=True, flags="less_likely") -> int:
        event = s.heard(sci, common, at(TODAY, hhmm), status="unconfirmed", conf=conf, hits=hits, flags=flags)
        if clip:
            s.repo.add_clip(
                event, f"{event}.opus", codec="opus", sample_rate=48000, duration_ms=6000, size_bytes=10
            )
        return event

    owl = waits(*OWL, "05:10")
    waits(*OWL, "05:40")  # the same bird again today: once is enough
    waits(*WARBLER, "06:00", hits=1, conf=0.6)  # too faint to have counted anyway
    waits("Corvus ossifragus", "Fish Crow", "06:05", clip=False)  # nothing to listen to
    waits("Passerina ciris", "Painted Bunting", "06:10", flags="out_of_range")  # set aside: no alert
    faint = s.heard("Sitta canadensis", "Red-breasted Nuthatch", at(TODAY, "06:20"), status="unconfirmed")
    assert faint  # unconfirmed for being faint, not for being less usual: nothing to tell
    assert delivery.follow(s.con, t.all(), NOW, TZ, location) == 1
    assert queued(s, asks) == [("Barred Owl", "possible")] and queued(s, quiet) == []

    payload = json.loads(s.con.execute("SELECT payload FROM outbox").fetchone()[0])
    message = compose.news_message([payload], "Oak Hill", TZ)
    assert (
        message["title"] == "Possibly a new bird, Barred Owl: listen and say"
        and message["path"] == f"/detections/{owl}"
    )
    assert (
        "less usual here at this time of year, so it won’t count until you listen and confirm it"
        in message["body"]
    )
    assert "confirmed" not in message["body"]
    # A bird nobody is to be told about stays quiet here too.
    crow = s.repo.ensure_species("Corvus ossifragus", "Fish Crow")
    s.repo.set_pref(crow, alerts="never")
    waits("Corvus ossifragus", "Fish Crow", "06:40")
    assert delivery.follow(s.con, t.all(), NOW, TZ, location) == 0
    # Nor is anyone told of a bird they have said no to in Review, or said is never here.
    grosbeak = s.repo.ensure_species("Coccothraustes vespertinus", "Evening Grosbeak")
    s.repo.settle_question(grosbeak, "dropped", now_ms=NOW)
    waits("Coccothraustes vespertinus", "Evening Grosbeak", "07:10")
    jay = s.repo.ensure_species(*JAY)
    s.repo.set_verdict(jay, "not_here", user_id=None, now_ms=NOW)
    waits(*JAY, "07:20")
    assert delivery.follow(s.con, t.all(), NOW, TZ, location) == 0


# -- sending: the link, the photo ------------------------------------------------------------------


def test_the_link_and_the_birds_photo_go_along(station):
    s = station
    s.data.save(s.data.load().model_copy(update={"photos": True, "web_address": "http://wrennie.local:8390"}))
    t = s.targets()
    hook = t.add("webhook", "Hook", now_ms=NOW, secret={"url": "https://hooks.example/a"})
    phone = t.add(
        "apprise",
        "Phone",
        now_ms=NOW,
        secret={"urls": "ntfy://oak-hill"},
        config={"photo": True, "title": "{bird}!"},
    )
    plain = t.add("apprise", "Plain", now_ms=NOW, secret={"urls": "ntfy://oak-hill-2"})
    start_following(s)
    event = s.heard(*WARBLER, at(TODAY, "06:10"))
    warbler = s.repo.ensure_species(*WARBLER)
    folder = s.data.photos / str(warbler)
    folder.mkdir(parents=True)
    (folder / "large.jpg").write_bytes(b"jpeg")
    s.con.execute(
        "INSERT INTO photos (species_id, status, title, files) VALUES (?, 'ok', 'File:Yellow Warbler (1).jpg', ?)",
        (warbler, json.dumps({"large": "large.jpg"})),
    )
    delivery.follow(s.con, t.all(), NOW, TZ, s.data.load().location)

    posted, told = [], []

    def opener(request, timeout=15):
        posted.append(json.loads(request.data))
        return FakeResponse(b"ok")

    class Notifier:
        def add(self, url):
            return True

        def notify(self, title, body, **extra):
            told.append((title, extra))
            return True

    send = delivery.sender(s.data, "Oak Hill", TZ, opener=opener, notifier=Notifier())
    assert delivery.deliver(s.con, t.all(), NOW, TZ, send)["sent"] == 3
    assert posted[0]["url"] == f"http://wrennie.local:8390/detections/{event}"
    assert posted[0]["photo_url"] == (
        "https://commons.wikimedia.org/wiki/Special:FilePath/Yellow%20Warbler%20%281%29.jpg?width=640"
    )
    assert told == [
        ("Yellow Warbler!", {"attach": str(folder / "large.jpg")}),
        ("Yellow Warbler is new here", {}),
    ]
    assert {hook, phone, plain} == {t_.id for t_ in t.all()}

    # The Test button shows a target's own wording, with the station's latest bird.
    told.clear()
    delivery.send_test(s.data, t.get(phone), "Oak Hill", TZ, notifier=Notifier())
    delivery.send_test(s.data, t.get(plain), "Oak Hill", TZ, notifier=Notifier())
    assert [title for title, _ in told] == ["Yellow Warbler!", "Hello from Oak Hill"]


def test_a_browser_alert_carries_the_photos_address(station):
    pytest.importorskip("cryptography")  # the station's own VAPID keys
    from wrennie.notify import push

    s = station
    s.data.save(s.data.load().model_copy(update={"photos": True}))
    t = s.targets()
    t.add("push", "Browsers and phones", now_ms=NOW, config={"photo": True})
    push.subscribe(s.con, None, "https://push.example/a", "p256dh-a", "auth-a", NOW)
    start_following(s)
    s.heard(*WARBLER, at(TODAY, "06:10"))
    warbler = s.repo.ensure_species(*WARBLER)
    (s.data.photos / str(warbler)).mkdir(parents=True)
    (s.data.photos / str(warbler) / "large.jpg").write_bytes(b"jpeg")
    s.con.execute(
        "INSERT INTO photos (species_id, status, title, files) VALUES (?, 'ok', 'File:W.jpg', ?)",
        (warbler, json.dumps({"large": "large.jpg"})),
    )
    delivery.follow(s.con, t.all(), NOW, TZ, s.data.load().location)
    sent = []

    def webpush(subscription_info, data, **_):
        sent.append(json.loads(data))

    send = delivery.sender(s.data, "Oak Hill", TZ, webpush=webpush)
    assert delivery.deliver(s.con, t.all(), NOW, TZ, send)["sent"] == 1
    assert sent[0]["image"] == f"/api/v2/species/{warbler}/photo?size=large"
    assert sent[0]["title"] == "Yellow Warbler is new here"

    # A message too long for a push service to carry is shortened, never refused.
    long = {"title": "T" * 400, "body": "Zaunkönig, zum ersten Mal ’ " * 400, "path": "/"}
    carried = push.fitted(long)
    told = json.loads(carried)
    assert len(carried) <= push.PAYLOAD_MAX and len(told["title"]) == 200
    assert told["body"].endswith("…") and told["body"].startswith("Zaunkönig, zum ersten Mal")
    short = {"title": "Fox Sparrow is new here", "body": "Heard at 6:12 AM.", "path": "/detections/7"}
    assert json.loads(push.fitted(short)) == short


# -- the uptime monitor ----------------------------------------------------------------------------


def test_an_uptime_monitor_hears_from_a_listening_station(station):
    s = station
    t = s.targets()
    with pytest.raises(TargetRejected, match="needs its address"):
        t.add("monitor", "Uptime", now_ms=NOW)
    with pytest.raises(TargetRejected, match="between 1 minute and a day"):
        t.add(
            "monitor",
            "Uptime",
            now_ms=NOW,
            secret={"url": "https://kuma.example/p/abc"},
            config={"every_minutes": 0},
        )
    monitor = t.add(
        "monitor", "Uptime Kuma", now_ms=NOW, secret={"url": "https://kuma.example/api/push/s3cret"}
    )
    public = t.get(monitor).public()
    assert public["url_set"] and "s3cret" not in json.dumps(public)

    asked = []

    def opener(request, timeout=10):
        asked.append((request.get_method(), request.full_url))
        return FakeResponse(b"ok")

    def engine(running=True, age_ms=5_000, heard=True, **more):
        # (a station that hears its microphone, unless ``heard`` says otherwise)
        source = {"state": "running", "last_audio_utc_ms": NOW - age_ms - 1_000}
        status = {"running": running, "updated_utc_ms": NOW - age_ms, "sources": [source] if heard else []}
        s.repo.set_meta("engine.status", json.dumps({**status, **more}))

    def tell(now=NOW, how=opener):
        return delivery.tell_monitors(s.con, t.all(), now, opener=how)

    assert tell() == 0 and not asked  # no engine has ever run here: silence
    engine()
    assert tell() == 1 and asked == [("GET", "https://kuma.example/api/push/s3cret")]
    assert tell(NOW + 60_000) == 0  # not for another five minutes
    engine(age_ms=-295_000)  # (the engine's word as of five minutes on)
    assert tell(NOW + 300_000) == 1
    for stopped in ({"running": False}, {"age_ms": 600_000}, {"waiting": "model"}):
        engine(**{"age_ms": -900_000, **stopped} if "age_ms" not in stopped else stopped)
        assert (
            tell(NOW + 900_000) == 0
        )  # stopped, gone quiet or waiting for BirdNET: its silence is the alarm
    # Up, but hearing nothing: the only stream went away (BirdNET-Pi's, when it is removed), or no
    # sound has come from it for a while. That is an alarm too.
    for deaf in (
        {"heard": False},
        {"sources": [{"state": "error", "message": "stream ended", "last_audio_utc_ms": NOW + 890_000}]},
        {"sources": [{"state": "running", "last_audio_utc_ms": NOW + 800_000}]},
    ):
        engine(age_ms=-900_000, **deaf)
        assert tell(NOW + 900_000) == 0
    assert len(asked) == 2
    # Paused from the app on purpose, it hears nothing, and that is no alarm. With nothing to listen
    # to (beside a BirdNET-Pi whose stream isn't set up, say) or every microphone turned off, it is.
    engine(age_ms=-600_000, heard=False, paused={"by": "sources", "until_utc_ms": None})
    assert tell(NOW + 600_000) == 0
    engine(age_ms=-600_000, heard=False, paused={"by": "pause", "until_utc_ms": None})
    assert tell(NOW + 600_000) == 1
    asked.pop()

    def down(request, timeout=10):
        raise urllib.error.URLError("[Errno 111] Connection refused")

    engine(age_ms=-900_000)
    assert tell(NOW + 900_000, down) == 0
    after = t.get(monitor)
    assert (
        after.failures == 1
        and "refused the connection" in after.last_error
        and "s3cret" not in after.last_error
    )

    # It gets no alerts, summaries or uploads; its Test button tells it now.
    start_following(s)
    s.heard(*WARBLER, at(TODAY, "06:10"))
    assert delivery.follow(s.con, t.all(), NOW, TZ, s.data.load().location) == 0
    assert delivery.summaries(s.con, t.all(), NOW, TZ, "Oak Hill") == 0
    delivery.send_test(s.data, t.get(monitor), "Oak Hill", TZ, opener=opener)
    assert len(asked) == 3
    with pytest.raises(ChannelError, match="answered 500"):
        channels.ping(
            t.get(monitor),
            opener=lambda request, timeout=10: type("R", (FakeResponse,), {"status": 500})(b""),
        )


# -- as BirdNET-Pi's owners had them ---------------------------------------------------------------


def test_a_birds_own_setting_decides_for_it():
    from wrennie.notify.news import News

    def news(kind, first=True):
        return News(kind, 1, 1, "x", "X", 0, TODAY, 0.9, None, first)

    repeat, first, back = news("repeat", False), news("first_of_day"), news("back")
    # Left as it was, a bird follows the place's level.
    assert [wanted(level, "unusual", back) for level in ("reports", "unusual", "firsts", "everything")] == [
        False,
        True,
        True,
        True,
    ]
    assert [wanted(level, "unusual", repeat) for level in ("reports", "unusual", "firsts", "everything")] == [
        False,
        False,
        False,
        True,
    ]
    # Its own setting decides, quieter than the level or louder (as in BirdNET-Pi).
    assert wanted("everything", "first_of_day", first) and not wanted("everything", "first_of_day", repeat)
    assert wanted("everything", "news", back) and not wanted("everything", "news", first)
    assert wanted("reports", "news", back) and wanted("reports", "every", repeat)
    assert wanted("reports", "first_of_day", first) and not wanted("reports", "first_ever", back)
    assert not wanted("everything", "never", news("first_ever"))


def test_a_bird_is_told_about_once_a_visit(station):
    s = station
    t = s.targets()
    every = t.add(
        "webhook",
        "Every visit",
        now_ms=NOW,
        level="everything",
        secret={"url": "https://hooks.example/x"},
        config={"gap_minutes": 0},
    )
    start_following(s)
    for hhmm in ("06:40", "06:42", "06:44", "06:55", "06:58"):  # two visits (five quiet minutes apart)
        s.heard(*CARDINAL, at(TODAY, hhmm))
    location = s.data.load().location
    delivery.follow(s.con, t.all(), NOW, TZ, location)
    assert [kind for _, kind in queued(s, every)] == ["first_of_day", "repeat"]
    assert s.con.execute(
        "SELECT json_extract(payload, '$.utc_ms') FROM outbox WHERE target_id = ? AND json_extract(payload, "
        "'$.kind') = 'repeat'",
        (every,),
    ).fetchone()[0] == at(TODAY, "06:55")
    # A station whose visits last longer: the same five detections are one visit.
    s.con.execute("DELETE FROM outbox")
    s.con.execute("DELETE FROM events WHERE local_date = ?", (TODAY,))
    s.con.execute("DELETE FROM meta WHERE key = ?", (delivery.CURSOR,))
    start_following(s)
    for hhmm in ("06:40", "06:42", "06:44", "06:55", "06:58"):
        s.heard(*CARDINAL, at(TODAY, hhmm))
    delivery.follow(s.con, t.all(), NOW, TZ, location, Counting(visit_gap_minutes=15))
    assert [kind for _, kind in queued(s, every)] == ["first_of_day"]


def test_only_the_reports_and_a_message_for_each_bird(station):
    s = station
    t = s.targets()
    reports = t.add(
        "webhook",
        "Reports",
        now_ms=NOW,
        level="reports",
        daily_summary=True,
        secret={"url": "https://hooks.example/r"},
    )
    each = t.add(
        "webhook",
        "Each bird",
        now_ms=NOW,
        level="everything",
        secret={"url": "https://hooks.example/e"},
        config={"one_per_bird": True},
    )
    start_following(s)
    owl = s.repo.ensure_species(*OWL)
    s.repo.set_pref(owl, alerts="every")  # a bird of its own choosing still comes
    s.heard(*WARBLER, at(TODAY, "06:10"))
    s.heard(*OWL, at(TODAY, "06:12"))
    delivery.follow(s.con, t.all(), NOW, TZ, s.data.load().location)
    assert queued(s, reports) == [("Barred Owl", "first_ever")]
    assert queued(s, each) == [("Yellow Warbler", "first_ever"), ("Barred Owl", "first_ever")]
    assert delivery.summaries(s.con, t.all(), NOW, TZ, "Oak Hill") == 1  # its summary still comes
    sent = []
    delivery.deliver(
        s.con, t.all(), NOW, TZ, lambda target, kind, payload, _: sent.append((target.name, kind))
    )
    assert sent.count(("Each bird", "news")) == 2  # one message a bird
    assert sent.count(("Reports", "news")) == 1 and ("Reports", "summary") in sent
    with pytest.raises(TargetRejected, match="yes or no"):
        t.update(each, {"config": {"one_per_bird": "yes"}})


def test_quiet_hours_that_end_when_they_start_are_none(station):
    s = station
    t = s.targets()
    phone = t.add(
        "webhook",
        "Phone",
        now_ms=NOW,
        quiet_from="00:00",
        quiet_to="00:00",
        secret={"url": "https://hooks.example/a"},
    )
    assert (t.get(phone).quiet_from, t.get(phone).quiet_to) == (None, None)
    assert t.update(phone, {"quiet_from": "22:00", "quiet_to": "06:30"}).quiet_to == "06:30"
    assert t.update(phone, {"quiet_to": "22:00"}).quiet_from is None
    # One kept before: never a whole day held back.
    s.con.execute("UPDATE notify_targets SET quiet_from = '07:00', quiet_to = '07:00' WHERE id = ?", (phone,))
    assert delivery.quiet_until(t.get(phone), at(TODAY, "12:00"), TZ) is None


def test_birdweather_uploads_have_no_hourly_limit(station):
    s = station
    t = s.targets()
    bw = t.add("birdweather", "BirdWeather", now_ms=NOW, secret={"token": "abcdef1234567890"})
    for i in range(delivery.PER_HOUR + 20):
        delivery.enqueue(s.con, bw, "upload", f"bw:{i}", {"event_id": i}, NOW)
    sent = []

    def send(target, kind, payload, _):
        sent.append(payload["event_id"])

    first = delivery.deliver(s.con, t.all(), NOW, TZ, send)
    assert first["sent"] == delivery.UPLOADS_PER_RUN and first["waiting"] == 40 - delivery.UPLOADS_PER_RUN
    now = NOW
    while len(sent) < 40:
        now += 10_000
        delivery.deliver(s.con, t.all(), now, TZ, send)
    assert sorted(sent) == list(range(40)) and now - NOW < 60_000  # all of them within a minute


def test_apprise_reads_addresses_as_apprise_does(station):
    read = channels.apprise_addresses
    assert read("ntfy://yard?tags=bird,house") == (["ntfy://yard?tags=bird,house"], [])
    assert read("mailto://me:pw@gmail.com?to=a@x.com,b@y.com")[0] == [
        "mailto://me:pw@gmail.com?to=a@x.com,b@y.com"
    ]
    assert read("# mine\n; old\n\nphone, tablet=ntfy://one ntfy://two,tgram://bot/chat\n=pover://u@t") == (
        ["ntfy://one", "ntfy://two", "tgram://bot/chat", "pover://u@t"],
        [],
    )
    assert read("include http://example.com/more.txt\nnot an address\nntfy://ok") == (
        ["ntfy://ok"],
        ["include http://example.com/more.txt", "not an address"],
    )
    assert channels.is_apprise_yaml("version: 1\nurls:\n  - ntfy://x") and not channels.is_apprise_yaml(
        "ntfy://x"
    )

    class Notifier:
        def __init__(self):
            self.urls, self.sent = [], []

        def add(self, url):
            if url.startswith("myplugin://"):  # one of BirdNET-Pi's own Apprise plugins
                return False
            self.urls.append(url)
            return True

        def notify(self, title, body):
            self.sent.append(title)
            return True

    t = station.targets()
    both = t.get(
        t.add(
            "apprise", "Phone", now_ms=NOW, secret={"urls": "myplugin://secret-token\nntfy://yard?tags=a,b"}
        )
    )
    notifier = Notifier()
    channels.apprise(both, compose.test_message("Oak Hill"), station="Oak Hill", notifier=notifier)
    assert notifier.urls == ["ntfy://yard?tags=a,b"] and notifier.sent  # the rest still get it
    only = t.get(t.add("apprise", "Plugin", now_ms=NOW, secret={"urls": "myplugin://secret-token"}))
    with pytest.raises(ChannelError, match="recognize the address myplugin://…") as told:
        channels.apprise(only, compose.test_message("Oak Hill"), station="Oak Hill", notifier=Notifier())
    assert "secret-token" not in str(told.value)
    with pytest.raises(TargetRejected, match="at least one Apprise address"):
        t.add("apprise", "Comments", now_ms=NOW, secret={"urls": "# ntfy://not-yet\n; nothing"})


def test_the_test_button_says_what_apprise_left_out(station):
    s = station
    app = create_app(s.data, clock=lambda: NOW)
    admin = signed_in(app, s.data)

    class Notifier:
        def add(self, url):
            return True

        def notify(self, title, body):
            return True

    app.state.wrennie.notify_channels = {"notifier": Notifier()}
    made = admin.post(
        "/api/v2/notify/targets",
        json={"kind": "apprise", "secret": {"urls": "include http://example.com/x.txt\nntfy://yard"}},
    ).json()["target"]
    tested = admin.post(f"/api/v2/notify/targets/{made['id']}/test").json()
    assert tested["ok"] and tested["message"] == (
        "Sent. Check that it arrived. (“include http://…” isn’t an address, so it was left out.)"
    )
    assert (
        admin.patch(f"/api/v2/notify/targets/{made['id']}", json={"level": "reports"}).json()["target"][
            "level"
        ]
        == "reports"
    )
    owl = s.repo.ensure_species(*OWL)
    assert admin.post(f"/api/v2/species/{owl}/prefs", json={"alerts": "news"}).status_code == 200
    assert admin.get(f"/api/v2/species/{owl}").json()["prefs"]["alerts"] == "news"


def test_alert_choices_come_through_the_schema_change(tmp_path):
    """Targets and the outbox survive the change that brought "reports" and "news", and quiet
    hours that ended when they started are cleared on the way."""
    from wrennie.store import connect
    from wrennie.store.db import available_migrations

    con = connect(tmp_path / "old.db")
    for version, _, sql in available_migrations():
        if version >= 15:
            break
        con.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {version};\nCOMMIT;")
    con.execute(
        "INSERT INTO notify_targets (kind, name, level, quiet_from, quiet_to, created_utc_ms) "
        "VALUES ('apprise', 'Old', 'firsts', '00:00', '00:00', 1), ('webhook', 'Night', 'unusual', '22:00', '06:00', 1)"
    )
    con.execute(
        "INSERT INTO outbox (target_id, kind, dedupe_key, payload, next_attempt_utc_ms, expires_utc_ms, "
        "created_utc_ms) VALUES (1, 'news', 'k1', '{}', 1, 9, 1)"
    )
    from wrennie.store.db import migrate

    migrate(con)
    assert [
        tuple(r) for r in con.execute("SELECT level, quiet_from, quiet_to FROM notify_targets ORDER BY id")
    ] == [
        ("firsts", None, None),
        ("unusual", "22:00", "06:00"),
    ]
    assert con.execute("SELECT count(*) FROM outbox").fetchone()[0] == 1
    con.execute("UPDATE notify_targets SET level = 'reports' WHERE id = 1")


# -- weather from the station's own sensors --------------------------------------------------------


class Assistant:
    """A stand-in Home Assistant: answers /api/states/<entity> to whoever brings its token."""

    def __init__(self, states: dict, token: str = "tok") -> None:
        self.states, self.token, self.asked = states, token, []

    def __call__(self, request, timeout=10):
        self.asked.append(request.full_url)
        if request.get_header("Authorization") != f"Bearer {self.token}":
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)
        entity = request.full_url.rsplit("/", 1)[1]
        if entity not in self.states:
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)
        return io.BytesIO(json.dumps(self.states[entity]).encode())


GARDEN = {
    "sensor.garden_temperature": {"state": "61.7", "attributes": {"unit_of_measurement": "°F"}},
    "weather.home": {
        "state": "cloudy",
        "attributes": {
            "temperature": 14.0,
            "temperature_unit": "°C",
            "wind_speed": 18.0,
            "wind_speed_unit": "km/h",
            "wind_bearing": 270,
        },
    },
    "sensor.broken": {"state": "unavailable", "attributes": {}},
}
HA = "http://homeassistant.local:8123"


def test_reading_the_stations_own_sensors():
    ha = Assistant(GARDEN)
    both = weather.read_sensors(ha, HA, "tok", "sensor.garden_temperature", "weather.home")
    # The thermometer chosen for it beats the weather entity's own temperature; °F and km/h are converted.
    assert both == {"temp_c": 16.5, "condition_code": 3, "wind_ms": 5.0, "wind_dir": 270}
    assert ha.asked == [f"{HA}/api/states/weather.home", f"{HA}/api/states/sensor.garden_temperature"]
    assert weather.read_sensors(ha, HA, "tok", weather="weather.home")["temp_c"] == 14.0
    assert weather.read_sensors(ha, HA, "tok", "sensor.garden_temperature") == {"temp_c": 16.5}
    assert fmt.fill(weather.describe(both), US) == "62°F, cloudy, wind 11 mph"

    for args, says in (
        ((HA, "wrong", "sensor.garden_temperature"), "didn't accept the token. Check it"),
        ((HA, "tok", "sensor.pond"), "doesn’t know sensor.pond"),
        ((HA, "tok", "sensor.broken"), "isn’t giving a temperature right now (it says “unavailable”)"),
        ((HA, "", "sensor.garden_temperature"), "needs a token"),
        (("", "tok", "sensor.garden_temperature"), "Enter Home Assistant’s address"),
    ):
        with pytest.raises(weather.SensorError, match=says.replace("(", r"\(").replace(")", r"\)")):
            weather.read_sensors(ha, *args)

    def nowhere(request, timeout=10):
        raise urllib.error.URLError("[Errno -2] Name or service not known")

    with pytest.raises(weather.SensorError, match="address couldn’t be found"):
        weather.read_sensors(nowhere, HA, "tok", "sensor.garden_temperature")


def test_a_sensor_home_assistant_has_not_heard_from_is_left_out():
    """As BirdNET-Pi did: a thermometer whose battery ran flat days ago isn't the weather now."""
    now = round(dt.datetime(2026, 10, 1, 12, 0, tzinfo=dt.UTC).timestamp() * 1000)

    def at(hours_ago: float) -> str:
        return (dt.datetime(2026, 10, 1, 12, 0, tzinfo=dt.UTC) - dt.timedelta(hours=hours_ago)).isoformat()

    states = {
        "sensor.fresh": {**GARDEN["sensor.garden_temperature"], "last_reported": at(0.2)},
        "sensor.flat": {"state": "12.3", "attributes": {"unit_of_measurement": "°C"}, "last_updated": at(3)},
        "weather.home": {**GARDEN["weather.home"], "last_reported": at(0.5)},
        "weather.stale": {**GARDEN["weather.home"], "last_updated": at(30)},
        "weather.gone": {"state": "unavailable", "attributes": {"temperature": 30.0}},
    }
    ha = Assistant(states)
    read = weather.read_sensors
    assert read(ha, HA, "tok", "sensor.fresh", now_ms=now) == {"temp_c": 16.5}
    with pytest.raises(weather.SensorError, match="sensor.flat hasn’t reported for 3 hours"):
        read(ha, HA, "tok", "sensor.flat", now_ms=now)
    # A flat thermometer beside a working weather entity: the weather entity's own temperature.
    assert read(ha, HA, "tok", "sensor.flat", "weather.home", now_ms=now)["temp_c"] == 14.0
    with pytest.raises(
        weather.SensorError, match="Nothing up to date from Home Assistant: weather.stale hasn’t"
    ):
        read(ha, HA, "tok", weather="weather.stale", now_ms=now)
    with pytest.raises(weather.SensorError, match="weather.gone says it is unavailable"):
        read(ha, HA, "tok", weather="weather.gone", now_ms=now)
    assert read(ha, HA, "tok", "sensor.fresh", "weather.gone", now_ms=now) == {"temp_c": 16.5}
    # A wind's bearing as a point of the compass.
    states["weather.home"]["attributes"] = {**states["weather.home"]["attributes"], "wind_bearing": "SW"}
    assert read(ha, HA, "tok", weather="weather.home", now_ms=now)["wind_dir"] == 225


def test_what_the_sensors_measured_stays_whatever_open_meteo_says(station):
    s = station
    location = s.data.load().location
    hour = at(TODAY, "08:10")
    weather.store_reading(s.con, {"temp_c": 16.0, "wind_ms": 4.0, "wind_dir": 270}, TZ, hour, location)
    weather.store_reading(s.con, {"temp_c": 17.0, "condition_code": 3}, TZ, hour + 20 * 60_000, location)
    row = dict(
        s.con.execute(
            "SELECT * FROM weather_hourly WHERE local_date = ? AND local_hour = 8", (TODAY,)
        ).fetchone()
    )
    assert (row["temp_c"], row["wind_ms"], row["condition_code"]) == (
        16.5,
        4.0,
        3,
    )  # averaged; the sky is the latest
    assert (row["own"], row["own_n"], row["source"], row["is_day"]) == (
        "sky=1,temp=2,wind=1",
        2,
        "home-assistant",
        1,
    )
    # A sensor that reports only now and then is averaged over its own readings, not the hour's.
    weather.store_reading(s.con, {"temp_c": 18.0, "wind_ms": 6.0}, TZ, hour + 40 * 60_000, location)
    third = s.con.execute(
        "SELECT temp_c, wind_ms, own, own_n FROM weather_hourly WHERE local_date = ? AND local_hour = 8",
        (TODAY,),
    ).fetchone()
    assert tuple(third) == (17.0, 5.0, "sky=1,temp=3,wind=2", 3)

    # Open-Meteo's hourly estimate fills the hours the sensors didn't cover, and only those fields.
    start = int(dt.datetime.fromisoformat(f"{TODAY}T12:00:00+00:00").timestamp())  # 07:00 in Chicago
    answer = {
        "hourly": {
            "time": [start, start + 3600],
            "temperature_2m": [9.0, 10.0],
            "weather_code": [61, 61],
            "is_day": [1, 1],
            "wind_speed_10m": [1.0, 1.0],
            "wind_direction_10m": [90, 90],
        }
    }
    assert weather.store(s.con, answer, TZ, at(TODAY, "09:00")) == 2
    rows = {
        r["local_hour"]: (r["temp_c"], r["condition_code"], r["wind_ms"], r["wind_dir"], r["source"])
        for r in s.con.execute("SELECT * FROM weather_hourly WHERE local_date = ?", (TODAY,))
    }
    assert rows == {7: (9.0, 61, 1.0, 90, "open-meteo"), 8: (17.0, 3, 5.0, 270, "home-assistant")}
    # A thermometer alone: Open-Meteo still gives that hour its sky and wind.
    weather.store_reading(s.con, {"temp_c": 20.0}, TZ, at(TODAY, "07:30"), location)
    weather.store(s.con, answer, TZ, at(TODAY, "09:00"))
    seven = s.con.execute(
        "SELECT temp_c, condition_code, wind_ms, own FROM weather_hourly WHERE local_hour = 7"
    ).fetchone()
    assert tuple(seven) == (20.0, 61, 1.0, "temp=1")


def test_the_token_never_follows_a_redirect():
    """An address that sends the station on elsewhere is refused, and the other place never sees
    the token (two stand-ins on this machine; nothing leaves it)."""
    import http.server
    import threading

    seen: list[dict] = []

    class Elsewhere(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(dict(self.headers))
            body = json.dumps({"state": "20", "attributes": {"unit_of_measurement": "°C"}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Elsewhere)

    class SendsOn(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{other.server_port}{self.path}")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    front = http.server.ThreadingHTTPServer(("127.0.0.1", 0), SendsOn)
    for server in (other, front):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(weather.SensorError, match="That address redirects to another one"):
            weather.read_sensors(
                weather.open_sensors,
                f"http://127.0.0.1:{front.server_port}",
                "made-up-token",
                "sensor.garden_temperature",
            )
        assert seen == []
        direct = weather.read_sensors(
            weather.open_sensors,
            f"http://127.0.0.1:{other.server_port}",
            "made-up-token",
            "sensor.garden_temperature",
        )
        assert direct == {"temp_c": 20.0} and seen[0]["Authorization"] == "Bearer made-up-token"
    finally:
        for server in (front, other):
            server.shutdown()
            server.server_close()


def test_the_sensors_job_and_their_settings(station):
    s = station
    assert weather.run_sensors(s.data, opener=Assistant(GARDEN)) == "no sensors of its own"
    settings = s.data.load().model_copy(
        update={
            "home_assistant": HomeAssistant(
                url=HA + "/", temperature="sensor.garden_temperature", weather="weather.home"
            )
        }
    )
    assert settings.home_assistant.url == HA  # tidied
    s.data.save(settings)
    with pytest.raises(RuntimeError, match="needs a token"):
        weather.run_sensors(s.data, now_ms=NOW, opener=Assistant(GARDEN))
    SecretStore(s.data.root).save({"home_assistant": {"token": "tok"}})
    assert weather.run_sensors(s.data, now_ms=NOW, opener=Assistant(GARDEN)) == "read temperature, sky, wind"
    assert s.con.execute("SELECT temp_c, own FROM weather_hourly").fetchone()[:] == (
        16.5,
        "sky=1,temp=1,wind=1",
    )
    for bad in (
        {"url": "homeassistant.local"},
        {"temperature": "garden temperature"},
        {"weather": "Weather.Home"},
    ):
        with pytest.raises(ValueError):
            HomeAssistant(**bad)
    with pytest.raises(ValueError, match="web address"):
        Settings(web_address="wrennie.local")
    assert Settings(web_address=" http://wrennie.local:8390/ ").web_address == "http://wrennie.local:8390"
    assert Settings(web_address="").web_address is None


# -- in the app ------------------------------------------------------------------------------------


def _save(client, change):
    current = client.get("/api/v2/settings").json()
    body = {k: v for k, v in current.items() if k not in ("revision", "applied_revision")}
    change(body)
    return client.put("/api/v2/settings", json={"revision": current["revision"], "settings": body})


def test_alert_wording_and_birds_in_the_app(station):
    s = station
    s.heard(*WARBLER, at(TODAY, "06:10"))
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin, member = signed_in(app, s.data), signed_in(app, s.data, "member")
    assert member.post("/api/v2/notify/preview", json={}).status_code == 403
    assert member.get("/api/v2/notify/birds").status_code == 403

    listing = admin.get("/api/v2/notify/targets").json()
    assert listing["available"]["monitor"] and listing["defaults"] == {"gap_minutes": 30, "every_minutes": 5}
    assert [p["name"] for p in listing["placeholders"]][:3] == ["bird", "scientific", "reason"]
    assert listing["web_address"] is None and listing["photos"] is True  # (on as a station comes)

    # A preview: the station's latest bird in these words, and a few at once; nothing is sent.
    shown = admin.post(
        "/api/v2/notify/preview",
        json={"title": "{bird} at {station}", "body": "{reason}, {time} {link}{oops}", "many_line": "{bird}"},
    ).json()
    assert shown["one"] == {"title": "Yellow Warbler at Oak Hill", "body": "new here, 6:10 AM {oops}"}
    assert shown["several"]["body"].splitlines() == ["Yellow Warbler", "Carolina Wren", "Gray Catbird"]
    assert shown["unknown"] == ["oops"] and shown["link"] is False and shown["bird"] == "Yellow Warbler"
    usual = admin.post("/api/v2/notify/preview", json={}).json()
    assert usual["one"]["title"] == "Yellow Warbler is new here" and "{{" not in json.dumps(usual)

    # A target with wording of its own; an unknown placeholder is refused in plain words.
    made = admin.post(
        "/api/v2/notify/targets",
        json={
            "kind": "webhook",
            "name": "Hook",
            "secret": {"url": "https://hooks.example/a"},
            "config": {"title": "{bird}!"},
        },
    ).json()["target"]
    assert made["config"] == {"title": "{bird}!"}
    refused = admin.patch(f"/api/v2/notify/targets/{made['id']}", json={"config": {"body": "{nope}"}})
    assert refused.status_code == 422 and "{nope}" in refused.json()["detail"]
    changed = admin.patch(
        f"/api/v2/notify/targets/{made['id']}",
        json={"config": {"title": "", "gap_minutes": 0, "possible": True}},
    ).json()["target"]
    assert changed["config"] == {"gap_minutes": 0, "possible": True}
    monitor = admin.post(
        "/api/v2/notify/targets",
        json={
            "kind": "monitor",
            "name": "Uptime",
            "secret": {"url": "https://kuma.example/p/abc"},
            "config": {"every_minutes": 2},
        },
    ).json()["target"]
    assert monitor["kind"] == "monitor" and monitor["url_set"] and monitor["config"] == {"every_minutes": 2}

    # Birds no one is told about, and the list for a station that hears about only some.
    assert admin.get("/api/v2/notify/birds").json() == {"mode": "all", "never": [], "listed": []}
    birds = admin.post("/api/v2/notify/birds", json={"sci_name": WARBLER[0], "never": True}).json()
    assert [b["common_name"] for b in birds["never"]] == ["Yellow Warbler"]
    birds = admin.post("/api/v2/notify/birds", json={"sci_name": CARDINAL[0], "listed": True}).json()
    assert [b["common_name"] for b in birds["listed"]] == ["Northern Cardinal"]
    birds = admin.post("/api/v2/notify/birds", json={"sci_name": WARBLER[0], "never": False}).json()
    assert birds["never"] == [] and birds["listed"]
    assert admin.post("/api/v2/notify/birds", json={"sci_name": "Dog", "listed": True}).status_code == 422
    saved = _save(admin, lambda body: body["alerts"].update(birds="listed"))
    assert saved.status_code == 200 and [e["key"] for e in saved.json()["effects"]] == ["api"]
    assert admin.get("/api/v2/notify/birds").json()["mode"] == "listed"
    # A member may still choose a bird's alerts on its page, the new mode included.
    cardinal = s.repo.ensure_species(*CARDINAL)
    assert (
        member.post(f"/api/v2/species/{cardinal}/prefs", json={"alerts": "first_ever"}).json()["alerts"]
        == "first_ever"
    )


def test_home_assistant_and_the_web_address_in_the_app(station):
    s = station
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    app.state.wrennie.sensor_opener = Assistant(GARDEN, "long-lived-abc")
    admin, member = signed_in(app, s.data), signed_in(app, s.data, "member")
    sensors = {"url": HA, "temperature": "sensor.garden_temperature", "weather": "weather.home"}
    assert member.post("/api/v2/settings/home-assistant/test", json=sensors).status_code == 403
    tried = admin.post(
        "/api/v2/settings/home-assistant/test", json={**sensors, "token": "long-lived-abc"}
    ).json()
    assert tried["ok"] and tried["message"] == "Home Assistant says: 62°F, cloudy, wind 11 mph."
    wrong = admin.post("/api/v2/settings/home-assistant/test", json={**sensors, "token": "nope"}).json()
    assert not wrong["ok"] and "didn't accept the token. Check it" in wrong["message"]
    assert not admin.post("/api/v2/settings/home-assistant/test", json=sensors).json()[
        "ok"
    ]  # no token stored yet
    odd = admin.post(
        "/api/v2/settings/home-assistant/test", json={**sensors, "url": "ha.local", "token": "long-lived-abc"}
    ).json()
    assert not odd["ok"] and "should look like http://homeassistant.local:8123" in odd["message"]

    # Saved: the token goes to the secret store, and the app only ever learns that one is set.
    saved = _save(
        admin,
        lambda body: body.update(
            home_assistant={**sensors, "token": "long-lived-abc"},
            web_address=HA.replace("8123", "8390") + "/",
        ),
    )
    assert saved.status_code == 200, saved.text
    settings = saved.json()["settings"]
    assert settings["home_assistant"] == {**sensors, "token_set": True} and "long-lived" not in saved.text
    assert settings["web_address"] == "http://homeassistant.local:8390"
    assert SecretStore(s.data.root).home_assistant() == {"token": "long-lived-abc"}
    assert admin.post("/api/v2/settings/home-assistant/test", json=sensors).json()["ok"]  # the stored one now
    assert _save(admin, lambda body: body.update(station_name="Oak Hill North")).status_code == 200
    assert SecretStore(s.data.root).home_assistant() == {
        "token": "long-lived-abc"
    }  # sent back untouched: kept
    cleared = _save(admin, lambda body: body["home_assistant"].update(token=""))
    assert cleared.json()["settings"]["home_assistant"]["token_set"] is False
    assert SecretStore(s.data.root).home_assistant() == {}
    bad = _save(admin, lambda body: body.update(web_address="wrennie.local"))
    assert bad.status_code == 422 and bad.json()["errors"][0]["field"] == "web_address"
    for odd_token in (12345, "x" * 5000):
        refused = _save(admin, lambda body, t=odd_token: body["home_assistant"].update(token=t))
        assert refused.status_code == 422 and refused.json()["errors"][0]["field"] == "home_assistant.token"
    fields = [
        json.loads(r[0])["fields"]
        for r in s.con.execute("SELECT detail FROM audit_log WHERE action = 'settings_changed' ORDER BY id")
    ]
    assert "home_assistant.token" in fields[0] and "home_assistant.token" in fields[-1]
