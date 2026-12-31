"""Getting a station ready (admins): BirdNET's files, what is still to do, and the end of setup. The
setup wizard uses these, and so does Settings. (Coming from BirdNET-Pi is in ``moving``.)"""

from __future__ import annotations

from fastapi import APIRouter, Request

from ... import switch
from ...auth import AuthStore, client_address
from ...models import install
from ...oldapp import named
from ..context import App, Db, Me

router = APIRouter(prefix="/api/v2")


def _models(ctx) -> dict:
    settings = ctx.settings
    files = install.wanted(settings)
    return {
        "model": settings.detection.model,
        "size": settings.detection.model_size if settings.detection.model == "birdnet-3.0" else None,
        "beside": ctx.beside.home is not None,
        **install.status(ctx.data.model_dir(settings), files),
        "install": ctx.models.state(),
    }


@router.get("/models")
def models(ctx: App) -> dict:
    """BirdNET's files on the station: which are here and checked, and what fetching the rest takes."""
    return _models(ctx)


@router.post("/models/install", status_code=202)
def install_models(request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Fetch (or check) BirdNET's files in the background. Progress is in ``GET /models``."""
    settings = ctx.settings
    started = ctx.models.start(ctx.data.model_dir(settings), install.wanted(settings))
    if started:
        AuthStore(con).audit(
            "models_install",
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
        )
    return _models(ctx)


CHECKLIST_KEY = "setup.checklist"
ALERTS_KEY = "setup.alerts"
# The places that hear about birds. (BirdWeather is sent every counted bird, and a monitor only hears
# that the station listens; the row for browsers stands also when none of them gets alerts.)
HEARS = "kind NOT IN ('birdweather', 'monitor') AND (kind != 'push' OR ?)"


@router.get("/setup/checklist")
def checklist(ctx: App, con: Db) -> dict:
    """What a station has set up and what it hasn't, for whoever runs it: the things it needs to
    do its job, and the ones that make it nicer. The Today page shows it until everything needed is
    done or someone puts it away."""
    from ...notify import push
    from ...runtime import model_problem

    s = ctx.settings
    counts = ctx.counts(con)
    places = [
        bool(on)
        for (on,) in con.execute(
            f"SELECT enabled FROM notify_targets WHERE {HEARS}", (push.devices(con) > 0,)
        )
    ]
    people = con.execute("SELECT count(*) FROM users WHERE disabled = 0").fetchone()[0]
    links = con.execute(
        "SELECT count(*) FROM share_links WHERE revoked_utc_ms IS NULL "
        "AND (expires_utc_ms IS NULL OR expires_utc_ms > ?)",
        (ctx.clock(),),
    ).fetchone()[0]
    finished = con.execute("SELECT 1 FROM meta WHERE key = 'setup.finished'").fetchone() is not None

    def item(key: str, title: str, text: str, done: bool, href: str, needed: bool = False) -> dict:
        return {"key": key, "title": title, "text": text, "done": bool(done), "href": href, "needed": needed}

    items = [
        item(
            "place",
            "Say where the station is",
            "Used for sunrise times, the date, the weather and leaving out birds that don’t live here.",
            s.location.is_set,
            "/station/settings/station#where-title",
            needed=True,
        ),
    ]
    if s.detection.model != "fake":
        items.append(
            item(
                "birdnet",
                "Download BirdNET",
                "The model that identifies birds. The station needs it to recognize any.",
                model_problem(s, ctx.data) is None,
                "/station/settings/advanced#files-title",
                needed=True,
            )
        )
    items += [
        item(
            "first",
            "Hear a first bird",
            "Shows that the microphone and BirdNET are working.",
            counts["events"] > 0,
            "/live",
            needed=True,
        ),
        item(
            "photos",
            "Show photos of your birds",
            "Downloaded once from Wikipedia, with credit to the photographer.",
            s.photos,
            "/station/settings/recordings#photos-title",
        ),
        item(
            "weather",
            "Keep a record of the weather",
            "Lets Insights show how rain, wind and temperature affect birdsong.",
            (s.weather and s.location.is_set) or s.home_assistant.is_set,  # (no place, nothing to ask about)
            "/station/settings/station#weather-title",
        ),
        item(
            "alerts",
            "Get alerts about birds",
            "On your phone, by email, in a chat app or wherever you like.",
            any(places),
            "/station/settings/notifications#where-title",
        ),
        item(
            "people",
            "Let others in",
            "Add an account for your family, or make a link to share.",
            people > 1 or links > 0,
            "/station/settings/people#people-title",
        ),
    ]
    if ctx.beside.home is not None:
        # Beside a BirdNET-Pi the station is on trial, and BirdNET-Pi still has the microphone: said
        # here, where whoever runs it looks first, with the way to finish the move.
        last = switch.last(ctx.data.root)
        items.insert(
            next(i for i, it in enumerate(items) if it["key"] == "first") + 1,
            item(
                "switch",
                named("Switch over from BirdNET-Pi", ctx.beside.name),
                named(
                    "BirdNET-Pi is still in charge of the microphone, and Wrennie is running alongside "
                    "it so you can try it out. When you’re ready, switch to Wrennie. You can always go "
                    "back.",
                    ctx.beside.name,
                ),
                bool(last and last.get("switched")),
                "/station/settings/advanced#taking-over",
            ),
        )
        if last and last.get("switched"):
            # A station that has moved: what came over with it is said once, as it is first opened.
            # Whoever left before reading it finds it here.
            items.insert(
                0,
                item(
                    "moved",
                    f"See what was brought over from {ctx.beside.name}",
                    "Check which history, recordings and settings were brought over, and what wasn’t.",
                    finished,
                    "/setup/moved",
                ),
            )

    def closed(key: str) -> bool:
        return con.execute("SELECT 1 FROM meta WHERE key = ?", (key,)).fetchone() is not None

    put_away, no_alerts = closed(CHECKLIST_KEY), closed(ALERTS_KEY)
    # (Whoever closed the card about alerts isn't asked again by a list with nothing else left on it.)
    left = any(not i["done"] and not (no_alerts and i["key"] == "alerts") for i in items)
    needed_left = sum(1 for i in items if i["needed"] and not i["done"])
    # A station that is still being set up, or moved, has that to finish first.
    moving = any(i["key"] in ("switch", "moved") and not i["done"] for i in items)
    return {
        "items": items,
        "done": sum(1 for i in items if i["done"]),
        "total": len(items),
        "needed_left": needed_left,
        "wizard_finished": finished,
        "put_away": put_away,
        # Shown until everything is done, or someone puts it away once what is needed is done.
        "show": left and not (put_away and needed_left == 0),
        # Alerts on a phone are easy to miss, so Today shows what one looks like, in the list's place,
        # while no alerts are set up. Once closed it doesn't come back.
        "phone_alerts": not places and push.available() and needed_left == 0 and not moving and not no_alerts,
    }


@router.post("/setup/checklist/put-away")
def put_checklist_away(ctx: App, con: Db) -> dict:
    """Stop showing the checklist on the Today page (it comes back only while something needed is undone)."""
    return _put_away(ctx, con, CHECKLIST_KEY)


@router.post("/setup/alerts/put-away")
def put_alerts_away(ctx: App, con: Db) -> dict:
    """Stop showing the card about alerts on a phone on the Today page."""
    return _put_away(ctx, con, ALERTS_KEY)


def _put_away(ctx, con, key: str) -> dict:
    con.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, str(ctx.clock())),
    )
    return {"put_away": True}


@router.post("/setup/finish")
def finish_setup(request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """The admin has been through setup: stop suggesting it."""
    now = ctx.clock()
    con.execute(
        "INSERT INTO meta (key, value) VALUES ('setup.finished', ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (str(now),),
    )
    AuthStore(con).audit(
        "setup_finished", now_ms=now, user_id=identity.user_id, address=client_address(request.scope)
    )
    return {"finished_utc_ms": now}
