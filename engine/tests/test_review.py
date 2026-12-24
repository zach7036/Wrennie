"""Review: the birds it asks about and what comes of each answer, the latest answer stands, one
answer for a whole visit, a "no" because it wasn't a wild bird, the answers given, and spot checks of
what the station counted."""

from __future__ import annotations

import datetime as dt
import random

import pytest

from tests.conftest import likely_here, signed_in
from tests.test_notify import NOW, TODAY, TZ, Station, at, day
from wrennie.api import create_app
from wrennie.insights import Ctx
from wrennie.insights import station as accuracy
from wrennie.jobs import tasks
from wrennie.settings import Review
from wrennie.store import queries as q
from wrennie.store import reviewing

WREN = ("Thryothorus ludovicianus", "Carolina Wren")
OWL = ("Strix varia", "Barred Owl")
JAY = ("Cyanocitta cristata", "Blue Jay")
CARDINAL = ("Cardinalis cardinalis", "Northern Cardinal")
WARBLER = ("Setophaga aestiva", "Yellow Warbler")
NUTHATCH = ("Sitta canadensis", "Red-breasted Nuthatch")
GROSBEAK = ("Coccothraustes vespertinus", "Evening Grosbeak")
SISKIN = ("Spinus pinus", "Pine Siskin")
GAP = 5 * 60_000
DAY_MS = 86_400_000
EVIDENCE = q.Evidence()


class Yard(Station):
    def clip(self, event_id: int) -> int:
        """Give a detection a recording (the row; the tests never play it)."""
        self.repo.add_clip(
            event_id, f"x/{event_id}.flac", codec="flac", sample_rate=48000, duration_ms=6000, size_bytes=9
        )
        return event_id

    def waiting(self, bird, date: str, hhmm: str, conf: float = 0.6) -> int:
        """A faint detection with a recording: not counted until someone says."""
        return self.clip(self.heard(*bird, at(date, hhmm), status="unconfirmed", conf=conf, hits=1))

    def possible(self, bird, date: str, hhmm: str, conf: float = 0.9, *, clip=True, **how) -> int:
        """A clear detection of a bird that was only possible here that week: it waits for a yes."""
        event = self.heard(*bird, at(date, hhmm), status="unconfirmed", conf=conf, flags="less_likely", **how)
        return self.clip(event) if clip else event

    def counted(self, bird, date: str, hhmm: str, conf: float = 0.9) -> int:
        return self.clip(self.heard(*bird, at(date, hhmm), conf=conf))

    def status(self, event_id: int) -> str:
        return self.con.execute("SELECT status FROM events WHERE id = ?", (event_id,)).fetchone()[0]

    def flags(self, event_id: int) -> str:
        return self.con.execute("SELECT flags FROM events WHERE id = ?", (event_id,)).fetchone()[0]

    def days_counted(self, bird, date: str) -> int:
        row = self.con.execute(
            "SELECT d.events FROM daily_species d JOIN species s ON s.id = d.species_id "
            "WHERE s.sci_name = ? AND d.local_date = ?",
            (bird[0], date),
        ).fetchone()
        return row[0] if row else 0

    def counts(self, bird) -> int:
        """On how many days a bird counts."""
        return self.con.execute(
            "SELECT count(*) FROM daily_species WHERE species_id = ?", (self.repo.ensure_species(*bird),)
        ).fetchone()[0]

    def asks(self, now_ms: int = NOW) -> list[tuple[str, str]]:
        """The birds Review asks about, and why."""
        today = dt.date.fromisoformat(TODAY) + dt.timedelta(days=(now_ms - NOW) // DAY_MS)
        names = dict(self.con.execute("SELECT id, common_name FROM species").fetchall())
        found = reviewing.questions(self.con, today, now_ms, EVIDENCE)
        return [(names[f["species_id"]], f["kind"]) for f in found]

    def ctx(self, now_ms: int = NOW) -> Ctx:
        return Ctx(self.con, TZ, now_ms)


@pytest.fixture
def yard(tmp_path) -> Yard:
    s = Yard(tmp_path)
    for d in range(-40, 0):  # a cardinal every day: an everyday bird, long established
        s.heard(*CARDINAL, at(day(d), "07:00"), origin="import")
    return s


# -- answers ---------------------------------------------------------------------------------------


def test_the_latest_answer_stands(yard):
    s = yard
    wren = s.waiting(WREN, TODAY, "07:10")
    yes = s.repo.record_review(wren, "yes")
    assert yes.status == "verified" and s.days_counted(WREN, TODAY) == 1
    # "Not sure" after a yes takes the yes back: the detection is the station's to settle again.
    unsure = s.repo.record_review(wren, "unsure")
    assert unsure.status == "unconfirmed" and s.days_counted(WREN, TODAY) == 0
    no = s.repo.record_review(wren, "no")
    assert no.status == "rejected"
    assert s.repo.undo_review(no.review_id) == "unconfirmed"  # back to "not sure", not to the old yes
    assert s.repo.undo_review(unsure.review_id) == "verified"  # and from there to the yes
    # However often it was answered, it is one check of the bird, by the answer that stands.
    wren_id = s.repo.ensure_species(*WREN)
    detail = q.species_detail(s.con, wren_id, TZ, NOW)
    assert detail["stats"]["reviews"] == {"yes": 1, "no": 0, "unsure": 0}
    checks = accuracy.reviews(s.ctx())
    assert (checks["checked"], checks["confirmed"]) == (1, 1)


def test_one_answer_for_a_whole_visit(yard):
    s = yard
    first = s.waiting(WREN, TODAY, "07:10")
    second = s.waiting(WREN, TODAY, "07:12")
    strong = s.counted(WREN, TODAY, "07:14")  # counted already; nobody has said anything about it
    said_no = s.waiting(WREN, TODAY, "07:16")
    s.repo.record_review(said_no, "no")  # someone listened to this one and answered it on its own
    later = s.waiting(WREN, TODAY, "07:40")  # twenty quiet minutes later: another visit
    other = s.waiting(JAY, TODAY, "07:11")  # another bird in the same minutes

    members = [r["id"] for r in reviewing.visit_members(s.con, second, GAP)]
    assert members == [first, second, strong]  # not the one already decided, nor the later visit
    summary = reviewing.visit_summary(s.con, second, GAP, at(TODAY, "07:17"))
    assert summary["detections"] == 3 and summary["start_utc_ms"] == at(TODAY, "07:10") and summary["ongoing"]
    assert not reviewing.visit_summary(s.con, second, GAP, NOW)["ongoing"]
    assert reviewing.visit_summary(s.con, later, GAP) is None  # alone in its visit
    assert reviewing.visit_members(s.con, 10**9, GAP) == []

    done = s.repo.review_visit(second, members, "yes", request_id="v-1", user_id=None)
    assert (done.count, done.status, done.replayed) == (3, "verified", False) and done.batch
    assert [s.status(i) for i in (first, second, strong, said_no, later, other)] == [
        "verified",
        "verified",
        "verified",
        "rejected",
        "unconfirmed",
        "unconfirmed",
    ]
    assert s.days_counted(WREN, TODAY) == 3
    again = s.repo.review_visit(second, members, "yes", request_id="v-1")
    assert again.replayed and again.count == 3 and again.batch == done.batch
    # One listen is one check of the model, however many detections it settled.
    sources = [
        r[0] for r in s.con.execute("SELECT source FROM reviews WHERE batch = ? ORDER BY id", (done.batch,))
    ]
    assert sorted(sources) == ["app", "visit", "visit"]
    wren = next(b for b in accuracy.reviews(s.ctx())["by_species"] if b["sci_name"] == WREN[0])
    assert (wren["yes"], wren["no"]) == (1, 1)

    # Taken back from the whole visit at once, whichever of them is undone.
    assert s.repo.undo_review(done.review_id) == "unconfirmed"
    assert [s.status(i) for i in (first, second, strong, said_no)] == [
        "unconfirmed",
        "unconfirmed",
        "confirmed",
        "rejected",
    ]
    assert s.days_counted(WREN, TODAY) == 1

    # A visit that was a different bird moves as one, and comes back as one.
    jay = s.repo.ensure_species(*JAY)
    moved = s.repo.review_visit(first, members, "no", species_id=jay)
    assert moved.count == 3 and s.days_counted(JAY, TODAY) == 3 and s.days_counted(WREN, TODAY) == 0
    s.repo.undo_review(moved.review_id)
    assert s.days_counted(JAY, TODAY) == 0 and s.days_counted(WREN, TODAY) == 1


def test_not_a_wild_bird_leaves_the_counts_without_a_mark_against_the_bird(yard):
    s = yard
    owl = s.repo.ensure_species(*OWL)
    for d in (-3, -2):
        s.counted(OWL, day(d), "02:00")
    tv = s.counted(OWL, TODAY, "20:15")  # an owl on the television
    assert s.days_counted(OWL, TODAY) == 1
    done = s.repo.record_review(tv, "no", reason="not_wild")
    assert done.status == "rejected" and s.flags(tv) == "not_wild" and s.days_counted(OWL, TODAY) == 0
    # It says nothing against the owl (known here from its two clear days), and BirdNET wasn't wrong.
    assert q.species_standing(s.con, owl) == ({owl}, set(), set(), {owl})
    assert q._review_counts(s.con, owl)[owl] == {"not_wild": 1}
    checks = accuracy.reviews(s.ctx())
    assert checks["checked"] == 0 and checks["by_confidence"] == []
    assert q.species_detail(s.con, owl, TZ, NOW)["stats"]["standing"] == "counts"

    # Said to be the wrong bird instead, it is a check of the model: BirdNET was wrong that once.
    # Of the owl it still says nothing: a no is about one recording.
    s.repo.record_review(tv, "no")
    assert s.flags(tv) == "" and q.species_standing(s.con, owl) == ({owl}, set(), set(), {owl})
    assert accuracy.reviews(s.ctx())["checked"] == 1
    s.repo.record_review(tv, "no", reason="not_wild")
    assert s.flags(tv) == "not_wild"
    undone = s.con.execute("SELECT max(id) FROM reviews").fetchone()[0]
    s.repo.undo_review(undone)
    assert s.flags(tv) == ""  # back to the plain no before it

    for verdict, extra in (("yes", {}), ("unsure", {}), ("no", {"species_id": owl})):
        with pytest.raises(ValueError, match="a reason goes with a plain no"):
            s.repo.record_review(tv, verdict, reason="not_wild", **extra)
    with pytest.raises(ValueError):
        s.repo.record_review(tv, "no", reason="because")


# -- the questions ---------------------------------------------------------------------------------


def test_what_review_asks_about(yard):
    s = yard
    s.possible(WREN, day(-9), "07:10")
    s.possible(WREN, day(-2), "07:20", conf=0.95)
    s.possible(WREN, day(-2), "07:40", conf=0.93)
    s.counted(WARBLER, day(-3), "06:10")  # new to the list
    s.waiting(JAY, TODAY, "07:30")  # too faint to ask about
    s.possible(OWL, day(-35), "02:00")  # not heard for a month
    s.possible(SISKIN, TODAY, "09:00", clip=False)  # nothing to listen to
    grosbeak = s.clip(s.heard(*GROSBEAK, at(TODAY, "09:20"), status="unconfirmed", flags="out_of_range"))
    s.heard(*NUTHATCH, at(day(-8), "09:00"), origin="import")  # new, and from BirdNET-Pi
    assert s.asks() == [("Carolina Wren", "waiting"), ("Yellow Warbler", "new")]

    likely_here(s.repo, {WREN: 0.31, WARBLER: 0.64, OWL: 0.2})
    today = dt.date.fromisoformat(TODAY)
    wren, warbler = (
        reviewing.ask(s.con, question, EVIDENCE)
        for question in reviewing.questions(s.con, today, NOW, EVIDENCE)
    )
    assert (wren["local_date"], wren["max_conf"], wren["counts"]) == (day(-2), 0.95, False)
    assert (wren["heard_days"], wren["first_date"], wren["last_date"]) == (2, day(-9), day(-2))
    assert wren["recording"] == {"n": 1, "of": 3} and wren["likely_then"] == 31
    assert warbler["counts"] and warbler["likely_then"] == 64 and warbler["recording"] == {"n": 1, "of": 1}
    # The clearest of each day first, then the next clearest.
    played = reviewing.to_play(s.con, s.repo.ensure_species(*WREN), EVIDENCE)
    assert [(r["local_date"], r["max_conf"]) for r in played] == [
        (day(-2), 0.95),
        (day(-9), 0.9),
        (day(-2), 0.93),
    ]
    # The birds that wait with nothing lately to play are listed apart; one set aside is neither.
    asked = {s.repo.ensure_species(*WREN), s.repo.ensure_species(*WARBLER)}
    others = reviewing.without_recording(s.con, EVIDENCE, asked)
    assert [(o["common_name"], o["days"], o["last_date"]) for o in others] == [
        ("Barred Owl", 1, day(-35)),
        ("Pine Siskin", 1, TODAY),
    ]
    assert s.status(grosbeak) == "unconfirmed"
    # New for a month; and answered in any way, a bird isn't asked about again.
    assert s.asks(NOW + 26 * DAY_MS) == [("Carolina Wren", "waiting"), ("Yellow Warbler", "new")]
    assert s.asks(NOW + 29 * DAY_MS) == []
    unsure = s.repo.record_review(wren["id"], "unsure")
    assert s.asks() == [("Yellow Warbler", "new")]
    s.repo.undo_review(unsure.review_id)
    s.repo.set_verdict(s.repo.ensure_species(*WARBLER), "here", user_id=None, now_ms=NOW)
    assert s.asks() == [("Carolina Wren", "waiting")]


def test_nothing_new_is_asked_about_in_a_stations_first_four_weeks(tmp_path):
    s = Yard(tmp_path)
    for d in range(-20, 1):  # it began listening twenty days ago: every bird is new then
        s.heard(*CARDINAL, at(day(d), "07:00"))
    s.counted(WARBLER, day(-9), "06:10")
    s.possible(WREN, TODAY, "07:10")  # one that waits is asked about all the same
    assert s.asks() == [("Carolina Wren", "waiting")]
    s.counted(JAY, day(9), "08:00")  # four weeks in
    assert ("Blue Jay", "new") in s.asks(NOW + 10 * DAY_MS)
    assert "Yellow Warbler" not in [name for name, _ in s.asks(NOW + 10 * DAY_MS)]


def test_a_no_plays_the_next_recording_and_the_third_drops_the_bird(yard):
    s = yard
    wrens = [s.possible(WREN, day(d), "07:10", conf=0.99 + d / 100) for d in (-1, -2, -3, -4)]
    s.repo.ensure_species(*JAY)
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    member = signed_in(app, s.data, "member")

    def queue() -> list[tuple[int, dict]]:
        return [(i["id"], i["recording"]) for i in member.get("/api/v2/review/queue").json()["items"]]

    def answer(verdict: str, **more) -> dict:
        event = queue()[0][0]
        return member.post(
            "/api/v2/reviews", json={"event_id": event, "verdict": verdict, "question": True, **more}
        ).json()

    assert queue() == [(wrens[0], {"n": 1, "of": 3})]
    first = answer("no", request_id="a")
    assert first["question"]["outcome"] == "next" and queue() == [(wrens[1], {"n": 2, "of": 3})]
    # The same answer sent again is the same answer.
    again = member.post(
        "/api/v2/reviews",
        json={"event_id": wrens[0], "verdict": "no", "question": True, "request_id": "a"},
    ).json()
    assert again["replayed"] and queue() == [(wrens[1], {"n": 2, "of": 3})]
    # A television, and another bird, are a no to the recording too.
    tv = answer("no", reason="not_wild")
    assert tv["question"]["outcome"] == "next"
    other = member.post(
        f"/api/v2/events/{wrens[2]}/species", json={"sci_name": JAY[0], "question": True}
    ).json()
    assert other["question"]["outcome"] == "dropped" and queue() == []
    wren = s.repo.ensure_species(*WREN)
    assert [d["common_name"] for d in member.get("/api/v2/review/aside").json()["dropped"]] == [WREN[1]]
    assert member.get(f"/api/v2/species/{wren}").json()["stats"]["standing"] == "dropped"
    # Nothing of it counts from then on, when it is likely either.
    likely = s.counted(WREN, TODAY, "06:00")
    s.repo.resettle(wren)
    assert s.status(likely) == "unconfirmed" and "doubted" in s.flags(likely)
    # Undone, the question is where it was.
    assert member.post(f"/api/v2/reviews/{other['review_id']}/undo").status_code == 200
    assert queue() == [(wrens[2], {"n": 3, "of": 3})] and s.status(likely) == "confirmed"
    assert member.get("/api/v2/review/aside").json()["dropped"] == []
    member.post(f"/api/v2/reviews/{tv['review_id']}/undo")
    member.post(f"/api/v2/reviews/{first['review_id']}/undo")
    assert queue() == [(wrens[0], {"n": 1, "of": 3})]
    # A yes puts the bird on the list with every day it was heard.
    yes = answer("yes")
    assert yes["question"]["outcome"] == "confirmed" and yes["question"]["days"] == 5
    assert queue() == [] and s.counts(WREN) == 5


def test_a_new_bird_that_counts_already(yard):
    s = yard
    warblers = [s.counted(WARBLER, day(d), "06:10") for d in (-5, -3)]
    member = signed_in(create_app(s.data, clock=lambda: NOW, run_jobs=False), s.data, "member")

    def answer(verdict: str, event: int, **more) -> dict:
        return member.post(
            "/api/v2/reviews", json={"event_id": event, "verdict": verdict, "question": True, **more}
        ).json()

    listed = {b["common_name"]: b for b in member.get("/api/v2/species").json()["items"]}
    assert listed[WARBLER[1]]["confirmed"] is False and member.get("/api/v2/now").json()["review_count"] == 1
    # "Can't tell" changes nothing, and it isn't asked again.
    unsure = answer("unsure", warblers[1])
    assert unsure["question"]["outcome"] == "unsure" and unsure["question"]["counted"] is True
    assert s.counts(WARBLER) == 2 and s.asks() == []
    member.post(f"/api/v2/reviews/{unsure['review_id']}/undo")
    # No to each recording there is takes it off the list, with nothing else left to play.
    first = answer("no", warblers[1])
    assert first["question"]["outcome"] == "next" and s.counts(WARBLER) == 1
    last = answer("no", warblers[0])
    assert last["question"]["outcome"] == "dropped" and s.counts(WARBLER) == 0
    # Heard again, it stays off, and is asked about only with a clearly better recording, a month on.
    month = NOW + 30 * DAY_MS
    s.possible(WARBLER, TODAY, "11:00", conf=0.92)
    assert s.asks(month) == [] and s.asks() == []
    better = s.possible(WARBLER, day(2), "06:30", conf=0.99)
    assert s.asks(month - DAY_MS) == [] and s.asks(month) == [("Yellow Warbler", "again")]
    today = dt.date.fromisoformat(day(30))
    [question] = reviewing.questions(s.con, today, month, EVIDENCE)
    item = reviewing.ask(s.con, question, EVIDENCE)
    assert (item["id"], item["kind"], item["recording"]) == (better, "again", {"n": 1, "of": 1})
    # A no to that one drops it for another month at least; a yes brings the bird back.
    later = signed_in(create_app(s.data, clock=lambda: month, run_jobs=False), s.data, "member")
    body = {"event_id": better, "verdict": "no", "question": True}
    no = later.post("/api/v2/reviews", json=body).json()
    assert no["question"]["outcome"] == "dropped" and s.asks(month) == []
    later.post(f"/api/v2/reviews/{no['review_id']}/undo")
    assert s.asks(month) == [("Yellow Warbler", "again")]
    yes = later.post("/api/v2/reviews", json=body | {"verdict": "yes"}).json()
    assert yes["question"]["outcome"] == "confirmed" and s.counts(WARBLER) == 2


def test_a_no_on_a_birds_own_page_never_drops_it(yard):
    """Only an answer to Review's question can drop a bird; and one somebody has said yes to is
    never dropped."""
    s = yard
    warblers = [s.counted(WARBLER, day(-d), "06:10") for d in range(1, 6)]
    member = signed_in(create_app(s.data, clock=lambda: NOW, run_jobs=False), s.data, "member")
    for event in warblers[:3]:
        plain = member.post("/api/v2/reviews", json={"event_id": event, "verdict": "no"}).json()
        assert plain["question"] is None
    assert s.counts(WARBLER) == 2
    member.post("/api/v2/reviews", json={"event_id": warblers[3], "verdict": "yes"})
    member.post("/api/v2/reviews", json={"event_id": warblers[4], "verdict": "no", "question": True})
    assert s.counts(WARBLER) == 1  # (the one said yes to)
    assert member.get("/api/v2/review/aside").json()["dropped"] == []


def test_a_bird_with_nothing_to_play_can_be_said_yes_to_or_left_out(yard):
    s = yard
    owls = [s.possible(OWL, day(d), "02:00", clip=False, origin="import") for d in (-70, -60)]
    member, viewer = (
        signed_in(create_app(s.data, clock=lambda: NOW, run_jobs=False), s.data, role)
        for role in ("member", "viewer")
    )
    owl = s.repo.ensure_species(*OWL)

    def others() -> list[tuple]:
        return [
            (o["common_name"], o["days"], bool(o["imported"]))
            for o in member.get("/api/v2/review/queue").json()["others"]
        ]

    assert others() == [("Barred Owl", 2, True)] and s.asks() == []
    assert member.get("/api/v2/species").json()["waiting"] == 1
    assert viewer.put(f"/api/v2/review/left-out/{owl}").status_code == 403
    assert member.put(f"/api/v2/review/left-out/{owl}").json()["left_out"] is True and others() == []
    assert member.delete(f"/api/v2/review/left-out/{owl}").json()["left_out"] is False
    assert others() == [("Barred Owl", 2, True)]
    assert member.put("/api/v2/review/left-out/999999").status_code == 404
    here = member.post(f"/api/v2/species/{owl}/verdict", json={"verdict": "here"}).json()
    assert here["days"] == 2 and [s.status(e) for e in owls] == ["confirmed"] * 2 and others() == []
    assert member.delete(f"/api/v2/species/{owl}/verdict").status_code == 200
    assert others() == [("Barred Owl", 2, True)] and s.counts(OWL) == 0
    # Left out, then "Yes, I have this bird", then Undo: it is left out again, as it was.
    member.put(f"/api/v2/review/left-out/{owl}")
    member.post(f"/api/v2/species/{owl}/verdict", json={"verdict": "here"})
    assert s.counts(OWL) == 2
    member.delete(f"/api/v2/species/{owl}/verdict")
    assert others() == [] and s.counts(OWL) == 0
    member.delete(f"/api/v2/review/left-out/{owl}")
    assert others() == [("Barred Owl", 2, True)]


def test_a_yes_taken_back_gives_a_dropped_bird_back_as_it_was(yard):
    """A bird dropped in Review stays dropped when a later yes to it is undone, whichever yes it was:
    "Yes, I have this bird" on its page, or a yes to one more of its recordings. (The yes used to
    forget that the bird was dropped, so its Undo left the bird counting.)"""
    s = yard
    wrens = [s.possible(WREN, day(d), "07:10", conf=0.99 + d / 100) for d in (-1, -2, -3, -4)]
    member = signed_in(create_app(s.data, clock=lambda: NOW, run_jobs=False), s.data, "member")
    wren = s.repo.ensure_species(*WREN)
    for _ in range(3):
        event = member.get("/api/v2/review/queue").json()["items"][0]["id"]
        last = member.post(
            "/api/v2/reviews", json={"event_id": event, "verdict": "no", "question": True}
        ).json()
    assert last["question"]["outcome"] == "dropped"

    def dropped() -> list[tuple]:
        return [
            (d["common_name"], d["nos"], d["review_id"])
            for d in member.get("/api/v2/review/aside").json()["dropped"]
        ]

    def standing() -> str:
        return member.get(f"/api/v2/species/{wren}").json()["stats"]["standing"]

    was = dropped()
    assert was == [(WREN[1], 3, last["review_id"])] and standing() == "dropped"
    # "Yes, I have this bird", and Undo.
    member.post(f"/api/v2/species/{wren}/verdict", json={"verdict": "here"})
    assert dropped() == [] and standing() == "counts" and s.counts(WREN) == 1
    member.delete(f"/api/v2/species/{wren}/verdict")
    assert dropped() == was and standing() == "dropped" and s.counts(WREN) == 0
    # A yes to one more recording, undone; and taken back for good.
    for back in ("undo", "take back"):
        yes = member.post("/api/v2/reviews", json={"event_id": wrens[3], "verdict": "yes"}).json()
        assert dropped() == [] and standing() == "counts"
        if back == "undo":
            assert member.post(f"/api/v2/reviews/{yes['review_id']}/undo").status_code == 200
        else:
            assert member.delete(f"/api/v2/reviews/{yes['review_id']}").status_code == 200
        assert dropped() == was and standing() == "dropped" and s.counts(WREN) == 0
    # "Never count this bird", and "Count this bird again": the same.
    member.post(f"/api/v2/species/{wren}/verdict", json={"verdict": "not_here"})
    assert dropped() == [] and standing() == "never"
    member.delete(f"/api/v2/species/{wren}/verdict")
    assert dropped() == was and standing() == "dropped"
    # Both at once: it stays confirmed until the last yes is taken back.
    member.post(f"/api/v2/species/{wren}/verdict", json={"verdict": "here"})
    yes = member.post("/api/v2/reviews", json={"event_id": wrens[3], "verdict": "yes"}).json()
    member.delete(f"/api/v2/species/{wren}/verdict")
    assert dropped() == [] and standing() == "counts"
    member.post(f"/api/v2/reviews/{yes['review_id']}/undo")
    assert dropped() == was and standing() == "dropped"
    # The no that dropped it, taken back, still opens the question again.
    assert member.post(f"/api/v2/reviews/{last['review_id']}/undo").status_code == 200
    assert dropped() == [] and [i["id"] for i in member.get("/api/v2/review/queue").json()["items"]] == [
        wrens[2]
    ]


# -- the answers given -----------------------------------------------------------------------------


def test_the_answers_given(yard):
    s = yard
    jay = s.repo.ensure_species(*JAY)
    yes = s.waiting(WREN, day(-1), "07:10")
    no = s.waiting(WREN, day(-1), "09:00")
    other = s.waiting(WREN, TODAY, "07:10")
    tv = s.counted(OWL, TODAY, "20:15")
    unsure = s.waiting(JAY, TODAY, "08:00")
    visit = [s.waiting(JAY, TODAY, f"10:{m:02d}") for m in (0, 2, 4)]

    s.repo.record_review(yes, "yes")
    changed = s.repo.record_review(no, "yes")
    s.repo.record_review(no, "no")  # a change of mind: only this stands
    s.repo.record_review(other, "no", species_id=jay)
    s.repo.record_review(tv, "no", reason="not_wild")
    s.repo.record_review(unsure, "unsure")
    together = s.repo.review_visit(visit[1], visit, "yes")
    taken_back = s.repo.record_review(s.waiting(CARDINAL, TODAY, "11:00"), "no")
    s.repo.undo_review(taken_back.review_id)

    everything = reviewing.answers(s.con)
    said = [(i["id"], i["answer"]["said"], i["answer"]["detections"]) for i in everything["items"]]
    assert said == [
        (visit[1], "yes", 3),  # the whole visit, once
        (unsure, "unsure", 1),
        (tv, "not_wild", 1),
        (other, "different", 1),
        (no, "no", 1),
        (yes, "yes", 1),
    ]
    assert changed.review_id not in [i["answer"]["review_id"] for i in everything["items"]]
    moved = everything["items"][3]
    assert moved["common_name"] == "Blue Jay" and moved["answer"]["heard_as"] == "Carolina Wren"
    assert everything["items"][0]["answer"]["review_id"] == together.review_id
    assert not everything["more"] and not everything["several_people"]

    def ids(**how):
        return [i["id"] for i in reviewing.answers(s.con, **how)["items"]]

    assert ids(said="yes") == [visit[1], yes]
    assert ids(said="no") == [no] and ids(said="different") == [other]
    assert ids(said="not_wild") == [tv] and ids(said="unsure") == [unsure]
    assert ids(species_id=jay) == [visit[1], unsure, other]  # the bird named, by the model or a person
    assert ids(limit=2) == [visit[1], unsure]
    page = reviewing.answers(s.con, limit=2)
    assert page["more"] and ids(before_id=page["items"][-1]["answer"]["review_id"])[0] == tv

    # An answer brought from BirdNET-Pi Enhanced is written down now and was given long ago: it
    # stands where it was given, after every newer one, on whichever page that is.
    brought = s.repo.record_review(
        s.waiting(CARDINAL, day(-3), "09:00"), "yes", source="import", created_utc_ms=at(day(-40), "12:00")
    )
    assert ids()[-1] == brought.event_id and ids(said="yes") == [visit[1], yes, brought.event_id]
    pages, before = [], None
    while True:
        got = reviewing.answers(s.con, limit=2, before_id=before)
        pages += [i["id"] for i in got["items"]]
        if not got["more"]:
            break
        before = got["items"][-1]["answer"]["review_id"]
    assert pages == ids() and len(set(pages)) == len(pages)
    s.repo.take_back(brought.review_id)

    # A day's answers, and the birds a person confirmed on it.
    yesterday = reviewing.answers(s.con, day=day(-1))
    assert [i["id"] for i in yesterday["items"]] == [no, yes]
    assert [(b["common_name"], b["detections"]) for b in yesterday["confirmed"]] == [("Carolina Wren", 1)]
    today = reviewing.answers(s.con, day=TODAY)
    assert [(b["common_name"], b["detections"]) for b in today["confirmed"]] == [("Blue Jay", 4)]

    # Taken back for good, a detection has no answer at all, however often it was answered.
    assert s.status(no) == "rejected"
    assert s.repo.take_back(reviewing.answers(s.con, said="no")["items"][0]["answer"]["review_id"]) == 1
    assert s.status(no) == "unconfirmed" and ids(said="no") == [] and no not in ids()
    with pytest.raises(KeyError):
        s.repo.take_back(10**9)

    # If the one that was listened to is answered again on its own, the rest of its visit still shows.
    s.repo.record_review(visit[1], "no")
    # Each of those is taken back on its own; the visit's answer, by the detection that was
    # listened to, from every detection it still stands for.
    after = reviewing.answers(s.con)["items"]
    assert s.repo.take_back(after[1]["answer"]["review_id"]) == 1
    assert [s.status(i) for i in visit] == ["verified", "rejected", "unconfirmed"]
    assert s.repo.take_back(together.review_id) == 2
    assert [s.status(i) for i in visit] == ["unconfirmed"] * 3
    s.repo.review_visit(visit[1], visit, "yes")
    s.repo.record_review(visit[1], "no")
    after = reviewing.answers(s.con)["items"]
    assert [(i["id"], i["answer"]["said"]) for i in after[:3]] == [
        (visit[1], "no"),
        (visit[2], "yes"),
        (visit[0], "yes"),
    ]


def test_answers_come_back_with_a_deleted_detection(yard):
    s = yard
    tv = s.counted(OWL, TODAY, "20:15")
    s.repo.record_review(tv, "no", reason="not_wild")
    s.repo.move_to_deleted([tv], user_id=None, now_ms=NOW)
    assert reviewing.answers(s.con)["items"] == []
    assert s.repo.restore_deleted([tv])["events"] == 1
    again = reviewing.answers(s.con)["items"]
    assert [i["answer"]["said"] for i in again] == ["not_wild"]
    assert "not_wild" in s.flags(again[0]["id"]) and s.status(again[0]["id"]) == "rejected"


# -- spot checks -----------------------------------------------------------------------------------


def test_spot_checks_are_a_fair_pick_weighed_by_each_days_detections(yard):
    s = yard
    busy, quiet = day(-4), [day(-3), day(-2), day(-1)]
    for i in range(100):  # a busy day: a hundred counted detections with recordings
        s.counted(CARDINAL, busy, f"{6 + i // 60:02d}:{i % 60:02d}")
    for d in quiet:
        for i in range(10):
            s.counted(CARDINAL, d, f"07:{i:02d}")
    s.heard(*CARDINAL, at(busy, "12:00"))  # counted, but no recording to listen to
    s.waiting(CARDINAL, busy, "12:10")  # not counted
    answered = s.counted(CARDINAL, busy, "12:20")
    s.repo.record_review(answered, "yes")  # already answered

    rng = random.Random(7)
    assert reviewing.pick_spot_checks(s.con, busy, 5, now_ms=NOW, rng=rng) == 5
    assert reviewing.pick_spot_checks(s.con, busy, 5, now_ms=NOW, rng=rng) == 0  # a day is picked once
    assert reviewing.pick_spot_checks(s.con, day(-9), 5, now_ms=NOW, rng=rng) == 0  # nothing that day
    assert reviewing.pick_spot_checks(s.con, quiet[0], 0, now_ms=NOW, rng=rng) == 0  # turned off
    for d in quiet:
        assert reviewing.pick_spot_checks(s.con, d, 5, now_ms=NOW, rng=rng) == 5
    picks = s.con.execute(
        "SELECT k.event_id, k.local_date, k.day_total, e.status FROM spot_checks k JOIN events e ON e.id = k.event_id"
    ).fetchall()
    assert {(p["local_date"], p["day_total"]) for p in picks} == {(busy, 100), *((d, 10) for d in quiet)}
    assert all(p["status"] == "confirmed" for p in picks) and answered not in [p["event_id"] for p in picks]
    assert len({p["event_id"] for p in picks}) == 20

    today = dt.date.fromisoformat(TODAY)
    asked = reviewing.spot_waiting(s.con, today, 3)
    assert [i["local_date"] for i in asked] == [quiet[2]] * 3  # the newest day first
    assert all(i["kind"] == "spot" for i in asked)
    assert reviewing.spot_count(s.con, today) == 20
    assert reviewing.spot_count(s.con, today + dt.timedelta(days=13)) == 5  # older ones are let go
    assert accuracy.spot(s.ctx())["rate"] is None  # nothing answered: nothing to say

    # On the busy day one of the five was wrong; the quiet days were all right.
    by_day: dict[str, list[int]] = {}
    for p in picks:
        by_day.setdefault(p["local_date"], []).append(p["event_id"])
    for d, ids in by_day.items():
        for n, event_id in enumerate(sorted(ids)):
            s.repo.record_review(event_id, "no" if d == busy and n == 0 else "yes")
    assert reviewing.spot_count(s.con, today) == 0
    spot = accuracy.spot(s.ctx())
    assert (spot["picked"], spot["answered"], spot["right"], spot["days"]) == (20, 20, 19, 4)
    # Each of the busy day's picks stands for twenty detections, a quiet day's for two: the wrong
    # one weighs far more than one in twenty.
    assert spot["rate"] == pytest.approx((100 * 0.8 + 30) / 130, abs=0.001)
    assert spot["worth"] == pytest.approx(130**2 / (5 * 20**2 + 15 * 2**2), abs=0.1)
    assert 0 < spot["low"] < spot["rate"] < spot["high"] <= 1
    assert accuracy.reviews(s.ctx())["spot"]["rate"] == spot["rate"]

    # "Not sure", and a sound that wasn't a wild bird, say nothing either way: they leave the sample.
    some = sorted(by_day[quiet[0]])
    s.repo.record_review(some[0], "unsure")
    s.repo.record_review(some[1], "no", reason="not_wild")
    fewer = accuracy.spot(s.ctx())
    assert fewer["answered"] == 18 and fewer["rate"] is None  # under twenty answers: no share given


def test_what_review_looks_up_on_every_page_is_read_from_an_index(yard):
    """The number beside Review's name is worked out for every page, so nothing in it may read the
    whole history: on 200,000 detections that was half a second."""
    plan = " ".join(r[3] for r in yard.con.execute("EXPLAIN QUERY PLAN " + q.CONFIRMED_BIRDS))
    assert "events_reviewed" in plan, plan
    plan = " ".join(
        r[3]
        for r in yard.con.execute(
            f"EXPLAIN QUERY PLAN SELECT species_id, count(*) FROM events WHERE {q.ANSWERED} "
            "AND status = 'rejected' GROUP BY species_id"
        )
    )
    assert "events_reviewed" in plan, plan


def test_the_answers_bird_by_bird(yard):
    s = yard
    jay, owl = s.repo.ensure_species(*JAY), s.repo.ensure_species(*OWL)
    for m in (10, 20):
        s.repo.record_review(s.waiting(WREN, TODAY, f"07:{m}"), "yes")
    s.repo.record_review(s.waiting(WREN, TODAY, "07:30"), "no")
    s.repo.record_review(s.waiting(WREN, day(-2), "07:30"), "no", species_id=jay)
    s.repo.record_review(s.counted(WARBLER, day(-1), "06:00"), "unsure")
    s.repo.set_verdict(owl, "not_here", user_id=None, now_ms=NOW)
    birds = {b["common_name"]: b for b in reviewing.answered_birds(s.con)}
    said = {name: (b["said"], b["yes"], b["no"], b["unsure"]) for name, b in birds.items()}
    assert said == {
        "Carolina Wren": ("yes", 2, 2, 0),
        "Blue Jay": ("yes", 1, 0, 0),  # a person named it
        "Yellow Warbler": ("unsure", 0, 0, 1),
        "Barred Owl": ("never", 0, 0, 0),
    }
    assert birds["Carolina Wren"]["latest"] == TODAY and birds["Barred Owl"]["verdict"] == "not_here"


# -- in the app ------------------------------------------------------------------------------------


def test_review_in_the_app(yard):
    s = yard
    first, second, third = (s.waiting(WREN, TODAY, f"07:{m}") for m in (10, 12, 14))
    jay = s.waiting(JAY, TODAY, "07:30")
    tv = s.counted(OWL, day(-1), "20:15")
    for d in (-3, -2):
        s.counted(OWL, day(d), "02:00")
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin, member, viewer = (signed_in(app, s.data, role) for role in ("admin", "member", "viewer"))

    queue = member.get("/api/v2/review/queue").json()
    assert queue["total"] == 1 and queue["others"] == []
    assert [(i["common_name"], i["kind"], i["heard_days"]) for i in queue["items"]] == [
        ("Barred Owl", "new", 3)
    ]

    # Looking is not answering.
    assert viewer.post("/api/v2/reviews", json={"event_id": jay, "verdict": "yes"}).status_code == 403
    for path in ("/api/v2/review/answers", "/api/v2/review/aside", "/api/v2/reviews"):
        assert viewer.get(path).status_code == 403

    # The whole visit, in one answer, and taken back in one.
    whole = member.post("/api/v2/reviews", json={"event_id": third, "verdict": "yes", "visit": True}).json()
    assert whole["detections"] == 3 and whole["status"] == "verified"
    assert [s.status(i) for i in (first, second, third)] == ["verified"] * 3
    assert member.post(f"/api/v2/reviews/{whole['review_id']}/undo").json()["status"] == "unconfirmed"
    assert [s.status(i) for i in (first, second, third)] == ["unconfirmed"] * 3
    assert member.post(f"/api/v2/reviews/{10**9}/undo").status_code == 404

    # Not a wild bird; and a reason only goes with a no.
    assert (
        member.post(
            "/api/v2/reviews", json={"event_id": tv, "verdict": "yes", "reason": "not_wild"}
        ).status_code
        == 422
    )
    hidden = member.post(
        "/api/v2/reviews", json={"event_id": tv, "verdict": "no", "reason": "not_wild"}
    ).json()
    assert hidden["status"] == "rejected" and "not_wild" in s.flags(tv)
    owl = s.repo.ensure_species(*OWL)
    assert member.get(f"/api/v2/species/{owl}").json()["stats"]["standing"] == "counts"

    # A different bird, for the whole visit.
    moved = member.post(f"/api/v2/events/{first}/species", json={"sci_name": JAY[0], "visit": True}).json()
    assert moved["detections"] == 3 and s.days_counted(JAY, TODAY) == 3
    member.post(f"/api/v2/reviews/{moved['review_id']}/undo")
    assert s.days_counted(JAY, TODAY) == 0 and s.status(first) == "unconfirmed"

    # The answers given say who gave them.
    admin.post("/api/v2/reviews", json={"event_id": jay, "verdict": "no"})
    listed = member.get("/api/v2/reviews").json()
    assert [(i["id"], i["answer"]["said"], i["answer"]["answered_by"]) for i in listed["items"]] == [
        (jay, "no", "Test admin"),
        (tv, "not_wild", "Test member"),
    ]
    assert listed["several_people"] is True
    assert [i["id"] for i in member.get("/api/v2/reviews", params={"said": "not_wild"}).json()["items"]] == [
        tv
    ]
    on_day = member.get("/api/v2/reviews", params={"day": day(-1)}).json()
    assert [i["id"] for i in on_day["items"]] == [tv] and on_day["confirmed"] == []
    assert member.get("/api/v2/reviews", params={"said": "maybe"}).status_code == 422
    by_bird = member.get("/api/v2/review/answers").json()["items"]
    assert {(b["common_name"], b["said"]) for b in by_bird} == {("Blue Jay", "no"), ("Barred Owl", "no")}
    # Taken back for good: the question is open again, and looking alone can't do it.
    theirs = listed["items"][0]["answer"]["review_id"]
    assert viewer.delete(f"/api/v2/reviews/{theirs}").status_code == 403
    assert member.delete(f"/api/v2/reviews/{theirs}").json() == {"review_id": theirs, "detections": 1}
    assert s.status(jay) == "unconfirmed" and member.delete(f"/api/v2/reviews/{10**9}").status_code == 404
    detection = member.get(f"/api/v2/detections/{tv}").json()
    assert detection["reviews"][0]["reason"] == "not_wild" and detection["reviews"][0]["by"] == "Test member"


def test_an_answer_says_what_it_changed_for_the_bird(yard):
    """One answer can change more than the detection it was given to: the bird's standing follows
    it, and its other detections with it. The app is told how many, so it can say so."""
    s = yard
    jays = [s.counted(JAY, day(d), "08:00") for d in (-3, -2, -1)]  # counted, and never checked
    faint = s.waiting(WREN, TODAY, "07:10")
    clear = s.waiting(WREN, TODAY, "09:40", conf=0.84)  # counts once the wren is known here
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    member = signed_in(app, s.data, "member")
    nothing = dict.fromkeys(q.RESETTLED, 0)

    def said(event_id: int, verdict: str, **more) -> dict:
        return member.post("/api/v2/reviews", json={"event_id": event_id, "verdict": verdict, **more}).json()

    def answer(event_id: int, verdict: str, **more) -> dict:
        return said(event_id, verdict, **more)["changed"]

    # A no is about the recording it was given to: the bird's other detections stay as they are.
    assert answer(jays[0], "no", request_id="r-1") == nothing
    assert [s.status(i) for i in jays] == ["rejected", "confirmed", "confirmed"]
    # Sent again (a retry), it is the same answer, and changes nothing more.
    assert answer(jays[0], "no", request_id="r-1") == nothing
    jay_id = s.repo.ensure_species(*JAY)
    # "Never here" takes out the rest, and Review stops asking about the bird.
    never = member.post(f"/api/v2/species/{jay_id}/verdict", json={"verdict": "not_here"}).json()
    assert never["changed"] == {**nothing, "doubted": 2} and never["days"] == 0
    assert [s.status(i) for i in jays] == ["rejected", "unconfirmed", "unconfirmed"]
    assert JAY[1] not in [i["common_name"] for i in member.get("/api/v2/review/queue").json()["items"]]
    # A yes says it is here after all, and gives the rest back.
    assert answer(jays[1], "yes") == {**nothing, "restored": 1} and s.status(jays[2]) == "confirmed"
    # A first yes makes a bird known here: its clear detection counts without anyone being asked.
    assert answer(faint, "yes") == {**nothing, "established": 1} and s.status(clear) == "confirmed"
    # Not sure changes nothing; nor does naming another bird, here, for either of the two birds.
    assert answer(jays[2], "unsure") == nothing
    moved = member.post(f"/api/v2/events/{jays[2]}/species", json={"sci_name": WREN[0]}).json()
    assert moved["changed"] == nothing and moved["status"] == "verified"

    # The Birds page says which a person has confirmed, by an answer or by their word on the bird.
    owl_id = s.repo.ensure_species(*OWL)
    s.counted(OWL, day(-2), "02:00")
    cardinal_id = s.repo.ensure_species(*CARDINAL)
    assert member.post(f"/api/v2/species/{owl_id}/verdict", json={"verdict": "here"}).status_code == 200
    birds = {b["species_id"]: b["confirmed"] for b in member.get("/api/v2/species").json()["items"]}
    assert birds[jay_id] and birds[owl_id] and not birds[cardinal_id]


def test_spot_checks_are_picked_each_night_and_kept_apart(yard):
    s = yard
    yesterday = day(-1)
    for i in range(12):
        s.counted(CARDINAL, yesterday, f"07:{i:02d}")
    job = tasks.spot_checks(s.data)
    assert job() == "spot checks are off"

    # Turned on (Insights, Station accuracy): yesterday's are picked straight away.
    import time

    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin = signed_in(app, s.data)
    current = admin.get("/api/v2/settings").json()
    body = {k: v for k, v in current.items() if k not in ("revision", "applied_revision")}
    assert current["review"] == {"spot_checks": 0}  # as a station comes
    assert admin.get("/api/v2/review/spot-checks").json() == {"per_day": 0, "waiting": 0, "items": []}
    body["review"] = {"spot_checks": 3}
    saved = admin.put("/api/v2/settings", json={"revision": current["revision"], "settings": body})
    assert saved.status_code == 200 and saved.json()["settings"]["review"] == {"spot_checks": 3}
    poked = s.con.execute("SELECT value FROM meta WHERE key LIKE '%spot_checks'").fetchone()
    assert poked is not None and int(poked[0]) == NOW + 3_000
    body["review"] = {"spot_checks": 9}
    again = admin.put("/api/v2/settings", json={"revision": saved.json()["revision"], "settings": body})
    assert again.status_code == 422 and again.json()["errors"][0]["field"] == "review.spot_checks"
    with pytest.raises(ValueError):
        Review(spot_checks=-1)

    # The job goes by the real clock: stand in for it, as the morning after ``yesterday``.
    real = time.time
    time.time = lambda: NOW / 1000
    try:
        assert job() == f"3 picked from {yesterday}" and job() == f"nothing new to pick from {yesterday}"
    finally:
        time.time = real

    # They are nobody's question: Review has nothing to ask, and they wait on their own page.
    assert admin.get("/api/v2/review/queue").json()["total"] == 0
    checks = admin.get("/api/v2/review/spot-checks").json()
    assert (checks["per_day"], checks["waiting"]) == (3, 3)
    assert [i["kind"] for i in checks["items"]] == ["spot"] * 3
    # Answering one is an ordinary answer.
    answer = {"event_id": checks["items"][0]["id"], "verdict": "yes"}
    assert admin.post("/api/v2/reviews", json=answer).json()["status"] == "verified"
    assert admin.get("/api/v2/review/spot-checks").json()["waiting"] == 2
