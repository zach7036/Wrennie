"""Changing settings from the app: revisions, plain errors, secrets kept apart, and what a change affects."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import threading
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from tests.conftest import signed_in
from wrennie.api import create_app
from wrennie.audio.probe import listen_briefly
from wrennie.audio.sources import AudioSource, SourceError
from wrennie.config import (
    SecretStore,
    SettingsRejected,
    SettingsStore,
    StaleSettings,
    plan,
    redact,
    split_credentials,
    with_credentials,
)
from wrennie.demo import seed_demo
from wrennie.settings import DataDir, Location, Settings, Source
from wrennie.store import connect
from wrennie.timeutil import to_utc_ms, zone

NOW = to_utc_ms(dt.datetime(2026, 9, 28, 8, 41, tzinfo=zone("America/Chicago")))


def test_credentials_come_out_of_addresses_and_messages():
    assert redact("ffmpeg: rtsp://ann:hunter2@cam.local/audio: 401 Unauthorized") == (
        "ffmpeg: rtsp://***@cam.local/…: 401 Unauthorized"
    )
    assert redact("http://cam.local/stream") == "http://cam.local/stream"
    # Cameras that take the password in the middle of the address, or a key for one.
    for address, said in (
        (
            "rtsp://10.0.0.9:554/user=admin&password=hunter2&channel=1&stream=0.sdp?real_stream",
            "rtsp://10.0.0.9:554/…",
        ),
        ("rtsps://10.0.0.1:7441/hunter2Key?enableSrtp", "rtsps://10.0.0.1:7441/…"),
        ("rtsp://[fe80::9]:554/hunter2", "rtsp://[fe80::9]:554/…"),
        (
            "http://cam.local/videostream.asf?user=admin&pwd=hunter2&res=1",
            "http://cam.local/videostream.asf?user=***&pwd=***&res=1",
        ),
        ("http://cam.local/user=admin&password=hunter2/live", "http://cam.local/user=***&password=***/live"),
    ):
        assert redact(f"Error opening input file {address}.") == f"Error opening input file {said}" + (
            "" if "…" in said else "."
        )
        assert redact(f"'{address}' failed") == f"'{said}' failed"
    assert redact("BirdNET says 0.70 & pass=1") == "BirdNET says 0.70 & pass=1"
    assert split_credentials("http://birdnet:p%40ss:w@birdnetpi.local/stream") == (
        "http://birdnetpi.local/stream",
        "birdnet",
        "p@ss:w",
    )
    url = with_credentials("http://birdnetpi.local/stream", "birdnet", "p@ss/w:d")
    assert url == "http://birdnet:p%40ss%2Fw%3Ad@birdnetpi.local/stream"
    assert split_credentials(url)[1:] == ("birdnet", "p@ss/w:d")
    # A password typed with an "@" in it: the host is after the last one, as ffmpeg reads it.
    assert split_credentials("rtsp://admin:p@ssw0rd@cam.local/s") == (
        "rtsp://cam.local/s",
        "admin",
        "p@ssw0rd",
    )
    assert redact("rtsp://admin:p@ssw0rd@cam.local/s failed") == "rtsp://***@cam.local/… failed"
    assert split_credentials("http://cam.local:8080/snap?to=a@b.org") == (
        "http://cam.local:8080/snap?to=a@b.org",
        None,
        None,
    )


def test_a_change_says_what_it_affects():
    old = Settings()
    assert plan(old, old.model_copy(update={"station_name": "Oak Hill"})) == ["api"]
    new = old.model_copy(
        update={
            "detection": old.detection.model_copy(update={"min_conf": 0.8, "slope": 1.2}),
            "storage": old.storage.model_copy(update={"clip_codec": "flac"}),
        }
    )
    assert plan(old, new) == ["clips", "detector", "model"]
    assert plan(old, old, secrets_changed=True) == ["sources"]


@pytest.fixture
def store(tmp_path):
    data = DataDir(tmp_path / "s")
    data.save(Settings(station_name="Oak Hill"))
    return SettingsStore(data)


def _editable(settings: Settings) -> dict:
    return {k: v for k, v in settings.model_dump(mode="json").items() if k != "revision"}


def test_saving_keeps_passwords_apart_and_counts_revisions(store):
    body = _editable(store.current())
    body["sources"] = [
        {"name": "Pi stream", "kind": "stream", "url": "http://birdnet:hunter2@birdnetpi.local/stream"}
    ]
    old, new, effects, fields = store.update(body, 0)
    assert new.revision == 1 and effects == ["sources"] and "sources.credentials" in fields
    saved = store.data.settings_path.read_text(encoding="utf-8")
    assert "hunter2" not in saved and "http://birdnetpi.local/stream" in saved
    assert store.secrets.source("Pi stream") == {"username": "birdnet", "password": "hunter2"}
    if os.name == "posix":
        assert oct(store.secrets.path.stat().st_mode & 0o777) == "0o600"
    # The password isn't sent back, so saving without it keeps it; "" clears it.
    again = _editable(new)
    again["sources"] = [{**again["sources"][0], "password": None}]
    store.update(again, 1)
    assert store.secrets.source("Pi stream")["password"] == "hunter2"
    again["sources"] = [{**again["sources"][0], "password": ""}]
    store.update(again, 2)
    assert store.secrets.source("Pi stream") == {"username": "birdnet", "password": None}
    with pytest.raises(StaleSettings):
        store.update(again, 1)  # someone saved revision 2 and 3 since


def test_bad_settings_are_refused_in_plain_words(store):
    body = _editable(store.current())
    body["location"] = {"latitude": 123, "longitude": 0, "timezone": "Mars/Olympus"}
    body["sources"] = [
        {"name": "Roof", "kind": "stream", "url": "file:///etc/passwd"},
        {"name": "roof", "kind": "alsa", "device": "hw:1"},
    ]
    with pytest.raises(SettingsRejected) as err:
        store.update(body, 0)
    fields = {e["field"] for e in err.value.errors}
    assert "location.latitude" in fields and "location.timezone" in fields
    assert any("rtsp://" in e["message"] for e in err.value.errors)  # not a local file
    assert store.current().revision == 0  # nothing was saved


@pytest.fixture(scope="module")
def station(tmp_path_factory):
    data = DataDir(tmp_path_factory.mktemp("settings"))
    seed_demo(data, days=5, now_ms=NOW, with_clips=False)
    return data


def test_the_settings_api(station):
    app = create_app(station, clock=lambda: NOW)
    admin, member = signed_in(app, station), signed_in(app, station, "member")
    current = admin.get("/api/v2/settings").json()
    assert current["revision"] == station.load().revision and current["applied_revision"] is None
    body = {k: v for k, v in current.items() if k not in ("revision", "applied_revision")}
    changed = {**body, "station_name": "Maple Lane North"}
    assert (
        member.put(
            "/api/v2/settings", json={"revision": current["revision"], "settings": changed}
        ).status_code
        == 403
    )
    saved = admin.put("/api/v2/settings", json={"revision": current["revision"], "settings": changed}).json()
    assert saved["revision"] == current["revision"] + 1 and [e["key"] for e in saved["effects"]] == ["api"]
    assert admin.get("/api/v2/station").json()["name"] == "Maple Lane North"  # at once
    stale = admin.put("/api/v2/settings", json={"revision": current["revision"], "settings": changed})
    assert stale.status_code == 409 and stale.json()["settings"]["station_name"] == "Maple Lane North"
    bad = admin.put(
        "/api/v2/settings",
        json={
            "revision": saved["revision"],
            "settings": {**changed, "detection": {**changed["detection"], "min_conf": 2}},
        },
    )
    assert bad.status_code == 422 and bad.json()["errors"][0]["field"] == "detection.min_conf"
    con = connect(station.db_path)
    entry = con.execute("SELECT detail FROM audit_log WHERE action = 'settings_changed'").fetchone()
    assert json.loads(entry[0])["fields"] == ["station_name"]
    con.close()


def test_moving_the_station_works_insights_out_again(station):
    """Sunrise and local dates run through Insights, so a new place asks for them afresh at once."""
    from wrennie.insights.snapshots import data_version

    app = create_app(station, clock=lambda: NOW)
    admin = signed_in(app, station)

    def meta(key):
        con = connect(station.db_path)
        try:
            row = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return (row[0] if row else None), data_version(con)
        finally:
            con.close()

    assert meta("jobs.poke.snapshot")[0] is None
    before = meta("insights.basis")[1]
    current = admin.get("/api/v2/settings").json()
    body = {k: v for k, v in current.items() if k not in ("revision", "applied_revision")}
    body["station_name"] = "Maple Lane West"  # not something Insights depend on
    saved = admin.put("/api/v2/settings", json={"revision": current["revision"], "settings": body}).json()
    assert meta("jobs.poke.snapshot")[0] is None and meta("insights.basis")[1] == before
    body["location"] = {**body["location"], "latitude": 38.7, "longitude": -90.4}
    saved = admin.put("/api/v2/settings", json={"revision": saved["revision"], "settings": body}).json()
    assert "location" in [e["key"] for e in saved["effects"]]
    assert meta("jobs.poke.snapshot")[0] == str(NOW + 5_000)
    assert meta("insights.basis")[1] != before


def test_the_weather_record_starts_the_moment_the_station_has_its_place(tmp_path):
    """On as a station comes, with nothing to ask about until it knows where it is: given its place,
    it is fetched within seconds (not at the next hour); turned off, a new place asks for nothing.
    While the station is still being set up, the first ask waits: the place is given on one step and
    the switch is shown on the next, so turned off there, nothing was ever asked."""
    from wrennie.api.routes.settings import WEATHER_SETTING_UP_MS
    from wrennie.store import migrate

    data = DataDir(tmp_path / "new")
    data.save(Settings())
    con = connect(data.db_path)
    migrate(con)
    con.close()
    admin = signed_in(create_app(data, clock=lambda: NOW, run_jobs=False), data)

    def asked() -> str | None:
        con = connect(data.db_path)
        try:
            row = con.execute("SELECT value FROM meta WHERE key = 'jobs.poke.weather'").fetchone()
            con.execute("DELETE FROM meta WHERE key = 'jobs.poke.weather'")
            con.commit()
            return row[0] if row else None
        finally:
            con.close()

    def save(current: dict, **changes) -> dict:
        body = {k: v for k, v in current.items() if k not in ("revision", "applied_revision")} | changes
        saved = admin.put("/api/v2/settings", json={"revision": current["revision"], "settings": body})
        assert saved.status_code == 200, saved.text
        return admin.get("/api/v2/settings").json()

    current = admin.get("/api/v2/settings").json()
    assert current["weather"] is True and current["location"]["latitude"] is None
    current = save(current, station_name="Oak Hill")
    assert asked() is None  # no place yet: nothing to ask about
    here = {**current["location"], "latitude": 38.6, "longitude": -90.2, "timezone": "America/Chicago"}
    current = save(current, location=here)
    # Still being set up: its owner sees the switch on the step after this one, so it waits for that
    # (and a burst of saves asks once: the request that is waiting stays as it is).
    assert WEATHER_SETTING_UP_MS >= 60_000
    assert asked() == str(NOW + WEATHER_SETTING_UP_MS)
    assert admin.post("/api/v2/setup/finish").status_code == 200
    current = save(current, location={**here, "latitude": 38.65})
    assert asked() == str(NOW + 3_000)  # set up: another place's weather, at once
    current = save(current, station_name="Oak Hill West")
    assert asked() is None  # (nothing about the weather changed)
    current = save(current, location={**here, "latitude": 38.7})
    assert asked() == str(NOW + 3_000)  # another place: its weather, at once
    current = save(current, weather=False)
    current = save(current, location={**here, "latitude": 38.8})
    assert asked() is None  # turned off, it asks for nothing
    current = save(current, weather=True)
    assert asked() == str(NOW + 3_000)


def test_a_demo_asks_for_no_weather(station):
    # Its weather is made up with its birds: the real weather at its place would be written over it.
    assert station.load().weather is False


class Tone(AudioSource):
    kind = "stream"
    live = True

    def __init__(self, amplitude: float, fail: str | None = None) -> None:
        super().__init__("Test", 48000)
        self.amplitude, self.fail = amplitude, fail

    def read(self, frames: int):
        if self.fail:
            raise SourceError(self.fail)
        t = np.arange(frames) / self.sample_rate
        return (self.amplitude * np.sin(2 * np.pi * 3000 * t)).astype(np.float32)


def test_trying_a_microphone_says_how_it_sounds():
    heard = listen_briefly(Tone(0.05), seconds=1.0)
    assert heard.ok and -35 < heard.level_db < -25 and "clearly" in heard.message
    silent = listen_briefly(Tone(0.00001), seconds=1.0)
    assert not silent.ok and "there's no sound" in silent.message
    broken = listen_briefly(Tone(0.1, fail="ffmpeg stopped: rtsp://ann:hunter2@cam.local 401"), seconds=1.0)
    assert not broken.ok and "password" in broken.message
    assert "hunter2" not in broken.detail and "***@" in broken.detail
    odd = listen_briefly(Tone(0.1, fail="ffmpeg stopped: something new"), seconds=1.0)
    assert odd.message == "ffmpeg stopped: something new" and odd.detail is None


def test_the_source_test_route(station, monkeypatch):
    import wrennie.runtime

    monkeypatch.setattr(wrennie.runtime, "make_source", lambda src, rate, secrets=None, **_: Tone(0.05))
    admin = signed_in(create_app(station, clock=lambda: NOW), station)
    body = admin.post(
        "/api/v2/settings/sources/test", json={"source": {"name": "Yard", "kind": "alsa", "device": "hw:1"}}
    ).json()
    assert body["ok"] and body["seconds"] >= 2.5
    missing = admin.post("/api/v2/settings/sources/test", json={"source": {"kind": "stream", "url": ""}})
    assert missing.status_code == 422


@pytest.fixture
def in_use(station, monkeypatch):
    """A station listening to its USB microphone: what "Test it" says of a device, with the sound
    that comes in meanwhile, and what it opened to find out (as arecord does when it is taken)."""
    import wrennie.runtime
    from wrennie import soundcards
    from wrennie.audio.ring import RingBuffer
    from wrennie.engine import LiveSource

    rate, usb = 48000, "plughw:CARD=Lavalier,DEV=0"
    ring, opened = RingBuffer(rate * 20), []
    listed = (
        "card 1: Lavalier [USB Lavalier Microphone], device 0: USB Audio [USB Audio]\n"
        "card 2: Other [USB PnP Sound Device], device 0: USB Audio [USB Audio]\n"
    )
    found = soundcards.cards(lambda command, **_: subprocess.CompletedProcess(command, 0, listed, ""))
    monkeypatch.setattr(soundcards, "cards", lambda run: found)
    monkeypatch.setattr(soundcards, "own_default", lambda *a: False)
    busy = "arecord stopped (exit 1): arecord: main:850: audio open error: Device or resource busy"

    def make(src, rate, secrets=None, **_):
        opened.append(src.device)
        return Tone(0.05, fail=busy if src.device in (usb, "hw:1,0", "default") else None)

    monkeypatch.setattr(wrennie.runtime, "make_source", make)
    state = {"on": [LiveSource("Microphone", rate, ring, lambda i: NOW + i, usb, usb)]}
    admin = signed_in(create_app(station, clock=lambda: NOW, live=lambda: state["on"]), station)

    def test(device: str, loud: float | None = 0.05) -> dict:
        opened.clear()
        stop = threading.Event()

        def plays():
            while loud is not None and not stop.is_set():  # (faster than a microphone, to be done sooner)
                t = np.arange(rate) / rate
                ring.write((loud * np.sin(2 * np.pi * 3000 * t)).astype(np.float32))
                stop.wait(0.05)

        sound = threading.Thread(target=plays)
        sound.start()
        try:
            source = {"name": "Microphone", "kind": "alsa", "device": device}
            return admin.post("/api/v2/settings/sources/test", json={"source": source}).json()
        finally:
            stop.set()
            sound.join()

    return SimpleNamespace(test=test, opened=opened, state=state, usb=usb, ring=ring, rate=rate)


@pytest.mark.parametrize("device", ["plughw:CARD=Lavalier,DEV=0", "hw:1,0", "default"])
def test_the_microphone_in_use_is_heard_through_wrennie(in_use, device):
    """It can't be opened twice: "Test it" said that another program was using it, and that was Wrennie."""
    said = in_use.test(device)
    assert said["ok"] and said["message"] == "This microphone is working. Wrennie is listening to it now."
    assert said["detail"] is None and -35 < said["level_db"] < -25 and said["seconds"] == 3.0
    assert in_use.opened == []


def test_the_microphone_in_use_may_be_silent_or_too_loud(in_use):
    silent = in_use.test(in_use.usb, 0.0)
    assert not silent["ok"] and silent["message"] == (
        "Wrennie is listening to this microphone, but there's no sound. Make sure it's plugged in and not muted."
    )
    loud = in_use.test(in_use.usb, 0.9)
    assert loud["ok"] and "very loud" in loud["message"] and in_use.opened == []


def test_a_microphone_wrennie_isnt_using_is_opened_as_ever(in_use):
    other = in_use.test("plughw:CARD=Other,DEV=0")
    assert (
        other["ok"]
        and "Hearing it clearly" in other["message"]
        and in_use.opened == ["plughw:CARD=Other,DEV=0"]
    )
    # One that Wrennie can't record from either, as another program has it: it isn't giving any sound.
    in_use.state["on"] = [replace(on, device=None, opened=None) for on in in_use.state["on"]]
    taken = in_use.test(in_use.usb)
    assert not taken["ok"] and taken["message"].startswith("Another program is using that microphone.")


def test_a_microphone_that_stops_while_it_is_tested_is_opened(in_use, monkeypatch):
    import wrennie.audio.probe as probe

    monkeypatch.setattr(probe.listen_along, "__defaults__", (3.0, 0.2))
    assert "Another program" in in_use.test(in_use.usb, None)["message"] and in_use.opened == [in_use.usb]


def test_a_secret_store_starts_empty(tmp_path):
    secrets = SecretStore(tmp_path)
    assert secrets.load() == {} and secrets.source("anything") == {} and secrets.mtime() == 0.0
    Source(name="Yard", kind="alsa", device="plughw:CARD=Device,DEV=0")  # a typical ALSA device is fine
    with pytest.raises(ValueError):
        Source(name="Yard", kind="alsa", device="--help")


def test_a_station_set_to_the_older_model_runs_the_new_one():
    """BirdNET 2.4 could be chosen once. Its scores are on another scale, so the numbers set for it
    go with it, and the rest of the settings stay."""
    was = {"model": "birdnet-2.4", "min_conf": 0.4, "single_hit_conf": 0.6, "slope": 0.75, "min_hits": 3}
    now = Settings.model_validate({"detection": was, "location": {"timezone": "America/Chicago"}})
    new = Settings().detection
    assert now.detection.model == "birdnet-3.0" and now.detection.min_hits == 3
    assert (now.detection.min_conf, now.detection.single_hit_conf, now.detection.slope) == (
        new.min_conf,
        new.single_hit_conf,
        new.slope,
    )
    assert now.location.timezone == "America/Chicago"
    assert Settings.model_validate({"detection": {"min_conf": 0.8}}).detection.min_conf == 0.8


def test_nowhere_is_not_a_place():
    """0, 0 is what BirdNET-Pi writes when it couldn't find out where it is: no place, so the station
    asks for its own instead of judging its birds by what lives in the ocean off West Africa."""
    assert not Location(latitude=0, longitude=0).is_set
    assert not Settings.model_validate({"location": {"latitude": 0.0, "longitude": 0.0}}).location.is_set
    assert Location(latitude=51.4779, longitude=0).is_set and Location(latitude=0, longitude=9.45).is_set
