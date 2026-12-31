"""Insights, checked against the truth built into the demo year (see wrennie/demo.py)."""

import datetime as dt
import shutil

import pytest

from tests.conftest import signed_in
from wrennie.api import create_app
from wrennie.demo import DEMO_LOCATION, seed_demo
from wrennie.insights import Ctx
from wrennie.insights.rhythm import mornings
from wrennie.insights.stats import (
    chao2,
    fisher_exact,
    grouped_ratio,
    means_differ,
    t_quantile,
    t_test_p,
    wilson,
)
from wrennie.models.base import ModelInfo
from wrennie.settings import DataDir
from wrennie.store import Repository, connect, migrate
from wrennie.timeutil import local_stamp, local_to_utc_ms, to_utc_ms, zone

TZ = zone("America/Chicago")
NOW = to_utc_ms(dt.datetime(2026, 9, 28, 8, 41, tzinfo=TZ))


@pytest.fixture(scope="module")
def year_station(tmp_path_factory):
    data = DataDir(tmp_path_factory.mktemp("year"))
    seed_demo(data, now_ms=NOW, with_clips=False)
    return data


@pytest.fixture(scope="module")
def api(year_station):
    return signed_in(create_app(year_station, clock=lambda: NOW), year_station)


def by_name(rows, name):
    return next(r for r in rows if r["common_name"] == name)


# -- statistics --------------------------------------------------------------------------


def test_fisher_exact_matches_the_textbook():
    assert fisher_exact(3, 4, 1, 4) == pytest.approx(0.4857, abs=1e-4)  # Fisher's tea-tasting table
    assert fisher_exact(10, 10, 0, 10) < 0.001


def test_wilson_range_and_chao2():
    lo, hi = wilson(0, 20)
    assert lo == 0 and 0.1 < hi < 0.2
    est, low, high = chao2([1, 1, 1, 2, 5, 9, 30], 60)
    assert est > 7 and low >= 7 and high > est
    assert chao2([4, 5, 9], 60) == (3.0, 3.0, 3.0)


def test_a_ratio_goes_by_separate_days():
    observed = [0, 3, 1, 0, 6, 2] * 40
    expected = [2.0] * len(observed)
    ratio, lo, hi, p = grouped_ratio(observed, expected, list(range(len(observed))))
    assert ratio == pytest.approx(1.0) and lo < 1 < hi and p == pytest.approx(1.0)
    # The same hours, all on four days, two of them quiet: the range is wider, as four looks are.
    busy = [4.0] * 20 + [1.0] * 20 + [4.0] * 20 + [1.0] * 20
    alone = grouped_ratio(busy, [2.0] * 80, list(range(80)))
    together = grouped_ratio(busy, [2.0] * 80, [k // 20 for k in range(80)])
    assert alone[0] == together[0] and alone[3] < 0.05 < together[3]
    assert together[1] < alone[1] < alone[2] < together[2]


def test_two_weeks_differ_only_by_more_than_their_own_days_do():
    assert means_differ([10, 11, 10, 9, 10, 11, 10], [6, 5, 6, 7, 6, 5, 6]) < 0.001
    assert means_differ([10, 4, 12, 7, 3, 11, 9], [6, 9, 3, 8, 5, 10, 4]) > 0.2
    # Student's t as any table prints it: 5% and 1% points for ten degrees of freedom.
    assert t_test_p(2.228, 10) == pytest.approx(0.05, abs=1e-4)
    assert t_test_p(-3.169, 10) == pytest.approx(0.01, abs=1e-4)
    assert t_quantile(0.95, 5) == pytest.approx(2.015, abs=1e-3)


# -- the front page ------------------------------------------------------------------------


def test_front_page_picks_a_few_strong_findings(api):
    body = api.get("/api/v2/insights").json()
    assert [t["key"] for t in body["tiles"]] == [
        "migration",
        "rhythm",
        "weather",
        "records",
        "trends",
        "station",
    ]
    assert all(t["teaser"] for t in body["tiles"])
    highlights = body["highlights"]
    # Up to four things worth knowing, one from a topic, each leading somewhere.
    assert 3 <= len(highlights) <= 4 and len({h["topic"] for h in highlights}) == len(highlights)
    assert all(h["strength"] in ("clear", "early") and h["how"] and h["link"] for h in highlights)
    # It was likely here when it came, so it counts; nobody has listened, and it doesn't say they did.
    new = highlights[0]
    assert new["title"] == "Evening Grosbeak is new here" and new["link"] == "/birds?show=new"
    assert "likely here at this time of year, so it already counts" in new["body"].replace("’", "'")
    assert [(b["common_name"], b["confirmed"]) for b in new["birds"]] == [("Evening Grosbeak", False)]
    assert "confirmed" not in new["body"]
    assert body["effort"]["listening_days"] > 390 and body["effort"]["estimated_days"] == 0


# -- migration -------------------------------------------------------------------------------


def test_arrivals_are_paired_with_last_year(api):
    body = api.get("/api/v2/insights/migration").json()
    sparrow = by_name(body["arrivals"], "White-throated Sparrow")
    assert sparrow["date"] == "2026-09-28" and sparrow["reliable"] and -8 <= sparrow["delta_days"] <= -4
    assert by_name(body["arrivals"], "Ruby-crowned Kinglet")["delta_days"] in (-3, -2, -1)
    nuthatch = by_name(body["arrival_table"], "Red-breasted Nuthatch")
    assert nuthatch["delta_days"] < -60  # an irruption year: months early
    assert by_name(body["leaving"], "Gray Catbird")["last_year_last_day"].startswith("2025-10")
    titles = [f["title"] for f in body["findings"]]
    # The birds that are back are told of together, once.
    assert "2 birds are back" in titles and "Gray Catbird may leave soon" in titles
    back = next(f for f in body["findings"] if f["id"] == "migration.back")
    assert [b["common_name"] for b in back["birds"]] == ["White-throated Sparrow", "Ruby-crowned Kinglet"]
    assert back["link"] == "/insights/seasons"


def test_season_calendar_and_forecast(api):
    body = api.get("/api/v2/insights/migration", params={"year": 2025}).json()
    rows = body["calendar"]["rows"]
    sparrow = by_name(rows, "White-throated Sparrow")
    assert sparrow["category"] == "seasonal"
    assert by_name(rows, "Northern Cardinal")["category"] == "regular"
    assert body["calendar"]["year"] == 2025 and body["years"] == [2026, 2025]
    # What to listen for next: birds people near here start to report in the coming weeks, in
    # words, each with its year. One heard here lately isn't among them.
    coming = body["next"]
    assert coming["available"] and 1 <= len(coming["items"]) <= 12
    fox = by_name(coming["items"], "Fox Sparrow")
    assert (fox["begins"], fox["peak"], fox["last_heard"]) == ("late October", "early November", None)
    assert len(fox["year"]) == 48 and max(fox["year"]) <= 100
    # Never heard here, it has a page of its own all the same, so its line can be opened.
    assert api.get(f"/api/v2/species/{fox['species_id']}").json()["stats"]["detections"] == 0
    names = [i["common_name"] for i in coming["items"]]
    assert "Northern Cardinal" not in names and "White-throated Sparrow" not in names
    said = next(f for f in body["findings"] if f["id"] == "migration.next")
    assert said["title"] == "Listen for Fox Sparrow" and "of 100" not in said["body"]
    assert "likely" not in body and "expected" not in body


# -- daily rhythm ---------------------------------------------------------------------------


def test_rhythm_is_measured_from_sunrise(api):
    body = api.get("/api/v2/insights/rhythm").json()
    first = body["dawn"][0]
    assert first["common_name"] == "American Robin" and -45 <= first["median"] <= -25
    assert len(body["clock"]["weeks"]) == 52 and body["clock"]["max"] > 0
    assert body["night"]["nights"][-1]["big"]
    assert any(f["title"] == "Last night was a big night" for f in body["findings"])
    bins = [b for b in body["profile"]["bins"] if b["species"] is not None]
    peak = max(bins, key=lambda b: b["species"])
    assert 0 <= peak["offset"] <= 120  # the most voices soon after sunrise
    before = next(b for b in bins if b["offset"] == -120)
    assert before["species"] < peak["species"] / 3  # night migrants don't pass for a chorus
    lead = body["first_song"][-1]["sunrise_min"] - body["first_song"][-1]["first_song_min"]
    assert 30 <= lead <= 55
    assert all(d["median"] <= 120 for d in body["dawn"]) and all(
        d["median"] > 120 for d in body["dawn_later"]
    )
    busiest = body["profile"]["busiest_hour"]
    assert -60 <= busiest["offset"] <= 120 and busiest["species"] >= peak["species"]


def test_night_calls_do_not_make_the_chorus_early(year_station, tmp_path):
    """A day bird calling overnight (a migrant passing over, or a false alarm) is left out of that
    morning, so it can't pull the dawn order or the chorus start hours early."""
    copy = _copy(year_station, tmp_path, "night")
    con = connect(copy.db_path)
    ctx = Ctx(con, TZ, NOW, DEMO_LOCATION.latitude, DEMO_LOCATION.longitude)
    cardinal = con.execute("SELECT id FROM species WHERE sci_name = 'Cardinalis cardinalis'").fetchone()[0]
    source, model = con.execute("SELECT source_id, model_id FROM events LIMIT 1").fetchone()
    repo = Repository(con)
    for k in range(1, 21):
        rise = ctx.sunrise_ms(ctx.today - dt.timedelta(days=k))
        for ms in (rise - 150 * 60_000, rise - 110 * 60_000):  # calls in the night, then before dawn
            repo.insert_event(
                species_id=cardinal,
                source_id=source,
                model_id=model,
                start_ms=ms,
                end_ms=ms + 3000,
                stamp=local_stamp(ms, TZ),
                max_conf=0.8,
                mean_conf=0.8,
                hits=1,
            )
    con.close()
    client = signed_in(create_app(copy, clock=lambda: NOW), copy)
    body = client.get("/api/v2/insights/rhythm").json()
    assert body["dawn"][0]["common_name"] == "American Robin"
    assert -40 <= by_name(body["dawn"], "Northern Cardinal")["median"] <= -10
    lead = body["first_song"][-1]["sunrise_min"] - body["first_song"][-1]["first_song_min"]
    assert 30 <= lead <= 55
    stats = client.get(f"/api/v2/species/{cardinal}").json()["stats"]
    assert -40 <= stats["first_song_vs_sunrise_min"] <= -10


def test_mornings_the_station_missed_are_left_out(year_station):
    con = connect(year_station.db_path)
    ctx = Ctx(con, TZ, NOW, DEMO_LOCATION.latitude, DEMO_LOCATION.longitude)
    songs = mornings(ctx, 250)
    ago = lambda k: (ctx.today - dt.timedelta(days=k)).isoformat()  # noqa: E731
    assert ago(246) not in songs and ago(245) not in songs  # the ice storm took the station down
    assert songs[ago(244)] and songs[ago(1)]
    con.close()


# -- weather -------------------------------------------------------------------------------


def test_weather_recovers_the_effects_built_into_the_demo(api):
    body = api.get("/api/v2/insights/weather").json()
    assert body["sources"] == ["demo"]  # made up, so the page credits no one for it
    factors = {f["key"]: {b["key"]: b for b in f["bins"]} for f in body["factors"]}
    rain = factors["rain"]["rain"]
    assert (
        rain["verdict"] == "quieter" and -0.8 < rain["change"] < -0.55
    )  # the demo keeps 35% of song in rain
    assert factors["rain"]["clear"]["verdict"] == "no_difference"
    assert (
        factors["wind"]["windy"]["verdict"] == "quieter"
        and -0.55 < factors["wind"]["windy"]["change"] < -0.25
    )
    assert factors["wind"]["calm"]["verdict"] == "no_difference"


# -- records, trends and station accuracy ----------------------------------------------------


def test_records(api):
    body = api.get("/api/v2/insights/records").json()
    assert body["yard_list"]["total"] == 18 and body["yard_list"]["curve"][-1]["species"] == 18
    assert "rarities" not in body and "possible_new" not in body
    assert body["streaks"][0]["longest"] > 100
    assert {y["year"] for y in body["years"]} == {2026, 2025}


def test_trends_raise_no_false_alarms(api):
    body = api.get("/api/v2/insights/trends").json()
    changes = body["changes"]
    assert changes["available"] and len(changes["up"]) + len(changes["down"]) <= 1  # the demo's years match
    assert body["week"]["a_year_ago"] is not None
    days = body["species_per_day"]
    assert len(days) == 56 and days[-1]["last_year"] is not None
    assert days[0]["last_year"] is None  # a year before that, the station hadn't started listening


def test_station_accuracy_finds_the_outage_and_the_weak_bird(api):
    body = api.get("/api/v2/insights/station").json()
    gap = body["listening"]["gaps"][0]
    assert gap["from"] == "2026-09-16 13:00" and gap["hours"] == 5
    assert 0.97 < body["listening"]["share"] < 1
    # Every answer someone gave after listening: 57 from Review's own questions, 30 spot checks.
    assert body["reviews"]["checked"] == 87
    assert [r["common_name"] for r in body["reviews"]["often_wrong"]] == ["House Finch"]
    # The spot checks alone say how often what the station counts is right: 28 of 30 here, from
    # ten days, with a range around the share. (The last two days' picks wait for an answer, but
    # this station was made without recordings, so there is nothing to listen to: none can be asked.)
    spot = body["reviews"]["spot"]
    assert (spot["picked"], spot["answered"], spot["right"], spot["days"], spot["waiting"]) == (
        36,
        30,
        28,
        10,
        0,
    )
    assert 0.85 < spot["rate"] < 0.99 and spot["low"] < spot["rate"] < spot["high"]
    assert "% of what it counts is right" in body["teaser"]


def test_days_that_stood_out_and_how_clearly_birds_come_through(api):
    unusual = api.get("/api/v2/insights/trends").json()["unusual"]
    assert unusual["span"] == 90 and unusual["busy_days"] >= len(unusual["busy"]) > 0
    # Each is set against what is usual around it; the day of the outage isn't a quiet day.
    assert all(d["detections"] >= 1.5 * d["usual"] for d in unusual["busy"])
    assert all(d["detections"] <= 0.5 * d["usual"] for d in unusual["quiet"])
    assert "2026-09-28" not in {d["date"] for d in unusual["busy"] + unusual["quiet"]}  # today is under way

    clarity = api.get("/api/v2/insights/station").json()["clarity"]
    weeks = clarity["weeks"]
    assert len(weeks) == 26 and weeks[-1]["week"] == "2026-09-28" and weeks[0]["week"] == "2026-04-06"
    assert all(w["score"] is None or 0.7 <= w["score"] <= 1 for w in weeks)
    assert weeks[-1]["score"] is None  # one morning's birds are too few to put a point on
    assert clarity["change"] is not None and abs(clarity["change"]) < 0.03  # the demo's microphone is steady


def test_how_warm_it_was_when_each_bird_was_heard(api):
    temps = api.get("/api/v2/insights/weather").json()["temperatures"]
    birds = temps["birds"]
    assert len(birds) >= 8 and all(b["hours"] >= temps["min_hours"] for b in birds)
    assert [b["middle"] for b in birds] == sorted(b["middle"] for b in birds)
    assert all(b["low"] <= b["middle"] <= b["high"] for b in birds)
    # A winter visitor was heard in colder hours than a summer one: when it was here, not what it likes.
    sparrow, catbird = by_name(birds, "White-throated Sparrow"), by_name(birds, "Gray Catbird")
    assert sparrow["middle"] < temps["all_hours"]["middle"] < catbird["middle"]


def test_outages_are_not_absences(year_station):
    con = connect(year_station.db_path)
    ctx = Ctx(con, TZ, NOW, DEMO_LOCATION.latitude, DEMO_LOCATION.longitude)
    assert ctx.effort.hours("2026-09-16") == pytest.approx(19, abs=0.1)
    assert not ctx.effort.is_listening_day("2026-01-25")  # the ice storm
    assert "2026-01-25" not in ctx.listening_days
    con.close()


# -- explore and export -------------------------------------------------------------------------


def test_explore_measures(api):
    cardinal = by_name(api.get("/api/v2/species").json()["items"], "Northern Cardinal")["species_id"]
    weekly = api.get(
        "/api/v2/explore",
        params={"species": cardinal, "from": "2026-06-01", "to": "2026-09-27", "measure": "days"},
    ).json()
    shares = [p["y"] for p in weekly["series"][0]["points"] if p["y"] is not None]
    assert weekly["series"][0]["label"] == "Northern Cardinal" and all(0.7 <= s <= 1 for s in shares)
    everyone = api.get(
        "/api/v2/explore", params={"by": "month", "measure": "rate", "from": "2025-09-01"}
    ).json()
    assert everyone["series"][0]["label"] == "All birds" and len(everyone["series"][0]["points"]) == 13
    hourly = api.get("/api/v2/explore", params={"species": cardinal, "by": "hour", "measure": "rate"}).json()
    points = hourly["series"][0]["points"]
    assert len(points) == 24 and max(points, key=lambda p: p["y"] or 0)["x"] in (6, 7, 8)
    csv_text = api.get("/api/v2/explore.csv", params={"species": cardinal, "by": "month"}).text
    assert csv_text.splitlines()[0].startswith("month,Northern Cardinal")
    assert api.get("/api/v2/explore", params={"measure": "loudness"}).status_code == 422


def test_export_detections_streams_every_row(api, year_station):
    response = api.get("/api/v2/export/detections.csv", params={"from": "2026-09-27", "to": "2026-09-27"})
    lines = response.text.strip().splitlines()
    con = connect(year_station.db_path)
    expected = con.execute("SELECT count(*) FROM events WHERE local_date = '2026-09-27'").fetchone()[0]
    con.close()
    assert lines[0].startswith("date,time,common_name") and len(lines) == expected + 1
    # Of each one that doesn't count, why not; nothing of one that does.
    assert lines[0].endswith(",status,hits,seconds,not_counted_because")
    rows = [line.split(",") for line in lines[1:]]
    assert {row[-1] for row in rows if row[5] in ("confirmed", "verified")} <= {""}
    assert all(row[-1] for row in rows if row[5] not in ("confirmed", "verified"))
    assert response.headers["content-type"].startswith("text/csv")


def test_bird_details(api):
    sparrow = by_name(api.get("/api/v2/species").json()["items"], "White-throated Sparrow")["species_id"]
    body = api.get(f"/api/v2/species/{sparrow}/insights").json()
    assert body["category"] == "seasonal"
    latest = body["seasons"][-1]
    assert latest["start"] == "2026-09-28" and latest["arrival"] and latest["delta_days"] < 0
    assert body["months"]["2026"][0] > 0.5 and body["months"]["2026"][6] == 0
    assert body["window"] is None  # back only since this morning: too early to say when it sings
    cardinal = by_name(api.get("/api/v2/species").json()["items"], "Northern Cardinal")["species_id"]
    body = api.get(f"/api/v2/species/{cardinal}/insights").json()
    assert body["window"]["basis"] == "sunrise" and body["window"]["early"] < 0 < body["window"]["late"]
    assert body["confidence"]["median"] > 0.8 and body["streak"]["current"] > 30
    # Heard about as often all year: no peak to name.
    assert body["peak"] == {"available": True, "even": True, "share": body["peak"]["share"]}
    assert body["peak"]["share"] > 0.9
    # The sparrow winters here: its four best weeks fall in the cold months, and this isn't one of them
    # (it came back only this morning).
    sparrow_peak = api.get(f"/api/v2/species/{sparrow}/insights").json()["peak"]
    assert sparrow_peak["available"] and not sparrow_peak["even"] and not sparrow_peak["now"]
    assert sparrow_peak["from"][:2] in ("11", "12", "01", "02", "03") and sparrow_peak["share"] > 0.8
    assert sparrow_peak["share"] - sparrow_peak["year_share"] >= 0.15
    assert api.get("/api/v2/species/999999/insights").status_code == 404


# -- robustness ------------------------------------------------------------------------------------


def test_a_brand_new_station_has_insights_without_errors(tmp_path):
    data = DataDir(tmp_path / "new")
    con = connect(data.db_path)
    migrate(con)
    con.close()
    client = signed_in(create_app(data, clock=lambda: NOW), data)
    body = client.get("/api/v2/insights").json()
    assert body["highlights"] == [] and len(body["tiles"]) == 6 and body["first_listening_date"] is None
    for topic in ("migration", "rhythm", "weather", "records", "trends", "station"):
        assert client.get(f"/api/v2/insights/{topic}").status_code == 200
    assert client.get("/api/v2/explore").json()["series"][0]["points"] == []


def test_imported_history_estimates_listening_time(year_station, tmp_path):
    copy = _copy(year_station, tmp_path, "imported")
    con = connect(copy.db_path)
    con.execute("DELETE FROM listening_hourly")  # an imported BirdNET-Pi station has no listening record
    con.close()
    client = signed_in(create_app(copy, clock=lambda: NOW), copy)
    body = client.get("/api/v2/insights").json()
    assert body["effort"]["estimated_days"] > 390 and body["highlights"]
    station = client.get("/api/v2/insights/station").json()
    assert station["listening"]["gaps"] == [] and station["listening"]["measured_since"] is None
    # an estimate isn't a measurement: no "listening 100% of the time"
    assert station["listening"]["share"] is None and "estimated" in station["teaser"]


def _copy(year_station, tmp_path, name):
    """A copy of the year station to change. Its stored Insights stay behind: they'd be out of date."""
    copy = DataDir(tmp_path / name)
    copy.root.mkdir()
    source = connect(year_station.db_path)
    target = connect(copy.db_path)
    source.backup(target)  # the whole database, including anything still in its write-ahead log
    source.close()
    target.execute("DELETE FROM insights_snapshots")
    target.close()
    shutil.copy(year_station.settings_path, copy.settings_path)
    return copy


def _add(con, sci, day, time, *, status="confirmed", seconds=3, conf=0.9):
    repo = Repository(con)
    sid = con.execute("SELECT id FROM species WHERE sci_name = ?", (sci,)).fetchone()[0]
    source, model = con.execute("SELECT source_id, model_id FROM events LIMIT 1").fetchone()
    ms = local_to_utc_ms(day, time, TZ)
    return repo.insert_event(
        species_id=sid,
        source_id=source,
        model_id=model,
        start_ms=ms,
        end_ms=ms + seconds * 1000,
        stamp=local_stamp(ms, TZ),
        max_conf=conf,
        mean_conf=conf,
        hits=1,
        status=status,
    )


def test_a_new_bird_is_told_of_once_and_says_who_confirmed_it(year_station, tmp_path):
    copy = _copy(year_station, tmp_path, "new")
    body = signed_in(create_app(copy, clock=lambda: NOW), copy).get("/api/v2/insights/records").json()
    [card] = [f for f in body["findings"] if f["id"] == "records.new"]
    assert card["title"] == "Evening Grosbeak is new here" and card["strength"] == "early"
    assert "already counts" in card["body"] and "18 birds on your list" in card["body"]
    # Its owner's yes makes it sure, and only that.
    con = connect(copy.db_path)
    grosbeak = con.execute("SELECT id FROM species WHERE sci_name = 'Coccothraustes vespertinus'").fetchone()[
        0
    ]
    con.execute(
        "INSERT INTO species_verdicts (species_id, verdict, updated_utc_ms) VALUES (?, 'here', ?)",
        (grosbeak, NOW),
    )
    con.commit()
    con.close()
    from wrennie.insights.records import records

    sure = records(Ctx(connect(copy.db_path), TZ, NOW))
    [card] = [f for f in sure["findings"] if f["id"] == "records.new"]
    assert card["strength"] == "clear" and card["body"].startswith("You’ve confirmed it by ear.")
    assert card["birds"][0]["confirmed"] is True


def test_passing_calls_before_dawn_are_not_song(year_station, tmp_path):
    """A migrant's single call as it flies over before dawn doesn't make it the first singer."""
    copy = _copy(year_station, tmp_path, "passing")
    con = connect(copy.db_path)
    ctx = Ctx(con, TZ, NOW, DEMO_LOCATION.latitude, DEMO_LOCATION.longitude)
    for k in range(1, 25):
        day = ctx.today - dt.timedelta(days=k)
        call = ctx.sunrise_ms(day) - 95 * 60_000  # one short call, then nothing for over an hour
        stamp = dt.datetime.fromtimestamp(call / 1000, TZ)
        _add(con, "Cardinalis cardinalis", day.isoformat(), stamp.strftime("%H:%M:%S"))
    con.close()
    body = signed_in(create_app(copy, clock=lambda: NOW), copy).get("/api/v2/insights/rhythm").json()
    assert body["dawn"][0]["common_name"] == "American Robin"
    assert -40 <= by_name(body["dawn"], "Northern Cardinal")["median"] <= -10


def test_the_species_estimate_waits_until_it_is_stable(tmp_path):
    from wrennie.insights.records import records

    data = DataDir(tmp_path / "thin")
    data.root.mkdir()
    con = connect(data.db_path)
    migrate(con)
    repo = Repository(con)
    source = repo.ensure_source("mic", "alsa", {})
    model = repo.ensure_model(ModelInfo("fake", "1", 48000, 3.0))
    start = dt.date(2026, 6, 1)
    for i in range(12):  # twelve birds heard once, one twice, five every week: too few "twice" birds
        sid = repo.ensure_species(f"Avis once{i}")
        ms = local_to_utc_ms((start + dt.timedelta(days=i)).isoformat(), "07:00:00", TZ)
        repo.insert_event(
            species_id=sid,
            source_id=source,
            model_id=model,
            start_ms=ms,
            end_ms=ms + 3000,
            stamp=local_stamp(ms, TZ),
            max_conf=0.9,
            mean_conf=0.9,
            hits=2,
        )
    ctx = Ctx(con, TZ, NOW, DEMO_LOCATION.latitude, DEMO_LOCATION.longitude)
    assert records(ctx)["yard_list"]["estimate"] is None
    con.close()


def test_beta_ranges_match_the_textbook():
    from wrennie.insights.stats import beta_cdf, beta_range, pooled_strength

    assert beta_range(1, 1) == pytest.approx((0.05, 0.95), abs=1e-9)
    x = 0.3  # Beta(2, 5) by its closed form: 1 - (1-x)^6 - 6x(1-x)^5
    assert beta_cdf(x, 2, 5) == pytest.approx(1 - (1 - x) ** 6 - 6 * x * (1 - x) ** 5, abs=1e-12)
    lo, hi = beta_range(10, 2)  # Beta(10, 2): 11x^10(1-x) + x^11
    for q, p in ((lo, 0.05), (hi, 0.95)):
        assert 11 * q**10 * (1 - q) + q**11 == pytest.approx(p, abs=1e-9)
    assert pooled_strength([(9, 10), (9, 10), (9, 10)]) == 50  # birds alike: a strong pull together
    assert pooled_strength([(10, 10), (0, 10), (5, 10)]) == 2  # birds far apart: a light one
    assert pooled_strength([(1, 2)]) == 10  # too few birds to tell


def test_station_accuracy_estimates_allow_for_chance(api):
    body = api.get("/api/v2/insights/station").json()["reviews"]
    many = [r for r in body["by_species"] if r["yes"] + r["no"] >= body["estimate_min"]]
    few = [r for r in body["by_species"] if r["yes"] + r["no"] < body["estimate_min"]]
    assert many and few and all(r["estimate"] is None for r in few)
    for r in many:
        assert r["estimate_low"] <= r["estimate"] <= r["estimate_high"]
        assert r["estimate"] < 1  # even a perfect record leaves room for doubt
        # Drawn from the bird's own share toward the station's.
        assert (
            min(r["rate"], body["rate"]) <= r["estimate"] + 0.01
            and r["estimate"] <= max(r["rate"], body["rate"]) + 0.01
        )
    bands = body["by_confidence"]
    assert bands and [b["from"] for b in bands] == sorted(b["from"] for b in bands)
    assert all(b["low"] <= b["rate"] <= b["high"] for b in bands)


def test_a_weather_finding_is_named_for_the_weather_it_is_about():
    """A title once said "Rain quiets the yard" over a sentence about snowy hours: the factor's
    name was used whatever its clearest condition was."""
    from wrennie.insights import weather

    def result(key: str, title: str, *bins: tuple[str, str, float, str]) -> dict:
        return {
            "factors": [
                {
                    "key": key,
                    "title": title,
                    "bins": [
                        {
                            "key": k,
                            "label": label,
                            "hours": 40,
                            "days": 12,
                            "change": change,
                            "verdict": verdict,
                        }
                        for k, label, change, verdict in bins
                    ],
                }
            ]
        }

    def said(*args) -> tuple[str, str]:
        (found,) = weather._findings(result(*args))
        return found["title"], found["body"]

    sky = ("rain", "Rain and snow")
    title, body = said(*sky, ("rain", "Rain", -0.2, "not_enough"), ("snow", "Snow", -0.7, "quieter"))
    assert title == "Snow quiets the yard" and body.startswith("In snowy hours, the yard was 70% quieter")
    assert "microphone" not in body  # snow falls quietly: only rain and wind are also harder to hear through
    title, body = said(*sky, ("rain", "Rain", -0.6, "quieter"), ("snow", "Snow", -0.3, "quieter"))
    assert title == "Rain quiets the yard" and body.startswith("In rainy hours") and "microphone" in body
    title, body = said(*sky, ("clear", "Clear", 0.12, "busier"), ("rain", "Rain", -0.1, "no_difference"))
    assert title == "Clear skies bring more song" and body.startswith(
        "In clear hours, the yard was 12% busier"
    )
    # Calm hours being busier is not "birds sing through the wind".
    title, body = said("wind", "Wind", ("calm", "Calm", 0.2, "busier"))
    assert title == "Calm hours bring more song" and body.startswith("In calm hours")
    assert said("wind", "Wind", ("windy", "Windy", 0.2, "busier"))[0] == "Birds sing through the wind"
    # A cold snap that brings more song is not a warm spell.
    temp = ("temperature", "Warmer or colder than usual")
    title, body = said(*temp, ("much_colder", "Much colder than usual", 0.25, "busier"))
    assert title == "Cold snaps bring more song" and "much colder than usual" in body
    # Ordinary warmth is what the others are measured against: on its own it is no finding.
    assert weather._findings(result(*temp, ("usual", "About usual", 0.08, "busier"))) == []
    # Every condition the charts can show has a name each way, and each names its own weather.
    keys = ["clear", "cloudy", "fog", "rain", "snow"] + [
        k for k, *_ in weather.WIND_BANDS + weather.TEMP_BANDS
    ]
    for key in keys:
        if key == "usual":
            continue
        for verdict in ("quieter", "busier"):
            assert (key, verdict) in weather.TITLES, (key, verdict)
    for (key, _verdict), words in weather.TITLES.items():
        about = {"rain": "rain", "snow": "snow", "fog": "fog", "cloudy": "cloud", "clear": "clear"}.get(key)
        if about:
            assert about in words.lower(), (key, words)
