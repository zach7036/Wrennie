"""Times, numbers, temperatures and wind written each reader's way (wrennie/fmt.py), the station's
defaults for it (Settings → Appearance & units) and each person's own choices (their account)."""

from __future__ import annotations

import datetime as dt
import json
import re

import pytest
from fastapi.testclient import TestClient

from tests.conftest import api_routes, signed_in
from wrennie import fmt
from wrennie.api import create_app
from wrennie.auth import AuthStore
from wrennie.demo import seed_demo
from wrennie.fmt import Formats
from wrennie.insights import snapshots
from wrennie.settings import Appearance, DataDir, Location, Settings
from wrennie.store import connect
from wrennie.timeutil import to_utc_ms, zone

NOW = to_utc_ms(dt.datetime(2026, 9, 28, 8, 41, tzinfo=zone("America/Chicago")))


def test_values_are_written_the_readers_way():
    text = (
        f"First song at {fmt.at(5 * 60 + 58)}, last at {fmt.at(20 * 60 + 5)}: {fmt.count(12345)} calls, "
        f"{fmt.count(1234.56, 1)} an hour, {fmt.degrees(21.4)} and {fmt.wind(5.2)}."
    )
    assert fmt.fill(text, Formats()) == (
        "First song at 5:58 AM, last at 8:05 PM: 12,345 calls, 1,234.6 an hour, 21°C and 19 km/h."
    )
    assert fmt.fill(text, Formats("24", "comma", "f", "mph")) == (
        "First song at 05:58, last at 20:05: 12.345 calls, 1.234,6 an hour, 71°F and 12 mph."
    )
    assert fmt.fill(text, Formats("24", "space", "c", "ms")) == (
        "First song at 05:58, last at 20:05: 12 345 calls, 1 234,6 an hour, 21°C and 5 m/s."
    )
    assert fmt.fill(f"{fmt.at(0)} to {fmt.at(12 * 60)}", Formats()) == "12:00 AM to 12:00 PM"
    assert fmt.at(1440 + 61) == fmt.at(61)  # past midnight wraps round


def test_small_whole_numbers_need_no_filling_in():
    assert fmt.count(0) == "0" and fmt.count(999) == "999" and fmt.count(-12) == "-12"
    assert fmt.count(-0.2) == "0"
    assert fmt.count(1000) == "{{n|1000}}" and fmt.fill(fmt.count(-1234567), Formats()) == "-1,234,567"
    assert fmt.fill(fmt.count(0.5, 1), Formats(numbers="comma")) == "0,5"


def test_text_that_only_looks_like_a_token_is_left_alone():
    for text in ("{{t|nope}}", "{{x|1}}", "{{n|12:30}}", "{{t|25:99}}", "{{ t|06:12 }}", "a {{ b }} c"):
        assert fmt.fill(text, Formats()) == text
        assert fmt.fill_bytes(text.encode(), Formats()) == text.encode()


def test_a_message_is_filled_all_the_way_down():
    message = {"title": f"Up at {fmt.at(372)}", "items": [{"body": fmt.count(4321), "n": 3}], "path": "/"}
    assert fmt.fill_deep(message, Formats("24", "comma")) == {
        "title": "Up at 06:12",
        "items": [{"body": "4.321", "n": 3}],
        "path": "/",
    }


def test_json_stays_json():
    body = json.dumps({"a": f"at {fmt.at(372)}, {fmt.count(1234567)} birds"}).encode()
    for formats in (Formats(), Formats("24", "space"), Formats("24", "comma")):
        assert json.loads(fmt.fill_bytes(body, formats))["a"] == fmt.fill(
            f"at {fmt.at(372)}, {fmt.count(1234567)} birds", formats
        )


def test_the_stations_place_sets_what_is_automatic():
    assert fmt.customs("America/Chicago") == Formats("12", "point", "f", "mph")
    assert fmt.customs("US/Central") == Formats("12", "point", "f", "mph")  # an old name for the same place
    assert fmt.customs("Europe/Berlin") == Formats("24", "comma", "c", "kmh")
    assert fmt.customs("Europe/Paris") == Formats("24", "space", "c", "kmh")
    assert fmt.customs("Europe/London") == Formats("24", "point", "c", "mph")
    assert fmt.customs("Australia/Sydney") == Formats("12", "point", "c", "kmh")
    assert fmt.customs("UTC") == Formats()  # no place: as Wrennie has always written
    assert fmt.country("Asia/Kolkata") == "IN" and fmt.country("Nowhere/Special") is None


def test_what_the_station_chose_comes_before_its_place():
    berlin = Settings(location=Location(latitude=52.5, longitude=13.4, timezone="Europe/Berlin"))
    assert fmt.station_formats(berlin) == Formats("24", "comma", "c", "kmh")
    chosen = berlin.model_copy(update={"appearance": Appearance(clock="12", temperature="f")})
    assert fmt.station_formats(chosen) == Formats("12", "comma", "f", "kmh")


def test_what_the_app_asks_for_wins():
    base = Formats()
    assert fmt.from_header(None, base) is base and fmt.from_header("", base) is base
    assert fmt.from_header("clock=24; numbers=comma", base) == Formats("24", "comma")
    assert fmt.from_header("clock=13;wind=knots;bogus=1;temperature", base) is base  # nonsense is ignored
    assert fmt.from_header(fmt.header(Formats("24", "space", "f", "ms")), base) == Formats(
        "24", "space", "f", "ms"
    )


# -- the API ---------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def station(tmp_path_factory):
    data = DataDir(tmp_path_factory.mktemp("demo"))
    seed_demo(data, days=40, now_ms=NOW)
    return data


@pytest.fixture
def client(station):
    return signed_in(create_app(station, clock=lambda: NOW, run_jobs=False), station)


def _sample(path: str) -> str:
    return re.sub(
        r"\{(\w+)\}",
        lambda m: "2026-09-27" if "date" in m.group(1) else ("rhythm" if m.group(1) == "topic" else "1"),
        path,
    )


TWELVE = re.compile(r"\b\d{1,2}:\d{2} [AP]M\b")
STREAMS = ("/api/v2/stream", "/api/v2/live/audio", "/api/v2/live/listen.mp3")


def test_no_token_ever_reaches_whoever_asks(client, station):
    """Every answer the app can ask for, each way round: no raw token, and the clock asked for."""
    paths = sorted(
        {_sample(path) for method, path in api_routes(client.app) if method == "GET"} - set(STREAMS)
    )
    paths += [
        f"/api/v2/insights/{topic}" for topic in ("migration", "records", "trends", "weather", "station")
    ]
    assert "/api/v2/now" in paths and "/api/v2/insights" in paths
    seen_times = 0
    for path in paths:
        usual = client.get(path)
        other = client.get(path, headers={"X-Wrennie-Formats": "clock=24;numbers=space"})
        for response in (usual, other):
            # (what is sent as a file, a full backup say, is nobody's sentence: its bytes are its own)
            if response.headers.get("content-type", "").startswith(("application/json", "text/")):
                assert "{{" not in response.text, path
        if usual.headers.get("content-type", "").startswith("application/json"):
            assert (
                int(usual.headers["content-length"]) == len(usual.content)
                or "content-encoding" in usual.headers
            )
            if TWELVE.search(usual.text):
                seen_times += 1
                assert not TWELVE.search(other.text), path
    assert seen_times >= 3  # Today's stories and Insights' findings do write times


def test_now_tells_its_stories_in_the_readers_clock(client):
    usual = client.get("/api/v2/now").json()["stories"]
    assert usual and any(TWELVE.search(s["body"]) for s in usual)  # Maple Lane is in the US
    other = client.get("/api/v2/now", headers={"X-Wrennie-Formats": "clock=24"}).json()["stories"]
    assert [s["title"] for s in usual] == [s["title"] for s in other]
    assert not any(TWELVE.search(s["body"]) for s in other)
    assert any(re.search(r"\b\d{2}:\d{2}\b", s["body"]) for s in other)


def test_stored_insights_keep_tokens_so_each_reader_gets_their_own(client, station):
    client.get("/api/v2/insights/rhythm")
    con = connect(station.db_path)
    try:
        stored = snapshots.read(con, "topic:rhythm")
    finally:
        con.close()
    assert stored is not None and "{{t|" in json.dumps(stored.body)


def test_a_program_without_choices_gets_the_stations_way(station):
    """No header: the station's own choices, and where it has none, the customs of its place."""
    app = create_app(station, clock=lambda: NOW, run_jobs=False)
    client = signed_in(app, station)
    assert any(TWELVE.search(s["body"]) for s in client.get("/api/v2/now").json()["stories"])
    ctx = app.state.wrennie
    before = ctx.settings
    try:
        ctx.settings = before.model_copy(update={"appearance": Appearance(clock="24")})
        assert not any(TWELVE.search(s["body"]) for s in client.get("/api/v2/now").json()["stories"])
    finally:
        ctx.settings = before


def test_your_own_choices(client, station):
    start = client.get("/api/v2/me/prefs").json()
    assert start["prefs"] == {} and start["station"]["clock"] is None
    assert start["usual"] == "clock=12;numbers=point;temperature=f;wind=mph"  # Maple Lane is in the US
    saved = client.put(
        "/api/v2/me/prefs", json={"prefs": {"clock": "24", "temperature": "c", "theme": "dark", "wind": None}}
    ).json()
    assert saved["prefs"] == {"clock": "24", "temperature": "c", "theme": "dark"}
    assert client.get("/api/v2/auth/me").json()["appearance"]["prefs"] == saved["prefs"]
    # Saving replaces: a choice left out goes back to following the station.
    assert client.put("/api/v2/me/prefs", json={"prefs": {"detail": "detailed"}}).json()["prefs"] == {
        "detail": "detailed"
    }
    assert client.put("/api/v2/me/prefs", json={"prefs": {"clock": "13"}}).status_code == 422
    # Listening aids are kept with the account too.
    aids = {"pitch": -12, "boost_db": 6, "low_cut_hz": 500, "high_cut_hz": 0}
    kept = client.put("/api/v2/me/prefs", json={"prefs": {"detail": "detailed", "listening": aids}}).json()
    assert kept["prefs"]["listening"] == aids
    assert client.put("/api/v2/me/prefs", json={"prefs": {"listening": {"pitch": -40}}}).status_code == 422
    client.put("/api/v2/me/prefs", json={"prefs": {"detail": "detailed"}})
    assert client.get("/api/v2/me/prefs").json()["prefs"] == {"detail": "detailed"}
    # Each person has their own.
    other = signed_in(client.app, station, role="viewer")
    assert other.get("/api/v2/me/prefs").json()["prefs"] == {}
    assert other.put("/api/v2/me/prefs", json={"prefs": {"numbers": "comma"}}).json()["prefs"] == {
        "numbers": "comma"
    }
    assert client.get("/api/v2/me/prefs").json()["prefs"] == {"detail": "detailed"}
    client.put("/api/v2/me/prefs", json={"prefs": {}})


def test_a_choice_that_no_longer_exists_is_dropped(client, station):
    con = connect(station.db_path)
    try:
        store = AuthStore(con)
        me = next(u for u in store.users() if u["name"] == "test-admin")
        store.set_prefs(me["id"], {"clock": "24", "numbers": "roman", "gone": True}, now_ms=NOW)
    finally:
        con.close()
    assert client.get("/api/v2/me/prefs").json()["prefs"] == {"clock": "24"}
    client.put("/api/v2/me/prefs", json={"prefs": {}})


def test_a_visitor_sees_the_stations_choices_and_keeps_their_own_on_the_device(station):
    app = create_app(station, clock=lambda: NOW, run_jobs=False)
    admin = signed_in(app, station)
    link = admin.post("/api/v2/share-links", json={"label": "Family", "can_listen": False}).json()
    visitor = TestClient(app)
    token = link["path"].rsplit("/", 1)[-1]
    me = visitor.post("/api/v2/auth/share", json={"token": token}).json()
    assert me["kind"] == "guest" and me["appearance"]["prefs"] == {}
    assert visitor.get("/api/v2/me/prefs").json()["station"]["theme"] is None
    visitor.headers["X-CSRF-Token"] = me["csrf"]
    assert visitor.put("/api/v2/me/prefs", json={"prefs": {"clock": "24"}}).status_code == 403
    # Nobody signed in still learns how the station looks (its sign-in page uses the theme).
    assert TestClient(app).get("/api/v2/auth/me").json()["appearance"]["station"]["theme"] is None


def test_the_stations_choices_are_settings(tmp_path):
    data = DataDir(tmp_path / "station")
    data.save(Settings(location=Location(latitude=48.1, longitude=11.6, timezone="Europe/Berlin")))
    from wrennie.store import migrate

    con = connect(data.db_path)
    migrate(con)
    con.close()
    client = signed_in(create_app(data, clock=lambda: NOW, run_jobs=False), data)
    current = client.get("/api/v2/settings").json()
    assert current["appearance"] == {
        "theme": None,
        "temperature": None,
        "wind": None,
        "clock": None,
        "numbers": None,
        "guides": ["allaboutbirds", "wikipedia", "xenocanto"],  # every field guide, until one is turned off
    }
    assert client.get("/api/v2/me/prefs").json()["usual"] == "clock=24;numbers=comma;temperature=c;wind=kmh"
    current["appearance"].update(theme="dark", clock="12", wind="ms")
    saved = client.put("/api/v2/settings", json={"revision": current["revision"], "settings": current})
    assert saved.status_code == 200 and [e["key"] for e in saved.json()["effects"]] == ["api"]
    assert client.get("/api/v2/me/prefs").json()["station"]["theme"] == "dark"
    assert client.get("/api/v2/me/prefs").json()["usual"] == "clock=12;numbers=comma;temperature=c;wind=ms"
    assert client.get("/api/v2/me/prefs").json()["place"] == "clock=24;numbers=comma;temperature=c;wind=kmh"
    viewer = signed_in(client.app, data, role="viewer")
    assert viewer.get("/api/v2/settings").json()["appearance"]["wind"] == "ms"
    current = client.get("/api/v2/settings").json()
    current["appearance"]["numbers"] = "roman"
    refused = client.put("/api/v2/settings", json={"revision": current["revision"], "settings": current})
    assert refused.status_code == 422 and refused.json()["errors"][0]["field"] == "appearance.numbers"
