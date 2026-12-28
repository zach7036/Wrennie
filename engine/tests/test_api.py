import datetime as dt
import shutil
import sqlite3

import pytest
from fastapi.testclient import TestClient

from tests.conftest import signed_in
from wrennie.api import create_app
from wrennie.api.app import sse_messages
from wrennie.demo import seed_demo
from wrennie.models.base import ModelInfo
from wrennie.settings import DataDir
from wrennie.store import Repository, connect, migrate
from wrennie.store.queries import RESETTLED
from wrennie.timeutil import local_stamp, local_to_utc_ms, to_utc_ms, zone

# 8:41 AM in St. Louis on September 28, 2026: the moment the design prototype shows.
NOW = to_utc_ms(dt.datetime(2026, 9, 28, 8, 41, tzinfo=zone("America/Chicago")))


@pytest.fixture(scope="module")
def station(tmp_path_factory):
    data = DataDir(tmp_path_factory.mktemp("demo"))
    seed_demo(data, days=30, now_ms=NOW)
    return data


@pytest.fixture
def client(station):
    return signed_in(create_app(station, clock=lambda: NOW), station)


def test_station(client):
    body = client.get("/api/v2/station").json()
    assert body["name"] == "Maple Lane" and body["local_date"] == "2026-09-28"
    sunrise = dt.datetime.fromtimestamp(body["sun"]["sunrise_utc_ms"] / 1000, zone("America/Chicago"))
    assert dt.time(6, 45) <= sunrise.time() <= dt.time(7, 5)


def test_now(client):
    body = client.get("/api/v2/now").json()
    assert body["local_date"] == "2026-09-28"
    assert body["hero"] and body["hero"]["start_utc_ms"] <= NOW
    assert body["today"]["species"] >= 8 and body["today"]["first_song"]
    names = {s["sci_name"]: s for s in body["species"]}
    assert names["Zonotrichia albicollis"]["badge"] == "new"
    assert names["Sitta canadensis"]["badge"] == "back"
    kinds = {s["kind"] for s in body["stories"]}
    assert {"first_ever", "back_after"} <= kinds
    assert body["review_count"] == 3  # (one bird waits for a yes, two are new)
    assert all(len(s["hours"]) == 24 for s in body["species"])


def test_species_list_and_detail(client):
    listing = client.get("/api/v2/species").json()
    assert listing["total"] >= 12 and len(listing["items"][0]["weeks"]) == 52
    cardinal = next(s for s in listing["items"] if s["sci_name"] == "Cardinalis cardinalis")
    detail = client.get(f"/api/v2/species/{cardinal['species_id']}").json()
    assert detail["stats"]["days_heard"] >= 25
    assert len(detail["rhythm"]) == 24 and max(detail["rhythm"]) > 0
    assert detail["best_recordings"] and detail["best_recordings"][0]["clip"]["pinned"]
    assert client.get("/api/v2/species/999999").status_code == 404


def test_day_journal(client):
    body = client.get("/api/v2/days/2026-09-27").json()
    assert body["summary"]["species"] >= 8
    firsts = [lane["visits"][0]["start_utc_ms"] for lane in body["lanes"]]
    assert firsts == sorted(firsts)
    assert client.get("/api/v2/days/yesterday").status_code == 422


def test_events_page_backwards_in_the_order_they_were_heard(client):
    first = client.get("/api/v2/events", params={"limit": 5}).json()
    assert len(first["items"]) == 5 and first["next_before_id"] and first["next_before_ms"]
    times = [e["start_utc_ms"] for e in first["items"]]
    assert times == sorted(times, reverse=True)
    cursor = {"limit": 5, "before_ms": first["next_before_ms"], "before_id": first["next_before_id"]}
    second = client.get("/api/v2/events", params=cursor).json()
    assert max(e["start_utc_ms"] for e in second["items"]) <= min(times)
    assert not {e["id"] for e in first["items"]} & {e["id"] for e in second["items"]}
    legacy = client.get("/api/v2/events", params={"limit": 5, "before_id": first["next_before_id"]}).json()
    assert [e["id"] for e in legacy["items"]] == [e["id"] for e in second["items"]]


def test_the_feed_leaves_out_what_cannot_be_played_or_counted(client):
    feed = client.get("/api/v2/events", params={"limit": 200, "feed": True}).json()["items"]
    assert feed and all(e["status"] in ("confirmed", "verified") or e["clip"] for e in feed)
    assert all(e["status"] != "rejected" for e in feed)


def test_the_detection_log_can_ask_for_what_counted_and_what_did_not(client):
    """Everything heard is one list; what counted and what didn't are its two halves, with nothing
    in both and nothing in neither."""
    everything = client.get("/api/v2/events", params={"limit": 200}).json()["items"]
    counted = client.get("/api/v2/events", params={"limit": 200, "counted": True}).json()["items"]
    held = client.get("/api/v2/events", params={"limit": 200, "held": True}).json()["items"]
    assert held and all(e["status"] in ("unconfirmed", "rejected") for e in held)
    assert counted and all(e["status"] in ("confirmed", "verified") for e in counted)
    # (Each is the newest 200 of its kind: the newest of everything is those two, shuffled together.)
    ids = [e["id"] for e in everything]
    assert [e["id"] for e in counted if e["id"] in ids] == [
        e["id"] for e in everything if e["status"] in ("confirmed", "verified")
    ]
    assert [e["id"] for e in held if e["id"] in ids] == [
        e["id"] for e in everything if e["status"] in ("unconfirmed", "rejected")
    ]
    # What it takes to count is said to everyone who can read the log, to explain each line by.
    detection = client.get("/api/v2/settings").json()["detection"]
    assert (detection["min_hits"], detection["single_hit_conf"]) == (2, 0.85)


def test_clips_are_served_with_a_media_type(client):
    body = client.get("/api/v2/events", params={"limit": 100}).json()
    with_clip = next(e for e in body["items"] if e["clip"])
    audio = client.get(with_clip["clip"]["url"])
    assert audio.status_code == 200 and audio.headers["content-type"].startswith("audio/")
    assert len(audio.content) > 1000
    without = next(e for e in body["items"] if not e["clip"])
    assert client.get(f"/api/v2/clips/{without['id']}").status_code == 404


def test_review_flow(client):
    queue = client.get("/api/v2/review/queue").json()
    assert queue["total"] == 3 and all(i["clip"] and i["recording"] for i in queue["items"])
    # Yesterday's faint goldfinch calls are one visit, to be answered as one.
    faint = client.get("/api/v2/events", params={"species_id": _id_of(client, "American Goldfinch")}).json()
    finch = [e for e in faint["items"] if e["status"] == "unconfirmed"]
    assert len(finch) == 3
    item = queue["items"][0]
    ok = client.post(
        "/api/v2/reviews", json={"event_id": item["id"], "verdict": "yes", "request_id": "t-1"}
    ).json()
    assert ok["status"] == "verified" and not ok["replayed"]
    again = client.post(
        "/api/v2/reviews", json={"event_id": item["id"], "verdict": "yes", "request_id": "t-1"}
    )
    assert again.json()["replayed"]
    clash = client.post(
        "/api/v2/reviews", json={"event_id": item["id"], "verdict": "no", "request_id": "t-1"}
    )
    assert clash.status_code == 409
    undone = client.post(f"/api/v2/reviews/{ok['review_id']}/undo").json()
    assert undone["status"] == item["status"]  # back to what it was before the check
    assert client.post("/api/v2/reviews", json={"event_id": 10**9, "verdict": "yes"}).status_code == 404
    assert (
        client.post("/api/v2/reviews", json={"event_id": item["id"], "verdict": "maybe"}).status_code == 422
    )


def _id_of(client, name: str) -> int:
    return next(
        i["species_id"] for i in client.get("/api/v2/species").json()["items"] if i["common_name"] == name
    )


def test_species_preferences(client):
    sid = client.get("/api/v2/species").json()["items"][0]["species_id"]
    prefs = client.post(f"/api/v2/species/{sid}/prefs", json={"favorite": True, "alerts": "every"}).json()
    assert prefs["favorite"] == 1 and prefs["alerts"] == "every"


def test_health(client):
    body = client.get("/api/v2/health").json()
    from wrennie.store.db import available_migrations

    assert body["database"]["schema_version"] == len(available_migrations())
    assert body["database"]["events"] > 100
    assert body["status"] == "idle"  # no engine has run against the demo station
    assert body["clips"]["count"] > 10 and body["clips"]["bytes"] > 10_000


def test_settings_summary_hides_source_details(station):
    from wrennie.settings import Settings, Source

    settings = Settings(
        station_name="Maple Lane",
        sources=[Source(name="Roof", kind="stream", url="rtsp://user:hunter2-pw@cam.local/audio")],
    )
    app = create_app(station, settings=settings, clock=lambda: NOW)
    body = signed_in(app, station, "viewer").get("/api/v2/settings").json()
    assert body["sources"] == [{"name": "Roof", "kind": "stream", "enabled": True}]
    assert "hunter2" not in str(body) and body["live_audio"] is True
    full = signed_in(app, station).get("/api/v2/settings").json()  # an admin sees what to change...
    roof = full["sources"][0]
    assert roof["url"] == "rtsp://cam.local/audio" and roof["username"] == "user" and roof["password_set"]
    assert "hunter2" not in str(full)  # ...but never a password


def test_live_stream_messages(station):
    con = connect(station.db_path)
    latest = con.execute("SELECT max(id) FROM events").fetchone()[0]
    messages, last = sse_messages(con, latest - 3)
    assert len(messages) == 3 and last == latest
    assert messages[0].startswith(f"id: {latest - 2}\nevent: detection\ndata: {{")
    assert sse_messages(con, latest) == ([], latest)
    con.close()


def test_openapi_document(client):
    spec = client.get("/api/openapi.json").json()
    assert "/api/v2/now" in spec["paths"] and "/api/v2/reviews" in spec["paths"]


def test_species_list_explains_each_bird(client):
    listing = client.get("/api/v2/species").json()
    assert len(listing["listening_weeks"]) == 52 and listing["first_listening_date"]
    birds = {s["sci_name"]: s for s in listing["items"]}
    assert birds["Strix varia"]["night"] and birds["Catharus ustulatus"]["night"]
    assert not birds["Cardinalis cardinalis"]["night"]
    assert (
        birds["Cardinalis cardinalis"]["heard_today"] and birds["Cardinalis cardinalis"]["days_last_7"] >= 5
    )
    assert "confirmed" in birds["Strix varia"] and listing["waiting"] >= 1


def test_species_detail_facts(client):
    listing = client.get("/api/v2/species").json()["items"]
    cardinal = next(s for s in listing if s["sci_name"] == "Cardinalis cardinalis")
    detail = client.get(f"/api/v2/species/{cardinal['species_id']}").json()
    stats = detail["stats"]
    assert -90 <= stats["first_song_vs_sunrise_min"] <= 180
    assert stats["rank_30d"] >= 1 and stats["visits_today"] >= 1 and not stats["night"]
    assert set(detail["monthly"]) == {"2026", "2025"} and len(detail["monthly"]["2026"]) == 12
    assert detail["monthly"]["2026"][8] > 0 and detail["monthly"]["2025"][8] is None
    assert detail["presence"]["heard_today"]
    owl = next(s for s in listing if s["sci_name"] == "Strix varia")
    owl_stats = client.get(f"/api/v2/species/{owl['species_id']}").json()["stats"]
    assert owl_stats["night"] and owl_stats["first_song_vs_sunrise_min"] is None


def test_day_journal_has_sun_times(client):
    sun = client.get("/api/v2/days/2026-09-27").json()["sun"]
    assert sun["sunrise_utc_ms"] < sun["solar_noon_utc_ms"] < sun["sunset_utc_ms"]
    assert client.get("/api/v2/station").json()["first_listening_date"] <= "2026-08-29"


def test_notes(client):
    sid = client.get("/api/v2/species").json()["items"][0]["species_id"]
    note = client.post(f"/api/v2/species/{sid}/notes", json={"body": "  Nesting in the lilac.  "}).json()
    assert note["body"] == "Nesting in the lilac." and note["created_utc_ms"] == NOW
    notes = client.get(f"/api/v2/species/{sid}").json()["notes"]
    assert notes[0]["id"] == note["id"]
    assert client.post(f"/api/v2/species/{sid}/notes", json={"body": ""}).status_code == 422
    assert client.post("/api/v2/species/999999/notes", json={"body": "x"}).status_code == 404
    assert client.delete(f"/api/v2/notes/{note['id']}").json() == {"deleted": note["id"]}
    assert client.delete(f"/api/v2/notes/{note['id']}").status_code == 404


def test_serves_the_web_app(station, tmp_path):
    web = tmp_path / "build"
    (web / "_app" / "immutable").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><title>Wrennie</title>", encoding="utf-8")
    (web / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (web / "_app" / "immutable" / "app.abc123.js").write_text("export {}", encoding="utf-8")
    app = signed_in(create_app(station, clock=lambda: NOW, web_dir=web), station)
    for path in ("/", "/journal/2026-09-27", "/birds/3"):
        page = app.get(path)
        assert page.status_code == 200 and "<title>Wrennie</title>" in page.text
    asset = app.get("/_app/immutable/app.abc123.js")
    assert asset.status_code == 200 and "immutable" in asset.headers["cache-control"]
    assert app.get("/favicon.svg").text == "<svg/>"
    assert app.get("/api/v2/nothing-here").status_code == 404
    assert app.get("/api/v2/station").json()["name"] == "Maple Lane"
    assert app.get("/../settings.json").status_code in (200, 404)  # never a file outside the build
    assert "Maple Lane" not in app.get("/..%2Fwrennie.json").text


def test_birdnet_pis_own_addresses_lead_here(station, tmp_path):
    """Once Wrennie answers where BirdNET-Pi did, the links people kept still go somewhere: an old
    alert's detection opens its page here, its pages open the app, and its API and live stream say
    where they went. (Nothing is said about a detection to whoever asks: its page asks for sign-in.)"""
    web = tmp_path / "build"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>Wrennie</title>", encoding="utf-8")
    app = TestClient(create_app(station, clock=lambda: NOW, web_dir=web), follow_redirects=False)
    name = "House_Sparrow-57-2026-04-21-birdnet-12:36:18.mp3"
    con = connect(station.db_path)
    try:
        event = con.execute("SELECT id FROM events ORDER BY id LIMIT 1").fetchone()[0]
        con.execute("INSERT INTO legacy_detections (file_name, event_id) VALUES (?, ?)", (name, event))
        for path in (
            f"/?filename={name}",
            f"/By_Date/2026-04-21/House_Sparrow/{name}",
            f"/By_Date/2026-04-21/House_Sparrow/{name}.png",
        ):
            answer = app.get(path)
            assert answer.status_code == 302 and answer.headers["location"] == f"/detections/{event}", path
        assert app.get("/?filename=Nobody-50-2026-01-01-birdnet-00:00:00.mp3").headers["location"] == "/"
        assert app.get("/views.php?view=Overview").headers["location"] == "/"
        assert app.get("/").status_code == 200  # the app itself, as ever
    finally:
        con.execute("DELETE FROM legacy_detections WHERE file_name = ?", (name,))
        con.close()
    stream = app.get("/stream")
    assert stream.status_code == 410 and "Play in other apps" in stream.text
    for method in ("get", "post"):
        old = getattr(app, method)("/api/v1/detections/recent?limit=1")
        assert old.status_code == 410 and "/api/v2" in old.json()["detail"]


def test_journal_visits_know_their_recordings(client):
    body = client.get("/api/v2/days/2026-09-28").json()
    visits = [v for lane in body["lanes"] for v in lane["visits"]]
    assert all("clip_event_id" in v for v in visits)
    recorded = [v for v in visits if v["clip_event_id"]]
    assert recorded
    clip = client.get(f"/api/v2/clips/{recorded[0]['clip_event_id']}")
    assert clip.status_code == 200
    assert len(body["weather"]) == 24 and all(w["temp_c"] is not None for w in body["weather"])


def test_live_audio(station):
    import asyncio

    import numpy as np

    from wrennie.api.app import pcm_stream
    from wrennie.audio.ring import RingBuffer
    from wrennie.engine import LiveSource

    ring = RingBuffer(48000 * 2)
    ring.write(np.full(48000, 0.5, dtype=np.float32))
    src = LiveSource("Test mic", 48000, ring, lambda i: 1_000_000 + i * 1000 // 48000)
    app = signed_in(create_app(station, clock=lambda: NOW, live=lambda: [src]), station)
    info = app.get("/api/v2/live").json()
    assert info["available"] and info["sources"] == [{"index": 0, "name": "Test mic", "rate": 48000}]
    assert app.get("/api/v2/live/audio", params={"source": 1}).status_code == 404

    async def first_chunks():
        polls = 0

        async def disconnected():
            nonlocal polls
            polls += 1
            return polls > 1

        return [chunk async for chunk in pcm_stream(src, 24000, disconnected)]

    chunks = asyncio.run(first_chunks())
    assert len(chunks) == 1 and len(chunks[0]) == 24000 * 2
    assert np.frombuffer(chunks[0], "<i2")[0] == 16383

    separate = signed_in(create_app(station, clock=lambda: NOW), station).get("/api/v2/live").json()
    assert separate == {"available": False, "reason": "separate", "sources": []}


def test_a_no_takes_out_one_recording_and_never_here_the_rest(tmp_path):
    data = DataDir(tmp_path / "station")
    data.root.mkdir()
    con = connect(data.db_path)
    migrate(con)
    repo = Repository(con)
    tz = zone("America/Chicago")
    source = repo.ensure_source("mic", "alsa", {})
    model = repo.ensure_model(ModelInfo("fake", "1", 48000, 3.0))
    jay = repo.ensure_species("Cyanocitta cristata", "Blue Jay")
    ids = []
    for day in ("2026-09-25", "2026-09-26", "2026-09-27"):
        ms = local_to_utc_ms(day, "07:00:00", tz)
        ids.append(
            repo.insert_event(
                species_id=jay,
                source_id=source,
                model_id=model,
                start_ms=ms,
                end_ms=ms + 3000,
                stamp=local_stamp(ms, tz),
                max_conf=0.9,
                mean_conf=0.9,
                hits=2,
            )
        )
    con.close()
    client = signed_in(create_app(data, clock=lambda: NOW), data)

    def statuses():
        return [client.get(f"/api/v2/events/{i}").json()["status"] for i in ids]

    said = client.post("/api/v2/reviews", json={"event_id": ids[0], "verdict": "no"}).json()
    assert statuses() == ["rejected", "confirmed", "confirmed"]  # a no is about that recording alone
    assert said["changed"] == dict.fromkeys(said["changed"], 0)
    # Whether the bird is never here is its owner's to say, and takes the rest out.
    held = client.post(f"/api/v2/species/{jay}/verdict", json={"verdict": "not_here"}).json()
    assert held["changed"]["doubted"] == 2 and statuses() == ["rejected", "unconfirmed", "unconfirmed"]
    assert client.get("/api/v2/review/queue").json()["total"] == 0  # and nothing is asked of it
    # A yes to one of its recordings says it is here after all: the newer word stands.
    again = client.post("/api/v2/reviews", json={"event_id": ids[1], "verdict": "yes"}).json()
    assert statuses() == ["rejected", "verified", "confirmed"] and again["changed"]["restored"] == 1
    assert client.get(f"/api/v2/species/{jay}").json()["stats"]["verdict"] is None
    heard = client.get("/api/v2/species").json()["items"][0]
    assert heard["common_name"] == "Blue Jay" and heard["days_last_7"] == 2


def test_health_names_the_last_counted_bird_in_local_time(client):
    db = client.get("/api/v2/health").json()["database"]
    last = client.get("/api/v2/events", params={"limit": 1, "feed": True}).json()["items"][0]
    counted = client.get("/api/v2/events", params={"limit": 50}).json()["items"]
    newest_counted = max(e["start_utc_ms"] for e in counted if e["status"] in ("confirmed", "verified"))
    assert db["last_event_utc_ms"] == newest_counted and db["last_event_local_date"] == last["local_date"]


def test_now_tells_the_night_and_yesterday(client):
    now = client.get("/api/v2/now").json()
    assert now["night"]["calls"] > 50 and now["night"]["species"][0]["common_name"] == "Swainson’s Thrush"
    assert now["yesterday"]["local_date"] == "2026-09-27" and now["yesterday"]["species"] >= 8
    hero = now["hero"]
    assert hero["local_date"] == "2026-09-28" and hero["day_events"] == hero["events_today"] >= 1


def test_the_hero_counts_its_own_day(station):
    after_midnight = to_utc_ms(dt.datetime(2026, 9, 29, 0, 30, tzinfo=zone("America/Chicago")))
    now = signed_in(create_app(station, clock=lambda: after_midnight), station).get("/api/v2/now").json()
    hero = now["hero"]
    assert now["today"]["species"] == 0 and hero["events_today"] == 0
    assert hero["local_date"] == "2026-09-28" and hero["day_events"] >= 1 and hero["day_visits"] >= 1


def test_movement_matches_insights(client):
    body = client.get("/api/v2/movement").json()
    arrivals = {a["sci_name"]: a for a in body["arrivals"]}
    assert arrivals["Zonotrichia albicollis"]["first_ever"]  # arrived today, a month after listening began
    assert arrivals["Coccothraustes vespertinus"]["common_name"] == "Evening Grosbeak"
    migration = client.get("/api/v2/insights/migration").json()
    assert body == {k: migration[k] for k in ("arrivals", "leaving", "departed")}


def test_responses_say_how_long_they_took_and_json_is_compressed(client):
    station = client.get("/api/v2/station")
    assert station.headers["server-timing"].startswith("app;dur=")
    species = client.get("/api/v2/species", headers={"Accept-Encoding": "gzip"})
    assert species.headers["content-encoding"] == "gzip" and species.json()["items"]
    item = next(e for e in client.get("/api/v2/events", params={"limit": 100}).json()["items"] if e["clip"])
    audio = client.get(item["clip"]["url"], headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in audio.headers  # recordings go as they are


def test_the_live_feed_hands_each_new_detection_to_every_page(station, tmp_path):
    import asyncio
    import shutil

    from wrennie.api.livefeed import LiveFeed

    shutil.copytree(station.root, tmp_path / "live", ignore=shutil.ignore_patterns("clips"))
    db = tmp_path / "live" / "wrennie.db"
    con = connect(db)
    first_id = con.execute("SELECT max(id) FROM events").fetchone()[0]

    def detection(offset_ms):
        con.execute(
            "INSERT INTO events (species_id, source_id, model_id, start_utc_ms, end_utc_ms, tz_offset_min, "
            "local_date, local_hour, max_conf, mean_conf, hits, auto_status, status, origin) SELECT species_id, "
            "source_id, model_id, start_utc_ms + ?, end_utc_ms + ?, tz_offset_min, local_date, local_hour, max_conf, "
            "mean_conf, hits, auto_status, status, origin FROM events WHERE id = ?",
            (offset_ms, offset_ms, first_id),
        )
        return con.execute("SELECT max(id) FROM events").fetchone()[0]

    async def scenario():
        feed = LiveFeed(db, poll_s=5.0)  # slow rounds: a detection is seen at once only because of ring()
        stop = asyncio.Event()

        async def disconnected():
            return stop.is_set()

        async def collect(last_id, into):
            async for message in feed.stream(disconnected, last_id):
                if message.startswith("id:"):
                    into.append(int(message.splitlines()[0][4:]))

        a, b, c = [], [], []
        tasks = [
            asyncio.create_task(collect(None, a)),
            asyncio.create_task(collect(None, b)),
            asyncio.create_task(collect(str(first_id - 2), c)),  # a page reconnecting after a gap
        ]
        await asyncio.sleep(0.3)
        new_id = await asyncio.to_thread(detection, 1000)
        feed.ring()
        await asyncio.sleep(0.4)
        stop.set()
        await asyncio.gather(*tasks)
        await feed.close()
        return new_id, a, b, c

    new_id, a, b, c = asyncio.run(scenario())
    con.close()
    assert a == b == [new_id]
    assert c == [first_id - 1, first_id, new_id]


def test_a_page_left_while_its_stream_is_reading_ends_the_read_first(station, tmp_path, monkeypatch):
    """Leaving a page cancels its stream but not a read already begun. The database was closed under
    that read, which now and then took the whole program down, listening included."""
    import asyncio
    import threading
    import time

    from wrennie.api import livefeed

    shutil.copyfile(station.db_path, tmp_path / "wrennie.db")
    order, begun = [], threading.Event()

    class Watched(sqlite3.Connection):
        def close(self):
            order.append("closed")
            super().close()

    def opened(path):
        return sqlite3.connect(path, check_same_thread=False, factory=Watched)

    def slow(con):
        begun.set()
        time.sleep(0.3)
        order.append("read")
        return con.execute("SELECT coalesce(max(id), 0) FROM events").fetchone()[0]

    monkeypatch.setattr(livefeed, "connect", opened)
    monkeypatch.setattr(livefeed, "_newest", slow)

    async def scenario():
        feed = livefeed.LiveFeed(tmp_path / "wrennie.db")
        monkeypatch.setattr(feed, "_ensure_running", lambda: None)  # (the page's own reading alone)

        async def here():
            return False

        async def page():
            async for _ in feed.stream(here, None):
                pass

        task = asyncio.create_task(page())
        assert await asyncio.to_thread(begun.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())  # (which waits for the threads it began)
    assert order == ["read", "closed"]


def test_the_birds_weeks_and_night_birds_agree_with_the_long_way_round(client, station):
    import datetime as dt_

    from wrennie.store.queries import _is_night_bird, night_species

    listing = client.get("/api/v2/species").json()
    con = connect(station.db_path)
    rows = con.execute(
        "SELECT species_id, local_date FROM daily_species WHERE local_date >= '2026-01-01'"
    ).fetchall()
    expected: dict[int, list[int]] = {}
    listening: dict[int, set[str]] = {}
    for sid, day in rows:
        week = min(51, (dt_.date.fromisoformat(day).timetuple().tm_yday - 1) // 7)
        expected.setdefault(sid, [0] * 52)[week] += 1
        listening.setdefault(week, set()).add(day)
    for item in listing["items"]:
        assert item["weeks"] == expected.get(item["species_id"], [0] * 52), item["common_name"]
    assert listing["listening_weeks"] == [len(listening.get(w, ())) for w in range(52)]
    today = dt_.date(2026, 9, 28)
    night = night_species(con, today)
    assert night and all(
        _is_night_bird(con, i["species_id"], today) == (i["species_id"] in night) for i in listing["items"]
    )
    con.close()


def test_your_word_on_a_whole_bird(tmp_path):
    data = DataDir(tmp_path / "station")
    data.root.mkdir()
    con = connect(data.db_path)
    migrate(con)
    repo = Repository(con)
    tz = zone("America/Chicago")
    source = repo.ensure_source("mic", "alsa", {})
    model = repo.ensure_model(ModelInfo("fake", "1", 48000, 3.0))
    owl = repo.ensure_species("Strix varia", "Barred Owl")
    ids = []
    for day in ("2026-09-25", "2026-09-26"):  # heard twice on a station moved from since, never counted
        ms = local_to_utc_ms(day, "02:00:00", tz)
        ids.append(
            repo.insert_event(
                species_id=owl,
                source_id=source,
                model_id=model,
                start_ms=ms,
                end_ms=ms + 3000,
                stamp=local_stamp(ms, tz),
                max_conf=0.8,
                mean_conf=0.8,
                hits=1,
                status="unconfirmed",
                origin="import",
            )
        )
    con.close()
    app = create_app(data, clock=lambda: NOW)
    member = signed_in(app, data, "member")
    assert (
        signed_in(app, data, "viewer")
        .post(f"/api/v2/species/{owl}/verdict", json={"verdict": "here"})
        .status_code
        == 403
    )
    assert member.post(f"/api/v2/species/{owl}/verdict", json={"verdict": "perhaps"}).status_code == 422
    assert member.post("/api/v2/species/9999/verdict", json={"verdict": "here"}).status_code == 404
    answer = member.post(f"/api/v2/species/{owl}/verdict", json={"verdict": "here"}).json()
    assert answer == {
        "verdict": "here",
        "changed": {**dict.fromkeys(RESETTLED, 0), "established": 2},
        "days": 2,
    }
    assert [member.get(f"/api/v2/events/{i}").json()["status"] for i in ids] == ["confirmed", "confirmed"]
    detail = member.get(f"/api/v2/species/{owl}").json()
    assert detail["stats"]["verdict"] == "here" and detail["stats"]["days_heard"] == 2
    audit = signed_in(app, data).get("/api/v2/audit").json()["items"]
    assert any(a["action"] == "species_verdict" and a["detail"].get("verdict") == "here" for a in audit)
    # Taken back: the detections wait again.
    back = member.delete(f"/api/v2/species/{owl}/verdict").json()
    assert back["verdict"] is None and back["changed"]["withdrawn"] == 2
    assert member.get("/api/v2/species").json()["items"] == []


def test_what_the_demo_asks_about(tmp_path):
    """The demo shows each of Review's questions: a bird only possible at this time of year, waiting
    for a yes, and three new ones that count already. Two that wait have nothing left to play, and two
    that were unlikely are set aside."""
    data = DataDir(tmp_path / "quiet")
    seed_demo(data, now_ms=NOW)  # (the whole year: a station a month old finds its winter birds new)
    app = signed_in(create_app(data, clock=lambda: NOW), data)
    queue = app.get("/api/v2/review/queue").json()
    by = {i["common_name"]: i for i in queue["items"]}
    assert {name: (i["kind"], i["counts"]) for name, i in by.items()} == {
        "Pileated Woodpecker": ("waiting", False),
        "Evening Grosbeak": ("new", True),
        "Purple Finch": ("new", True),
        "Olive-sided Flycatcher": ("new", True),
    }
    assert queue["items"][0]["common_name"] == "Pileated Woodpecker"  # what waits for a yes comes first
    assert 10 <= by["Pileated Woodpecker"]["likely_then"] < 50 <= by["Purple Finch"]["likely_then"]
    assert all(app.get(i["clip"]["url"]).status_code == 200 for i in queue["items"])
    like = by["Purple Finch"]["like"]
    assert (like["common_name"], 5 <= like["times"] <= 8) == ("House Finch", True)
    assert app.get(like["recording"]["clip"]["url"]).status_code == 200
    assert {o["common_name"] for o in queue["others"]} == {"Common Nighthawk", "Veery"}
    assert app.get("/api/v2/now").json()["review_count"] == queue["total"] == 4
    aside = app.get("/api/v2/review/aside").json()
    assert {(a["common_name"], a["detections"]) for a in aside["items"]} == {
        ("Painted Bunting", 2),
        ("Swainson’s Warbler", 1),
    }
    listing = app.get("/api/v2/species").json()
    assert listing["waiting"] == 3
    counted = {i["common_name"]: i["confirmed"] for i in listing["items"]}
    assert not {"Pileated Woodpecker", "Painted Bunting", "Veery"} & set(counted)
    assert counted["Purple Finch"] is False and any(counted.values())


def test_what_a_share_links_visitor_is_not_told(tmp_path):
    """Not the exact place, which the sun's times used to give away to a few metres; not what people
    wrote; and not who answered in Review."""
    import math

    from tests.test_notify import NOW as THEN
    from tests.test_notify import TODAY, Station, at
    from wrennie.settings import Location
    from wrennie.sun import sun_json

    s = Station(tmp_path)
    home = (41.23456, -93.65432)  # (made up)
    s.data.save(
        s.data.load().model_copy(
            update={"location": Location(latitude=home[0], longitude=home[1], timezone="America/Chicago")}
        )
    )
    owl = s.heard("Strix varia", "Barred Owl", at(TODAY, "05:00"))
    bird = s.repo.ensure_species("Strix varia")
    s.repo.add_note("nobody is home until Sunday", species_id=bird)
    s.repo.add_note("the neighbour's radio", event_id=owl)
    app = create_app(s.data, clock=lambda: THEN, run_jobs=False)
    admin = signed_in(app, s.data)
    assert admin.post("/api/v2/reviews", json={"event_id": owl, "verdict": "yes"}).status_code == 200
    link = admin.post("/api/v2/share-links", json={"label": "A friend"}).json()
    friend = TestClient(app)
    friend.post("/api/v2/auth/share", json={"token": link["path"].split("/")[-1]})

    station = friend.get("/api/v2/station").json()
    # The sun's times are those of the place as it is shown: they say nothing more than it does.
    day, tz = dt.date.fromisoformat(station["local_date"]), zone("America/Chicago")
    shown = sun_json(day, station["latitude"], station["longitude"], tz)
    assert station["sun"] == shown and friend.get("/api/v2/now").json()["day"]["sun"] == shown
    assert math.dist((station["latitude"], station["longitude"]), home) > 0.001
    assert friend.get(f"/api/v2/species/{bird}").json()["notes"] == []
    seen = friend.get(f"/api/v2/detections/{owl}").json()
    assert seen["notes"] == [] and [r["by"] for r in seen["reviews"]] == [None]
    # Its own people still read all of it.
    assert len(admin.get(f"/api/v2/species/{bird}").json()["notes"]) == 1
    own = admin.get(f"/api/v2/detections/{owl}").json()
    assert len(own["notes"]) == 1 and own["reviews"][0]["by"] == "Test admin"


def test_the_day_another_model_began_to_name_the_birds(tmp_path):
    """A station whose history came over from another app says from which day Wrennie listened, for
    the charts to mark; one that has always been Wrennie's has no such day."""
    from tests.test_notify import NOW as THEN
    from tests.test_notify import TODAY, Station, at, day

    s = Station(tmp_path)
    s.heard("Strix varia", "Barred Owl", at(TODAY, "05:00"))
    app = create_app(s.data, clock=lambda: THEN, run_jobs=False)
    viewer = signed_in(app, s.data, "viewer")

    def moved() -> str | None:
        return viewer.get("/api/v2/station").json()["moved_on"]

    assert moved() is None
    s.repo.add_listening([(day(-8), 14, s.source, 1800.0), (TODAY, 5, s.source, 3600.0)])
    assert moved() is None  # (nothing came over)
    s.heard("Strix varia", "Barred Owl", at(day(-30), "05:00"), origin="import")
    assert moved() == day(-8)
