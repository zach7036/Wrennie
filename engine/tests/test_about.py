"""A few words about each bird, from its Wikipedia article: quoted as written, credited, and only
while the station may ask Wikipedia at all. Wikipedia is played by a stand-in here; nothing reaches
the internet."""

from __future__ import annotations

import datetime as dt
import io
import json
import urllib.error
from urllib.parse import parse_qs, urlparse

import pytest

from tests.conftest import signed_in
from wrennie import about
from wrennie.api import create_app
from wrennie.demo import seed_demo
from wrennie.settings import DataDir
from wrennie.store import connect
from wrennie.timeutil import to_utc_ms, zone

NOW = to_utc_ms(dt.datetime(2026, 9, 28, 8, 41, tzinfo=zone("America/Chicago")))

FIRST = "The northern cardinal (Cardinalis cardinalis) is a bird in the genus Cardinalis."
SECOND = "It can be found in southeastern Canada and through the eastern United States."


class Response(io.BytesIO):
    headers = {"Content-Type": "application/json"}


class Wikipedia:
    """Answers the one question asked of Wikipedia, from a dictionary of articles: each is its
    title, its sentences, and whether it is only a list of things by that name. ``redirects`` send
    a scientific name on to the article filed under the English one."""

    def __init__(self, articles: dict[str, dict], redirects: dict[str, str] | None = None):
        self.articles, self.redirects = articles, redirects or {}
        self.asked: list[dict] = []
        self.agents: set[str] = set()
        self.offline = False

    def __call__(self, request, timeout=30):
        self.agents.add(request.get_header("User-agent"))
        if self.offline:
            raise urllib.error.URLError("temporary failure in name resolution")
        parts = urlparse(request.full_url)
        assert parts.netloc == "en.wikipedia.org", f"unexpected address {request.full_url}"
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.asked.append(q)
        assert q["prop"] == "extracts|info|pageprops" and q["explaintext"] == "1" and q["exintro"] == "1"
        title = self.redirects.get(q["titles"], q["titles"])
        article = self.articles.get(title)
        address = "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")
        if article is None:
            page = {"title": title, "missing": True, "fullurl": address}
        else:
            page = {
                "title": title,
                "extract": " ".join(article["sentences"][: int(q["exsentences"])]),
                "fullurl": address,
                **({"pageprops": {"disambiguation": ""}} if article.get("list") else {}),
            }
        return Response(json.dumps({"query": {"pages": [page]}}).encode())


@pytest.fixture
def station(tmp_path) -> DataDir:
    data = DataDir(tmp_path / "about")
    seed_demo(data, days=5, now_ms=NOW, with_clips=False)
    settings = data.load()
    settings.photos = True
    data.save(settings)
    return data


def bird(con, sci: str) -> int:
    return con.execute("SELECT id FROM species WHERE sci_name = ?", (sci,)).fetchone()[0]


def test_a_bird_gets_the_opening_of_its_article_with_its_credit(station):
    wiki = Wikipedia(
        {"Northern cardinal": {"sentences": [FIRST, SECOND, "A third sentence that isn’t wanted."]}},
        {"Cardinalis cardinalis": "Northern cardinal"},
    )
    con = connect(station.db_path)
    cardinal = bird(con, "Cardinalis cardinalis")
    assert about.fetch(con, cardinal, opener=wiki, now_ms=NOW) == "ok"
    assert about.get(con, cardinal) == {
        "text": f"{FIRST} {SECOND}",  # two sentences, as they were written
        "title": "Northern cardinal",
        "source": "Wikipedia",
        "source_url": "https://en.wikipedia.org/wiki/Northern_cardinal",
        "license": "CC BY-SA 4.0",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
    }
    # Asked by its scientific name, once, and saying who is asking (as Wikimedia asks of everyone).
    assert [q["titles"] for q in wiki.asked] == ["Cardinalis cardinalis"]
    assert all(agent and agent.startswith("Wrennie/") for agent in wiki.agents)
    con.close()


def test_two_long_sentences_become_the_first_alone_and_never_a_cut_one(station):
    long_second = "It " + "ranges widely, " * 30 + "and so on."
    wiki = Wikipedia({"Cardinalis cardinalis": {"sentences": [FIRST, long_second]}})
    con = connect(station.db_path)
    cardinal = bird(con, "Cardinalis cardinalis")
    assert about.fetch(con, cardinal, opener=wiki, now_ms=NOW) == "ok"
    assert about.get(con, cardinal)["text"] == FIRST
    assert [q["exsentences"] for q in wiki.asked] == ["2", "1"]
    # A first sentence that runs on and on isn't "a few words": nothing is kept, and nothing is cut.
    wiki.articles["Cardinalis cardinalis"] = {"sentences": ["The bird " + "is very " * 80 + "long.", SECOND]}
    assert about.fetch(con, cardinal, opener=wiki, now_ms=NOW) == "none"
    assert about.get(con, cardinal) is None
    con.close()


def test_only_the_spacing_of_the_words_is_put_right():
    left = "The pileated woodpecker ( PY-lee-ay-tid ; Dryocopus pileatus ) is a large ,\n crow-sized  woodpecker ."
    assert (
        about._tidy(left)
        == "The pileated woodpecker (PY-lee-ay-tid; Dryocopus pileatus) is a large, crow-sized woodpecker."
    )
    assert about._tidy(None) == ""


def test_a_list_of_things_by_that_name_is_passed_over_for_the_bird_itself(station):
    con = connect(station.db_path)
    cardinal = bird(con, "Cardinalis cardinalis")
    common = con.execute("SELECT common_name FROM species WHERE id = ?", (cardinal,)).fetchone()[0]
    # Nothing under the scientific name; the English name has the article.
    wiki = Wikipedia({common: {"sentences": [FIRST, SECOND]}})
    assert about.fetch(con, cardinal, opener=wiki, now_ms=NOW) == "ok"
    assert [q["titles"] for q in wiki.asked] == ["Cardinalis cardinalis", common]
    assert about.get(con, cardinal)["title"] == common
    # Only a list of things called that: not about the bird, so nothing is quoted, and the bird
    # is looked for again in a couple of months (articles get written).
    wiki = Wikipedia({common: {"sentences": ["Cardinal may refer to several things."], "list": True}})
    assert about.fetch(con, cardinal, opener=wiki, now_ms=NOW) == "none"
    assert about.get(con, cardinal) is None
    status, again = con.execute(
        "SELECT status, next_utc_ms FROM about WHERE species_id = ?", (cardinal,)
    ).fetchone()
    assert status == "none" and again == NOW + about.NONE_RETRY_MS
    assert cardinal not in about.due(con, NOW + 1)
    assert cardinal in about.due(con, NOW + about.NONE_RETRY_MS, 1000)
    con.close()


def test_the_job_works_through_the_birds_heard_and_keeps_what_it_has_when_offline(station, monkeypatch):
    from wrennie.jobs.runner import POKE_PREFIX

    monkeypatch.setattr(about, "PER_RUN", 4)
    con = connect(station.db_path)
    names = [r[0] for r in con.execute("SELECT sci_name FROM species WHERE kind = 'bird'")]
    wiki = Wikipedia({sci: {"sentences": [f"{sci} is a bird.", "It sings."]} for sci in names})
    waiting = len(about.due(con, NOW, 1000))
    assert waiting > 4
    said = about.run(station, opener=wiki, now_ms=lambda: NOW, pause_s=0)
    assert said == "4 birds’ descriptions fetched"
    # More are waiting: the job is asked back in seconds, not in ten minutes.
    assert con.execute("SELECT 1 FROM meta WHERE key = ?", (POKE_PREFIX + "photos",)).fetchone()
    for _ in range(waiting):
        about.run(station, opener=wiki, now_ms=lambda: NOW, pause_s=0)
    assert about.due(con, NOW, 1000) == []
    assert about.run(station, opener=wiki, now_ms=lambda: NOW, pause_s=0) == ""  # nothing to do, nothing said
    have = con.execute("SELECT count(*) FROM about WHERE status = 'ok'").fetchone()[0]
    assert have == waiting

    # Months on, the articles are read again; with the station offline every bird keeps its words,
    # the job stops after two failures in a row, and those two are tried again within the hour.
    later = NOW + about.REFRESH_MS + 1
    wiki.offline = True
    said = about.run(station, opener=wiki, now_ms=lambda: later, pause_s=0)
    assert said == "Wikipedia couldn’t be reached for the birds’ descriptions; trying again later"
    assert con.execute("SELECT count(*) FROM about WHERE status = 'ok'").fetchone()[0] == have
    assert (
        con.execute(
            "SELECT count(*) FROM about WHERE next_utc_ms = ?", (later + about.RETRY_MS[0],)
        ).fetchone()[0]
        == 2
    )
    con.close()


def test_nothing_is_asked_while_photos_are_off(tmp_path):
    data = DataDir(tmp_path / "off")
    seed_demo(data, days=3, now_ms=NOW, with_clips=False, photos=False)
    wiki = Wikipedia({})
    assert about.run(data, opener=wiki, now_ms=lambda: NOW, pause_s=0) == ""
    assert wiki.asked == []


def test_a_birds_page_is_given_the_words_only_while_photos_are_on(station):
    wiki = Wikipedia({"Cardinalis cardinalis": {"sentences": [FIRST, SECOND]}})
    con = connect(station.db_path)
    cardinal = bird(con, "Cardinalis cardinalis")
    other = con.execute(
        "SELECT id FROM species WHERE kind = 'bird' AND id != ? LIMIT 1", (cardinal,)
    ).fetchone()[0]
    about.fetch(con, cardinal, opener=wiki, now_ms=NOW)
    con.commit()
    con.close()
    app = create_app(station, clock=lambda: NOW)
    viewer = signed_in(app, station, "viewer")
    told = viewer.get(f"/api/v2/species/{cardinal}").json()["about"]
    assert told["text"] == f"{FIRST} {SECOND}" and told["source"] == "Wikipedia"
    assert (
        told["source_url"].startswith("https://en.wikipedia.org/wiki/") and told["license"] == "CC BY-SA 4.0"
    )
    assert viewer.get(f"/api/v2/species/{other}").json()["about"] is None  # (not looked up yet)

    # With photos off the station doesn't ask Wikipedia, and doesn't show what it once fetched.
    settings = station.load()
    settings.photos = False
    station.save(settings)
    off = create_app(station, clock=lambda: NOW)
    assert signed_in(off, station, "viewer").get(f"/api/v2/species/{cardinal}").json()["about"] is None
