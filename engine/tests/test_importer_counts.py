"""What BirdNET-Pi counted counts here (its owner's choice): every visit that comes over is counted
as it was there, and the ones the station's own rule wouldn't have counted are marked as counting on
BirdNET-Pi's word. They stay counted through everything that settles detections again, until a
person says otherwise; they don't make their bird known here; and Review isn't asked about them.
Every BirdNET-Pi here is one this test lays out."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3

from tests.conftest import signed_in
from tests.test_importer_history import (
    CARDINAL,
    FINCH,
    JAY,
    OWL,
    SPARROW,
    TZ,
    events,
    ms,
    name_of,
    old_station,
    recorded,
    row,
)
from wrennie.api import create_app
from wrennie.clips import ClipStore
from wrennie.detect import DetectorConfig
from wrennie.detect.pipeline import DetectedEvent
from wrennie.engine import Engine
from wrennie.importers.birdnetpi import EvidenceRule, import_birdnetpi
from wrennie.models.fake import FakeClassifier
from wrennie.settings import Location, Settings
from wrennie.store import queries as q
from wrennie.store import reviewing
from wrennie.timeutil import zone

WORD = q.BIRDNETPI_WORD
NOW = ms("2026-09-28", "12:00:00")
NOTHING = dict.fromkeys(q.RESETTLED, 0)


def history() -> tuple[list, list]:
    """A BirdNET-Pi's detections and the answers given there: a cardinal heard clearly on three days
    and faintly on a fourth; a jay only ever heard faintly or once; an owl heard once, very clearly;
    a finch heard faintly twice, one of them confirmed there; and a sparrow heard faintly twice, one
    of them marked wrong there."""
    rows = [row(f"2026-09-{d}", f"07:00:0{s}", *CARDINAL, 0.9) for d in (20, 21) for s in (0, 3)]
    rows += [
        row("2026-09-22", "07:00:00", *CARDINAL, 0.8),  # (clear by being heard twice, not by how surely)
        row("2026-09-22", "07:00:03", *CARDINAL, 0.8),
        row("2026-09-23", "07:00:00", *CARDINAL, 0.75),
        row("2026-09-20", "08:00:00", *JAY, 0.75),
        row("2026-09-21", "08:00:00", *JAY, 0.6),
        row("2026-09-21", "08:00:03", *JAY, 0.65),
        row("2026-09-22", "08:00:00", *JAY, 0.8),
        row("2026-09-21", "02:00:00", *OWL, 0.95),
        row("2026-09-21", "09:00:00", *FINCH, 0.5),
        row("2026-09-22", "09:00:00", *FINCH, 0.55),
        row("2026-09-22", "10:00:00", *SPARROW, 0.6),
        row("2026-09-23", "10:00:00", *SPARROW, 0.6),
    ]
    answers = [
        (name_of(FINCH[1], 0.5, "2026-09-21", "09:00:00"), *FINCH, "2026-09-21", "09:00:00", "confirmed"),
        (
            name_of(SPARROW[1], 0.6, "2026-09-22", "10:00:00"),
            *SPARROW,
            "2026-09-22",
            "10:00:00",
            "false_positive",
        ),
    ]
    return rows, answers


# Each bird's detections as they stand once that history is in: (status, marks), in the order heard.
AS_COUNTED = {
    CARDINAL[0]: [("confirmed", "")] * 3 + [("confirmed", WORD)],
    JAY[0]: [("confirmed", WORD)] * 3,
    OWL[0]: [("confirmed", "")],
    FINCH[0]: [("verified", WORD), ("confirmed", WORD)],
    SPARROW[0]: [("rejected", WORD), ("confirmed", WORD)],
}
COUNTS = {CARDINAL[0]: 4, JAY[0]: 3, OWL[0]: 1, FINCH[0]: 2, SPARROW[0]: 1}


def imported(repo, tmp_path, **how):
    """That history brought in: BirdNET-Pi's database, and the report."""
    rows, answers = history()
    old = old_station(tmp_path / "birds.db", rows, reviews=answers)
    return old, import_birdnetpi(old, repo, TZ, now_ms=NOW, **how)


def standing_of(repo) -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = {}
    for e in events(repo):
        out.setdefault(e["sci_name"], []).append((e["status"], e["flags"]))
    return out


def counted(repo) -> dict[str, int]:
    """How many detections of each bird the day counts hold."""
    return dict(
        repo.con.execute(
            "SELECT s.sci_name, sum(d.events) FROM daily_species d JOIN species s ON s.id = d.species_id "
            "GROUP BY s.sci_name"
        ).fetchall()
    )


def bird(repo, which) -> int:
    return repo.ensure_species(*which)


def test_every_visit_birdnet_pi_counted_counts_and_the_weak_ones_are_marked(repo, tmp_path):
    _, report = imported(repo, tmp_path)
    assert standing_of(repo) == AS_COUNTED and counted(repo) == COUNTS
    assert (report.events, report.confirmed, report.verified, report.rejected) == (12, 10, 1, 1)
    assert (report.unconfirmed, report.established, report.doubted) == (0, 0, 0)
    # The report says it plainly: what counts, how much of it on BirdNET-Pi's word, and how many
    # birds count on that alone (the jay and the sparrow: the finch has a person's yes).
    assert report.birdnet_pi_counted == report.wrennie_counts == {"events": 11, "birds": 5}
    assert report.on_birdnet_pi_word == {"events": 6, "birds": 2}
    assert report.remarks[1:3] == [
        "Birds that BirdNET-Pi counted also count here: 11 visits of 5 kinds of birds. From now on, Wrennie "
        "counts a bird when it’s heard clearly twice, or once very clearly.",
        "2 birds were only ever heard faintly or once. They count here because BirdNET-Pi counted them. If you "
        "know one isn’t around, you can leave it out on its page.",
    ]
    assert not any("waiting for your approval" in said for said in report.remarks)
    # They are the station's birds, everywhere a bird is listed.
    listing = q.species_list(repo.con, zone(TZ), NOW)
    assert sorted(i["common_name"] for i in listing["items"]) == [
        "Barred Owl",
        "Blue Jay",
        "House Finch",
        "House Sparrow",
        "Northern Cardinal",
    ]


def test_they_stay_counted_through_everything_that_settles_detections_again(repo, data, tmp_path):
    old, _ = imported(repo, tmp_path)
    # Each bird's standing applied again, by the station's rule and by a far stricter one.
    for (species_id,) in repo.con.execute("SELECT id FROM species").fetchall():
        assert repo.resettle(species_id) == NOTHING
        assert repo.resettle(species_id, 0.95, min_hits=4, single_hit_conf=0.99) == NOTHING
    # The engine's look at where the birds stand (the second look is the one that settles).
    engine = Engine(repo, FakeClassifier(), DetectorConfig(), timezone=TZ, clips=ClipStore(data.clips))
    engine._standing()
    engine._standing_cache = (float("-inf"), engine._standing_cache[1])
    engine._standing()
    # Rules that changed with a version, and the day counts made afresh.
    repo.reapply_standing()
    repo.rebuild_rollups()
    assert standing_of(repo) == AS_COUNTED and counted(repo) == COUNTS
    # "How sure before counting" changed in Settings, there and back.
    client = signed_in(create_app(data, clock=lambda: NOW, run_jobs=False), data)
    for sure in (0.95, 0.5):
        current = client.get("/api/v2/settings").json()
        body = {k: v for k, v in current.items() if k not in ("revision", "applied_revision")}
        body["detection"]["min_conf"] = sure
        saved = client.put("/api/v2/settings", json={"revision": current["revision"], "settings": body})
        assert saved.status_code == 200
    assert standing_of(repo) == AS_COUNTED and counted(repo) == COUNTS
    # The finch's only yes taken back: it is no longer known here, and still counts, on BirdNET-Pi's word.
    finch = bird(repo, FINCH)
    yes = repo.con.execute("SELECT id FROM reviews WHERE verdict = 'yes'").fetchone()[0]
    assert repo.undo_review(yes) == "confirmed" and repo.resettle(finch) == NOTHING
    assert finch not in q.species_standing(repo.con).established
    assert standing_of(repo) == {**AS_COUNTED, FINCH[0]: [("confirmed", WORD)] * 2}
    assert counted(repo) == COUNTS
    # Brought in again: nothing new, nothing counted twice (and the yes taken back here stays so).
    again = import_birdnetpi(old, repo, TZ, now_ms=NOW)
    assert (again.events, again.already_imported) == (0, 12)
    assert standing_of(repo)[JAY[0]] == AS_COUNTED[JAY[0]] and counted(repo) == COUNTS
    # And again by a station that asks for far more before counting: all of it still counts, and only
    # the marks follow the rule (nothing here is clear by it).
    stricter = import_birdnetpi(
        old, repo, TZ, rule=EvidenceRule(min_conf=0.95, min_hits=2, single_hit_conf=0.99), now_ms=NOW
    )
    assert counted(repo) == COUNTS and stricter.wrennie_counts == {"events": 11, "birds": 5}
    assert stricter.on_birdnet_pi_word == {"events": 11, "birds": 5}
    assert {flags for marks in standing_of(repo).values() for _, flags in marks} == {WORD}


def test_a_persons_word_still_wins(repo, tmp_path):
    old, _ = imported(repo, tmp_path)
    jay, sparrow = bird(repo, JAY), bird(repo, SPARROW)
    first = repo.con.execute(
        "SELECT id FROM events WHERE species_id = ? ORDER BY start_utc_ms LIMIT 1", (jay,)
    ).fetchone()[0]
    # A no to one of them: that one stops counting, and bringing the history in again leaves it so.
    no = repo.record_review(first, "no")
    assert no.status == "rejected" and counted(repo)[JAY[0]] == 2
    assert import_birdnetpi(old, repo, TZ, now_ms=NOW).events == 0
    assert standing_of(repo)[JAY[0]][0] == ("rejected", WORD) and counted(repo)[JAY[0]] == 2
    # Taken back, it counts as before.
    assert repo.undo_review(no.review_id) == "confirmed"
    assert standing_of(repo) == AS_COUNTED and counted(repo) == COUNTS
    # Never here, said of the bird: nothing of it counts, and bringing the history in again doesn't
    # give it back. The report says so.
    assert repo.set_verdict(jay, "not_here", user_id=None, now_ms=NOW)["doubted"] == 3
    assert standing_of(repo)[JAY[0]] == [("unconfirmed", f"{WORD},doubted")] * 3
    assert JAY[0] not in counted(repo)
    again = import_birdnetpi(old, repo, TZ, now_ms=NOW)
    assert standing_of(repo)[JAY[0]] == [("unconfirmed", f"{WORD},doubted")] * 3
    assert JAY[0] not in counted(repo) and again.wrennie_counts == {"events": 8, "birds": 4}
    assert again.remarks[1] == (
        "Birds that BirdNET-Pi counted also count here: 8 visits of 4 kinds of birds. Not counted: 3 visits of "
        "birds you’ve said are never here. From now on, Wrennie counts a bird when it’s heard clearly twice, or "
        "once very clearly."
    )
    # Taken back, all of it counts again, marked as before.
    assert repo.set_verdict(jay, None, user_id=None, now_ms=NOW)["restored"] == 3
    assert standing_of(repo) == AS_COUNTED and counted(repo) == COUNTS
    # The same for a bird dropped in Review. Its owner's yes gives it back; that yes taken back, it
    # is dropped again, as it was; and with the answer that dropped it gone, all of it counts as before.
    repo.settle_question(sparrow, "dropped", now_ms=NOW)
    assert repo.resettle(sparrow)["doubted"] == 1 and SPARROW[0] not in counted(repo)
    repo.set_verdict(sparrow, "here", user_id=None, now_ms=NOW)
    assert SPARROW[0] in counted(repo)
    repo.set_verdict(sparrow, None, user_id=None, now_ms=NOW)
    assert SPARROW[0] not in counted(repo)
    repo.con.execute("DELETE FROM review_birds WHERE species_id = ?", (sparrow,))
    repo.resettle(sparrow)
    assert standing_of(repo) == AS_COUNTED and counted(repo) == COUNTS


def test_birdnet_pis_word_doesnt_make_a_bird_known_here(repo, data, tmp_path):
    """What Wrennie hears from the move on is held to Wrennie's rule: a bird that counts only because
    BirdNET-Pi counted it still has to be heard clearly here (on two days) before one faint detection
    of it counts, as for any bird. Its owner's word that it is here does it at once."""
    imported(repo, tmp_path)
    cardinal, jay, finch, sparrow = (bird(repo, b) for b in (CARDINAL, JAY, FINCH, SPARROW))
    standing = q.species_standing(repo.con)
    # (The cardinal was heard clearly on three days; the finch has a person's yes, which alone
    # lets a bird past the location filter.)
    assert standing.established == {cardinal, finch} and standing.allowed == {finch}
    source = repo.ensure_source("mic", "alsa")
    listening = Engine(repo, FakeClassifier(), DetectorConfig(), timezone=TZ, clips=ClipStore(data.clips))

    def hears(which, date: str, clock: str, *, clearly: bool = False, engine=listening) -> tuple[str, str]:
        """Wrennie hears a bird: once and none too surely, or (``clearly``) twice and surely."""
        at = ms(date, clock)
        heard = DetectedEvent(
            sci_name=which[0],
            start_ms=at,
            end_ms=at + 3000,
            hits=2 if clearly else 1,
            max_conf=0.9 if clearly else 0.75,
            mean_conf=0.9 if clearly else 0.75,
            best_start_ms=at,
            status="confirmed" if clearly else "unconfirmed",
            flags=(),
            clip=None,
            clip_start_ms=None,
            sample_rate=48000,
            strong=clearly,
        )
        event_id = engine._store(heard, source, "live", None)
        stored = repo.con.execute("SELECT status, flags FROM events WHERE id = ?", (event_id,)).fetchone()
        return stored["status"], stored["flags"]

    def look_again() -> set[int]:
        listening._standing_cache = (float("-inf"), listening._standing_cache[1])
        return listening._standing().established

    assert hears(CARDINAL, "2026-09-28", "07:00:00") == ("confirmed", "established")
    # (The jay counts on three days, all on BirdNET-Pi's word: that doesn't make it known here.)
    assert hears(JAY, "2026-09-28", "07:05:00") == ("unconfirmed", "")
    # Heard clearly, it counts like any bird; one such day doesn't make it known here.
    assert hears(JAY, "2026-09-28", "08:00:00", clearly=True) == ("confirmed", "")
    assert jay not in look_again()
    assert hears(JAY, "2026-09-29", "07:05:00") == ("unconfirmed", "")
    # A second day heard clearly does: what waited of it counts, and so does one faint detection from then on.
    assert hears(JAY, "2026-09-29", "08:00:00", clearly=True) == ("confirmed", "")
    assert jay in look_again()
    assert standing_of(repo)[JAY[0]] == [
        *AS_COUNTED[JAY[0]],
        ("confirmed", "established"),
        ("confirmed", ""),
        ("confirmed", "established"),
        ("confirmed", ""),
    ]
    assert hears(JAY, "2026-09-30", "07:05:00") == ("confirmed", "established")
    # Its owner's word that the bird is here makes it known at once.
    owl = bird(repo, OWL)
    assert owl not in q.species_standing(repo.con).established
    repo.set_verdict(owl, "here", user_id=None, now_ms=NOW)
    assert owl in look_again() and hears(OWL, "2026-09-30", "02:00:00") == ("confirmed", "established")


def test_review_isnt_asked_about_what_came_over(repo, tmp_path):
    """Hundreds of thousands of visits come over counted on BirdNET-Pi's word. None of them becomes
    a question in Review, with their recordings there to listen to."""
    rows, answers = history()
    theirs = tmp_path / "Extracted"
    for r in rows:
        recorded(theirs, r[0], r[3].replace(" ", "_"), r[-1])
    old = old_station(tmp_path / "birds.db", rows, reviews=answers)
    report = import_birdnetpi(old, repo, TZ, clips_root=theirs, now_ms=NOW)
    assert report.clips_linked == len(rows) and standing_of(repo) == AS_COUNTED
    today = dt.date(2026, 9, 28)
    assert reviewing.questions(repo.con, today, NOW, q.Evidence()) == []
    assert reviewing.without_recording(repo.con, q.Evidence(), set()) == []
    # Spot checks say how often the station is right, so they are picked from what it would have
    # counted itself: none from a day of faint visits, and the cardinal heard clearly, not the jay.
    assert reviewing.pick_spot_checks(repo.con, "2026-09-23", 5, now_ms=NOW) == 0
    assert reviewing.pick_spot_checks(repo.con, "2026-09-20", 5, now_ms=NOW) == 1
    picked = repo.con.execute(
        "SELECT s.sci_name FROM spot_checks k JOIN events e ON e.id = k.event_id JOIN species s ON s.id = e.species_id"
    ).fetchall()
    assert [r[0] for r in picked] == [CARDINAL[0]]


def test_history_an_earlier_version_left_waiting_is_put_right_by_bringing_it_in_again(repo, tmp_path):
    """An earlier version judged what came over by Wrennie's rule and left the rest waiting. Brought
    in again, all of it counts as BirdNET-Pi counted it, once; and what a still earlier version
    brought in without its chunks is settled by how it stood."""
    old, before = imported(repo, tmp_path, rejudge=True)  # as the earlier version left it
    assert standing_of(repo) == {
        CARDINAL[0]: [("confirmed", "")] * 3 + [("confirmed", "established")],
        JAY[0]: [("unconfirmed", "")] * 3,
        OWL[0]: [("confirmed", "")],
        FINCH[0]: [("verified", ""), ("unconfirmed", "")],
        SPARROW[0]: [("rejected", ""), ("unconfirmed", "")],
    }
    assert counted(repo) == {CARDINAL[0]: 4, OWL[0]: 1, FINCH[0]: 1}
    assert before.wrennie_counts == {"events": 6, "birds": 3} and before.on_birdnet_pi_word["events"] == 0
    assert any("The rest are saved and waiting for your approval." in said for said in before.remarks)
    # Two visits from a still earlier version, which kept no chunks, and which BirdNET-Pi has since
    # deleted: the cardinal heard twice (clear then), and the jay heard once.
    con = sqlite3.connect(old)
    for which, conf, date, clock in (
        (CARDINAL, 0.8, "2026-09-22", "07:00:00"),
        (CARDINAL, 0.8, "2026-09-22", "07:00:03"),
        (JAY, 0.8, "2026-09-22", "08:00:00"),
    ):
        file = name_of(which[1], conf, date, clock)
        con.execute("DELETE FROM detections WHERE File_Name = ?", (file,))
        repo.con.execute(
            "UPDATE legacy_detections SET at_utc_ms = NULL, conf = NULL WHERE file_name = ?", (file,)
        )
    con.commit()
    con.close()
    again = import_birdnetpi(old, repo, TZ, now_ms=NOW + 1000)
    assert again.events == 0 and standing_of(repo) == AS_COUNTED and counted(repo) == COUNTS
    assert again.wrennie_counts == {"events": 11, "birds": 5}
    assert again.on_birdnet_pi_word == {"events": 6, "birds": 2}
    assert repo.con.execute("SELECT count(*) FROM events").fetchone()[0] == 12
    # Once more changes nothing.
    import_birdnetpi(old, repo, TZ, now_ms=NOW + 4000)
    assert standing_of(repo) == AS_COUNTED and counted(repo) == COUNTS


def test_the_command_line_can_judge_the_history_by_wrennie_rule_instead(data, tmp_path, capsys):
    from wrennie import cli

    data.save(Settings(location=Location(timezone=TZ)))
    rows, answers = history()
    old = old_station(tmp_path / "birds.db", rows, reviews=answers)

    def run(*more: str) -> dict:
        done = cli.main(["import-birdnetpi", "--db", str(old), "--data", str(data.root), "--json", *more])
        assert done == 0
        return json.loads(capsys.readouterr().out.strip().splitlines()[-1])["report"]

    report = run()
    assert report["wrennie_counts"] == {"events": 11, "birds": 5}
    assert report["on_birdnet_pi_word"] == {"events": 6, "birds": 2}
    judged = run("--rejudge")
    assert judged["wrennie_counts"] == {"events": 6, "birds": 3}
    assert judged["on_birdnet_pi_word"]["events"] == 0
    assert any("waiting for your approval" in said for said in judged["remarks"])
    assert run()["wrennie_counts"] == {"events": 11, "birds": 5}  # and back, as it is unless asked
