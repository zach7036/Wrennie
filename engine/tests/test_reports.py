"""Reports (a week, a month or a year set against the one before), the weekly alert written from
them, and the Year page's birds that stood out."""

from __future__ import annotations

import datetime as dt

import pytest

from tests.conftest import signed_in
from tests.test_notify import NOW, TODAY, TZ, Station, at, day
from wrennie.api import create_app
from wrennie.insights import reports, trends, year
from wrennie.insights.bird import peak
from wrennie.insights.context import Ctx
from wrennie.notify import compose

CARDINAL = ("Cardinalis cardinalis", "Northern Cardinal")
JAY = ("Cyanocitta cristata", "Blue Jay")
WREN = ("Thryothorus ludovicianus", "Carolina Wren")
CHICKADEE = ("Poecile atricapillus", "Black-capped Chickadee")
WARBLER = ("Setophaga petechia", "Yellow Warbler")
ROBIN = ("Turdus migratorius", "American Robin")
OWL = ("Strix varia", "Barred Owl")
FINCH = ("Haemorhous mexicanus", "House Finch")


@pytest.fixture
def yard(tmp_path) -> Station:
    """Two months at a station. Today is Monday, September 28; the week just finished ran from
    Monday the 21st (seven days ago) to Sunday the 27th (yesterday)."""
    s = Station(tmp_path)
    for d in range(-60, 1):  # a cardinal every morning, today too
        s.heard(*CARDINAL, at(day(d), "07:00"))
    for d in (-7, -5, -3):  # the jay on three days of the week just finished...
        s.heard(*JAY, at(day(d), "07:20"))
    for d in range(-14, -8):  # ...and six of the week before
        s.heard(*JAY, at(day(d), "07:20"))
        s.heard(*CHICKADEE, at(day(d), "07:40"))
    for d in range(-14, -7):  # the wren every day of the week before, then not at all
        s.heard(*WREN, at(day(d), "07:30"))
    s.heard(*WARBLER, at(day(-3), "08:10"))  # new on Friday
    s.heard(*ROBIN, at(day(-70), "07:05"))
    s.heard(*ROBIN, at(day(-2), "07:05"))  # back after 68 days away
    for d in (-10, -9, -8):  # an owl in the small hours of three nights
        s.heard(*OWL, at(day(d), "02:00"))
    s.heard(*FINCH, at("2025-12-20", "08:00"))  # something heard the year before
    return s


def ctx_at(s: Station, now_ms: int = NOW) -> Ctx:
    loc = s.data.load().location
    return Ctx(s.con, TZ, now_ms, loc.latitude, loc.longitude)


def names(birds: list[dict]) -> list[str]:
    return [b["common_name"] for b in birds]


def listens(s: Station, d: int) -> None:
    s.con.executemany(
        "INSERT OR REPLACE INTO listening_hourly (local_date, local_hour, source_id, seconds) VALUES (?, ?, ?, 3600)",
        [(day(d), hour, s.source) for hour in range(24)],
    )


def test_what_a_period_is():
    wednesday = dt.date(2026, 9, 23)
    assert reports.bounds("week", wednesday) == (
        dt.date(2026, 9, 21),
        dt.date(2026, 9, 27),
    )  # Monday to Sunday
    assert reports.bounds("month", wednesday) == (dt.date(2026, 9, 1), dt.date(2026, 9, 30))
    assert reports.bounds("month", dt.date(2024, 2, 10))[1] == dt.date(2024, 2, 29)
    assert reports.bounds("year", wednesday) == (dt.date(2026, 1, 1), dt.date(2026, 12, 31))
    assert reports.before("week", dt.date(2026, 9, 21)) == (dt.date(2026, 9, 14), dt.date(2026, 9, 20))
    assert reports.before("month", dt.date(2026, 1, 1)) == (dt.date(2025, 12, 1), dt.date(2025, 12, 31))
    with pytest.raises(ValueError):
        reports.bounds("decade", wednesday)


def test_a_finished_week_against_the_one_before(yard):
    r = reports.report(ctx_at(yard), "week", dt.date(2026, 9, 24))
    assert (r["first"], r["last"], r["through"], r["complete"]) == (
        "2026-09-21",
        "2026-09-27",
        "2026-09-27",
        True,
    )
    assert r["previous"] == "2026-09-14" and r["next"] == "2026-09-28"  # this week has begun
    now, was = r["now"], r["before"]
    assert (now["species"], now["listening_days"], now["days"]) == (4, 7, 7)
    assert (was["species"], was["first"], was["last"]) == (5, "2026-09-14", "2026-09-20")
    assert now["detections"] == 7 + 3 + 1 + 1 and now["per_day"] == round(12 / 7, 1)

    # Ranked by the days a bird was heard on; then what is new, back, heard every day, and missed.
    assert names(r["birds"]) == ["Northern Cardinal", "Blue Jay", "American Robin", "Yellow Warbler"]
    jay = r["birds"][1]
    assert (jay["days"], jay["days_before"], jay["new"]) == (3, 6, False)
    assert names(r["new"]) == ["Yellow Warbler"] and r["new"][0]["date"] == day(-3)
    assert names(r["back"]) == ["American Robin"] and r["back"][0]["days_away"] == 68
    assert names(r["every_day"]) == ["Northern Cardinal"]
    assert names(r["missing"]) == ["Carolina Wren", "Black-capped Chickadee"]  # the owl was no regular
    assert r["busiest_day"] == {"date": day(-3), "species": 3, "detections": 3}
    assert r["peak_hour"] == {"hour": 7, "share": round(11 / 12, 2)}
    assert [d["species"] for d in r["days"]] == [2, 1, 2, 1, 3, 2, 1] and all(
        d["listening"] for d in r["days"]
    )


def test_a_week_under_way_is_set_against_the_same_stretch(yard):
    r = reports.report(ctx_at(yard), "week", dt.date.fromisoformat(TODAY))
    assert (r["first"], r["through"], r["complete"], r["next"]) == ("2026-09-28", TODAY, False, None)
    # A Monday morning says nothing of the week yet: there is no day of it to compare, or to average.
    assert r["before"] is None and r["over"] is None
    assert (r["now"]["species"], r["now"]["detections"], r["now"]["per_day"]) == (1, 1, None)
    # The week keeps its seven days: the one so far, and six still to come.
    assert [(d["species"], d["to_come"]) for d in r["days"]] == [(1, False)] + [(None, True)] * 6
    assert r["missing"] == []  # one day is too little to call anyone missing
    # A day still to come is reported as the period that has begun.
    assert reports.report(ctx_at(yard), "week", dt.date(2027, 1, 1))["first"] == "2026-09-28"


def test_a_week_is_compared_without_the_day_under_way(yard):
    """The birds of a whole morning against those of an hour would always look like a fall."""
    s = yard

    def on(date: str, clock: str) -> dict:
        return reports.report(ctx_at(s, at(date, clock)), "week", dt.date.fromisoformat(date))

    # Thursday the 24th, early: Monday to Wednesday against the same days last week.
    r = on(day(-4), "05:00")
    assert r["through"] == day(-4) and r["over"]["last"] == day(-5)
    assert (r["before"]["first"], r["before"]["last"]) == ("2026-09-14", "2026-09-16")
    assert (r["over"]["listening_days"], r["before"]["listening_days"]) == (3, 3)
    assert r["now"]["per_day"] == r["over"]["per_day"] == round(5 / 3, 1)
    assert names(r["every_day"]) == ["Northern Cardinal"]  # (which hasn't sung yet this morning)
    jay = next(b for b in r["birds"] if b["common_name"] == "Blue Jay")
    assert (jay["days_over"], jay["days_before"]) == (2, 3)
    # From the evening on, the day is as good as over; and two days of a week are too few to compare.
    assert on(day(-4), "20:30")["over"]["last"] == day(-4)
    assert on(day(-5), "12:00")["before"] is None


def test_weeks_the_station_didnt_listen_alike_arent_compared(tmp_path):
    """Set up on a Saturday: the first whole week has many more kinds of birds than the two days before
    it, and that says nothing of the birds."""
    s = Station(tmp_path)
    for d in range(-9, 0):
        for k, bird in enumerate((CARDINAL, JAY, WREN, CHICKADEE)):
            if k <= -d % 4 + 1:
                s.heard(*bird, at(day(d), f"07:{k}0"))
        listens(s, d)
    r = reports.report(ctx_at(s), "week", dt.date.fromisoformat(day(-1)))
    assert r["now"]["listening_days"] == 7 and r["before"] is None
    assert all(b["days_before"] is None for b in r["birds"]) and r["missing"] == []
    first = compose.weekly_report(s.con, "Oak Hill", TZ, day(-1))["body"].splitlines()[0]
    assert first == f"{r['now']['species']} kinds of birds in {r['now']['detections']} detections."
    # An outage of three days: the same. Of one day: compared.
    for off, compared in ((3, False), (1, True)):
        s = Station(tmp_path / str(off))
        for d in range(-14, 0):
            if d not in range(-5, -5 + off):
                s.heard(*CARDINAL, at(day(d), "07:00"))
                listens(s, d)
        r = reports.report(ctx_at(s), "week", dt.date.fromisoformat(day(-1)))
        assert r["now"]["listening_days"] == 7 - off and (r["before"] is not None) is compared


def test_a_month_and_a_year(yard):
    month = reports.report(ctx_at(yard), "month", dt.date(2026, 9, 10))
    assert (month["first"], month["last"], month["through"], month["complete"]) == (
        "2026-09-01",
        "2026-09-30",
        TODAY,
        False,
    )
    # (To yesterday, the last day that is over.)
    assert month["before"]["first"] == "2026-08-01" and month["before"]["last"] == "2026-08-27"
    assert month["now"]["species"] == 7 and month["before"]["species"] == 1 and len(month["days"]) == 30
    assert "Barred Owl" in names(month["new"]) and names(month["every_day"]) == ["Northern Cardinal"]

    whole = reports.report(ctx_at(yard), "year", dt.date(2026, 3, 3))
    assert whole["first"] == "2026-01-01" and whole["previous"] == "2025-01-01" and "days" not in whole
    months = {m["month"]: m for m in whole["months"]}
    assert (
        len(months) == 12 and months["2026-09"]["species"] == 7 and months["2026-09"]["listening_days"] == 28
    )
    assert (
        months["2026-03"]["species"] is None and months["2026-11"]["species"] is None
    )  # not listening; to come
    # Set against the same stretch of the year before, when nothing was listening yet (the finch
    # came that December): nothing to compare with, and it says so rather than "up from nothing".
    assert whole["before"] is None
    last_year = reports.report(ctx_at(yard), "year", dt.date(2025, 6, 1))
    assert last_year["previous"] is None and last_year["next"] == "2026-01-01" and last_year["before"] is None


def test_a_week_with_nothing_in_it(yard):
    r = reports.report(ctx_at(yard), "week", dt.date(2026, 3, 4))
    assert r["now"]["species"] == 0 and r["now"]["listening_days"] == 0 and r["now"]["per_day"] is None
    assert r["birds"] == [] and r["busiest_day"] is None and r["peak_hour"] is None and r["before"] is None
    assert [d["species"] for d in r["days"]] == [None] * 7  # the station wasn't listening: not "no birds"


def test_the_weekly_alert_is_the_report_in_a_few_lines(yard):
    s = yard
    message = compose.weekly_report(s.con, "Oak Hill", TZ, day(-1))
    assert message["title"] == "A week at Oak Hill"
    assert message["path"] == "/insights/reports?period=week&day=2026-09-21"
    assert message["body"].splitlines() == [
        "4 kinds of birds in 12 detections, 1 fewer than the week before.",
        "New this week: Yellow Warbler.",
        "Back this week: American Robin.",
        "Heard most: Northern Cardinal, Blue Jay, American Robin.",
        "Every day: the Northern Cardinal.",
        "Busiest day: Friday, with 3 kinds.",
        "Not heard this week: Carolina Wren, Black-capped Chickadee.",
    ]
    assert compose.weekly_report(s.con, "Oak Hill", TZ, "2026-03-08") is None  # a week nothing was heard in


def test_the_year_and_the_birds_that_stood_out(yard):
    s = yard
    y = year.year(ctx_at(s), 2026)
    assert y["year"] == 2026 and y["current"] and y["years"] == [2026, 2025]
    assert y["species"] == 7 and y["top"]["common_name"] == "Northern Cardinal"  # heard on the most days
    assert names(y["top_birds"])[:2] == ["Northern Cardinal", "Blue Jay"]
    assert "Yellow Warbler" in names(y["new"]) and "House Finch" not in names(y["new"])
    champions = y["champions"]
    # First to be heard on the most mornings; the owl, heard in the night, is never a morning's first.
    assert champions["dawn"]["common_name"] == "Northern Cardinal"
    # (One morning in July was the robin's: the cardinal took the other 61 of 62.)
    assert (champions["dawn"]["mornings"], champions["dawn"]["of"]) == (61, 62)
    assert champions["night"] == {**champions["night"], "common_name": "Barred Owl", "nights": 3}
    # Rare here and heard this year: the clearest of them, said to be unchecked...
    rarest = champions["rarest"]
    assert rarest["common_name"] == "Yellow Warbler" and rarest["days_ever"] == 1 and not rarest["confirmed"]
    # ...unless somebody confirmed one in Review: that one comes first.
    s.heard(*ROBIN, at(day(-2), "07:45"), status="verified")
    confirmed = year.year(ctx_at(s), 2026)["champions"]["rarest"]
    assert (
        confirmed["common_name"] == "American Robin"
        and confirmed["confirmed"]
        and confirmed["days_ever"] == 2
    )

    september = next(m for m in y["months"] if m["month"] == "2026-09")
    assert september["species"] == 7 and september["top"]["common_name"] == "Northern Cardinal"
    assert september["new_species"] == 5 and len(y["months"]) == 9  # the year as far as it has got
    before = year.year(ctx_at(s), 2025)
    assert before["species"] == 1 and not before["current"] and before["champions"]["dawn"] is None
    assert year.year(ctx_at(s), 2024) is None


def test_a_busy_day_a_quiet_day_and_a_day_off(tmp_path):
    s = Station(tmp_path)
    usual, busy, quiet, silent, off = 30, 60, 10, 0, None
    heard = {-12: busy, -8: quiet, -5: silent, -3: off}
    for d in range(-40, 0):
        count = heard.get(d, usual)
        for k in range(count or 0):
            s.heard(*CARDINAL, at(day(d), "07:00") + k * 60_000)
        if count is not None:  # the station listened all that day (on the day off it didn't)
            s.con.executemany(
                "INSERT INTO listening_hourly (local_date, local_hour, source_id, seconds) VALUES (?, ?, ?, 3600)",
                [(day(d), hour, s.source) for hour in range(24)],
            )
    found = trends.unusual_days(ctx_at(s))
    assert [(d["date"], d["detections"], d["usual"]) for d in found["busy"]] == [(day(-12), 60, 30)]
    # A day the station listened through and heard little or nothing is quiet; a day off is not.
    assert [(d["date"], d["detections"]) for d in found["quiet"]] == [(day(-5), 0), (day(-8), 10)]
    assert (found["busy_days"], found["quiet_days"]) == (1, 2)

    # A station too young to know its year names no peak weeks (now would always be the peak).
    cardinal = s.repo.ensure_species(*CARDINAL)
    assert peak(ctx_at(s), cardinal) == {"available": False, "weeks": 5, "needed": 40}


def test_reports_and_the_year_in_the_app(yard):
    s = yard
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    viewer = signed_in(app, s.data, "viewer")
    # Without a day: the week yesterday was in, so a Monday morning shows the week just finished.
    week = viewer.get("/api/v2/insights/reports").json()
    assert week["period"] == "week" and week["first"] == "2026-09-21" and week["complete"]
    assert viewer.get("/api/v2/insights/reports?period=month&day=2026-08-15").json()["first"] == "2026-08-01"
    assert viewer.get("/api/v2/insights/reports?period=year").json()["first"] == "2026-01-01"
    assert viewer.get("/api/v2/insights/reports?period=decade").status_code == 422
    assert viewer.get("/api/v2/insights/reports?day=yesterday").status_code == 422
    # The sentences in it are written the reader's way like everything else.
    assert viewer.get("/api/v2/insights/year").json()["champions"]["night"]["common_name"] == "Barred Owl"
    assert viewer.get("/api/v2/insights/year?year=2025").json()["species"] == 1
    assert viewer.get("/api/v2/insights/year?year=2024").json() == {
        "year": 2024,
        "empty": True,
        "years": [2026, 2025],
    }
    assert viewer.get("/api/v2/insights/year?year=1999").status_code == 422
    # The topics beside them still answer.
    assert viewer.get("/api/v2/insights/trends").json()["topic"] == "trends"
