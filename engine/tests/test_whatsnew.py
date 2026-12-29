"""What's new: each person is told once, after a new version is installed, what changed in it."""

from __future__ import annotations

from tests.conftest import signed_in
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

    assert unread(None, "0.3.0") == []  # a new account has nothing to catch up on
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


def test_each_person_is_told_once(repo, data):
    app = create_app(data, clock=lambda: NOW, run_jobs=False)
    admin = signed_in(app, data)
    member = signed_in(app, data, "member")

    # Opening the app for the first time: nothing to catch up on, and this version is where they start.
    first = admin.get("/api/v2/me/whatsnew").json()
    assert first["version"] == __version__ and first["unread"] == []
    assert [note["version"] for note in first["notes"]] == [note["version"] for note in whatsnew.notes()]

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

    assert told("test-admin") == __version__ and told("test-member") is None

    # A newer version is installed (said here by what they were last told being older).
    told("test-admin", "0.0.9")
    told("test-member", "0.0.9")
    unread = admin.get("/api/v2/me/whatsnew").json()["unread"]
    assert [note["version"] for note in unread] == [note["version"] for note in whatsnew.notes()]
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
    from fastapi.testclient import TestClient

    assert TestClient(app).get("/api/v2/me/whatsnew").status_code in (401, 403)
