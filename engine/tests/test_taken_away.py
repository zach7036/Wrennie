"""Who was removed, and what was turned off, stays that way when an older backup is restored."""

from __future__ import annotations

import contextlib
import io

import pytest

from tests.test_backup import NOW
from wrennie import backup, fullbackup
from wrennie.auth.access import keep_taken_away
from wrennie.auth.store import AuthStore
from wrennie.runtime import open_store
from wrennie.settings import DataDir
from wrennie.store import connect

DAY = 86_400_000
WORD = "a long enough phrase 42"


class House:
    """A station with an owner and whoever they let in, before and after a backup."""

    def __init__(self, tmp_path, name: str = "house", at: int = NOW) -> None:
        self.data = DataDir(tmp_path / name)
        self.con, _ = open_store(self.data)
        self.auth, self.at = AuthStore(self.con), at
        self.ids: dict[str, int] = {}
        self.add("owner", "admin")

    def add(self, name: str, role: str = "member") -> int:
        self.at += 1000
        self.ids[name] = self.auth.add_user(name, WORD, role=role, display_name=None, now_ms=self.at)
        self.auth.audit("person_added", now_ms=self.at, name=name)
        return self.ids[name]

    def remove(self, name: str) -> None:
        self.at += 1000
        self.auth.remove_user(self.ids[name])
        self.auth.audit("person_removed", now_ms=self.at, person=self.ids[name], name=name)

    def restore(self, path, kind: str = "small") -> None:
        self.con.close()
        self.at += DAY
        if kind == "small":
            backup.restore(self.data, path, now_ms=self.at)
        else:
            fullbackup.read_all(self.data, io.BytesIO(path))
            fullbackup.apply(self.data, now_ms=self.at)
        self.con = connect(self.data.db_path)
        self.auth = AuthStore(self.con)

    def keep(self, kind: str = "small"):
        self.at += DAY
        if kind == "small":
            return backup.make(self.data, "manual", now_ms=self.at)
        return b"".join(fullbackup.Outgoing(self.data, now_ms=self.at).pieces())

    def people(self) -> dict[str, tuple[str, bool]]:
        return {u["name"]: (u["role"], bool(u["disabled"])) for u in self.auth.users()}


@pytest.fixture
def house(tmp_path):
    h = House(tmp_path)
    yield h
    h.con.close()


@pytest.mark.parametrize("kind", ["small", "full"])
def test_a_restore_lets_nobody_back_in(house, kind):
    h = house
    for name in ("guest", "lodger", "cousin"):
        h.add(name)
    a = h.auth
    links = {
        n: a.add_share_link(n, can_listen=True, created_by=1, now_ms=h.at, expires_utc_ms=None) for n in "xy"
    }
    keys = {n: a.add_token(h.ids["owner"], n, "read", now_ms=h.at) for n in "xy"}
    theirs = a.add_token(h.ids["guest"], "theirs", "write", now_ms=h.at)[1]
    tokens = {
        n: a.start_session(user_id=h.ids["owner"], now_ms=h.at, label=n) for n in ("here", "lost phone")
    }
    older = h.keep(kind)

    h.remove("guest")
    a.update_user(h.ids["lodger"], disabled=True)
    a.revoke_share_link(links["x"][0], now_ms=h.at)
    a.revoke_token(keys["x"][0], now_ms=h.at)
    h.con.execute("DELETE FROM sessions WHERE label = 'lost phone'")
    h.add("newcomer")  # (since the backup: they go, as whatever is newer than a backup does)

    h.restore(older, kind)
    assert h.people() == {"owner": ("admin", False), "lodger": ("member", True), "cousin": ("member", False)}
    assert h.auth.check_password("guest", WORD) is None and h.auth.check_password("lodger", WORD) is None
    assert h.auth.check_password("cousin", WORD)
    works = {n: bool(h.auth.share_link_for(secret, h.at)) for n, (_, secret) in links.items()}
    assert works == {"x": False, "y": True}
    assert {n: bool(h.auth.token_identity(t, h.at)) for n, (_, t) in keys.items()} == {"x": False, "y": True}
    assert h.auth.token_identity(theirs, h.at) is None
    assert [r[0] for r in h.con.execute("SELECT label FROM sessions")] == ["here"]
    assert h.auth.session_identity(tokens["here"], h.at - 2 * DAY)
    assert h.auth.session_identity(tokens["lost phone"], h.at - 2 * DAY) is None

    # Restored again, or another one after it: the database that is there now has no word of the
    # guest's removal but what the first restore noted.
    h.restore(older, kind)
    assert "guest" not in h.people() and not h.auth.share_link_for(links["x"][1], h.at)


def test_someone_new_with_a_removed_persons_number_is_let_in(house):
    h = house
    h.add("guest")
    first = h.keep()
    h.remove("guest")
    assert h.add("neighbor") == h.ids["guest"]  # (the number is used again)
    second = h.keep()
    h.restore(first)
    assert set(h.people()) == {"owner"}
    h.restore(second)
    assert set(h.people()) == {"owner", "neighbor"}


def test_there_is_always_an_admin_after_a_restore(house):
    h = house
    h.add("friend")
    older = h.keep()
    # The station changes hands: who set it up is removed, a friend runs it, and later someone new.
    h.auth.update_user(h.ids["friend"], role="admin")
    h.remove("owner")
    h.restore(older)
    assert h.people() == {"friend": ("admin", False)}
    h.add("successor", "admin")
    h.remove("friend")
    h.restore(older)
    assert h.people() == {"successor": ("admin", False)}
    assert h.auth.check_password("successor", WORD)


def test_another_stations_backup_brings_all_its_people(tmp_path, house):
    h = house
    h.add("guest")
    older = h.keep()
    # A new memory card, set up afresh: it has an owner of its own, and has removed someone too.
    new = House(tmp_path, "new", at=NOW + 90 * DAY)
    new.add("other")
    new.remove("other")
    new.restore(older)
    assert set(new.people()) == {"owner", "guest"}
    new.con.close()


def test_a_database_that_cant_be_read_stops_no_restore(tmp_path, house):
    broken, older = tmp_path / "broken.db", tmp_path / "older.db"
    broken.write_bytes(b"not a database" * 100)
    house.con.execute("VACUUM INTO ?", (str(older),))
    assert keep_taken_away(broken, older) is None
    assert keep_taken_away(tmp_path / "none.db", older) is None
    assert keep_taken_away(older, broken) is None
    # A backup of a time before there were accounts has nobody to keep out.
    with contextlib.closing(connect(tmp_path / "early.db")) as con:
        con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    assert keep_taken_away(older, tmp_path / "early.db") is None
