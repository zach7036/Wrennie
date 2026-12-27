"""What Insights and Today say after a station has moved from BirdNET-Pi: its birds are named by
another model from then on, so a bird that model names less readily hasn't left, and a change since
last year may be the model's."""

from __future__ import annotations

import pytest

from tests.test_notify import NOW, TODAY, TZ, Station, at, day
from wrennie.insights import Ctx
from wrennie.insights.migration import migration
from wrennie.insights.trends import trends
from wrennie.store import queries as q

CARDINAL = ("Cardinalis cardinalis", "Northern Cardinal")
JAY = ("Cyanocitta cristata", "Blue Jay")
SCREECH = ("Megascops asio", "Eastern Screech-Owl")


@pytest.fixture
def station(tmp_path):
    s = Station(tmp_path)
    yield s
    s.con.close()


def heard_on(s: Station, bird, days, *, moved: int | None) -> None:
    """The bird on each of these days (0 is today), by the older model before the move."""
    for d in days:
        origin = "import" if moved is not None and d < moved else "live"
        s.heard(*bird, at(day(d), "07:00"), origin=origin)


def listens(s: Station, since: int) -> None:
    """Wrennie's own record of its listening, from its first day on."""
    s.con.executemany(
        "INSERT INTO listening_hourly (source_id, local_date, local_hour, seconds) VALUES (?, ?, ?, 3600)",
        [(s.source, day(d), hour) for d in range(since, 1) for hour in range(24 if d else 9)],
    )


def titles(findings) -> list[str]:
    return [f["title"] for f in findings]


def test_a_bird_the_new_model_hardly_names_hasnt_gone_quiet(station):
    s = station
    heard_on(s, CARDINAL, range(-200, 1), moved=-21)
    heard_on(s, SCREECH, (d for d in range(-200, -21) if d % 4), moved=-21)
    listens(s, -21)
    ctx = Ctx(s.con, TZ, NOW)
    assert ctx.moved_on == day(-21)
    found = migration(ctx)
    assert found["departed"] == [] and not any("gone" in t or "left" in t for t in titles(found["findings"]))
    # One the new model does name, and then stops naming, has gone quiet all the same.
    heard_on(s, JAY, range(-200, -9), moved=-21)
    found = migration(Ctx(s.con, TZ, NOW))
    assert [b["common_name"] for b in found["departed"]] == ["Blue Jay"]


def test_at_a_station_that_never_moved_the_owl_has_gone(station):
    s = station
    heard_on(s, CARDINAL, range(-200, 1), moved=None)
    heard_on(s, SCREECH, (d for d in range(-200, -21) if d % 4), moved=None)
    found = migration(Ctx(s.con, TZ, NOW))
    assert [b["common_name"] for b in found["departed"]] == ["Eastern Screech-Owl"]


def test_a_return_across_the_move_says_what_may_be_behind_it(station):
    s = station
    heard_on(s, CARDINAL, range(-200, 1), moved=-6)
    heard_on(s, SCREECH, [*range(-200, -150), *range(-5, 1)], moved=-6)
    listens(s, -6)
    back = next(f for f in migration(Ctx(s.con, TZ, NOW))["findings"] if "Screech-Owl is back" in f["title"])
    assert "A newer BirdNET model has named the birds here since September 22" in back["body"]
    assert "it may have been here all along" in back["body"] and back["strength"] == "early"


def test_a_change_since_last_year_may_be_the_models(station):
    s = station
    heard_on(s, CARDINAL, range(-420, 1), moved=-60)
    heard_on(s, SCREECH, [*range(-420, -330), *range(-60, 0, 6)], moved=-60)
    listens(s, -60)
    changed = next(f for f in trends(Ctx(s.con, TZ, NOW))["findings"] if "Screech-Owl" in f["title"])
    assert changed["title"] == "Eastern Screech-Owl is heard less than last year"
    assert "the new model may explain this change" in changed["body"] and changed["strength"] == "early"


def test_two_weeks_named_by_two_models_arent_set_side_by_side(station):
    s = station
    for bird in (CARDINAL, JAY, SCREECH):
        heard_on(s, bird, range(-60, -7), moved=-7)
    heard_on(s, CARDINAL, range(-7, 1), moved=-7)
    listens(s, -7)
    findings = trends(Ctx(s.con, TZ, NOW))["findings"]
    assert not any("quiet" in t.lower() or "steady" in t.lower() for t in titles(findings))
    # Nor on Today: a regular of the older model's hasn't "gone quiet" the week after.
    now = q.now_summary(s.con, TZ, at(TODAY, "10:30"))
    assert not {"missing", "quiet", "busy"} & {story["kind"] for story in now["stories"]}
