"""What the station adds to its front page (a note, a picture, the weather now, what is left to
set up) and the kinds of story a day can have. Cameras are stand-ins: nothing here reaches one."""

from __future__ import annotations

import datetime as dt
import json
import struct
import urllib.error
import zlib

import pytest

from tests.conftest import likely_here, signed_in
from tests.test_notify import NOW, TODAY, TZ, Station, at, day
from wrennie import picture
from wrennie.api import create_app
from wrennie.bare import bare
from wrennie.config import SecretStore, SettingsRejected, SettingsStore, public_settings
from wrennie.notify.news import classify
from wrennie.settings import FrontPage
from wrennie.store import queries as q
from wrennie.timeutil import birdnet_week

CARDINAL = ("Cardinalis cardinalis", "Northern Cardinal")
JAY = ("Cyanocitta cristata", "Blue Jay")
THRUSH = ("Hylocichla mustelina", "Wood Thrush")
MAGPIE = ("Pica pica", "Eurasian Magpie")


def chunk(kind: bytes, body: bytes = b"") -> bytes:
    """A piece of a PNG."""
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def piece(kind: int, body: bytes) -> bytes:
    """A piece of a JPEG."""
    return bytes((0xFF, kind)) + struct.pack(">H", len(body) + 2) + body


def notes(way_up: int) -> bytes:
    """What a phone writes in a photo: which way up it was held, and where it was."""
    where = b"N\x00\x00\x00 41.9999 W 87.9999"
    return (
        b"MM\x00\x2a"
        + struct.pack(">IHHHIHHHHIII", 8, 2, 0x0112, 3, 1, way_up, 0, 0x8825, 4, 1, 38, 0)
        + where
    )


SCAN = piece(0xDA, b"\x01\x01\x00\x00\x3f\x00") + b"drawn \xff\x00 here \xff\xd0 too"
JFIF = piece(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")
PNG = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", bytes(13)) + chunk(b"IDAT", b"drawn") + chunk(b"IEND")
JPEG = b"\xff\xd8" + JFIF + SCAN + b"\xff\xd9"


# -- pictures ---------------------------------------------------------------------------------------


def test_only_pictures_are_pictures(tmp_path):
    assert picture.kind_of(JPEG) == ("jpg", "image/jpeg") and picture.kind_of(PNG) == ("png", "image/png")
    assert picture.kind_of(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == ("webp", "image/webp")
    assert picture.kind_of(b"GIF89a...") == ("gif", "image/gif")
    # Whatever a file calls itself, these aren't pictures a page should ever be handed.
    for other in (b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"<html><script>", b"%PDF-1.7", b""):
        assert picture.kind_of(other) is None

    s = Station(tmp_path)
    assert picture.uploaded(s.data) is None and picture.remove_upload(s.data) is False
    assert picture.save_upload(s.data, PNG) == {"bytes": len(PNG), "type": "image/png"}
    assert picture.uploaded(s.data).name == "station-picture.png"
    picture.save_upload(s.data, JPEG)  # another photo takes its place, whatever kind it is
    assert [p.name for p in (s.data.root / "media").iterdir()] == ["station-picture.jpg"]
    with pytest.raises(picture.PictureError, match="Wrennie can’t show that type of file"):
        picture.save_upload(s.data, b"<html>")
    with pytest.raises(picture.PictureError, match="larger than 8 MB"):
        picture.save_upload(s.data, JPEG + b"\x00" * picture.MAX_BYTES)
    assert picture.uploaded(s.data).read_bytes() == JPEG  # what was refused changed nothing
    assert picture.remove_upload(s.data) and picture.uploaded(s.data) is None


def test_a_photo_doesnt_say_where_it_was_taken(tmp_path):
    exif = b"Exif\x00\x00"
    photo = b"\xff\xd8" + JFIF + piece(0xE1, exif + notes(1)) + piece(0xFE, b"87.9999") + SCAN + b"\xff\xd9"
    assert bare(photo) == JPEG
    # A second picture or a video some phones add after the first has notes of its own.
    assert bare(photo + b"\xff\xd8" + piece(0xE1, exif + notes(1)) + SCAN + b"\xff\xd9") == JPEG
    # Which way up it was held is kept (or it would lie on its side), and only that.
    turned = bare(photo.replace(exif + notes(1), exif + notes(6)))
    assert b"87.9999" not in turned and len(turned) == len(JPEG) + 36
    assert struct.unpack("<H", turned[len(JFIF) + 2 + 4 + 6 + 18 :][:2]) == (6,)
    assert bare(turned) == turned

    png = PNG[:-12] + chunk(b"tEXt", b"where\x0087.9999") + chunk(b"eXIf", notes(1)) + PNG[-12:]
    assert bare(png) == PNG
    webp = b"WEBPVP8X" + struct.pack("<I", 10) + b"\x0c" + bytes(9)
    webp += b"VP8 \x05\x00\x00\x00drawn\x00" + b"EXIF" + struct.pack("<I", len(notes(1))) + notes(1)
    assert bare(b"RIFF" + struct.pack("<I", len(webp)) + webp) == (
        b"RIFF"
        + struct.pack("<I", 36)
        + b"WEBPVP8X\x0a\x00\x00\x00"
        + bytes(10)
        + b"VP8 \x05\x00\x00\x00drawn\x00"
    )
    gif = b"GIF89a" + bytes(7)
    drawn = b"\x2c" + bytes(9) + b"\x02\x03abc\x00"
    assert bare(gif + b"\x21\xfe\x0787.9999\x00" + drawn + b"\x3b and more") == gif + drawn + b"\x3b"

    s = Station(tmp_path)
    picture.save_upload(s.data, photo)
    assert picture.uploaded(s.data).read_bytes() == JPEG
    # One that is there already, from an earlier version, is shown without its notes too.
    picture.uploaded(s.data).write_bytes(photo)
    assert picture.photo(s.data) == (JPEG, "image/jpeg")
    assert picture.still("http://cam/", None, None, lambda *_: photo) == (JPEG, "image/jpeg")
    with pytest.raises(picture.PictureError, match="It may be damaged"):
        picture.save_upload(s.data, photo[:30])
    assert picture.photo(s.data) == (JPEG, "image/jpeg")


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class FakeCamera:
    """A camera that answers with a still, or as cameras do when something is wrong."""

    def __init__(self) -> None:
        self.asked: list[tuple] = []
        self.answer: bytes | Exception = JPEG

    def __call__(self, url, username, password) -> bytes:
        self.asked.append((url, username, password))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_a_camera_is_asked_once_a_minute_and_its_last_still_stands_in(tmp_path):
    clock, lens = Clock(), FakeCamera()
    camera = picture.Camera(lens, clock)
    url = "http://camera.local/snapshot.jpg"
    assert camera.latest(url, "bird", "seed") == (JPEG, "image/jpeg")
    clock.now += 30
    camera.latest(url, "bird", "seed")
    assert lens.asked == [(url, "bird", "seed")]  # ten phones in one minute are one question

    # It stops answering: the last still stands in for a few minutes, and it isn't asked more
    # than once a minute; then there is no picture, and the reason is said.
    lens.answer = TimeoutError("timed out")
    clock.now += 40
    assert camera.latest(url, "bird", "seed")[0] == JPEG and len(lens.asked) == 2
    clock.now += 20
    assert camera.latest(url, "bird", "seed")[0] == JPEG and len(lens.asked) == 2
    clock.now += picture.STALE_S
    with pytest.raises(picture.PictureError, match="didn’t answer in time"):
        camera.latest(url, "bird", "seed")
    with pytest.raises(picture.PictureError, match="didn’t answer in time"):
        camera.latest(url, "bird", "seed")  # (told again, without asking the camera again)
    assert len(lens.asked) == 3

    # Another camera, or another password, starts afresh.
    lens.answer = PNG
    assert camera.latest(url, "bird", "other") == (PNG, "image/png")

    # What cameras say when something is wrong, in plain words.
    for wrong, said in (
        (urllib.error.HTTPError(url, 401, "Unauthorized", {}, None), "user name and password"),
        (urllib.error.HTTPError(url, 404, "Not Found", {}, None), "nothing at that address"),
        (urllib.error.HTTPError(url, 302, "Found", {}, None), "a different address"),
        (ConnectionRefusedError("[Errno 111] Connection refused"), "Nothing answered"),
        (OSError("[Errno -2] Name or service not known"), "couldn’t find that camera on its network"),
    ):
        lens.answer = wrong
        with pytest.raises(picture.PictureError, match=said):
            picture.still(url, None, None, lens)
    lens.answer = b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"  # a video stream, not a still
    with pytest.raises(picture.PictureError, match="not its video address"):
        picture.still(url, None, None, lens)


def test_a_real_camera_is_asked_with_care():
    """The fetch itself, against a camera on this machine: it signs in when asked to, goes nowhere
    it wasn't sent, and doesn't wait for a video to end."""
    import base64
    import http.server
    import threading

    login = "Basic " + base64.b64encode(b"bird:s@ed").decode()

    class Cam(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/snap.png":
                self.answer(200, {"Content-Type": "image/png"}, PNG)
            elif self.path == "/private.jpg" and self.headers.get("Authorization") == login:
                self.answer(200, {"Content-Type": "image/jpeg"}, JPEG)
            elif self.path == "/private.jpg":
                self.answer(401, {"WWW-Authenticate": 'Basic realm="camera"'})
            elif self.path == "/moved":
                self.answer(302, {"Location": "/snap.png"})
            elif self.path == "/video":
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.end_headers()
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + JPEG)
            else:
                self.answer(404, {})

        def answer(self, status, headers, body=b""):
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Cam)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    camera = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert picture.still(f"{camera}/snap.png", None, None) == (PNG, "image/png")
        assert picture.still(f"{camera}/private.jpg", "bird", "s@ed") == (JPEG, "image/jpeg")
        for path, login_as, said in (
            ("/private.jpg", (None, None), "user name and password"),
            ("/private.jpg", ("bird", "wrong"), "user name and password"),
            ("/moved", (None, None), "a different address"),  # a still is next door, and isn't fetched
            ("/video", (None, None), "not its video address"),
            ("/nothing.jpg", (None, None), "nothing at that address"),
        ):
            with pytest.raises(picture.PictureError, match=said):
                picture.still(camera + path, *login_as)
    finally:
        server.shutdown()
        server.server_close()


# -- settings ---------------------------------------------------------------------------------------


def test_the_cameras_password_is_a_secret(tmp_path):
    s = Station(tmp_path)
    store = SettingsStore(s.data)
    secrets = SecretStore(s.data.root)
    with pytest.raises(ValueError, match="camera's snapshot address"):
        FrontPage(picture="camera")
    with pytest.raises(ValueError, match="http://"):
        FrontPage(camera_url="rtsp://camera/stream")
    assert FrontPage(note="  Hello  ").note == "Hello"

    def save(**front) -> dict:
        body = public_settings(store.current(), secrets, applied_revision=None)
        body["front_page"] = {**body["front_page"], **front}
        store.update(body, store.current().revision)
        return public_settings(store.current(), secrets, applied_revision=None)["front_page"]

    # A password typed into the address is moved out of it; the app only learns that one is set.
    shown = save(
        picture="camera", camera_url="http://bird:s%40ed@camera.local/snap.jpg", caption="The feeder"
    )
    assert shown["camera_url"] == "http://camera.local/snap.jpg" and shown["caption"] == "The feeder"
    assert shown["camera_username"] == "bird" and shown["camera_password_set"] is True
    assert "s@ed" not in json.dumps(shown) and "s%40ed" not in s.data.settings_path.read_text()
    assert secrets.camera() == {"username": "bird", "password": "s@ed"}
    # Saving something else keeps it (the app sends no password back); "" forgets it.
    assert save(note="Feeder filled on Sundays.")["camera_password_set"] is True
    assert secrets.camera()["password"] == "s@ed"
    assert save(camera_password="")["camera_password_set"] is False and secrets.camera() == {
        "username": "bird"
    }
    assert save(camera_password="new")["camera_password_set"] is True
    # No camera: nothing of its is kept.
    assert save(picture="none", camera_url="")["camera_username"] is None and secrets.camera() == {}
    with pytest.raises(SettingsRejected):
        save(picture="camera", camera_url="")


# -- in the app -------------------------------------------------------------------------------------


def test_the_front_page_in_the_app(tmp_path):
    s = Station(tmp_path)
    s.heard(*CARDINAL, at(TODAY, "07:00"))
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    ctx = app.state.wrennie
    lens = FakeCamera()
    ctx.camera = picture.Camera(lens)
    admin, member = signed_in(app, s.data), signed_in(app, s.data, "member")

    station = admin.get("/api/v2/station").json()
    assert station["note"] is None and station["picture"] is None and station["weather"] is None
    assert admin.get("/api/v2/station/picture").status_code == 404

    # A photo: only an admin may put one up; anyone signed in sees it; only pictures are taken.
    assert member.post("/api/v2/station/picture", content=PNG).status_code == 403
    assert admin.post("/api/v2/station/picture", content=b"<html>").status_code == 422
    assert (
        admin.post("/api/v2/station/picture", content=b"\xff\xd8\xff" + b"0" * picture.MAX_BYTES).status_code
        == 413
    )
    kept = admin.post("/api/v2/station/picture", content=PNG).json()
    assert kept["picture"]["kind"] == "upload" and kept["type"] == "image/png"
    assert s.data.load().front_page.picture == "upload"
    shown = member.get("/api/v2/station/picture")
    assert shown.content == PNG and shown.headers["content-type"] == "image/png"
    assert shown.headers["x-content-type-options"] == "nosniff"  # shown as a picture, and as nothing else
    assert member.get("/api/v2/station").json()["picture"]["kind"] == "upload"
    assert member.delete("/api/v2/station/picture").status_code == 403
    assert admin.delete("/api/v2/station/picture").json() == {"removed": True, "picture": None}
    assert s.data.load().front_page.picture == "none"

    # A note, and a camera: tried before it is saved, then fetched by the station for whoever looks.
    tried = admin.post("/api/v2/settings/camera/test", json={"url": "http://bird:seed@camera.local/snap.jpg"})
    assert tried.json()["ok"] and "sent a picture" in tried.json()["message"]
    assert lens.asked[-1] == ("http://camera.local/snap.jpg", "bird", "seed")
    assert admin.post("/api/v2/settings/camera/test", json={"url": "camera.local"}).json() == {
        "ok": False,
        "message": "The camera's address should start with http:// or https://",
    }
    lens.answer = urllib.error.HTTPError("x", 401, "Unauthorized", {}, None)
    assert (
        "user name and password"
        in admin.post("/api/v2/settings/camera/test", json={"url": "http://camera.local/snap.jpg"}).json()[
            "message"
        ]
    )
    assert member.post("/api/v2/settings/camera/test", json={"url": "http://x/y"}).status_code == 403
    lens.answer = JPEG

    settings = admin.get("/api/v2/settings").json()
    revision = settings.pop("revision")
    settings.pop("applied_revision")
    settings["front_page"] = {
        "note": "Feeder filled on **Sundays**. [Our list](https://example.org/list)",
        "picture": "camera",
        "camera_url": "http://bird:seed@camera.local/snap.jpg",
        "caption": "The feeder, a minute ago",
    }
    saved = admin.put("/api/v2/settings", json={"revision": revision, "settings": settings}).json()
    assert saved["settings"]["front_page"]["camera_password_set"] is True
    assert "seed" not in json.dumps(saved)
    station = member.get("/api/v2/station").json()
    assert (
        station["note"].startswith("Feeder filled")
        and station["picture"]["caption"] == "The feeder, a minute ago"
    )
    assert station["picture"]["kind"] == "camera"
    still = member.get("/api/v2/station/picture")
    assert still.content == JPEG and still.headers["content-type"] == "image/jpeg"
    assert lens.asked[-1] == ("http://camera.local/snap.jpg", "bird", "seed")
    lens.answer = TimeoutError("timed out")
    ctx.camera.forget()
    gone = member.get("/api/v2/station/picture")
    assert gone.status_code == 503 and "didn’t answer in time" in gone.json()["detail"]

    # The weather this hour, when the station has it.
    assert member.get("/api/v2/station").json()["weather"] is None
    s.con.execute(
        "INSERT INTO weather_hourly (local_date, local_hour, temp_c, condition_code, is_day, wind_ms, source) "
        "VALUES (?, 7, 14.5, 2, 1, 3.0, 'open-meteo')",
        (TODAY,),
    )
    weather = member.get("/api/v2/station").json()["weather"]  # 8:41: the last hour's stands in
    assert weather == {
        "temp_c": 14.5,
        "condition_code": 2,
        "is_day": 1,
        "wind_ms": 3.0,
        "own": False,
        "open_meteo": 1,  # (so the app names them beside it)
    }


def test_what_is_left_to_set_up(tmp_path):
    s = Station(tmp_path)
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin, member = signed_in(app, s.data), signed_in(app, s.data, "member")
    assert member.get("/api/v2/setup/checklist").status_code == 403
    first = admin.get("/api/v2/setup/checklist").json()
    items = {i["key"]: i for i in first["items"]}
    assert items["place"]["done"] and items["place"]["needed"]  # this station knows where it is
    assert not items["birdnet"]["done"] and not items["first"]["done"]  # no model here, no bird yet
    assert items["people"]["done"]  # two accounts already
    # The weather record is on as a station comes, and this one has a place to ask about.
    assert items["weather"]["done"] and not items["weather"]["needed"]
    assert first["show"] and first["needed_left"] == 2 and not first["put_away"]
    # Putting it away doesn't hide what the station needs.
    assert admin.post("/api/v2/setup/checklist/put-away").json() == {"put_away": True}
    assert admin.get("/api/v2/setup/checklist").json()["show"] is True

    # The demo's make-believe model needs no files; with a bird heard, only the nice-to-haves are left.
    from wrennie.settings import Detection

    s.data.save(s.data.load().model_copy(update={"detection": Detection(model="fake")}))
    app.state.wrennie.settings = s.data.load()
    s.heard(*CARDINAL, at(TODAY, "07:00"))
    app.state.wrennie._counts = None
    later = admin.get("/api/v2/setup/checklist").json()
    assert "birdnet" not in {i["key"] for i in later["items"]}
    assert later["needed_left"] == 0 and later["put_away"] and later["show"] is False
    assert later["done"] < later["total"]  # alerts are still to choose
    # Without a place there is no weather to keep, on or not: the line isn't called done.
    settings = s.data.load()
    nowhere = settings.location.model_copy(update={"latitude": None, "longitude": None})
    app.state.wrennie.settings = settings.model_copy(update={"location": nowhere})
    unplaced = {i["key"]: i for i in admin.get("/api/v2/setup/checklist").json()["items"]}
    assert not unplaced["place"]["done"] and not unplaced["weather"]["done"]


def test_a_station_without_alerts_is_shown_one(tmp_path, monkeypatch):
    """Today's card about alerts on a phone: only once the station has what it needs, only while
    nothing tells anyone about birds, and never again after "Not now"."""
    from wrennie.settings import Detection

    s = Station(tmp_path)
    s.data.save(s.data.load().model_copy(update={"detection": Detection(model="fake")}))
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin, member = signed_in(app, s.data), signed_in(app, s.data, "member")

    def asked() -> tuple[bool, bool]:  # whether the card shows, and whether alerts count as set up
        got = admin.get("/api/v2/setup/checklist").json()
        return got["phone_alerts"], next(i["done"] for i in got["items"] if i["key"] == "alerts")

    assert asked() == (False, False)  # no bird yet: the station has something of its own to finish
    s.heard(*CARDINAL, at(TODAY, "07:00"))
    app.state.wrennie._counts = None
    assert asked() == (True, False)
    # It shows also where the list of what is left was put away before there was a card.
    assert admin.post("/api/v2/setup/checklist/put-away").status_code == 200
    assert asked() == (True, False)

    # What goes to BirdWeather or a monitor tells nobody about a bird, and neither does the row for
    # browsers when none of them gets alerts.
    def place(kind: str, enabled: int = 1) -> int:
        return s.con.execute(
            "INSERT INTO notify_targets (kind, name, enabled, created_utc_ms) VALUES (?, ?, ?, ?)",
            (kind, kind, enabled, NOW),
        ).lastrowid

    for kind in ("birdweather", "monitor", "push"):
        place(kind)
    assert asked() == (True, False)
    # A phone does. One that is turned off was set up all the same: its owner knows of alerts.
    phone = place("phone")
    assert asked() == (False, True)
    s.con.execute("UPDATE notify_targets SET enabled = 0 WHERE id = ?", (phone,))
    assert asked() == (False, False)
    s.con.execute("DELETE FROM notify_targets WHERE id = ?", (phone,))
    assert asked() == (True, False)

    # A station that can't send to phones doesn't offer it.
    with monkeypatch.context() as m:
        m.setattr("wrennie.notify.push.available", lambda: False)
        assert asked() == (False, False)

    assert member.post("/api/v2/setup/alerts/put-away").status_code == 403
    assert asked() == (True, False)
    assert admin.post("/api/v2/setup/alerts/put-away").json() == {"put_away": True}
    assert asked() == (False, False)


def test_alerts_turned_down_arent_asked_about_by_the_list(tmp_path):
    from wrennie.settings import Detection

    s = Station(tmp_path)
    s.data.save(s.data.load().model_copy(update={"detection": Detection(model="fake")}))
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin, _ = signed_in(app, s.data), signed_in(app, s.data, "member")
    s.heard(*CARDINAL, at(TODAY, "07:00"))
    app.state.wrennie._counts = None

    def left() -> tuple[bool, list[str]]:
        got = admin.get("/api/v2/setup/checklist").json()
        return got["show"], [i["key"] for i in got["items"] if not i["done"]]

    def photos(on: bool) -> None:
        settings = app.state.wrennie.settings
        app.state.wrennie.settings = settings.model_copy(update={"photos": on})

    photos(True)
    assert left() == (True, ["alerts"])
    assert admin.post("/api/v2/setup/alerts/put-away").status_code == 200
    assert left() == (False, ["alerts"])  # nothing else is left to say
    photos(False)
    assert left() == (True, ["photos", "alerts"])  # with something else to turn on, the list is there


# -- what is happening: the day's latest visits ---------------------------------------------------------


def test_the_days_latest_visits_one_line_each(tmp_path):
    s = Station(tmp_path)
    # The cardinal calls four times within minutes (one visit), then again an hour later (another).
    for hm in ("07:00", "07:02", "07:04"):
        s.heard(*CARDINAL, at(TODAY, hm), conf=0.8)
    best = s.heard(*CARDINAL, at(TODAY, "07:03"), conf=0.97)
    later = s.heard(*CARDINAL, at(TODAY, "08:00"), conf=0.62)
    jay = s.heard(*JAY, at(TODAY, "08:39"), conf=0.91)
    s.heard(*THRUSH, at(day(-1), "21:00"))  # yesterday's bird is not today's activity
    s.heard(*MAGPIE, at(TODAY, "08:10"), status="unconfirmed")  # nor is one that doesn't count

    now = q.now_summary(s.con, TZ, NOW)  # 8:41
    feed = now["activity"]
    assert feed["gap_ms"] == 5 * 60_000
    assert [(v["common_name"], v["events"]) for v in feed["visits"]] == [
        ("Blue Jay", 1),
        ("Northern Cardinal", 1),
        ("Northern Cardinal", 4),
    ]
    newest, _, first = feed["visits"]
    assert newest["best_event_id"] == jay and newest["confidence_word"] == "Almost certain"
    assert newest["end_utc_ms"] == at(TODAY, "08:39") + 3000  # still under way at 8:41: within the gap
    assert feed["visits"][1]["best_event_id"] == later and feed["visits"][1]["confidence_word"] == "Likely"
    assert (first["start_utc_ms"], first["end_utc_ms"]) == (at(TODAY, "07:00"), at(TODAY, "07:04") + 3000)
    assert first["best_event_id"] == best and first["max_conf"] == 0.97
    assert first["species_id"] == now["species"][-1]["species_id"] and first["sci_name"] == CARDINAL[0]

    # A longer gap between calls makes them one visit; the station's own meaning of a visit is used.
    from wrennie.settings import Counting

    wide = q.now_summary(s.con, TZ, NOW, counting=Counting(visit_gap_minutes=60))["activity"]
    assert wide["gap_ms"] == 60 * 60_000
    assert [(v["common_name"], v["events"]) for v in wide["visits"]] == [
        ("Blue Jay", 1),
        ("Northern Cardinal", 5),
    ]

    # Only the latest dozen are sent, however busy the day.
    for minute in range(0, 40):
        s.heard(*JAY, at(TODAY, "00:00") + minute * 9 * 60_000)  # every nine minutes: each its own visit
    busy = q.now_summary(s.con, TZ, NOW)["activity"]["visits"]
    assert len(busy) == q.ACTIVITY_MAX
    assert [v["end_utc_ms"] for v in busy] == sorted((v["end_utc_ms"] for v in busy), reverse=True)
    assert busy[0]["best_event_id"] == jay


# -- the day, midnight to midnight ----------------------------------------------------------------------


def test_the_day_a_quarter_hour_at_a_time_from_midnight_to_midnight(tmp_path):
    s = Station(tmp_path)
    quarter = 15 * 60_000
    s.heard(*THRUSH, at(day(-1), "08:45"))  # yesterday's: not in the chart of today
    s.heard(*CARDINAL, at(day(-1), "23:59"))
    s.heard(*JAY, at(TODAY, "00:10"), status="unconfirmed")  # what doesn't count isn't charted
    s.heard(*CARDINAL, at(TODAY, "00:00"))  # the first quarter of today
    kept = s.heard(*CARDINAL, at(TODAY, "07:10"))
    s.heard(*CARDINAL, at(TODAY, "07:12"))
    s.heard(*JAY, at(TODAY, "08:40"))  # the quarter it is now: 8:30 to 8:45
    s.heard(*JAY, at(TODAY, "23:50"))  # (stamped later than now: still in its own quarter of the day)
    s.repo.add_clip(
        kept, "2026/09/28/kept.opus", codec="opus", sample_rate=48000, duration_ms=6000, size_bytes=1
    )

    now = q.now_summary(s.con, TZ, NOW, latitude=38.6271, longitude=-90.1994)  # 8:41
    assert "last_day" not in now  # (the last 24 hours, yesterday's afternoon first, were what it showed)
    chart = now["day"]
    assert chart["bin_ms"] == quarter and len(chart["counts"]) == 96
    # The whole day on the calendar: the hours still to come are there, and empty.
    assert chart["start_utc_ms"] == at(TODAY, "00:00")
    assert chart["end_utc_ms"] == at(day(1), "00:00") == chart["start_utc_ms"] + 96 * quarter
    assert {i: n for i, n in enumerate(chart["counts"]) if n} == {0: 1, 28: 2, 34: 1, 95: 1}

    # Each bird heard today has its own quarters of the same day.
    birds = {b["common_name"]: b for b in now["species"]}
    assert set(birds) == {"Northern Cardinal", "Blue Jay"}
    assert {i: n for i, n in enumerate(birds["Northern Cardinal"]["quarters"]) if n} == {0: 1, 28: 2}
    assert {i: n for i, n in enumerate(birds["Blue Jay"]["quarters"]) if n} == {34: 1, 95: 1}
    assert all("last_day" not in b for b in now["species"])

    # The recording a bird's play button plays: its latest detection today that has one.
    assert (birds["Northern Cardinal"]["clip_event_id"], birds["Northern Cardinal"]["clip_utc_ms"]) == (
        kept,
        at(TODAY, "07:10"),
    )
    assert birds["Blue Jay"]["clip_event_id"] is None and birds["Blue Jay"]["clip_utc_ms"] is None

    # The sun that day, for shading the night at either end; none where the station has no place.
    sun = chart["sun"]
    assert chart["start_utc_ms"] < sun["sunrise_utc_ms"] < sun["sunset_utc_ms"] < chart["end_utc_ms"]
    assert q.now_summary(s.con, TZ, NOW)["day"]["sun"] is None


def test_a_day_the_clocks_change_has_the_quarters_it_lasted(tmp_path):
    s = Station(tmp_path)
    for local, n in (("2026-03-08", 92), ("2026-11-01", 100), ("2026-06-01", 96)):
        noon = q.day_bounds_utc_ms(dt.date.fromisoformat(local), TZ)[0] + 12 * 3_600_000
        chart = q.now_summary(s.con, TZ, noon)["day"]
        assert len(chart["counts"]) == n == (chart["end_utc_ms"] - chart["start_utc_ms"]) // chart["bin_ms"]


# -- the day's stories ----------------------------------------------------------------------------------


def kinds(s: Station, now_ms: int) -> dict[str, dict]:
    return {story["kind"]: story for story in q.now_summary(s.con, TZ, now_ms)["stories"]}


def test_a_rare_visitor_a_bird_out_of_place_and_a_regular_gone_quiet(tmp_path):
    s = Station(tmp_path)
    for d in range(-40, 1):
        s.heard(*CARDINAL, at(day(d), "06:10"))
    for d in range(-14, -2):  # the jay on twelve of the last fourteen days, then not since Friday
        s.heard(*JAY, at(day(d), "07:20"))
    s.heard(*THRUSH, at(day(-1), "06:40"))  # the thrush: yesterday and today, its only two days
    s.heard(*THRUSH, at(TODAY, "06:40"))
    for d in range(-5, 1):  # the magpie: six days here, where BirdNET's map expects none
        s.heard(*MAGPIE, at(day(d), "07:05"))
    likely_here(s.repo, {MAGPIE: 0.011, CARDINAL: 0.9})

    told = kinds(s, at(TODAY, "10:30"))
    assert told["rare"]["common_name"] == "Wood Thrush" and "only 2 days so far" in told["rare"]["body"]
    assert told["unusual_here"]["common_name"] == "Eurasian Magpie"
    assert told["missing"]["common_name"] == "Blue Jay" and told["missing"]["event_id"] is None
    assert told["missing"]["body"] == "Heard on 12 of the 14 days before today, but not since Friday."
    assert "busy" not in told and "quiet" not in told and "first_ever" not in told
    # The most notable first.
    order = [story["kind"] for story in q.now_summary(s.con, TZ, at(TODAY, "10:30"))["stories"]]
    assert order == ["rare", "unusual_here", "missing"]
    # Early in the morning nobody is missed yet: a bird that sings at all may still sing.
    assert "missing" not in kinds(s, at(TODAY, "07:30"))
    # Once it sings again it isn't missing.
    s.heard(*JAY, at(TODAY, "10:00"))
    assert "missing" not in kinds(s, at(TODAY, "10:30"))


def test_every_bird_that_is_news_is_named_however_many_there_are(tmp_path):
    s = Station(tmp_path)
    for d in range(-40, 1):
        s.heard(*CARDINAL, at(day(d), "06:10"))
    for d in range(-14, -2):  # a regular gone quiet: a story, but not news about a bird heard today
        s.heard(*JAY, at(day(d), "07:20"))
    new = [
        ("Sitta carolinensis", "White-breasted Nuthatch"),
        ("Baeolophus bicolor", "Tufted Titmouse"),
        ("Poecile atricapillus", "Black-capped Chickadee"),
        ("Spinus tristis", "American Goldfinch"),
        ("Haemorhous mexicanus", "House Finch"),
        ("Zenaida macroura", "Mourning Dove"),
    ]
    for k, bird in enumerate(new):
        s.heard(*bird, at(TODAY, "07:00") + k * 60_000)
    s.heard(*THRUSH, at(day(-1), "06:40"))  # the thrush: yesterday and today, its only two days
    s.heard(*THRUSH, at(TODAY, "06:40"))

    now = q.now_summary(s.con, TZ, at(TODAY, "10:30"))
    # The bell keeps to a few stories; the Today page's headline counts every bird, so it has them all.
    assert len(now["stories"]) == q.STORIES_MAX
    news = now["news"]
    assert [(n["kind"], n["common_name"]) for n in news] == [
        *(("first_ever", common) for _, common in new),  # the biggest news first, then as they happened
        ("rare", "Wood Thrush"),
    ]
    ids = {sp["sci_name"]: sp["species_id"] for sp in now["species"]}
    for n in news:  # each opens its bird
        assert set(n) == {"kind", "species_id", "sci_name", "common_name", "utc_ms"}
        assert n["species_id"] == ids[n["sci_name"]]
    # A day without news has none.
    assert q.now_summary(s.con, TZ, at(day(-20), "10:30"))["news"] == []


def test_a_bird_that_is_back_is_not_the_headlines_news_but_a_rare_one_that_is_back_is(tmp_path):
    s = Station(tmp_path)
    for d in range(-40, 1):
        s.heard(*CARDINAL, at(day(d), "06:10"))
    for d in range(-40, -20):  # the jay: a regular once, then three weeks away
        s.heard(*JAY, at(day(d), "07:20"))
    s.heard(*JAY, at(TODAY, "07:20"))
    s.heard(*THRUSH, at(day(-30), "06:40"))  # the thrush: once a month ago, and today
    s.heard(*THRUSH, at(TODAY, "06:40"))

    now = q.now_summary(s.con, TZ, at(TODAY, "10:30"))
    # The headline's news is a new bird, a rare visitor or one unusual for here, and no more (the
    # station's owner). The thrush is back as well, as a rare bird nearly always is:
    # it is told of as rare.
    assert [(n["kind"], n["common_name"]) for n in now["news"]] == [("rare", "Wood Thrush")]
    # The bell still tells of the jay, after the bigger news, and its line still says "Back".
    assert [(st["kind"], st["common_name"]) for st in now["stories"]] == [
        ("rare", "Wood Thrush"),
        ("back_after", "Blue Jay"),
    ]
    badges = {sp["common_name"]: sp["badge"] for sp in now["species"]}
    assert badges["Blue Jay"] == "back" and badges["Wood Thrush"] == "back"


def test_today_and_the_alerts_call_the_same_birds_unusual(tmp_path):
    """A summer bird in December is news, however many summers it was heard in; a bird the map never
    expects but the station hears week after week isn't. The page and the alerts say the same."""
    s = Station(tmp_path)
    for d in range(-60, 1):
        s.heard(*CARDINAL, at(day(d), "06:10"))
    for d in range(-150, -130):  # the thrush: twenty days in summer, and today
        s.heard(*THRUSH, at(day(d), "05:40"))
    week = birdnet_week(dt.date.fromisoformat(TODAY))
    likely_here(s.repo, {CARDINAL: 0.9, THRUSH: {(week + 27) % 48 + 1: 0.8, week: 0.15}, JAY: 0.04})
    heard = {"Wood Thrush": s.heard(*THRUSH, at(TODAY, "06:40"), status="verified")}
    for d in range(-9, 1):  # the jay: the map never expects it, and it has been here ten days now
        heard["Blue Jay"] = s.heard(*JAY, at(day(d), "07:20"), status="verified")

    def said() -> tuple[set[str], set[str]]:
        now = q.now_summary(s.con, TZ, at(TODAY, "10:30"))
        page = {n["common_name"] for n in now["news"] if n["kind"] == "unusual_here"}
        return page, {name for name, e in heard.items() if classify(s.con, e).kind == "unusual_here"}

    assert said() == ({"Wood Thrush", "Blue Jay"}, {"Wood Thrush", "Blue Jay"})
    s.heard(*JAY, at(day(-10), "07:20"), status="verified")  # an eleventh day: the station is used to it
    assert said() == ({"Wood Thrush"}, {"Wood Thrush"})
    # The same weeks of an earlier year say as much of it as these do.
    for d in range(-366, -354):
        s.heard(*THRUSH, at(day(d), "05:40"))
    assert said() == (set(), set())


def test_a_busy_day_and_a_quiet_one_for_the_time_of_day(tmp_path):
    s = Station(tmp_path)

    def sang(d: int, times: int) -> None:
        for k in range(times):
            s.heard(*CARDINAL, at(day(d), "06:00") + k * 60_000)

    for d in range(-14, 0):
        sang(d, 30)
    sang(0, 50)
    busy = kinds(s, at(TODAY, "10:30"))["busy"]
    assert busy["sci_name"] is None and busy["title"] == "A busy day so far"
    assert busy["body"] == "50 detections by {{t|10:00}}, where about 30 is usual for this time of day."
    assert "busy" not in kinds(s, at(TODAY, "05:30"))  # before anything usually sings there is nothing to say

    # A quiet day is said only when the station is known to have been listening all the while.
    quiet = Station(tmp_path / "quiet")
    for d in range(-14, 0):
        for k in range(30):
            quiet.heard(*CARDINAL, at(day(d), "06:00") + k * 60_000)
    for k in range(10):
        quiet.heard(*CARDINAL, at(TODAY, "06:00") + k * 60_000)
    assert "quiet" not in kinds(quiet, at(TODAY, "10:30"))  # no record of its listening: it may have been off
    quiet.con.executemany(
        "INSERT INTO listening_hourly (local_date, local_hour, source_id, seconds) VALUES (?, ?, ?, 3600)",
        [(TODAY, hour, quiet.source) for hour in range(10)],
    )
    said = kinds(quiet, at(TODAY, "10:30"))["quiet"]
    assert said["title"] == "Quieter than usual" and said["body"].startswith("10 detections by {{t|10:00}}")
    assert "quiet" not in kinds(quiet, at(TODAY, "08:30"))  # too early in the day to call it quiet


# -- the day's first song --------------------------------------------------------------------------


def test_the_first_song_is_the_first_from_a_bird_of_the_day(tmp_path):
    # Sunrise at Maple Lane on September 28 is a few minutes before 7 AM. A thrush calling through
    # the small hours is one of the night's voices: the day's first song is the cardinal's, as the
    # Journal has it, though the thrush was heard first.
    s = Station(tmp_path)
    for minute in (0, 20, 40, 100, 130):
        s.heard(*THRUSH, at(TODAY, "00:10") + minute * 60_000)
    s.heard(*THRUSH, at(TODAY, "07:40"))  # one call by day doesn't make it a bird of the day
    s.heard(*CARDINAL, at(TODAY, "06:32"))  # before sunrise, and within the 45 minutes: the day's
    s.heard(*JAY, at(TODAY, "07:15"))
    here = {"latitude": 38.6271, "longitude": -90.1994}
    first = q.now_summary(s.con, TZ, NOW, **here)["today"]["first_song"]
    assert (first["common_name"], first["utc_ms"]) == ("Northern Cardinal", at(TODAY, "06:32"))

    # A station that hasn't said where it is draws the night from 9 PM to 5 AM.
    first = q.now_summary(s.con, TZ, NOW)["today"]["first_song"]
    assert first["common_name"] == "Northern Cardinal"

    # A day with only the night's voices so far has no first song yet.
    night = Station(tmp_path / "night")
    night.heard(*THRUSH, at(TODAY, "00:10"))
    assert q.now_summary(night.con, TZ, NOW, **here)["today"]["first_song"] is None
    assert q.first_song_on(night.con, TODAY, TZ, **here) is None


def test_a_bird_of_the_day_heard_in_the_night_has_not_sung_the_day_in(tmp_path):
    # An owl that hoots at 1 AM and is heard on and off through the day is a bird of the day by the
    # count (most of what was heard of it was by day). Its hoot at 1 AM is still not the day's
    # first song: the cardinal's, before sunrise, is. And the daily summary says the same.
    s = Station(tmp_path)
    s.heard(*JAY, at(TODAY, "01:01"))
    for clock in ("08:10", "09:40", "12:05", "15:30"):
        s.heard(*JAY, at(TODAY, clock))
    s.heard(*CARDINAL, at(TODAY, "06:32"))
    here = {"latitude": 38.6271, "longitude": -90.1994}
    first = q.now_summary(s.con, TZ, NOW, **here)["today"]["first_song"]
    assert (first["common_name"], first["utc_ms"]) == ("Northern Cardinal", at(TODAY, "06:32"))
    assert q.first_song_on(s.con, TODAY, TZ, **here) == first
    # (Without the cardinal, it is the jay's first visit by day, not its call at 1 AM.)
    alone = Station(tmp_path / "alone")
    alone.heard(*JAY, at(TODAY, "01:01"))
    for clock in ("08:10", "09:40", "12:05"):
        alone.heard(*JAY, at(TODAY, clock))
    first = q.now_summary(alone.con, TZ, NOW, **here)["today"]["first_song"]
    assert (first["common_name"], first["utc_ms"]) == ("Blue Jay", at(TODAY, "08:10"))
