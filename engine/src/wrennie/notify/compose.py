"""Alerts in words: one bird, a few at once, the day's summary and the week's report.

Times and counts are written as tokens (``wrennie.fmt``) and filled in with the station's own choices
when the alert is sent, so they read as the station's people read them.

Each place alerts go can have its own wording: a title and a message for one bird, and for several
birds at once a title and a line for each. They are plain text with ``{placeholders}`` (see
``PLACEHOLDERS``); anything left empty is written Wrennie's own way.
"""

from __future__ import annotations

import datetime as dt
import re
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from urllib.parse import quote
from zoneinfo import ZoneInfo

from .. import fmt
from ..settings import Counting
from ..timeutil import from_utc_ms, local_to_utc_ms

# What a message can say, and how the app explains each (in this order).
PLACEHOLDERS: tuple[tuple[str, str], ...] = (
    ("bird", "The bird’s name"),
    ("scientific", "Its scientific name"),
    ("reason", "Why you’re getting this alert, like “new here” or “back after 12 days”"),
    ("headline", "Both together, like “Fox Sparrow is new here”"),
    ("time", "When it was heard, in the station’s time"),
    ("date", "The date, like 2026-10-01"),
    ("week", "The week of the year"),
    ("confidence", "BirdNET’s score from 0 to 1, like 0.93"),
    ("confidence_percent", "The score out of 100, like 93"),
    ("station", "The station’s name"),
    (
        "link",
        "A link to the detection’s page, where you can play the recording (needs the station’s web address)",
    ),
    ("listen_link", "The same link in Markdown, like [Listen](…), for apps that support it"),
    ("photo", "A photo of the bird from Wikimedia Commons, if there is one"),
    ("latitude", "The station’s latitude, to about a kilometer"),
    ("longitude", "The station’s longitude, to about a kilometer"),
    ("min_confidence", "The minimum score a bird needs to count"),
    ("sensitivity", "BirdNET’s sensitivity, as BirdNET-Pi wrote it"),
    ("overlap", "How much each three-second check overlaps the next, in seconds"),
    ("count", "How many birds the message includes"),
)
NAMES = frozenset(name for name, _ in PLACEHOLDERS)
# What BirdNET-Pi called them in its title and body.txt (longest first, so $confidencepct isn't
# read as $confidence).
BIRDNET_PI = (
    ("$confidencepct", "{confidence_percent}"),
    ("$confidence", "{confidence}"),
    ("$friendlyurl", "{listen_link}"),
    ("$flickrimage", "{photo}"),
    ("$listenurl", "{link}"),
    ("$longitude", "{longitude}"),
    ("$latitude", "{latitude}"),
    ("$sciname", "{scientific}"),
    ("$comname", "{bird}"),
    ("$overlap", "{overlap}"),
    ("$reason", "{reason}"),
    ("$cutoff", "{min_confidence}"),
    ("$image", "{photo}"),
    ("$date", "{date}"),
    ("$time", "{time}"),
    ("$week", "{week}"),
    ("$sens", "{sensitivity}"),
)
_PLACE = re.compile(r"\{([a-z_]+)\}")
TEMPLATE_FIELDS = ("title", "body", "many_title", "many_line")
TEMPLATE_MAX = {"title": 200, "body": 2000, "many_title": 200, "many_line": 500}


@dataclass(frozen=True)
class Context:
    """What a message can say about the station it comes from."""

    station: str
    tz: ZoneInfo
    web_address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    min_conf: float = 0.7
    slope: float = 1.0
    hop_seconds: float = 1.5
    window_seconds: float = 3.0
    # The address of a bird's picture (by species id), when it has one.
    photo: Callable[[int], str | None] | None = None

    def link(self, path: str) -> str:
        """``path`` as an address someone can open, when the station knows its own."""
        return f"{self.web_address}{path}" if self.web_address else ""


def from_birdnet_pi(template: str) -> str:
    """A BirdNET-Pi title or body.txt, with its ``$variables`` as Wrennie's placeholders."""
    for old, new in BIRDNET_PI:
        template = template.replace(old, new)
    return template


def unknown(template: str) -> list[str]:
    """Placeholders in ``template`` that Wrennie doesn't know (they would be sent as written)."""
    return sorted({m.group(1) for m in _PLACE.finditer(template or "")} - NAMES)


def render(template: str, values: Mapping[str, object]) -> str:
    """``template`` with each ``{placeholder}`` it knows filled in; anything else is left as written
    (so braces in someone's own text, or a mistyped name, do no harm)."""
    return _PLACE.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), template)


def _time(ms: int, tz: ZoneInfo) -> str:
    return fmt.at_ms(ms, tz)


def _sure(conf: float) -> str:
    return "almost certainly" if conf >= 0.9 else "very likely" if conf >= 0.75 else "likely"


def headline(item: dict) -> str:
    name = item["common_name"]
    kind = item["kind"]
    if kind == "first_ever":
        return f"{name} is new here"
    if kind == "back":
        return f"{name} is back after {item['days_away']} days"
    if kind == "rare":
        return f"A rare visitor: {name}"
    if kind == "unusual_here":
        return f"Unusual here this week: {name}"
    if kind == "possible":
        return f"Possibly a new bird, {name}: listen and say"
    if kind == "first_of_day":
        return f"{name}, first of the day"
    return name


def reason(item: dict) -> str:
    """Why someone is hearing about it, in a few words."""
    kind = item["kind"]
    return {
        "first_ever": "new here",
        "back": f"back after {item.get('days_away')} days",
        "rare": "rare here",
        "unusual_here": "unusual for your area this week",
        "possible": "it would be new here. Listen to confirm",
        "first_of_day": "first of the day",
    }.get(kind, "heard again")


def values(item: dict, ctx: Context) -> dict[str, str]:
    """Everything a message can say about one bird."""
    when = from_utc_ms(item["utc_ms"], ctx.tz)
    link = ctx.link(f"/detections/{item['event_id']}")
    photo = ctx.photo(item["species_id"]) if ctx.photo and item.get("species_id") is not None else None
    return {
        "bird": item["common_name"],
        "scientific": item.get("sci_name", ""),
        "reason": reason(item),
        "headline": headline(item),
        "time": _time(item["utc_ms"], ctx.tz),
        "date": when.date().isoformat(),
        "week": str(when.isocalendar().week),
        "confidence": f"{item['max_conf']:.2f}",
        "confidence_percent": str(round(item["max_conf"] * 100)),
        "station": ctx.station,
        "link": link,
        "listen_link": f"[Listen]({link})" if link else "",
        "photo": photo or "",
        "latitude": f"{ctx.latitude:.2f}" if ctx.latitude is not None else "",
        "longitude": f"{ctx.longitude:.2f}" if ctx.longitude is not None else "",
        "min_confidence": f"{ctx.min_conf:.2f}",
        # BirdNET-Pi's "sensitivity" is the slope turned round: 1.0 is the same in both.
        "sensitivity": f"{2.0 - ctx.slope:.2f}",
        "overlap": f"{max(0.0, ctx.window_seconds - ctx.hop_seconds):.1f}",
        "count": "1",
    }


def news_message(
    items: list[dict],
    station: str,
    tz: ZoneInfo,
    *,
    context: Context | None = None,
    templates: Mapping[str, str] | None = None,
) -> dict:
    """One message for one or more birds (a burst at dawn becomes one alert, not ten), in the
    target's own words where it has any (``templates``: title, body, many_title, many_line)."""
    ctx = context or Context(station, tz)
    templates = {k: v for k, v in (templates or {}).items() if isinstance(v, str) and v.strip()}
    items = sorted(items, key=lambda i: i["utc_ms"])
    if len(items) == 1:
        item = items[0]
        say = values(item, ctx)
        title = render(templates["title"], say) if "title" in templates else headline(item)
        if "body" in templates:
            body = render(templates["body"], say)
        elif item["kind"] == "possible":
            body = (
                f"BirdNET named it at {ctx.station} at {say['time']} ({say['confidence']}). It’s less usual here at this time of year, so it won’t count until you listen and "
                "confirm it."
            )
        else:
            body = (
                f"Heard at {ctx.station} at {say['time']}: {_sure(item['max_conf'])} ({say['confidence']})."
            )
        path = f"/detections/{item['event_id']}"  # its own page, with the recording to hear
    else:
        unusual = [i for i in items if i["kind"] in ("first_ever", "back", "rare", "unusual_here")]
        lead = unusual[0] if unusual else items[0]
        say = {**values(lead, ctx), "count": str(len(items)), "link": ctx.link("/")}
        say["listen_link"] = f"[Open {ctx.station}]({say['link']})" if say["link"] else ""
        if "many_title" in templates:
            title = render(templates["many_title"], say)
        elif unusual:
            title = f"{headline(unusual[0])}, and {len(items) - 1} more"
        else:
            title = f"{len(items)} birds at {ctx.station}"
        line = templates.get("many_line", "• {headline} · {time}")
        body = "\n".join(render(line, {**values(i, ctx), "count": str(len(items))}) for i in items)
        path = "/"
    out = {"title": title, "body": body, "path": path, "items": items}
    if ctx.web_address:
        out["url"] = ctx.link(path)
    if len(items) == 1 and ctx.photo and (photo := ctx.photo(items[0]["species_id"])):
        out["photo_url"] = photo
    return out


def sample_item(con: sqlite3.Connection | None = None) -> dict:
    """A bird to show a message's wording with: the station's latest counted detection, or a
    stand-in when it has none yet."""
    row = None
    if con is not None:
        row = con.execute(
            "SELECT e.id, e.species_id, e.start_utc_ms, e.local_date, e.max_conf, s.sci_name, s.common_name "
            "FROM events e CROSS JOIN species s ON s.id = e.species_id "
            "WHERE e.status IN ('confirmed', 'verified') ORDER BY e.start_utc_ms DESC LIMIT 1"
        ).fetchone()
    if row is None:
        now = dt.datetime.now(dt.UTC).replace(hour=11, minute=12, second=0, microsecond=0)
        return {
            "kind": "first_ever",
            "event_id": 1,
            "species_id": None,
            "sci_name": "Passerella iliaca",
            "common_name": "Fox Sparrow",
            "utc_ms": int(now.timestamp() * 1000),
            "local_date": now.date().isoformat(),
            "max_conf": 0.93,
            "days_away": None,
            "first_today": True,
        }
    return {
        "kind": "first_ever",
        "event_id": row["id"],
        "species_id": row["species_id"],
        "sci_name": row["sci_name"],
        "common_name": row["common_name"],
        "utc_ms": row["start_utc_ms"],
        "local_date": row["local_date"],
        "max_conf": round(row["max_conf"], 4),
        "days_away": None,
        "first_today": True,
    }


def sample_others(sample: dict) -> list[dict]:
    """Two more birds a few minutes after ``sample``, to show how several read together."""
    return [
        {
            **sample,
            "kind": kind,
            "common_name": name,
            "sci_name": sci,
            "species_id": None,
            "utc_ms": sample["utc_ms"] + minutes * 60_000,
            "days_away": days_away,
        }
        for kind, name, sci, minutes, days_away in (
            ("first_of_day", "Carolina Wren", "Thryothorus ludovicianus", 2, None),
            ("back", "Gray Catbird", "Dumetella carolinensis", 5, 21),
        )
    ]


def photo_address(con: sqlite3.Connection) -> Callable[[int], str | None]:
    """A bird's picture as an address anyone can open: its file on Wikimedia Commons, at a
    sensible width. None for a bird without a photo."""

    def address(species_id: int) -> str | None:
        row = con.execute(
            "SELECT title FROM photos WHERE species_id = ? AND status = 'ok'", (species_id,)
        ).fetchone()
        if row is None or not row[0]:
            return None
        name = row[0].removeprefix("File:")
        return f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(name)}?width=640"

    return address


def daily_summary(
    con: sqlite3.Connection,
    station: str,
    tz: ZoneInfo,
    date: str,
    *,
    counting: Counting | None = None,
    place: tuple[float | None, float | None] = (None, None),
) -> dict | None:
    """The day in a few lines; None on a day without birds. ``place`` is the station's latitude and
    longitude, for where the night ends: the first song is the front page's own."""
    from ..store.queries import first_song_on  # (here: the store reads the news from this package)

    rows = con.execute(
        "SELECT d.species_id, s.common_name, d.events, d.first_utc_ms FROM daily_species d "
        "JOIN species s ON s.id = d.species_id WHERE d.local_date = ? ORDER BY d.events DESC",
        (date,),
    ).fetchall()
    if not rows:
        return None
    visits = sum(r[2] for r in rows)
    first = min(rows, key=lambda r: r[3])
    song = first_song_on(con, date, tz, counting=counting, latitude=place[0], longitude=place[1])
    new = [
        r[1]
        for r in rows
        if con.execute(
            "SELECT 1 FROM daily_species WHERE species_id = ? AND local_date < ? LIMIT 1", (r[0], date)
        ).fetchone()
        is None
    ]
    lines = [
        f"{len(rows)} kinds of birds in {fmt.count(visits)} detections.",
        # (A day with only the night's voices has no first song: it says who was heard first.)
        f"First song: {song['common_name']} at {_time(song['utc_ms'], tz)}."
        if song
        else f"First heard: {first[1]} at {_time(first[3], tz)}.",
        f"Heard most: {', '.join(r[1] for r in rows[:3])}.",
    ]
    if new:
        lines.insert(1, f"New here: {', '.join(new)}.")
    day = dt.date.fromisoformat(date)
    return {
        "title": f"{station} on {day:%A}",
        "body": "\n".join(lines),
        "path": f"/journal/{date}",
        "items": [],
    }


def weekly_report(
    con: sqlite3.Connection,
    station: str,
    tz: ZoneInfo,
    last_date: str,
    *,
    counting: Counting | None = None,
) -> dict | None:
    """The week (Monday to Sunday) that ``last_date`` is in, as far as that day, set against the
    week before: Insights, Reports in a few lines, with a link to the whole of it. None when
    nothing was heard."""
    from ..insights import reports
    from ..insights.context import Ctx

    end = dt.date.fromisoformat(last_date)
    ctx = Ctx(con, tz, local_to_utc_ms(last_date, "23:59:00", tz), counting=counting or Counting())
    report = reports.report(ctx, "week", end)
    now, was, over = report["now"], report["before"], report["over"]
    if not now["species"]:
        return None

    def names(birds: list[dict], most: int = 4) -> str:
        said = [b["common_name"] for b in birds[:most]]
        return ", ".join(said) + (f" and {len(birds) - most} more" if len(birds) > most else "")

    line = f"{now['species']} kinds of birds in {fmt.count(now['detections'])} detections"
    if was:
        more = over["species"] - was["species"]
        line += (
            f", {abs(more)} {'more' if more > 0 else 'fewer'} than the week before"
            if more
            else ", as many as the week before"
        )
    lines = [line + "."]
    if report["new"]:
        lines.append(f"New this week: {names(report['new'])}.")
    if report["back"]:
        lines.append(f"Back this week: {names(report['back'])}.")
    lines.append(f"Heard most: {', '.join(b['common_name'] for b in report['birds'][:3])}.")
    every_day = report["every_day"]
    if every_day:
        lines.append(
            f"Every day: {len(every_day)} birds, like the {every_day[0]['common_name']}."
            if len(every_day) > 1
            else f"Every day: the {every_day[0]['common_name']}."
        )
    busiest = report["busiest_day"]
    if busiest:
        day = dt.date.fromisoformat(busiest["date"])
        lines.append(f"Busiest day: {day:%A}, with {busiest['species']} kinds.")
    if report["missing"]:
        lines.append(f"Not heard this week: {names(report['missing'])}.")
    return {
        "title": f"A week at {station}",
        "body": "\n".join(lines),
        "path": f"/insights/reports?period=week&day={report['first']}",
        "items": [],
    }


def test_message(station: str) -> dict:
    return {
        "title": f"Hello from {station}",
        "body": "This is a test from Wrennie. Alerts about birds will arrive like this.",
        "path": "/",
        "items": [],
    }
