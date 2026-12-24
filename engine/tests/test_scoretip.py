"""The tip about a bird that is often wrong: when it is given, and which birds it names."""

from __future__ import annotations

import pytest

from tests.conftest import signed_in
from wrennie import scoretip
from wrennie.api import create_app
from wrennie.models.base import ModelInfo
from wrennie.timeutil import local_stamp, zone

NOW = 1_797_000_000_000
DAY = scoretip.DAY_MS
TZ = zone("America/Chicago")
OWL, JAY, WREN = "Bubo virginianus", "Cyanocitta cristata", "Thryothorus ludovicianus"
NAMES = {OWL: "Great Horned Owl", JAY: "Blue Jay", WREN: "Carolina Wren"}


def heard(repo, sci, *, score=0.65, days_ago=1.0, origin="live"):
    start = int(NOW - days_ago * DAY)
    return repo.insert_event(
        species_id=repo.ensure_species(sci, NAMES[sci]),
        source_id=repo.ensure_source("mic", "alsa"),
        model_id=repo.ensure_model(ModelInfo("fake", "1", 48000, 3.0)),
        start_ms=start,
        end_ms=start + 3000,
        stamp=local_stamp(start, TZ),
        max_conf=score,
        mean_conf=score,
        hits=2,
        status="confirmed",
        origin=origin,
    )


def said(repo, sci, verdict="no", *, times=1, at=NOW - DAY, heard_as=None, **how):
    """``times`` detections of ``sci``, a few minutes apart, each answered."""
    how_heard = heard_as or {}
    for n in range(times):
        event = heard(repo, sci, **{"days_ago": 1 + n / 200, **how_heard})
        repo.record_review(event, verdict, created_utc_ms=at, **how)


def often(repo, score=0.6):
    return [(b["common_name"], b["wrong"]) for b in scoretip.often_wrong(repo.con, NOW, score)]


def test_a_bird_said_no_to_a_few_times_is_named(repo):
    said(repo, OWL, times=2)
    assert often(repo) == []
    said(repo, OWL, reason="not_bird")
    said(repo, JAY, times=5, heard_as={"days_ago": 2})
    assert often(repo) == [("Blue Jay", 5), ("Great Horned Owl", 3)]  # the most often wrong first


def test_the_bird_the_model_named_is_the_one_that_is_wrong(repo):
    wren = repo.ensure_species(WREN, NAMES[WREN])
    said(repo, JAY, times=3, species_id=wren)
    assert often(repo) == [("Blue Jay", 3)]


@pytest.mark.parametrize(
    "why",
    ["right more often", "scored high", "long ago", "from before", "a recording or a pet", "taken back"],
)
def test_a_bird_a_higher_score_would_not_help_is_not_named(repo, why):
    if why == "right more often":
        said(repo, OWL, times=3)
        said(repo, OWL, "yes", times=4, heard_as={"days_ago": 3})
    elif why == "scored high":
        said(repo, OWL, times=1)
        said(repo, OWL, times=3, heard_as={"score": 0.87, "days_ago": 3})
    elif why == "long ago":
        said(repo, OWL, times=5, at=NOW - 31 * DAY)
    elif why == "from before":
        said(repo, OWL, times=5, heard_as={"origin": "import"})
    elif why == "a recording or a pet":
        said(repo, OWL, times=5, reason="not_wild")
    else:
        said(repo, OWL, times=3)
        repo.undo_review(repo.con.execute("SELECT max(id) FROM reviews").fetchone()[0])
    assert often(repo) == []


def test_a_bird_already_seen_to_is_not_named(repo):
    said(repo, OWL, times=3)
    owl = repo.ensure_species(OWL, NAMES[OWL])
    repo.set_pref(owl, min_conf=0.7)
    assert often(repo) == [("Great Horned Owl", 3)]  # (raised, but not yet to what is suggested)
    repo.set_pref(owl, min_conf=0.8)
    assert often(repo) == []
    repo.set_pref(owl, min_conf=None)
    repo.set_pref(owl, rule="never")
    assert often(repo) == []


def test_when_it_is_given(repo):
    def show(told, now=NOW, score=0.6):
        return scoretip.tip(repo.con, told, now, score)["show"]

    heard(repo, JAY, days_ago=1)
    heard(repo, JAY, days_ago=2)
    heard(repo, JAY, days_ago=3, origin="import")
    assert not show({})  # a station that has only just started
    heard(repo, JAY, days_ago=3)
    assert show({})
    assert not show({}, score=0.8)  # (every bird is held to that already)
    told = scoretip.mark({}, [], NOW)
    assert not show(told) and not show(told, NOW + 20 * DAY)  # once

    said(repo, OWL, times=3)
    assert not show(told, NOW + 6 * DAY)  # not again within the week
    assert show(told, NOW + 7 * DAY)
    owl = repo.ensure_species(OWL, NAMES[OWL])
    told = scoretip.mark(told, [owl], NOW + 7 * DAY)
    assert not show(told, NOW + 20 * DAY)  # and once for each bird
    assert scoretip.mark(told, [], NOW + 21 * DAY)["birds"] == [owl]


def test_a_new_station_is_told_as_soon_as_a_bird_is_often_wrong(repo):
    said(repo, OWL, times=3)
    assert scoretip.tip(repo.con, {}, NOW, 0.6)["show"]


def test_it_is_told_once_to_each_admin(repo, data):
    said(repo, OWL, times=3)
    owl = repo.ensure_species(OWL, NAMES[OWL])
    app = create_app(data, clock=lambda: NOW, run_jobs=False)
    admin = signed_in(app, data)
    tip = admin.get("/api/v2/me/score-tip").json()
    assert tip["show"] and (tip["score"], tip["raise_to"], tip["firmer"]) == (0.7, 0.8, 0.85)
    assert [(b["species_id"], b["wrong"]) for b in tip["birds"]] == [(owl, 3)]

    assert admin.post("/api/v2/me/score-tip/seen", json={"birds": [owl]}).status_code == 200
    tip = admin.get("/api/v2/me/score-tip").json()
    assert not tip["show"] and tip["birds"]  # still there to be read again
    # It is kept beside this person's own choices, which neither shows it nor loses it.
    assert admin.put("/api/v2/me/prefs", json={"prefs": {"clock": "24"}}).json()["prefs"] == {"clock": "24"}
    assert not admin.get("/api/v2/me/score-tip").json()["show"]
    # The score is an admin's to change, so only an admin is told.
    member = signed_in(app, data, "member")
    assert member.get("/api/v2/me/score-tip").status_code == 403
    # It changes nothing by itself.
    assert repo.con.execute("SELECT count(*) FROM species_prefs").fetchone()[0] == 0
