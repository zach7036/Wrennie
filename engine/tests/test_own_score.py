"""A bird's own score to count from, applied to what was heard of it before as well: what scored under
it stops counting, nothing is deleted, and taking it back gives every detection back as it was."""

from __future__ import annotations

import datetime as dt
import random

import pytest

from tests.conftest import signed_in
from wrennie import retention
from wrennie.api import create_app
from wrennie.likely import POSSIBLE, UNLIKELY
from wrennie.models.base import ModelInfo
from wrennie.store import queries as q
from wrennie.store import reviewing
from wrennie.timeutil import local_stamp, zone

NOW = 1_797_000_000_000
DAY = 86_400_000
TZ = zone("America/Chicago")
OWL, JAY = "Bubo virginianus", "Cyanocitta cristata"
NAMES = {OWL: "Great Horned Owl", JAY: "Blue Jay"}


def heard(repo, sci=OWL, *, score=0.65, hits=2, days_ago=1.0, origin="live", status="confirmed", flags=""):
    start = int(NOW - days_ago * DAY)
    event = repo.insert_event(
        species_id=repo.ensure_species(sci, NAMES[sci]),
        source_id=repo.ensure_source("mic", "alsa"),
        model_id=repo.ensure_model(ModelInfo("fake", "1", 48000, 3.0)),
        start_ms=start,
        end_ms=start + 3000,
        stamp=local_stamp(start, TZ),
        max_conf=score,
        mean_conf=score,
        hits=hits,
        status=status,
        flags=flags,
        origin=origin,
    )
    repo.add_clip(event, f"{event}.opus", codec="opus", sample_rate=48000, duration_ms=9000, size_bytes=1)
    return event


def give(repo, score, past=True, sci=OWL):
    owl = repo.ensure_species(sci, NAMES[sci])
    repo.set_pref(owl, min_conf=score, score_past=int(past and score is not None))
    return repo.resettle(owl, 0.6)


def statuses(repo):
    return dict(repo.con.execute("SELECT id, status FROM events").fetchall())


def everything(repo):
    """Every detection as it is kept, and every count made of them."""
    rows = [
        (*r[:4], ",".join(sorted(filter(None, r[4].split(",")))))
        for r in repo.con.execute("SELECT id, species_id, status, auto_status, flags FROM events ORDER BY id")
    ]
    days = repo.con.execute("SELECT * FROM daily_species ORDER BY local_date, species_id").fetchall()
    hours = repo.con.execute(
        "SELECT * FROM hourly_species ORDER BY local_date, local_hour, species_id"
    ).fetchall()
    return rows, [tuple(d) for d in days], [tuple(h) for h in hours]


def test_what_scored_under_it_stops_counting_and_comes_back(repo):
    low, high = heard(repo, score=0.65), heard(repo, score=0.93, days_ago=2)
    jay = heard(repo, JAY, score=0.61)
    before = everything(repo)
    assert give(repo, 0.8, past=False) == dict.fromkeys(q.RESETTLED, 0)  # from now on, unless asked
    assert everything(repo) == before
    assert q.under_own_score(repo.con, repo.ensure_species(OWL)) == {
        "score": 0.8,
        "under": 1,
        "held": 0,
        "imported": False,
    }
    assert give(repo, 0.8)["under"] == 1
    assert statuses(repo) == {low: "unconfirmed", high: "confirmed", jay: "confirmed"}
    days = repo.con.execute("SELECT sum(events) FROM daily_species").fetchone()[0]
    assert days == 2  # the owl's clear one, and the jay
    assert repo.con.execute("SELECT count(*) FROM clips").fetchone()[0] == 3  # no recording goes
    assert give(repo, 0.8)["under"] == 0  # settled again, nothing more changes
    assert give(repo, None)["given_back"] == 1
    assert everything(repo) == before


def test_what_a_person_said_yes_to_stays(repo):
    yes, no, unsure = heard(repo), heard(repo, days_ago=2), heard(repo, days_ago=3)
    for event, verdict in ((yes, "yes"), (no, "no"), (unsure, "unsure")):
        repo.record_review(event, verdict, created_utc_ms=NOW)
    before = everything(repo)
    give(repo, 0.8)
    assert statuses(repo) == {yes: "verified", no: "rejected", unsure: "unconfirmed"}
    give(repo, None)
    assert everything(repo) == before


def test_an_answer_wins_over_the_score_and_taken_back_it_waits_again(repo):
    low = heard(repo)
    heard(repo, score=0.95, days_ago=3)
    give(repo, 0.8)
    review = repo.record_review(low, "yes", created_utc_ms=NOW)
    owl = repo.ensure_species(OWL)
    repo.resettle(owl, 0.6)
    assert statuses(repo)[low] == "verified"
    repo.undo_review(getattr(review, "review_id", review))
    repo.resettle(owl, 0.6)
    assert statuses(repo)[low] == "unconfirmed"
    give(repo, None)
    assert statuses(repo)[low] == "confirmed"


def test_what_birdnet_pi_counted_stays_as_it_was_there(repo):
    old, own = heard(repo, origin="import"), heard(repo, days_ago=2)
    assert give(repo, 0.8, past=False)["under"] == 0
    assert q.under_own_score(repo.con, repo.ensure_species(OWL))["imported"]
    give(repo, 0.8)
    assert statuses(repo) == {old: "confirmed", own: "unconfirmed"}


def test_the_recordings_that_always_stay_still_do(repo):
    """Held back, a bird's clearest recordings are kept from tidying as they were: they may count again."""
    for n in range(5):
        heard(repo, score=0.6 + n / 100, days_ago=n + 1)
    before = retention.always_kept(repo.con)
    give(repo, 0.8)
    assert set(statuses(repo).values()) == {"unconfirmed"}
    assert retention.always_kept(repo.con) == before and len(before) == 3


def test_the_score_moved_again_moves_what_was_heard_with_it(repo):
    a, b, c = heard(repo, score=0.7), heard(repo, score=0.78, days_ago=2), heard(repo, score=0.9, days_ago=3)
    give(repo, 0.8)
    assert give(repo, 0.75)["given_back"] == 1
    assert statuses(repo) == {a: "unconfirmed", b: "confirmed", c: "confirmed"}
    give(repo, 0.95)
    assert set(statuses(repo).values()) == {"unconfirmed"}


def test_what_doesnt_count_for_its_score_doesnt_vouch_for_the_bird(repo):
    """Known here by two faint days: once those are held back, one short call waits again."""
    owl = repo.ensure_species(OWL, NAMES[OWL])
    heard(repo, days_ago=4), heard(repo, days_ago=5)
    once = heard(repo, score=0.82, hits=1, status="confirmed", flags="established")
    before = everything(repo)
    assert owl in q.species_standing(repo.con, owl).established
    give(repo, 0.8)
    assert owl not in q.species_standing(repo.con, owl).established
    assert statuses(repo)[once] == "unconfirmed"
    give(repo, None)
    assert everything(repo) == before


def test_review_doesnt_ask_about_them(repo):
    for n in range(4):
        heard(repo, days_ago=n + 1, flags=POSSIBLE, status="unconfirmed")
    heard(repo, score=0.9, days_ago=9)  # on the list by this one
    owl = repo.ensure_species(OWL)
    repo.resettle(owl, 0.6)
    assert set(statuses(repo).values()) == {"confirmed"}
    give(repo, 0.8)
    evidence, today = q.Evidence(), dt.date(2026, 12, 11)
    assert reviewing.waiting(repo.con, evidence) == []
    assert len(reviewing.to_play(repo.con, owl, evidence, 10)) == 1
    assert [x["species_id"] for x in reviewing.questions(repo.con, today, NOW, evidence)] in ([], [owl])


@pytest.mark.parametrize("seed", range(12))
def test_taking_it_back_gives_every_detection_back_whatever_it_was(repo, seed):
    """A made-up history of every kind of detection there is, held back by one score after another."""
    rng = random.Random(seed)
    for n in range(70):
        event = heard(
            repo,
            rng.choice((OWL, OWL, JAY)),
            score=round(rng.uniform(0.6, 0.99), 3),
            hits=rng.choice((1, 1, 2, 5)),
            days_ago=n / 2 + 0.1,
            origin=rng.choice(("live", "live", "live", "file", "import")),
            flags=rng.choice(("", "", "", POSSIBLE, UNLIKELY)),
            status="unconfirmed",
        )
        if rng.random() < 0.25:
            moved = repo.ensure_species(JAY, NAMES[JAY]) if rng.random() < 0.3 else None
            repo.record_review(
                event,
                "no" if moved else rng.choice(("yes", "no", "unsure")),
                created_utc_ms=NOW,
                species_id=moved,
            )
    owl, jay = repo.ensure_species(OWL, NAMES[OWL]), repo.ensure_species(JAY, NAMES[JAY])
    repo.con.execute(
        "UPDATE events SET status = 'confirmed', auto_status = 'confirmed' "
        "WHERE status = 'unconfirmed' AND flags = '' AND (hits >= 2 OR max_conf >= 0.85)"
    )
    word = rng.choice((None, None, "here", "not_here"))
    repo.set_verdict(owl, word, user_id=None, now_ms=NOW, min_conf=0.6)
    for bird in (owl, jay):
        repo.resettle(bird, 0.6)
        repo.resettle(bird, 0.6)
    repo.rebuild_rollups()
    before = everything(repo)
    for score in rng.sample((0.65, 0.7, 0.75, 0.8, 0.85, 0.9), 3):
        give(repo, score)
        wrong = repo.con.execute(
            "SELECT count(*) FROM events e WHERE species_id = ? AND status = 'confirmed' AND origin != 'import' "
            f"AND original_species_id IS NULL AND max_conf < ? AND {q.UNDECIDED}",
            (owl, score),
        ).fetchone()[0]
        assert wrong == 0
        held = everything(repo)
        repo.rebuild_rollups()
        assert everything(repo) == held  # the day counts say what the detections do
    give(repo, None)
    assert everything(repo) == before


def test_an_admin_does_it_from_the_birds_page(repo, data):
    for n in range(3):
        heard(repo, days_ago=n + 1)
    heard(repo, score=0.95, days_ago=5)
    owl = repo.ensure_species(OWL)
    app = create_app(data, clock=lambda: NOW, run_jobs=False)
    admin = signed_in(app, data)
    prefs, page = f"/api/v2/species/{owl}/prefs", f"/api/v2/species/{owl}"

    assert admin.get(page).json()["own_score"] is None
    assert admin.post(prefs, json={"score_past": True}).status_code == 422  # no score of its own yet
    said = admin.post(prefs, json={"min_conf": 0.8}).json()
    assert (said["min_conf"], said["score_past"], said["changed"]) == (0.8, 0, {})
    d = admin.get(page).json()
    assert (d["own_score"]["under"], d["own_score"]["held"], d["stats"]["events"]) == (3, 0, 4)

    assert admin.post(prefs, json={"score_past": True}).json()["changed"]["under"] == 3
    d = admin.get(page).json()
    assert (d["own_score"]["under"], d["own_score"]["held"], d["stats"]["events"]) == (0, 3, 1)
    assert d["prefs"]["score_past"] == 1 and d["stats"]["standing"] == "counts"

    # From Settings the same holds: a higher score takes what was heard before along.
    admin.post("/api/v2/rules", json={"sci_name": OWL, "min_conf": 0.99})
    assert admin.get(page).json()["stats"]["standing"] == "under"
    # Back to the station's score, all of it counts again.
    assert admin.post(prefs, json={"min_conf": None}).json()["changed"]["given_back"] == 4
    d = admin.get(page).json()
    assert d["own_score"] is None and d["stats"]["events"] == 4 and d["prefs"]["score_past"] == 0

    member = signed_in(app, data, "member")
    assert member.post(prefs, json={"score_past": True}).status_code == 403
