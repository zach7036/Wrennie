"""Birds' photos: only freely licensed photographs, credited, fetched once, and "Wrong photo?".
Wikipedia and Commons are played by a stand-in here; nothing reaches the internet."""

from __future__ import annotations

import datetime as dt
import io
import json
import urllib.error
from urllib.parse import parse_qs, urlparse

import pytest

from tests.conftest import signed_in
from wrennie import about, photos
from wrennie.api import create_app
from wrennie.demo import seed_demo
from wrennie.settings import DataDir
from wrennie.store import Repository, connect
from wrennie.timeutil import to_utc_ms, zone

NOW = to_utc_ms(dt.datetime(2026, 9, 28, 8, 41, tzinfo=zone("America/Chicago")))
JPEG = b"\xff\xd8\xff\xe0" + b"photo" * 200


def commons_file(
    mime="image/jpeg",
    license_="CC BY-SA 4.0",
    artist='<a href="//commons.wikimedia.org/wiki/User:Ann">Ann&nbsp;Smith</a>',
):
    return {"mime": mime, "license": license_, "artist": artist}


class Wikimedia:
    """Answers the few questions Wrennie asks Wikipedia and Commons, from dictionaries."""

    def __init__(
        self, articles: dict[str, str], files: dict[str, dict], searches: dict[str, list[str]] | None = None
    ):
        self.articles, self.files, self.searches = articles, files, searches or {}
        self.asked: list[str] = []
        self.agents: set[str] = set()
        self.offline = False

    def __call__(self, request, timeout=30):
        url = request.full_url if hasattr(request, "full_url") else request
        self.asked.append(url)
        self.agents.add(request.get_header("User-agent") if hasattr(request, "get_header") else "")
        if self.offline:
            raise urllib.error.URLError("temporary failure in name resolution")
        parts = urlparse(url)
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        if parts.netloc == "en.wikipedia.org":
            title = q["titles"]
            image = self.articles.get(title)
            return Response(
                json.dumps(
                    {"query": {"pages": [{"title": title, **({"pageimage": image} if image else {})}]}}
                )
            )
        if parts.netloc == "commons.wikimedia.org" and q.get("list") == "search":
            sci = q["srsearch"].split('"')[1]
            hits = [{"title": f"File:{name}"} for name in self.searches.get(sci, [])]
            return Response(json.dumps({"query": {"search": hits}}))
        if parts.netloc == "commons.wikimedia.org":
            name = q["titles"].removeprefix("File:")
            f = self.files.get(name)
            if f is None:
                return Response(json.dumps({"query": {"pages": [{"title": q["titles"], "missing": True}]}}))
            thumb = f"https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/{name}/500px-{name}"
            info = {
                "mime": f["mime"],
                "url": f"https://upload.wikimedia.org/wikipedia/commons/a/ab/{name}",
                "thumburl": thumb,
                "thumbwidth": 500,
                "thumbheight": 375,
                "width": 4000,
                "height": 3000,
                "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{name}",
                "extmetadata": {
                    "Artist": {"value": f["artist"]},
                    "LicenseShortName": {"value": f["license"]},
                    "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0"},
                },
            }
            return Response(json.dumps({"query": {"pages": [{"title": q["titles"], "imageinfo": [info]}]}}))
        if parts.netloc == "upload.wikimedia.org":
            return Response(JPEG, "image/jpeg")
        raise AssertionError(f"unexpected address {url}")


class Response(io.BytesIO):
    def __init__(self, body: str | bytes, kind: str = "application/json") -> None:
        super().__init__(body.encode() if isinstance(body, str) else body)
        self.headers = {"Content-Type": kind}


@pytest.fixture
def station(tmp_path) -> DataDir:
    data = DataDir(tmp_path / "photos")
    seed_demo(data, days=5, now_ms=NOW, with_clips=False)
    settings = data.load()
    settings.photos = True
    data.save(settings)
    return data


CARDINAL, WREN, JAY = "Cardinalis cardinalis", "Thryothorus ludovicianus", "Cyanocitta cristata"


def bird(con, sci: str) -> int:
    return con.execute("SELECT id FROM species WHERE sci_name = ?", (sci,)).fetchone()[0]


def test_only_free_licenses_are_kept():
    assert photos.free_license("CC BY-SA 4.0") == "CC BY-SA 4.0"
    assert photos.free_license("CC BY 2.0") == "CC BY 2.0"
    assert photos.free_license("CC BY-SA 3.0 de") == "CC BY-SA 3.0 de"
    assert photos.free_license("CC0") == "CC0"
    assert photos.free_license("Public domain") == "Public domain"
    for refused in (
        "CC BY-NC-SA 2.0",
        "CC BY-ND 4.0",
        "CC BY-NC 4.0",
        "GFDL",
        "All rights reserved",
        "",
        None,
    ):
        assert photos.free_license(refused) is None
    assert (
        photos.plain_text('<a href="//commons.wikimedia.org/wiki/User:Ann">Ann&nbsp;Smith</a>') == "Ann Smith"
    )


def test_a_bird_gets_its_article_photo_with_credit(station):
    wiki = Wikimedia({"Cardinalis cardinalis": "Cardinal.jpg"}, {"Cardinal.jpg": commons_file()})
    con = connect(station.db_path)
    cardinal = bird(con, "Cardinalis cardinalis")
    assert photos.fetch(con, station, cardinal, opener=wiki, now_ms=NOW) == "ok"
    credit = photos.gallery(con)["Cardinalis cardinalis"]
    assert credit["author"] == "Ann Smith" and credit["license"] == "CC BY-SA 4.0"
    assert credit["source_url"] == "https://commons.wikimedia.org/wiki/File:Cardinal.jpg"
    assert photos.photo_file(con, station, cardinal, "small").read_bytes() == JPEG
    asked = [u for u in wiki.asked if "upload.wikimedia.org" in u]
    assert sorted(u.rsplit("/", 1)[1] for u in asked) == ["120px-Cardinal.jpg", "500px-Cardinal.jpg"]
    assert wiki.agents == {photos.USER_AGENT}  # Wikimedia asks every program to say who it is
    # looked at again later, the same photo isn't fetched again
    wiki.asked.clear()
    assert photos.fetch(con, station, cardinal, opener=wiki, now_ms=NOW + 1) == "ok"
    assert not [u for u in wiki.asked if "upload.wikimedia.org" in u]
    con.close()


def test_non_free_and_non_photo_files_are_passed_over(station):
    wiki = Wikimedia(
        {"Cyanocitta cristata": "Jay-nc.jpg", "Blue Jay": "Jay.svg"},
        {
            "Jay-nc.jpg": commons_file(license_="CC BY-NC-SA 2.0"),
            "Jay.svg": commons_file(mime="image/svg+xml"),
            "Jay-free.jpg": commons_file(license_="CC0"),
        },
        {"Cyanocitta cristata": ["Jay-nc.jpg", "Jay-free.jpg"]},
    )
    con = connect(station.db_path)
    jay = bird(con, "Cyanocitta cristata")
    assert photos.fetch(con, station, jay, opener=wiki, now_ms=NOW) == "ok"
    credit = photos.gallery(con)["Cyanocitta cristata"]
    assert credit["title"] == "Jay-free.jpg" and credit["license"] == "CC0"
    con.close()


def test_no_free_photo_means_none_is_shown_and_a_later_look(station):
    wiki = Wikimedia({}, {})
    con = connect(station.db_path)
    wren = bird(con, "Thryothorus ludovicianus")
    assert photos.fetch(con, station, wren, opener=wiki, now_ms=NOW) == "none"
    assert "Thryothorus ludovicianus" not in photos.gallery(con)
    status, next_ms = con.execute(
        "SELECT status, next_utc_ms FROM photos WHERE species_id = ?", (wren,)
    ).fetchone()
    assert status == "none" and next_ms == NOW + photos.NONE_RETRY_MS
    con.close()


def test_a_bird_waits_only_until_its_photo_has_been_looked_for(station):
    wiki = Wikimedia({"Cardinalis cardinalis": "Cardinal.jpg"}, {"Cardinal.jpg": commons_file()})
    con = connect(station.db_path)
    cardinal, wren, jay = (bird(con, sci) for sci in (CARDINAL, WREN, JAY))
    # (A bird never heard here that the station has a row for, one somebody looked up or one
    # "Listen for next" names, waits like the birds heard.)
    Repository(con).ensure_species("Aythya americana", "Redhead")
    before = photos.waiting(con)
    assert {CARDINAL, WREN, JAY, "Aythya americana"} <= set(before) and before == sorted(before)
    # Found, not found, or couldn't be asked for: looked for once, none of them is waiting.
    assert photos.fetch(con, station, cardinal, opener=wiki, now_ms=NOW) == "ok"
    assert photos.fetch(con, station, wren, opener=wiki, now_ms=NOW) == "none"
    photos._failed(con, jay, NOW, "the network was down")
    after = set(photos.waiting(con))
    assert not {CARDINAL, WREN, JAY} & after and after == set(before) - {CARDINAL, WREN, JAY}
    # Nor is a bird someone chose to show without a photo.
    other = sorted(after)[0]
    photos.choose(con, station, bird(con, other), "drawing")
    assert other not in photos.waiting(con)
    con.close()


def test_wrong_photo_moves_on_or_shows_none(station):
    wiki = Wikimedia(
        {"Cardinalis cardinalis": "One.jpg"},
        {"One.jpg": commons_file(), "Two.jpg": commons_file(license_="CC BY 4.0")},
        {"Cardinalis cardinalis": ["One.jpg", "Two.jpg"]},
    )
    con = connect(station.db_path)
    cardinal = bird(con, "Cardinalis cardinalis")
    photos.fetch(con, station, cardinal, opener=wiki, now_ms=NOW)
    v1 = photos.gallery(con)["Cardinalis cardinalis"]["v"]
    assert photos.choose(con, station, cardinal, "another", opener=wiki, now_ms=NOW) == "ok"
    after = photos.gallery(con)["Cardinalis cardinalis"]
    assert after["title"] == "Two.jpg" and after["v"] == v1 + 1  # a new version, so browsers fetch it
    assert photos.choose(con, station, cardinal, "another", opener=wiki, now_ms=NOW) == "ok"
    assert photos.gallery(con)["Cardinalis cardinalis"]["title"] == "One.jpg"  # round again
    assert photos.choose(con, station, cardinal, "drawing") == "drawing"
    assert "Cardinalis cardinalis" not in photos.gallery(con)
    assert not (station.photos / str(cardinal)).exists()
    assert cardinal not in photos.due(con, NOW + 400 * 86_400_000)  # never fetched again unasked
    con.close()


def test_the_job_is_gentle_and_patient(station):
    wiki = Wikimedia({"Cardinalis cardinalis": "Cardinal.jpg"}, {"Cardinal.jpg": commons_file()})
    settings = station.load()
    settings.photos = False
    station.save(settings)
    assert photos.run(station, opener=wiki, pause_s=0) == "photos are off" and not wiki.asked

    settings.photos = True
    station.save(settings)
    wiki.offline = True
    con = connect(station.db_path)
    due_first = photos.due(con, NOW)
    assert len(due_first) == photos.PER_RUN  # a few birds at a time
    first = photos.run(station, opener=wiki, now_ms=lambda: NOW, pause_s=0)
    assert first == "Wikimedia couldn't be reached; trying again later"
    assert len(wiki.asked) == 2  # offline: it stops after two tries instead of failing bird after bird
    tried = due_first[:2]
    assert not set(tried) & set(photos.due(con, NOW + 60_000))  # none asked again before its retry time
    wiki.offline = False
    later = photos.run(station, opener=wiki, now_ms=lambda: NOW + 3_700_000, pause_s=0)
    assert "1 photos fetched" in later or "photos fetched" in later
    assert "Cardinalis cardinalis" in photos.gallery(con)
    # a failed look-up later keeps the photo it has
    cardinal = bird(con, "Cardinalis cardinalis")
    wiki.offline = True
    photos.run(station, opener=wiki, now_ms=lambda: NOW + photos.REFRESH_MS + 4_000_000, pause_s=0)
    assert con.execute("SELECT status FROM photos WHERE species_id = ?", (cardinal,)).fetchone()[0] == "ok"
    assert "Cardinalis cardinalis" in photos.gallery(con)
    con.close()


def test_with_more_birds_waiting_the_job_comes_back_in_seconds(station, monkeypatch):
    from wrennie.jobs.runner import POKE_PREFIX

    monkeypatch.setattr(photos, "PER_RUN", 5)
    wiki = Wikimedia({"Cardinalis cardinalis": "Cardinal.jpg"}, {"Cardinal.jpg": commons_file()})
    con = connect(station.db_path)

    def poked():
        row = con.execute("SELECT value FROM meta WHERE key = ?", (POKE_PREFIX + "photos",)).fetchone()
        con.execute("DELETE FROM meta WHERE key = ?", (POKE_PREFIX + "photos",))
        return int(row[0]) if row else None

    waiting = len(photos.due(con, NOW, 1000))
    assert waiting > 5
    # (The station's birds, each new when first heard, asked for their photos already: the runner
    # takes that request as it starts the job.)
    assert poked() is not None
    runs = 0
    while photos.due(con, NOW, 1):  # what the runner does with each poke
        note = photos.run(station, opener=wiki, now_ms=lambda: NOW, pause_s=0)
        runs += 1
        last = not photos.due(con, NOW, 1)
        assert note.endswith("more on the way") != last
        assert poked() == (None if last else NOW + photos.FOLLOW_ON_MS)
    assert runs == -(-waiting // 5)  # every bird looked at, five at a time, without waiting 10 minutes
    assert "Cardinalis cardinalis" in photos.gallery(con)
    con.close()


def test_possible_birds_get_photos_after_the_counted_ones(station):
    con = connect(station.db_path)
    order = photos.due(con, NOW, 1000)
    counted = {r[0] for r in con.execute("SELECT DISTINCT species_id FROM daily_species")}
    possible = [sid for sid in order if sid not in counted]
    assert bird(con, "Dryocopus pileatus") in possible  # only ever heard faintly: its photo helps decide
    assert order[len(order) - len(possible) :] == possible  # all after the birds that count
    # A bird never heard here (looked up, or one to listen for next) comes after every bird heard.
    redhead = Repository(con).ensure_species("Aythya americana", "Redhead")
    assert photos.due(con, NOW, 1000) == [*order, redhead]
    assert about.due(con, NOW, 1000)[-1] == redhead
    con.close()


def test_photos_in_the_app(station):
    wiki = Wikimedia(
        {"Cardinalis cardinalis": "One.jpg"},
        {"One.jpg": commons_file(), "Two.jpg": commons_file()},
        {"Cardinalis cardinalis": ["One.jpg", "Two.jpg"]},
    )
    app = create_app(station, clock=lambda: NOW)
    app.state.wrennie.photo_opener = wiki
    member, viewer = signed_in(app, station, "member"), signed_in(app, station, "viewer")
    con = connect(station.db_path)
    cardinal = bird(con, "Cardinalis cardinalis")
    photos.fetch(con, station, cardinal, opener=wiki, now_ms=NOW)
    con.close()

    body = viewer.get("/api/v2/photos").json()
    assert body["enabled"] and body["items"]["Cardinalis cardinalis"]["author"] == "Ann Smith"
    # The birds still to be looked for are named, so the app can show theirs as on its way.
    assert "Cardinalis cardinalis" not in body["waiting"] and "Cyanocitta cristata" in body["waiting"]
    small = viewer.get(f"/api/v2/species/{cardinal}/photo?size=small")
    assert small.status_code == 200 and small.headers["content-type"] == "image/jpeg"
    assert "immutable" in small.headers["cache-control"] and small.content == JPEG
    assert viewer.post(f"/api/v2/species/{cardinal}/photo", json={"action": "another"}).status_code == 403
    moved = member.post(f"/api/v2/species/{cardinal}/photo", json={"action": "another"}).json()
    assert moved["status"] == "ok" and moved["photo"]["title"] == "Two.jpg" and not moved["same"]


def test_turning_photos_on_starts_the_job(tmp_path):
    data = DataDir(tmp_path / "off")
    seed_demo(data, days=3, now_ms=NOW, with_clips=False, photos=False)
    app = create_app(data, clock=lambda: NOW)
    admin = signed_in(app, data)
    assert admin.get("/api/v2/photos").json() == {"enabled": False, "items": {}, "waiting": []}
    current = admin.get("/api/v2/settings").json()
    settings = {k: v for k, v in current.items() if k not in ("revision", "applied_revision")}
    settings["photos"] = True
    saved = admin.put("/api/v2/settings", json={"revision": current["revision"], "settings": settings})
    assert saved.status_code == 200 and saved.json()["settings"]["photos"] is True
    con = connect(data.db_path)
    assert con.execute("SELECT 1 FROM meta WHERE key = 'jobs.poke.photos'").fetchone()
    con.close()


def test_a_bird_heard_for_the_first_time_gets_its_photo_looked_for_at_once(tmp_path):
    """Not at the job's next round, ten minutes away: a new bird asks for it within seconds. Many new
    birds at once ask once, and a sound that isn't a bird asks for nothing."""
    from wrennie.jobs.runner import POKE_PREFIX
    from wrennie.runtime import open_store
    from wrennie.settings import Settings
    from wrennie.store.repo import NEW_BIRD_PHOTO_MS
    from wrennie.timeutil import now_utc_ms

    data = DataDir(tmp_path / "new")
    data.save(Settings())
    con, repo = open_store(data)

    def asked():
        row = con.execute("SELECT value FROM meta WHERE key = ?", (POKE_PREFIX + "photos",)).fetchone()
        con.execute("DELETE FROM meta WHERE key = ?", (POKE_PREFIX + "photos",))
        return int(row[0]) if row else None

    assert asked() is None
    repo.ensure_species("Engine", "Engine")  # (one of the sounds BirdNET names that isn't a bird)
    assert asked() is None
    before = now_utc_ms()
    repo.ensure_species("Cardinalis cardinalis", "Northern Cardinal")
    first = asked()
    assert first is not None and before + NEW_BIRD_PHOTO_MS <= first <= now_utc_ms() + NEW_BIRD_PHOTO_MS
    # Known already, it asks for nothing more.
    repo.ensure_species("Cardinalis cardinalis", "Northern Cardinal")
    assert asked() is None
    # Several new ones in a row: the request already waiting is the one that stands.
    repo.ensure_species("Cyanocitta cristata", "Blue Jay")
    waiting = con.execute("SELECT value FROM meta WHERE key = ?", (POKE_PREFIX + "photos",)).fetchone()[0]
    repo.ensure_species("Poecile atricapillus", "Black-capped Chickadee")
    assert (
        con.execute("SELECT value FROM meta WHERE key = ?", (POKE_PREFIX + "photos",)).fetchone()[0]
        == waiting
    )
    con.close()
