"""Listening live: the pitch lowered as the sound arrives, the microphone as MP3 for apps that
aren't Wrennie, and the address with a key that opens that one stream and nothing else. The
microphone here is a buffer filled by the test: nothing is recorded and nothing leaves."""

from __future__ import annotations

import asyncio
import base64
import json
import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from tests.conftest import signed_in
from tests.test_notify import NOW, Station
from wrennie.api import create_app
from wrennie.api.routes import live
from wrennie.api.routes.live import MP3_LISTENERS, mp3_stream, pcm_stream
from wrennie.audio import mp3
from wrennie.audio.pitch import LivePitch
from wrennie.audio.ring import RingBuffer
from wrennie.engine import LiveSource

RATE = 48000


def tone(hz: float, seconds: float) -> np.ndarray:
    t = np.arange(round(RATE * seconds)) / RATE
    return (0.4 * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def loudest_hz(x: np.ndarray) -> float:
    spectrum = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return float(np.argmax(spectrum) * RATE / len(x))


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x**2)))


def microphone(sound: np.ndarray) -> LiveSource:
    ring = RingBuffer(RATE * 4)
    ring.write(sound)
    return LiveSource("Yard", RATE, ring, lambda i: 1_000_000 + i * 1000 // RATE)


def once():
    """Listening that ends after the first block (a listener who hangs up)."""
    polls = 0

    async def disconnected() -> bool:
        nonlocal polls
        polls += 1
        return polls > 1

    return disconnected


# -- the pitch, lowered as the sound arrives ---------------------------------------------------------------


def test_the_pitch_is_lowered_as_the_sound_arrives():
    song = tone(4000, 3)
    for semitones, wanted in ((-12, 2000.0), (-6, 4000 / 2**0.5), (-24, 1000.0)):
        whole = LivePitch(RATE, semitones).process(song)
        assert abs(len(whole) - len(song)) <= 2048  # as long as what went in, give or take a window
        middle = whole[RATE : 2 * RATE]
        assert abs(loudest_hz(middle) - wanted) < 2, semitones
        assert 0.8 < rms(middle) / rms(song) < 1.1, semitones  # and about as loud

        # However the sound is cut into blocks, the same comes out: nothing clicks where they join.
        rng = np.random.default_rng(7)
        lower, parts, at = LivePitch(RATE, semitones), [], 0
        while at < len(song):
            n = int(rng.integers(100, 9000))
            parts.append(lower.process(song[at : at + n]))
            at += n
        assert np.allclose(np.concatenate(parts), whole, atol=1e-4), semitones

    # Nothing is left above where the lowered sound can be (the stretching's echo is taken out).
    lowered = LivePitch(RATE, -12).process(tone(9000, 2))[RATE // 2 : RATE + RATE // 2]
    spectrum = np.abs(np.fft.rfft(lowered * np.hanning(len(lowered))))
    hz = np.arange(len(spectrum)) * RATE / len(lowered)
    assert spectrum[hz > 13_000].max() < 0.001 * spectrum.max()
    assert abs(loudest_hz(lowered) - 4500) < 2
    assert len(LivePitch(RATE, -12).process(np.zeros(0, np.float32))) == 0


def test_the_microphone_is_sent_lowered_when_asked():
    src = microphone(tone(4000, 2))
    plain = asyncio.run(_first(pcm_stream(src, 0, once())))
    assert len(plain) == 2 * RATE * 2  # every sample, two bytes each
    lowered = asyncio.run(_first(pcm_stream(src, 0, once(), -12)))
    heard = np.frombuffer(lowered, "<i2").astype(np.float32) / 32767
    assert abs(len(heard) - 2 * RATE) <= 2048
    assert abs(loudest_hz(heard[RATE // 2 : RATE + RATE // 2]) - 2000) < 2


async def _first(stream) -> bytes:
    return b"".join([chunk async for chunk in stream])


# -- MP3, for apps that aren't Wrennie -------------------------------------------------------------------


def test_the_microphone_becomes_mp3_as_it_arrives():
    if not mp3.available():
        pytest.skip("this machine's sound library can't write MP3")
    encoder = mp3.Mp3Stream(RATE)
    block = tone(3000, 0.25)
    sent = [encoder.encode(block) for _ in range(40)]  # ten seconds, a quarter of a second at a time
    encoder.close()
    assert all(len(part) > 0 for part in sent[1:])  # frames go out as the sound comes in, not at the end
    data = b"".join(sent)
    assert data[0] == 0xFF and data[1] & 0xE0 == 0xE0  # an MPEG frame, from the first byte
    assert 100_000 < len(data) * 8 / 10 < 175_000  # about 128 kbit/s
    encoder.close()  # closing twice is nobody's problem

    # As a stream: it counts who is listening, and stops counting when they hang up.
    counted = []
    src = microphone(tone(3000, 1))
    data = asyncio.run(_first(mp3_stream(src, 0, once(), counted.append)))
    assert data[0] == 0xFF and counted == [1, -1]


def test_a_listener_who_hangs_up_mid_block_waits_for_it(monkeypatch):
    """The encoder was closed under a block still being encoded, which took the whole program down."""
    if not mp3.available():
        pytest.skip("this machine's sound library can't write MP3")
    encoder = mp3.Mp3Stream(RATE)
    order, begun, real = [], threading.Event(), encoder._file

    class Slow:
        def write(self, samples):
            begun.set()
            time.sleep(0.2)
            real.write(samples)
            order.append("encoded")

        def close(self):
            order.append("closed")
            real.close()

    encoder._file = Slow()
    thread = threading.Thread(target=encoder.encode, args=(tone(3000, 0.25),))
    thread.start()
    assert begun.wait(5)
    encoder.close()
    thread.join()
    assert order == ["encoded", "closed"]


def test_the_listening_address_opens_one_stream_and_nothing_else(tmp_path):
    s = Station(tmp_path)
    src = microphone(tone(3000, 1))
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False, live=lambda: [src])
    ctx = app.state.wrennie
    admin, member = signed_in(app, s.data), signed_in(app, s.data, "member")
    stranger = TestClient(app)
    # A source that isn't there answers at once: getting that far means the door was opened.
    door = "/api/v2/live/listen.mp3?source=5"

    assert admin.get("/api/v2/live/address").json()["on"] is False
    assert member.get("/api/v2/live/address").status_code == 403
    assert member.post("/api/v2/live/address").status_code == 403
    closed = stranger.get(door)
    assert closed.status_code == 401 and closed.headers["www-authenticate"].startswith("Basic")
    assert stranger.get(f"{door}&key=anything").status_code == 401
    assert member.get(door).status_code == 404  # whoever may listen in the app may listen this way too

    made = admin.post("/api/v2/live/address").json()
    key = made["key"]
    assert made["on"] and made["path"] == f"/api/v2/live/listen.mp3?key={key}" and len(key) >= 30
    assert stranger.get(f"{door}&key={key}").status_code == 404
    assert stranger.get(f"{door}&key={key}x").status_code == 401
    # A player that asks for a name and password is given the key as the password.
    basic = base64.b64encode(f"vlc:{key}".encode()).decode()
    assert stranger.get(door, headers={"Authorization": f"Basic {basic}"}).status_code == 404
    assert stranger.get(door, headers={"Authorization": "Basic not-base64!"}).status_code == 401
    # The key opens that stream and nothing else.
    for elsewhere in ("/api/v2/now", "/api/v2/live/audio", "/api/v2/live", "/api/v2/settings"):
        assert stranger.get(f"{elsewhere}?key={key}").status_code == 401, elsewhere
    # The station keeps the key's hash, never the key; and the app is never told it again.
    kept = json.loads((s.data.root / "secrets.json").read_text(encoding="utf-8"))
    assert key not in json.dumps(kept) and len(kept["listening"]["key_hash"]) == 64
    state = admin.get("/api/v2/live/address").json()
    assert (
        state["on"]
        and state["created_utc_ms"] == NOW
        and "key" not in state
        and state["limit"] == MP3_LISTENERS
    )

    # Saving settings leaves it be; a new address stops the old one working; off is off.
    settings = admin.get("/api/v2/settings").json()
    revision = settings.pop("revision")
    settings.pop("applied_revision")
    assert admin.put("/api/v2/settings", json={"revision": revision, "settings": settings}).status_code == 200
    assert stranger.get(f"{door}&key={key}").status_code == 404
    second = admin.post("/api/v2/live/address").json()["key"]
    assert second != key
    assert stranger.get(f"{door}&key={key}").status_code == 401
    assert stranger.get(f"{door}&key={second}").status_code == 404
    assert admin.delete("/api/v2/live/address").json()["on"] is False
    assert stranger.get(f"{door}&key={second}").status_code == 401
    made_log = [e["action"] for e in admin.get("/api/v2/audit").json()["items"]]
    assert made_log.count("listening_address_made") == 2 and "listening_address_removed" in made_log

    # No more apps at once than the station allows, and none when listening in is turned off.
    third = admin.post("/api/v2/live/address").json()["key"]
    ctx.mp3_listeners = MP3_LISTENERS
    assert stranger.get(f"/api/v2/live/listen.mp3?key={third}").status_code == 503
    ctx.mp3_listeners = 0
    s.data.save(s.data.load().model_copy(update={"live_audio": False}))
    ctx.settings = s.data.load()
    assert stranger.get(f"/api/v2/live/listen.mp3?key={third}").status_code == 404
    assert admin.get("/api/v2/live/address").json()["listening_allowed"] is False

    # The app's own stream takes a pitch, within what the station will lower it by.
    assert admin.get("/api/v2/live/audio?pitch=3").status_code == 422
    assert admin.get("/api/v2/live/audio?pitch=-30").status_code == 422


# -- who may listen is asked again and again, and which microphone it is ------------------------------------


@pytest.fixture
def listening(tmp_path, monkeypatch):
    """A station with a microphone, and a way to listen that says when the station ended it."""
    monkeypatch.setattr(live, "ALLOWED_S", 0.0)
    s = Station(tmp_path)
    s.data.save(s.data.load().model_copy(update={"live_audio": True}))
    sources = [microphone(tone(3000, 2))]
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False, live=lambda: list(sources))

    def end_of(path: str, headers: dict, meanwhile) -> bytes:
        """Ask for ``path``; once sound has come, do ``meanwhile``, and give what came in all. The
        listener never hangs up: it is the station that must end it."""

        async def ask() -> bytes:
            got, first, asked = b"", asyncio.Event(), False
            address, _, query = path.partition("?")
            scope = {
                "type": "http", "http_version": "1.1", "method": "GET", "scheme": "http", "path": address,
                "raw_path": address.encode(), "query_string": query.encode(), "root_path": "",
                "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
                "client": ("10.0.0.9", 5), "server": ("station", 80), "app": app, "state": {},
            }  # fmt: skip

            async def receive():
                nonlocal asked
                if not asked:
                    asked = True
                    return {"type": "http.request", "body": b"", "more_body": False}
                await asyncio.sleep(3600)

            async def send(message):
                nonlocal got
                if message["type"] == "http.response.body" and message.get("body"):
                    got += message["body"]
                    first.set()

            answering = asyncio.create_task(app(scope, receive, send))
            for _ in range(500):  # (an MP3 begins with what is heard from now on)
                if first.is_set():
                    break
                sources[0].ring.write(tone(3000, 0.2))
                await asyncio.sleep(0.02)
            assert first.is_set()
            await asyncio.to_thread(meanwhile)
            await asyncio.wait_for(answering, 10)  # (it would go on for ever)
            return got

        return asyncio.run(ask())

    return s, app, sources, end_of


def cookie_of(client) -> dict:
    return {"Cookie": "; ".join(f"{c.name}={c.value}" for c in client.cookies.jar)}


def test_sound_ends_when_its_listener_may_no_longer_listen(listening):
    s, app, _, end_of = listening
    admin = signed_in(app, s.data)
    link = admin.post("/api/v2/share-links", json={"label": "A friend", "listen": True}).json()

    def visitor() -> dict:
        friend = TestClient(app)
        assert (
            friend.post("/api/v2/auth/share", json={"token": link["path"].split("/")[-1]}).status_code == 200
        )
        return cookie_of(friend)

    # The microphone turned off in Settings, the listening address made anew, the link taken back.
    sound = "/api/v2/live/audio?preroll=2"
    off = s.data.load().model_copy(update={"live_audio": False})
    assert end_of(sound, visitor(), lambda: s.data.save(off))
    s.data.save(off.model_copy(update={"live_audio": True}))
    if mp3.available():
        key = admin.post("/api/v2/live/address").json()["key"]
        assert end_of(f"/api/v2/live/listen.mp3?key={key}", {}, lambda: admin.post("/api/v2/live/address"))
    them = visitor()
    assert end_of(sound, them, lambda: admin.delete(f"/api/v2/share-links/{link['id']}"))
    # The news of what is heard ends with it too: it is a feed as long as the sound.
    link = admin.post("/api/v2/share-links", json={"label": "Another", "listen": False}).json()
    assert end_of("/api/v2/stream", visitor(), lambda: admin.delete(f"/api/v2/share-links/{link['id']}"))


def test_sound_ends_with_the_microphone_it_comes_from(listening):
    """Listening started again has a new microphone, with sound of its own: whoever waited at the
    old one is let go, and connects to the new one."""
    s, app, sources, end_of = listening
    admin = cookie_of(signed_in(app, s.data))

    def started_again() -> None:
        sources[0] = microphone(tone(2000, 2))

    assert end_of("/api/v2/live/audio?preroll=2", admin, started_again)
    assert end_of("/api/v2/live/audio?preroll=2", admin, sources.clear)  # paused: nothing to listen to


def test_an_open_page_does_not_hold_up_a_stop(tmp_path):
    """The server waits for the answers it is giving, and an open page's never end: with one open, a
    restart (and every update) took the minute and a half until systemd ended the program."""
    import http.client

    from wrennie import jobs
    from wrennie.api.serving import server

    s = Station(tmp_path)
    source = microphone(tone(1000, 2))
    app = create_app(s.data, live=lambda: [source])
    cookies = "; ".join(f"{k}={v}" for k, v in signed_in(app, s.data).cookies.items())
    serving = server(app, host="127.0.0.1", port=0)
    running = threading.Thread(target=serving.run, daemon=True)
    running.start()
    until = time.monotonic() + 20
    while not (serving.started and app.state.wrennie.runner.leader) and time.monotonic() < until:
        time.sleep(0.05)
    port = serving.servers[0].sockets[0].getsockname()[1]
    pages = []
    for path in ("/api/v2/stream", "/api/v2/stream", "/api/v2/live/audio"):
        page = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        page.request("GET", path, headers={"Cookie": cookies})
        answer = page.getresponse()
        assert answer.status == 200 and answer.read(8), path
        pages.append((page, answer))
    assert jobs.active(s.con, round(time.time() * 1000))

    asked = time.monotonic()
    serving.should_exit = True  # as SIGTERM has it
    running.join(15)
    assert not running.is_alive() and time.monotonic() - asked < 10
    for page, answer in pages:
        answer.read()  # each ended as an answer does, not cut off
        page.close()
    # It stopped in good order: the next start takes the background work up at once, where it
    # waited a minute for the lease of a program that was gone.
    assert not jobs.active(s.con, round(time.time() * 1000))
