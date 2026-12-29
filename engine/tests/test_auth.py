"""Accounts and access: setting up, signing in, roles, share links, tokens and the route list."""

from __future__ import annotations

import datetime as dt
import json
import re

import pytest
from fastapi.testclient import TestClient

from tests.conftest import TEST_PASSWORD, api_routes, signed_in
from wrennie.api import create_app
from wrennie.auth import Throttle, listed, required
from wrennie.auth.passwords import PasswordRejected, check_policy, hash_password, verify_password
from wrennie.demo import DEMO_LOGIN, seed_demo
from wrennie.settings import DataDir, Pause
from wrennie.store import connect, migrate
from wrennie.timeutil import to_utc_ms, zone

NOW = to_utc_ms(dt.datetime(2026, 9, 28, 8, 41, tzinfo=zone("America/Chicago")))


@pytest.fixture(scope="module")
def station(tmp_path_factory):
    data = DataDir(tmp_path_factory.mktemp("auth"))
    seed_demo(data, days=10, now_ms=NOW)
    return data


@pytest.fixture
def fresh(tmp_path):
    data = DataDir(tmp_path / "new")
    con = connect(data.db_path)
    migrate(con)
    con.close()
    return data


def test_passwords_are_hashed_checked_and_upgradable():
    stored = hash_password("correct horse battery")
    assert stored.startswith("scrypt$") and "correct" not in stored
    assert verify_password("correct horse battery", stored) == (True, False)
    assert verify_password("wrong horse battery", stored) == (False, False)
    weaker = hash_password("correct horse battery", n=2**12)
    assert verify_password("correct horse battery", weaker) == (True, True)  # rehash on next sign-in
    for bad, name in (("short", "ann"), ("ann-smith", "Ann-Smith")):
        with pytest.raises(PasswordRejected):
            check_policy(bad, name)


def test_a_new_station_is_claimed_with_the_setup_code(fresh):
    app = create_app(fresh, clock=lambda: NOW)
    code = app.state.wrennie.setup_code
    assert code and (fresh.root / "setup-code").read_text(encoding="utf-8").strip() == code
    client = TestClient(app)
    me = client.get("/api/v2/auth/me").json()
    assert me["kind"] == "anonymous" and me["setup_needed"] is True
    assert client.get("/api/v2/now").status_code == 401  # nothing is open before setup
    wrong = client.post(
        "/api/v2/auth/setup", json={"code": "AAAA-AAAA", "name": "ann", "password": "a long password"}
    )
    assert wrong.status_code == 403
    weak = client.post("/api/v2/auth/setup", json={"code": code, "name": "ann", "password": "short"})
    assert weak.status_code == 422 and "8 characters" in weak.json()["detail"]
    done = client.post(
        "/api/v2/auth/setup",
        json={"code": code.lower().replace("-", ""), "name": "ann", "password": "a long password"},
    )
    assert done.status_code == 200 and done.json()["role"] == "admin" and done.json()["setup_needed"] is False
    cookie = done.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie and "Path=/" in cookie and "Secure" not in cookie
    assert not (fresh.root / "setup-code").exists()
    assert client.get("/api/v2/now").status_code == 200
    again = TestClient(create_app(fresh, clock=lambda: NOW)).post(
        "/api/v2/auth/setup", json={"code": code, "name": "eve", "password": "another long one"}
    )
    assert again.status_code == 409


def test_signing_in_out_and_guessing(station):
    client = TestClient(create_app(station, clock=lambda: NOW))
    assert (
        client.post("/api/v2/auth/login", json={"name": "demo", "password": "nope-nope"}).status_code == 401
    )
    assert (
        client.post("/api/v2/auth/login", json={"name": "nobody", "password": "nope-nope"}).status_code == 401
    )
    ok = client.post("/api/v2/auth/login", json={"name": DEMO_LOGIN[0], "password": DEMO_LOGIN[1]})
    assert ok.status_code == 200 and ok.json()["user"]["name"] == "demo" and ok.json()["demo"] is True
    csrf = ok.json()["csrf"]
    assert client.get("/api/v2/now").status_code == 200
    assert client.post("/api/v2/auth/logout", headers={"X-CSRF-Token": csrf}).json() == {"signed_out": True}
    assert client.get("/api/v2/now").status_code == 401
    con = connect(station.db_path)
    actions = [r[0] for r in con.execute("SELECT action FROM audit_log ORDER BY id")]
    assert actions.count("sign_in_failed") >= 2 and "sign_in" in actions
    con.close()


def test_repeated_wrong_passwords_are_slowed_down():
    clock = [1000.0]
    throttle = Throttle(clock=lambda: clock[0])
    for _ in range(5):
        assert throttle.wait("name:ann") == 0
        throttle.failed("name:ann")
    throttle.failed("name:ann")  # the sixth wrong try in a row
    assert throttle.wait("name:ann") == pytest.approx(2.0)
    clock[0] += 2.5
    assert throttle.wait("name:ann") == 0
    throttle.succeeded("name:ann")
    assert throttle.wait("name:ann") == 0


def test_the_api_says_how_long_to_wait(station):
    client = TestClient(create_app(station, clock=lambda: NOW))
    for _ in range(6):
        client.post("/api/v2/auth/login", json={"name": "guesser", "password": "wrong-password"})
    slowed = client.post("/api/v2/auth/login", json={"name": "guesser", "password": "wrong-password"})
    assert slowed.status_code == 429 and int(slowed.headers["retry-after"]) >= 1


def test_changes_need_the_csrf_token_and_the_same_site(station):
    client = signed_in(create_app(station, clock=lambda: NOW), station)
    sid = client.get("/api/v2/species").json()["items"][0]["species_id"]
    csrf = client.headers.pop("X-CSRF-Token")
    assert client.post(f"/api/v2/species/{sid}/prefs", json={"favorite": True}).status_code == 403
    wrong = client.post(
        f"/api/v2/species/{sid}/prefs", json={"favorite": True}, headers={"X-CSRF-Token": "x" * 32}
    )
    assert wrong.status_code == 403
    cross = client.post(
        f"/api/v2/species/{sid}/prefs",
        json={"favorite": True},
        headers={"X-CSRF-Token": csrf, "Sec-Fetch-Site": "cross-site"},
    )
    assert cross.status_code == 403
    ok = client.post(f"/api/v2/species/{sid}/prefs", json={"favorite": True}, headers={"X-CSRF-Token": csrf})
    assert ok.status_code == 200


def test_roles(station):
    app = create_app(station, clock=lambda: NOW)
    viewer, member, admin = (signed_in(app, station, role) for role in ("viewer", "member", "admin"))
    item = admin.get("/api/v2/events", params={"limit": 1}).json()["items"][0]
    answer = {"event_id": item["id"], "verdict": "unsure"}
    assert (
        viewer.get("/api/v2/now").status_code == 200 and viewer.get("/api/v2/review/queue").status_code == 200
    )
    assert viewer.post("/api/v2/reviews", json=answer).status_code == 403
    assert member.post("/api/v2/reviews", json=answer).status_code == 200
    assert member.get("/api/v2/people").status_code == 403
    assert admin.get("/api/v2/people").status_code == 200
    health = viewer.get("/api/v2/health").json()
    assert "database" in health and "jobs" in health
    anonymous = TestClient(app).get("/api/v2/health").json()
    assert set(anonymous) == {"status", "version", "heard_utc_ms", "starting", "updating", "setup_needed"}


def test_a_microphone_that_is_only_starting_is_no_problem(fresh):
    """For some seconds after any start the engine is up and its microphones aren't yet: the pages used
    to call that "Listening, with a problem"."""

    def health(*states):
        con = connect(fresh.db_path)
        said = {
            "running": True,
            "updated_utc_ms": NOW - 5000,
            "sources": [{"name": "Yard", "state": x} for x in states],
        }
        con.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('engine.status', ?)", (json.dumps(said),)
        )
        con.commit()
        con.close()
        said = TestClient(create_app(fresh, clock=lambda: NOW)).get("/api/v2/health").json()
        return said["status"], said["starting"]

    assert health("starting") == health("starting", "starting") == ("ok", True)
    assert health("running") == ("ok", False)
    assert health("running", "starting") == ("ok", False)  # one is enough to be listening
    # One in trouble isn't on its way (nor is one that never got going: the engine calls that an error).
    assert health("error") == health("starting", "error") == ("ok", False)


def test_the_updater_can_ask_when_a_microphone_last_gave_sound(fresh):
    """Without signing in (it runs beside the app), and without being told anything else."""

    def heard(**status):
        con = connect(fresh.db_path)
        said = {"running": True, "updated_utc_ms": NOW - 5000, "sources": [], **status}
        con.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('engine.status', ?)", (json.dumps(said),)
        )
        con.commit()
        con.close()
        return TestClient(create_app(fresh, clock=lambda: NOW)).get("/api/v2/health").json()["heard_utc_ms"]

    def source(state, ms):
        return {"name": "Yard", "state": state, "last_audio_utc_ms": ms}

    assert heard() is None and heard(sources=[source("running", None)]) is None
    assert heard(sources=[source("error", NOW - 1000)]) is None  # (a camera that dropped out just now)
    # One that works is enough: an offline camera beside it changes nothing.
    assert heard(sources=[source("error", NOW - 9000), source("running", NOW - 2000)]) == NOW - 2000
    # While someone has it paused there is nothing to hear, and that is as it should be.
    settings = fresh.load()
    settings.pause = Pause()
    fresh.save(settings)
    assert heard(paused={"by": "pause", "until_utc_ms": None}, sources=[source("off", None)]) == NOW


def test_the_last_admin_stays(station):
    admin = signed_in(create_app(station, clock=lambda: NOW), station)
    people = admin.get("/api/v2/people").json()["items"]
    admins = [p for p in people if p["role"] == "admin" and not p["disabled"]]
    for p in admins[1:]:
        assert admin.patch(f"/api/v2/people/{p['id']}", json={"role": "member"}).status_code == 200
    last = admins[0]
    assert admin.patch(f"/api/v2/people/{last['id']}", json={"role": "viewer"}).status_code == 422
    assert admin.delete(f"/api/v2/people/{last['id']}").status_code == 422
    for p in admins[1:]:
        admin.patch(f"/api/v2/people/{p['id']}", json={"role": "admin"})


def test_share_links_let_visitors_look(station):
    app = create_app(station, clock=lambda: NOW)
    admin = signed_in(app, station)
    link = admin.post("/api/v2/share-links", json={"label": "For the neighbours"}).json()
    secret = link["path"].rsplit("/", 1)[1]
    visitor = TestClient(app)
    me = visitor.post("/api/v2/auth/share", json={"token": secret}).json()
    assert me["kind"] == "guest" and me["level"] == "guest" and me["can_listen"] is False
    assert (
        visitor.get("/api/v2/now").status_code == 200 and visitor.get("/api/v2/insights").status_code == 200
    )
    assert visitor.get("/api/v2/review/queue").status_code == 403
    assert visitor.get("/api/v2/export/detections.csv").status_code == 403
    assert visitor.get("/api/v2/live").json()["reason"] == "not_shared"
    assert visitor.get("/api/v2/live/audio").status_code == 403
    assert admin.delete(f"/api/v2/share-links/{link['id']}").status_code == 200
    assert visitor.get("/api/v2/now").status_code == 401  # the link is off: so is its visitor
    assert TestClient(app).post("/api/v2/auth/share", json={"token": secret}).status_code == 404


def test_tokens_for_programs(station):
    app = create_app(station, clock=lambda: NOW)
    admin = signed_in(app, station)
    read = admin.post("/api/v2/tokens", json={"label": "Home Assistant", "scope": "read"}).json()
    program = TestClient(app, headers={"Authorization": f"Bearer {read['token']}"})
    assert program.get("/api/v2/now").status_code == 200
    item = admin.get("/api/v2/events", params={"limit": 1}).json()["items"][0]
    assert (
        program.post("/api/v2/reviews", json={"event_id": item["id"], "verdict": "unsure"}).status_code == 403
    )
    # Nor its owner's own things: signing them out, or how the app looks for them.
    session = program.get("/api/v2/auth/sessions").json()["items"][0]["id"]
    ended = program.delete(f"/api/v2/auth/sessions/{session}")
    assert ended.status_code == 403 and "only read" in ended.json()["detail"]
    assert program.put("/api/v2/me/prefs", json={"prefs": {"theme": "dark"}}).status_code == 403
    assert admin.get("/api/v2/people").status_code == 200
    write = admin.post("/api/v2/tokens", json={"label": "Script", "scope": "write"}).json()
    writer = TestClient(app, headers={"Authorization": f"Bearer {write['token']}"})
    assert (
        writer.post("/api/v2/reviews", json={"event_id": item["id"], "verdict": "unsure"}).status_code == 200
    )
    assert admin.delete(f"/api/v2/tokens/{read['id']}").status_code == 200
    assert program.get("/api/v2/now").status_code == 401
    con = connect(station.db_path)
    assert (
        con.execute("SELECT count(*) FROM api_tokens WHERE token_hash = ?", (read["token"],)).fetchone()[0]
        == 0
    )
    con.close()


def test_changing_a_password_signs_out_elsewhere(station):
    app = create_app(station, clock=lambda: NOW)
    here, elsewhere = signed_in(app, station, "member"), signed_in(app, station, "member")
    weak = here.post("/api/v2/auth/password", json={"current": TEST_PASSWORD, "new": "short"})
    assert weak.status_code == 422
    wrong = here.post(
        "/api/v2/auth/password", json={"current": "not it at all", "new": "a brand new password"}
    )
    assert wrong.status_code == 403
    assert (
        here.post(
            "/api/v2/auth/password", json={"current": TEST_PASSWORD, "new": "a brand new password"}
        ).status_code
        == 200
    )
    assert here.get("/api/v2/now").status_code == 200 and elsewhere.get("/api/v2/now").status_code == 401
    assert [s["current"] for s in here.get("/api/v2/auth/sessions").json()["items"]] == [True]
    here.post("/api/v2/auth/password", json={"current": "a brand new password", "new": TEST_PASSWORD})


def test_an_expired_session_is_signed_out(station):
    client = signed_in(create_app(station, clock=lambda: NOW), station, "viewer")
    con = connect(station.db_path)
    con.execute("UPDATE sessions SET expires_utc_ms = ?", (NOW - 1,))
    con.close()
    assert (
        signed_in(create_app(station, clock=lambda: NOW), station, "viewer").get("/api/v2/now").status_code
        == 200
    )
    assert client.get("/api/v2/station").status_code in (200, 401)  # remembered for half a minute at most
    assert (
        TestClient(create_app(station, clock=lambda: NOW), cookies=client.cookies)
        .get("/api/v2/now")
        .status_code
        == 401
    )


def _sample(path: str) -> str:
    return re.sub(
        r"\{(\w+)(:\w+)?\}",
        lambda m: "2026-09-28" if "date" in m.group(1) else ("migration" if m.group(1) == "topic" else "1"),
        path,
    )


def test_every_route_says_who_may_use_it(station):
    app = create_app(station, clock=lambda: NOW, web_dir=None)
    unlisted = [f"{method} {path}" for method, path in api_routes(app) if not listed(method, _sample(path))]
    assert unlisted == [], "every API route needs a level in wrennie/auth/policy.py"
    assert required("GET", "/api/v2/a-route-nobody-listed") == "admin"  # deny by default


# -- many at once ------------------------------------------------------------------------------------------


def new_station(tmp_path) -> DataDir:
    data = DataDir(tmp_path / "station")
    data.root.mkdir()
    con = connect(data.db_path)
    migrate(con)
    con.close()
    return data


def test_a_burst_of_passwords_is_looked_at_a_few_at_a_time(tmp_path, monkeypatch):
    """Each password takes 32 MB to check, on purpose. Two hundred at the same moment are let in as
    five would be, two are worked on at once, and the rest are turned away."""
    import threading
    import time as clock_time

    from wrennie.auth import passwords

    data = new_station(tmp_path)
    app = create_app(data, run_jobs=False)
    signed_in(app, data)
    real, lock, now, most, checked = passwords.hashlib.scrypt, threading.Lock(), 0, 0, 0

    def scrypt(*args, **kw):
        nonlocal now, most, checked
        with lock:
            now, checked = now + 1, checked + 1
            most = max(most, now)
        try:
            clock_time.sleep(0.02)
            return real(*args, **kw)
        finally:
            with lock:
                now -= 1

    passwords.burn_time("warm up")
    monkeypatch.setattr(passwords.hashlib, "scrypt", scrypt)
    client, answers = TestClient(app), []

    def guess(k: int) -> None:
        r = client.post("/api/v2/auth/login", json={"name": f"someone{k}", "password": "not the password"})
        answers.append(r.status_code)

    threads = [threading.Thread(target=guess, args=(k,)) for k in range(60)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(answers) == 60 and set(answers) == {401, 429}
    assert most <= passwords.AT_ONCE and checked == answers.count(401) <= 8


def test_guessing_the_password_on_the_change_page_is_slowed_down_too(tmp_path):
    data = new_station(tmp_path)
    app = create_app(data, run_jobs=False)
    member = signed_in(app, data, "member")
    body = {"current": "wrong every time", "new": "a new password 123"}
    codes = [member.post("/api/v2/auth/password", json=body).status_code for _ in range(8)]
    assert codes[:5] == [403] * 5 and codes[-1] == 429
    # It locks nobody out of signing in.
    assert signed_in(app, data, "member").get("/api/v2/auth/me").status_code == 200
