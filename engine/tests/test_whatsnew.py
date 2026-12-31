"""What's new: each person is told once, after a new version is installed, what changed in it."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import TEST_PASSWORD, signed_in
from wrennie import __version__, whatsnew
from wrennie.api import create_app
from wrennie.auth import AuthStore
from wrennie.store import connect

NOW = 1_797_000_000_000


def test_every_version_says_what_changed():
    """A release can't be built without notes for its version, written for whoever uses the station."""
    notes = whatsnew.notes()
    versions = [whatsnew.numbers(note["version"]) for note in notes]
    assert whatsnew.numbers(__version__) in versions, f"whatsnew.json says nothing of version {__version__}"
    assert versions == sorted(set(versions), reverse=True)  # each once, newest first
    for note in notes:
        assert set(note) == {"version", "date", "headline", "changes"}, note
        assert note["headline"].strip() and 1 <= len(note["changes"]) <= 6, note["version"]
        for change in note["changes"]:
            assert (
                set(change) <= {"title", "text", "href", "link"}
                and change["title"].strip()
                and change["text"].strip()
            )
            assert len(change["title"]) <= 60 and len(change["text"]) <= 170, change[
                "title"
            ]  # a line or two each
            # Where it is, in the app: a page of its own, never somewhere else on the web.
            assert change.get("href", "/").startswith("/") and "//" not in change.get("href", "/")
            # ...and the way there says where it goes.
            assert ("href" in change) == bool(change.get("link", "").strip()), change["title"]


def test_what_someone_has_not_read():
    said = tuple(
        {"version": version, "date": "", "headline": version, "changes": [{"title": "t", "text": "x"}]}
        for version in ("0.3.0", "0.2.1", "0.2.0", "0.1.0")
    )

    def unread(seen, current):
        return [note["version"] for note in whatsnew.since(seen, current, said)]

    assert unread(None, "0.3.0") == []  # someone added to the station has nothing to catch up on
    assert unread("0.3.0", "0.3.0") == []
    assert unread("0.2.1", "0.3.0") == ["0.3.0"]
    assert unread("0.1.0", "0.3.0") == [
        "0.3.0",
        "0.2.1",
        "0.2.0",
    ]  # several updates since: all of it, newest first
    assert unread("0.1.0", "0.2.1") == ["0.2.1", "0.2.0"]  # (and nothing of a version that isn't installed)
    assert unread("0.3.0", "0.2.1") == []  # an update was undone: nothing new in going back
    # A trial build of a version has that version's notes, and counts as installed anew each time.
    assert unread("0.2.1", "0.3.0-test.1") == ["0.3.0"]
    assert unread("0.3.0-test.1", "0.3.0-test.2") == ["0.3.0"]
    assert unread("0.3.0-test.2", "v0.3") == ["0.3.0"]
    assert (
        unread("0.3.0", "0.4.0") == []
    )  # (a version nobody wrote notes for says nothing, rather than something old)
    assert whatsnew.numbers("v0.2.1-test.3") == (0, 2, 1) and whatsnew.numbers("1.0") == (1,)


def test_someone_new_to_wrennie_is_told_what_it_does():
    """A short welcome with the main things, laid out as a version's notes. (Not what changed in this or
    that version: they never had another.)"""
    said = whatsnew.welcome()
    assert set(said) == {"version", "date", "headline", "changes"} and said["version"] == __version__
    assert said["headline"].strip() and 3 <= len(said["changes"]) <= 5
    for change in said["changes"]:
        assert set(change) <= {"title", "text", "href", "link"}
        assert 0 < len(change["title"]) <= 60 and 0 < len(change["text"]) <= 170, change["title"]
        assert ("href" in change) == ("link" in change) and change.get("href", "/x").startswith("/")


def test_each_person_is_told_once(repo, data):
    app = create_app(data, clock=lambda: NOW, run_jobs=False)
    admin = signed_in(app, data)
    member = signed_in(app, data, "member")
    every = [note["version"] for note in whatsnew.notes()]

    # Whoever set the station up opens the app for the first time: a welcome with the main things
    # Wrennie does, until they have read it. Every version's notes are on the Station page.
    for _ in range(2):
        first = admin.get("/api/v2/me/whatsnew").json()
        assert first["version"] == __version__ and first["first"] is True
        assert first["unread"] == [whatsnew.welcome()]
        assert [note["version"] for note in first["notes"]] == every
    read = admin.post("/api/v2/me/whatsnew/seen").json()
    assert read["unread"] == [] and read["first"] is False
    after = admin.get("/api/v2/me/whatsnew").json()
    assert after["unread"] == [] and after["first"] is False

    # Someone added to the station has nothing to catch up on: this version is where they start.
    # (An admin as well: it is their station's owner who chose Wrennie, and has read it.)
    con = connect(data.db_path)
    AuthStore(con).add_user("second", TEST_PASSWORD, role="admin", display_name="Second", now_ms=NOW)
    con.close()
    second = TestClient(app)
    assert second.post("/api/v2/auth/login", json={"name": "second", "password": TEST_PASSWORD}).is_success
    theirs = second.get("/api/v2/me/whatsnew").json()
    assert theirs["unread"] == [] and theirs["first"] is False

    def told(name: str, version: str | None = None) -> str | None:
        con = connect(data.db_path)
        try:
            store = AuthStore(con)
            user_id = next(u["id"] for u in store.users() if u["name"] == name)
            if version is not None:
                store.set_told_of(user_id, version, now_ms=NOW)
                con.commit()
            return store.told_of(user_id)
        finally:
            con.close()

    assert told("test-admin") == told("second") == __version__ and told("test-member") is None

    # A newer version is installed (said here by what they were last told being older).
    told("test-admin", "0.0.9")
    told("test-member", "0.0.9")
    updated = admin.get("/api/v2/me/whatsnew").json()
    unread = updated["unread"]
    assert [note["version"] for note in unread] == every and updated["first"] is False
    assert unread[0]["headline"] and unread[0]["changes"][0]["title"]
    assert admin.get("/api/v2/me/whatsnew").json()["unread"] == unread  # until it has been read
    # Choosing how the app looks doesn't lose track of it, and never shows it as a choice of theirs.
    saved = admin.put("/api/v2/me/prefs", json={"prefs": {"theme": "dark"}}).json()
    assert saved["prefs"] == {"theme": "dark"} and told("test-admin") == "0.0.9"

    # Read: not shown again. It is each person's own: the member hasn't read it yet.
    assert admin.post("/api/v2/me/whatsnew/seen").json()["unread"] == []
    assert admin.get("/api/v2/me/whatsnew").json()["unread"] == []
    assert told("test-admin") == __version__
    assert admin.get("/api/v2/me/prefs").json()["prefs"] == {"theme": "dark"}
    assert member.get("/api/v2/me/whatsnew").json()["unread"] == unread

    # Nobody who isn't signed in is told anything.
    assert TestClient(app).get("/api/v2/me/whatsnew").status_code in (401, 403)
