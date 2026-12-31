"""A check-up of the station: each thing it depends on, how that is doing, in plain words, and what
to do about it where there is something to do.

Every check answers with a state: "ok", "look" (worth a look, nothing is lost), "problem" (the
station isn't doing its job until this is seen to) or "off" (not in use, or nothing to go by).
Where one press can put a thing right there is a ``fix`` (see ``FIXES`` in the API); where it
takes a choice, a ``link`` to the place it is made. Times and temperatures are written as tokens
(``wrennie.fmt``), so they read the way whoever is looking has chosen.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path
from zoneinfo import ZoneInfo

from . import backup, fmt, jobs, system
from .config import SecretStore
from .notify.delivery import PAUSE_AFTER_MS
from .notify.targets import Targets
from .runtime import beside_birdnet_pi, birdnet_pi_stream, model_problem
from .settings import DataDir, Settings
from .store import queries as q
from .timeutil import from_utc_ms

FRESH_MS = 60_000  # the engine's last word is this recent while it runs
QUIET_HOURS = 36  # listening this long without one counted bird is worth a look
BACKUP_DAYS = 8  # the nightly backup has been missing for this long
LOW_MEMORY = 0.08  # less than this share of memory left for programs
# A background job is worth a look once it has failed this often in a row, and for this long. One
# failed try isn't (alerts, say, are tried again ten seconds later).
FAILED_TIMES = 2
FAILED_FOR_MS = 5 * 60_000
# What each job does, as it is said to a person. (The logs have it by its short name.)
WORK = {
    "snapshot": "working out Insights",
    "backup": "the nightly backup",
    "upkeep": "looking after the database",
    "tidy": "removing old recordings",
    "trash": "emptying Recently deleted",
    "spot_checks": "choosing spot checks",
    "sound_alikes": "looking for birds that are often mixed up",
    "likely": "checking which birds are likely here",
    "space": "watching the free space",
    "birdnet_pi": "keeping up with BirdNET-Pi",
    "summaries": "the daily and weekly reports",
    "sound_check": "the sound check",
    "notify": "sending alerts",
}
GB = 1_000_000_000
# The newest counted detection and its bird's name. The join's order is fixed (CROSS JOIN): walk the
# detections from the newest and stop at the first, whatever SQLite's statistics suggest.
LAST_BIRD = (
    "SELECT e.start_utc_ms, s.common_name FROM events e CROSS JOIN species s ON s.id = e.species_id "
    f"WHERE e.status IN {q.COUNTED} ORDER BY e.start_utc_ms DESC LIMIT 1"
)

# Beside a BirdNET-Pi with no live stream to hear: where microphones and streams are set up, and the
# press that has Wrennie listen to the microphone itself (once BirdNET-Pi no longer records).
MICROPHONE = ("use-microphone", "Use the microphone")
SOURCES = ("/station/settings/listening", "Microphones and streams")

# What the Pi says of its power and heat: as it is now, and as it was at some point since it started.
POWER_NOW = {
    "under_voltage": "its power supply is too weak",
    "frequency_capped": "its speed is being limited",
    "throttled": "it’s running slower than normal",
    "soft_temperature_limit": "it’s running hot",
}
POWER_SINCE = {
    "under_voltage": "its power supply was too weak",
    "frequency_capped": "its speed was limited",
    "throttled": "it ran slower than normal",
    "soft_temperature_limit": "it ran hot",
}


def _item(key: str, title: str, state: str, text: str, *, fix=None, link=None) -> dict:
    return {
        "key": key,
        "title": title,
        "state": state,
        "text": text,
        "fix": {"name": fix[0], "label": fix[1]} if fix else None,
        "link": {"href": link[0], "label": link[1]} if link else None,
    }


def _day(ms: int, now_ms: int, tz: ZoneInfo) -> str:
    """The day and time of a moment: "today at 6:12 AM", "yesterday at 6:12 AM", "tomorrow at
    6:12 AM", or "28 September" for anything further off."""
    then, now = from_utc_ms(ms, tz), from_utc_ms(now_ms, tz)
    days = (then.date() - now.date()).days
    word = {0: "today", -1: "yesterday", 1: "tomorrow"}.get(days)
    return f"{word} at {fmt.at_ms(ms, tz)}" if word else f"{then.day} {then.strftime('%B')}"


def _when(ms: int, now_ms: int, tz: ZoneInfo) -> str:
    """A moment as it follows a verb: "at 6:12 AM", "yesterday at 6:12 AM", "on 28 September"."""
    said = _day(ms, now_ms, tz)
    if said.startswith("today at "):
        return said.removeprefix("today ")
    return said if " at " in said else f"on {said}"


def _hours(seconds: float) -> str:
    hours = seconds / 3600
    if hours < 1:
        return f"{max(1, round(seconds / 60))} minutes"
    if hours < 48:
        return f"{round(hours)} hours" if round(hours) != 1 else "an hour"
    return f"{round(hours / 24)} days"


def engine_state(con: sqlite3.Connection, now_ms: int) -> tuple[str, dict | None]:
    """What the listening engine last said of itself, and what that makes the station: "ok",
    "paused", "waiting" (for BirdNET), "stopped", "degraded" (gone quiet) or "idle" (never ran)."""
    row = con.execute("SELECT value FROM meta WHERE key = 'engine.status'").fetchone()
    try:
        status = json.loads(row[0]) if row else None
    except ValueError:
        status = None
    if status is None:
        return "idle", None
    fresh = now_ms - int(status.get("updated_utc_ms") or 0) < FRESH_MS
    if status.get("waiting") and fresh:
        return "waiting", status
    if not status.get("running"):
        return "stopped", status
    if not fresh:
        return "degraded", status
    return ("paused" if status.get("paused") else "ok"), status


def on_its_way(status: dict | None) -> bool:
    """Whether what the engine listens to is only just starting, all of it: true for some seconds after
    any start (Wrennie's, "Restart listening", the end of a pause), and no trouble."""
    sources = (status or {}).get("sources") or []
    return bool(sources) and all(source.get("state") == "starting" for source in sources)


def _listening(
    state: str,
    status: dict | None,
    now_ms: int,
    tz: ZoneInfo,
    settings: Settings,
    beside: bool,
    soon: bool = False,
) -> list[dict]:
    title = "Listening"
    if soon and state in ("stopped", "degraded", "idle"):
        return [_item("listening", title, "ok", "Wrennie just started. It will be listening in a moment.")]
    if state == "ok" and on_its_way(status):
        kinds = [source.get("kind") for source in (status or {})["sources"]]
        what = (
            "stream is" if kinds == ["stream"] else "microphone is" if len(kinds) == 1 else "microphones are"
        )
        items = [
            _item("listening", title, "ok", f"The {what} starting. Wrennie will be listening in a moment.")
        ]
    elif state == "ok":
        items = [_item("listening", title, "ok", "The station is listening.")]
    elif state == "paused":
        paused = (status or {}).get("paused") or {}
        if paused.get("by") == "none" or (paused.get("by") == "sources" and beside and not settings.sources):
            items = [
                _item(
                    "listening",
                    title,
                    "problem",
                    "Wrennie has nothing to listen to. No microphone or stream is set up, and BirdNET-Pi "
                    "is using the microphone. Add BirdNET-Pi’s live stream "
                    "(http://127.0.0.1:8000/stream), or use the microphone if BirdNET-Pi no longer "
                    "records.",
                    fix=MICROPHONE,
                    link=SOURCES,
                )
            ]
        elif paused.get("by") == "sources":
            items = [
                _item(
                    "listening",
                    title,
                    "look",
                    "Wrennie has nothing to listen to because every microphone and stream is turned off.",
                    link=("/station/settings/listening", "Turn one on"),
                )
            ]
        else:
            until = paused.get("until_utc_ms")
            text = (
                f"Listening is paused until {_day(until, now_ms, tz).removeprefix('today at ')}."
                if until
                else "Listening is paused until someone starts it again."
            )
            items = [_item("listening", title, "look", text, fix=("resume", "Listen again now"))]
    elif state == "waiting":
        items = [
            _item(
                "listening",
                title,
                "problem",
                f"{(status or {}).get('message') or 'BirdNET isn’t ready yet.'} Listening will start automatically once it is.",
                link=("/station/settings/advanced", "The BirdNET model"),
            )
        ]
    elif state == "degraded":
        items = [
            _item(
                "listening",
                title,
                "problem",
                "The part of Wrennie that listens has stopped responding. Restarting Wrennie usually fixes it.",
                fix=("restart-wrennie", "Restart Wrennie"),
            )
        ]
    else:
        items = [
            _item(
                "listening",
                title,
                "off" if state == "idle" else "problem",
                "The part of Wrennie that listens isn’t running.",
                fix=("restart-wrennie", "Restart Wrennie") if state == "stopped" else None,
            )
        ]
    if state != "ok" or status is None:
        return items
    capturing = any(s.get("state") == "running" for s in status.get("sources") or [])
    set_up = {s.name.lower(): s for s in settings.sources}
    for source in status.get("sources") or []:
        name = source.get("name") or "Microphone"
        what = "stream" if source.get("kind") == "stream" else "microphone"
        theirs = (src := set_up.get(name.lower())) is not None and birdnet_pi_stream(src)
        if source.get("state") not in ("running", "starting") and theirs and not capturing:
            # The BirdNET-Pi beside it has stopped streaming, or is gone: nothing is heard at all.
            items.append(
                _item(
                    f"source:{name}",
                    name,
                    "problem",
                    f"BirdNET-Pi’s live stream isn’t giving any sound: {source.get('message') or 'it stopped'}. "
                    "It’s the only thing this station listens to, so no birds are being heard. If "
                    "BirdNET-Pi was removed or no longer records, use the microphone instead. Otherwise, "
                    "make sure BirdNET-Pi’s Live Audio Stream is running.",
                    fix=MICROPHONE,
                    link=SOURCES,
                )
            )
        elif source.get("state") == "running" and (silent := source.get("silent_minutes")) is not None:
            long = f"{silent} minutes" if silent < 120 else f"{fmt.count(silent // 60)} hours"
            check = (
                "Make sure the microphone is plugged in all the way and not muted."
                if what == "microphone"
                else "Make sure the device sending it has its microphone turned on and not muted."
            )
            items.append(
                _item(
                    f"source:{name}",
                    name,
                    "problem" if what == "microphone" else "look",
                    f"This {what} is connected, but it has given only silence for {long}. {check}",
                    link=("/station/settings/listening", "Its settings"),
                )
            )
        elif source.get("state") == "running":
            dropped, restarts = source.get("dropped_seconds") or 0, source.get("restarts") or 0
            if dropped or restarts:
                bits = []
                if restarts:
                    bits.append(f"reconnected {fmt.count(restarts)} time{'s' if restarts != 1 else ''}")
                if dropped:
                    bits.append(f"skipped {fmt.count(dropped)} seconds of sound")
                text = f"This {what} is capturing, and has {' and '.join(bits)} since listening began."
                # Sound is skipped when the model takes longer over a stretch than the stretch
                # lasts: on a small computer, the light build of BirdNET+ V3.0 is the cure.
                det = settings.detection
                heavy = bool(dropped) and det.model == "birdnet-3.0" and det.model_size == "full"
                if heavy:
                    text += (
                        " If this keeps happening, the computer can’t keep up with the full model. The "
                        "light one is faster."
                    )
                items.append(
                    _item(
                        f"source:{name}",
                        name,
                        "look",
                        text,
                        link=("/station/settings/advanced", "Choose the light model") if heavy else None,
                    )
                )
            else:
                items.append(_item(f"source:{name}", name, "ok", f"This {what} is capturing."))
        elif source.get("state") == "starting":
            items.append(_item(f"source:{name}", name, "ok", f"This {what} is starting."))
        else:
            items.append(
                _item(
                    f"source:{name}",
                    name,
                    "problem",
                    f"This {what} isn’t giving any sound: {source.get('message') or 'it stopped'}. "
                    "The station keeps trying.",
                    fix=("restart-listening", "Restart listening"),
                    link=("/station/settings/listening", "Its settings"),
                )
            )
    return items


def _birdnet(settings: Settings, data: DataDir) -> dict:
    if settings.detection.model == "fake":
        return _item("birdnet", "BirdNET", "off", "This demo station uses test sounds instead of BirdNET.")
    problem = model_problem(settings, data)
    if problem is None:
        return _item("birdnet", "BirdNET", "ok", "BirdNET is downloaded, and its files are correct.")
    return _item(
        "birdnet",
        "BirdNET",
        "problem",
        problem[1],
        link=("/station/settings/advanced", "The BirdNET model"),
    )


def full_as_theirs(usage, keeps: float, theirs: bool) -> bool:
    """Whether the disk has less room than the station keeps only because the BirdNET-Pi that runs
    the station (``theirs``) keeps it nearly full: it deletes its oldest recordings at 95%, and
    beside it Wrennie keeps more free than that, so as never to push it there. Nothing is wrong, and
    there is nothing to see to. With much less room than that the disk is really filling up."""
    return theirs and min(keeps / 2, usage.total * 0.04) <= usage.free < keeps


def _disk(settings: Settings, data: DataDir, theirs: bool = False) -> dict:
    usage = shutil.disk_usage(data.root)
    # Sizes are written as the app writes them everywhere: a GB is a thousand MB.
    room = f"{fmt.count(usage.free / GB, 1)} GB free"
    keeps = settings.storage.min_free_gb * 1024**3
    kept = f"the {fmt.count(keeps / GB, 1)} GB the station keeps"
    thins = settings.storage.when_full == "thin"
    if not thins and full_as_theirs(usage, keeps, theirs):
        return _item(
            "disk",
            "Disk space",
            "ok",
            f"{room}. A nearly full disk is normal while BirdNET-Pi runs the station. Wrennie still counts birds, "
            f"but won’t save new recordings until {fmt.count(keeps / GB, 1)} GB is free.",
        )
    # Thinning old recordings is how a station set to do that stays under way: a little under the
    # room it keeps, with the thinning making it up, is that working. Well under is it not keeping up.
    if usage.free < (keeps / 2 if thins else keeps):
        doing = (
            "old recordings are being removed to make space, but there isn’t enough yet"
            if thins
            else "new recordings aren’t saved until there’s more space, but birds still count"
        )
        return _item(
            "disk",
            "Disk space",
            "problem",
            f"Only {room}, less than {kept}: {doing}.",
            link=("/station/settings/recordings", "Recordings & photos"),
        )
    if usage.free < keeps:
        return _item(
            "disk",
            "Disk space",
            "ok",
            f"{room}, just under {kept}: old recordings are being removed to make space, based on your settings.",
        )
    # How full the disk is says nothing by itself: a station whose old recordings make room for
    # new ones is nearly full for good, on purpose, and so is one that took over from a BirdNET-Pi
    # whose tidying carries on. What matters is the room the station keeps, and it has that.
    # (A disk nine tenths full used to be "worth a look", every day, with nothing to do about it.)
    used = (usage.total - usage.free) / usage.total
    more = f", more than {kept}" if used >= 0.9 else ""
    return _item("disk", "Disk space", "ok", f"{room} ({round(used * 100)}% used{more}).")


def _last_bird(con: sqlite3.Connection, state: str, status: dict | None, now_ms: int, tz: ZoneInfo) -> dict:
    row = con.execute(LAST_BIRD).fetchone()
    title = "The last bird"
    if row is None:
        return _item("last-bird", title, "off", "No bird has been counted yet.")
    said = f"{row['common_name']}, {_when(row['start_utc_ms'], now_ms, tz)}."
    started = (status or {}).get("started_utc_ms") or now_ms
    quiet_ms = now_ms - max(row["start_utc_ms"], started)
    if state == "ok" and quiet_ms > QUIET_HOURS * 3_600_000:
        return _item(
            "last-bird",
            title,
            "look",
            f"{said} The station has listened for {_hours(quiet_ms / 1000)} since then without counting another. Is the microphone working?",
            link=("/live", "Listen live"),
        )
    return _item("last-bird", title, "ok", said)


def _clock(details: dict, power_ready: bool) -> dict:
    synced = (details.get("clock") or {}).get("synced")
    if synced is None:
        return _item(
            "clock",
            "The clock",
            "off",
            "Wrennie can’t tell whether this computer sets its clock automatically.",
        )
    if synced:
        return _item("clock", "The clock", "ok", "Kept right over the network.")
    return _item(
        "clock",
        "The clock",
        "look",
        "The computer isn’t setting its clock from the internet. Most Raspberry Pis can’t keep time "
        "while they’re off, so detections could have the wrong date after a power outage.",
        fix=("clock", "Set it from this device") if power_ready else None,
    )


def _heat(details: dict) -> dict | None:
    temp = details.get("temperature_c")
    if temp is None:
        return None
    if temp >= system.HOT_C:
        return _item(
            "temperature",
            "Temperature",
            "problem",
            f"The processor is at {fmt.degrees(temp)}, which is hot enough to slow the computer down. Try better airflow, shade or a heat sink.",
        )
    state = "look" if temp >= system.WARM_C else "ok"
    return _item("temperature", "Temperature", state, f"The processor is at {fmt.degrees(temp)}.")


def _power(details: dict) -> dict | None:
    power = details.get("power")
    if power is None:
        return None
    now = [POWER_NOW[k] for k in power.get("now", []) if k in POWER_NOW]
    before = [POWER_SINCE[k] for k in power.get("since_start", []) if k in POWER_SINCE]
    if "under_voltage" in power.get("now", []):
        return _item(
            "power",
            "Power",
            "problem",
            "The computer isn’t getting enough power right now. This can make a Pi unreliable and damage "
            "its memory card. Use the official power supply.",
        )
    if now:
        return _item(
            "power",
            "Power",
            "look",
            f"The computer says {' and '.join(now)}. Check its power supply and cooling.",
        )
    if before:
        return _item(
            "power",
            "Power",
            "look",
            f"At some point since the computer started, {' and '.join(before)}. If this keeps happening, check its power supply and cooling.",
        )
    return _item("power", "Power", "ok", "Power has been steady since the computer started.")


def _memory(details: dict) -> dict | None:
    memory = details.get("memory")
    if not memory or not memory.get("total_bytes"):
        return None
    left = memory["available_bytes"] / memory["total_bytes"]
    text = (
        f"{fmt.count(memory['available_bytes'] / GB, 1)} GB free of "
        f"{fmt.count(memory['total_bytes'] / GB, 1)} GB."
    )
    if left < LOW_MEMORY:
        return _item(
            "memory", "Memory", "look", f"{text} That’s low, so another program may be using a lot of memory."
        )
    return _item("memory", "Memory", "ok", text)


def _job(con: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM job_state WHERE name = ?", (name,)).fetchone()


def _weather(con: sqlite3.Connection, settings: Settings, now_ms: int, tz: ZoneInfo) -> list[dict]:
    items = []
    if settings.weather:
        job = _job(con, "weather")
        if job is not None and job["last_status"] == "failed":
            items.append(
                _item(
                    "weather",
                    "Weather",
                    "look",
                    f"The last update didn’t work: {job['last_message'] or 'no reason given'}.",
                    fix=("weather", "Try again now"),
                )
            )
        elif not settings.location.is_set:
            # (On as a station comes, with nowhere yet to ask about: said under the place, with its button.)
            items.append(
                _item(
                    "weather",
                    "Weather",
                    "off",
                    "This will start once you set the station’s location.",
                )
            )
        elif job is not None and job["last_run_utc_ms"]:
            items.append(
                _item(
                    "weather", "Weather", "ok", f"Last fetched {_when(job['last_run_utc_ms'], now_ms, tz)}."
                )
            )
        else:
            items.append(
                _item("weather", "Weather", "look", "Not fetched yet.", fix=("weather", "Fetch it now"))
            )
    if settings.home_assistant.is_set:
        job = _job(con, "sensors")
        if job is not None and job["last_status"] == "failed":
            items.append(
                _item(
                    "sensors",
                    "Your own sensors",
                    "look",
                    f"{job['last_message'] or 'They couldn’t be read'}",
                    fix=("weather", "Read them now"),
                    link=("/station/settings/station#sensors", "Their settings"),
                )
            )
        elif job is not None and job["last_run_utc_ms"]:
            items.append(
                _item(
                    "sensors",
                    "Your own sensors",
                    "ok",
                    f"Last read {_when(job['last_run_utc_ms'], now_ms, tz)}.",
                )
            )
    if not items:
        items.append(
            _item(
                "weather",
                "Weather",
                "off",
                "Weather is turned off.",
                link=("/station/settings/station#weather-title", "Turn it on"),
            )
        )
    return items


def _photos(con: sqlite3.Connection, settings: Settings) -> dict:
    if not settings.photos:
        return _item(
            "photos",
            "Photos",
            "off",
            "Photos are turned off.",
            link=("/station/settings/recordings", "Turn them on"),
        )
    # Of the birds heard here (photos are also kept for birds only looked up, which aren't counted).
    have = con.execute(
        "SELECT count(*) FROM photos WHERE status = 'ok' "
        "AND species_id IN (SELECT DISTINCT species_id FROM daily_species)"
    ).fetchone()[0]
    birds = con.execute("SELECT count(DISTINCT species_id) FROM daily_species").fetchone()[0]
    job = _job(con, "photos")
    if job is not None and job["last_status"] == "failed":
        return _item(
            "photos",
            "Photos",
            "look",
            f"The last download didn’t work: {job['last_message'] or 'no reason given'}.",
            fix=("photos", "Try again now"),
        )
    if not birds:
        text = "The station downloads a photo for each bird after it’s heard."
    elif have >= birds:
        text = "Every bird heard here has a photo."
    elif not have:
        text = "No bird heard here has a photo yet."
    else:
        text = f"{fmt.count(have)} of the {fmt.count(birds)} birds heard here have a photo."
    return _item("photos", "Photos", "ok", text)


def _alerts(con: sqlite3.Connection, now_ms: int, data: DataDir) -> dict:
    rows = con.execute(
        "SELECT id, name, enabled, failures, paused_until_utc_ms, failing_since_utc_ms, last_error "
        "FROM notify_targets ORDER BY id"
    ).fetchall()
    on = [r for r in rows if r["enabled"]]
    link = ("/station/settings/notifications", "Where alerts go")
    if not on:
        return _item("alerts", "Alerts", "off", "No alerts are set up.", link=link)
    # (A backup without passwords was restored, and this one's didn't belong to what was in it.)
    unset = {t.id for t in Targets(con, SecretStore(data.root)).all() if not t.set_up}
    if bare := [r["name"] for r in on if r["id"] in unset]:
        them = "it" if len(bare) == 1 else "them"
        return _item(
            "alerts",
            "Alerts",
            "look",
            f"{', '.join(bare)}: the station doesn’t have the password or address. "
            f"Remove {them}, then add {them} again.",
            link=link,
        )
    # (One left for a few minutes between tries is failing, not paused: see notify/delivery.py.)
    paused = [
        r
        for r in on
        if (r["paused_until_utc_ms"] or 0) > now_ms
        and now_ms - (r["failing_since_utc_ms"] or 0) >= PAUSE_AFTER_MS
    ]
    failing = [r for r in on if r["failures"] and r not in paused]
    if paused:
        names = ", ".join(r["name"] for r in paused)
        return _item(
            "alerts",
            "Alerts",
            "problem",
            f"{names}: paused after failing for more than an hour ({paused[0]['last_error'] or 'no reason given'}).",
            link=link,
        )
    if failing:
        names = ", ".join(r["name"] for r in failing)
        return _item(
            "alerts",
            "Alerts",
            "look",
            f"{names}: the last try failed ({failing[0]['last_error'] or 'no reason given'}). Wrennie will try again.",
            link=link,
        )
    return _item("alerts", "Alerts", "ok", f"Going to {', '.join(r['name'] for r in on)}.", link=link)


def _backup(data: DataDir, now_ms: int, tz: ZoneInfo) -> dict:
    every = backup.listing(data)
    kept = [b for b in every if b["reason"] != "migration"]
    link = ("/station/settings/backups", "Backups")
    if not kept:
        # The copy an upgrade leaves behind is listed with the backups, so it is owned up to here.
        none = "The only backup is the one made before an update." if every else "There is no backup yet."
        return _item(
            "backup",
            "Backups",
            "look",
            f"{none} The station makes one every night, or you can make one now.",
            fix=("backup", "Back up now"),
            link=link,
        )
    newest = kept[0]["created_utc_ms"]
    if now_ms - newest > BACKUP_DAYS * 86_400_000:
        return _item(
            "backup",
            "Backups",
            "look",
            f"The newest backup is from {_day(newest, now_ms, tz)}. The nightly backup hasn’t run since then.",
            fix=("backup", "Back up now"),
            link=link,
        )
    return _item("backup", "Backups", "ok", f"The newest is from {_day(newest, now_ms, tz)}.", link=link)


def _place(settings: Settings) -> dict:
    if settings.location.is_set:
        return _item(
            "place",
            "The station’s place",
            "ok",
            "The location is set. It’s used for sunrise times, the date and which birds live nearby.",
        )
    return _item(
        "place",
        "The station’s place",
        "look",
        "The location isn’t set. Wrennie needs it for sunrise times, the weather and leaving out birds "
        "that don’t live here.",
        link=("/station/settings/station#where-title", "Set it"),
    )


def _background(con: sqlite3.Connection, now_ms: int, *, updating: bool = False, soon: bool = False) -> dict:
    title = "Background work"
    if updating:
        # An update keeps the computer busy enough to hold a job up, and restarts Wrennie at its end:
        # neither is anything to see to.
        return _item(
            "background", title, "ok", "An update is being installed. This will be checked again afterwards."
        )
    if jobs.active(con, now_ms):
        since = jobs.failing(con)
        failed = [
            r["name"]
            for r in con.execute("SELECT name FROM job_state WHERE last_status = 'failed' ORDER BY name")
            # Said under their own names: the weather, the sensors and the photos above, and the
            # look for a newer version below (once it has failed for long enough to matter).
            if r["name"] not in ("weather", "sensors", "photos", "updates")
            and (kept := since.get(r["name"])) is not None
            and kept["times"] >= FAILED_TIMES
            and now_ms - kept["since_utc_ms"] >= FAILED_FOR_MS
        ]
        if failed:
            said = ", ".join(f"{WORK.get(name, name)} (“{name}” in the logs)" for name in failed)
            return _item(
                "background",
                title,
                "look",
                f"This keeps failing: {said}. Everything else in the background is running.",
                link=("/station/logs", "Logs"),
            )
        return _item("background", title, "ok", "Insights, backups, tidying and alerts are up to date.")
    if soon:
        return _item("background", title, "ok", "Wrennie just started. This will be running in a moment.")
    return _item(
        "background",
        "Background work",
        "problem",
        "Insights, backups and alerts aren’t being updated because Wrennie’s background tasks aren’t running.",
        fix=("restart-wrennie", "Restart Wrennie"),
    )


def _restored_since(data: DataDir, status: dict) -> bool:
    """Whether a backup has been restored since that update (a copy is kept of what one replaces)."""
    since = status.get("at_utc_ms") or 0
    return any(b["reason"] == "restore" and b["created_utc_ms"] > since for b in backup.listing(data))


def _software(data: DataDir, settings: Settings, now_ms: int, tz: ZoneInfo) -> dict | None:
    try:
        status = json.loads((data.root / "update-status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    state = status.get("state")
    when = _when(status["at_utc_ms"], now_ms, tz) if status.get("at_utc_ms") else ""
    silent = status.get("why") == "sound"
    what = "didn’t get any sound from your microphone or camera" if silent else "didn’t start properly"
    if state == "rolled back" and status.get("restored") is False and not _restored_since(data, status):
        copy = Path(status.get("backup") or "").name
        return _item(
            "software",
            "The last update",
            "problem",
            f"Version {status.get('version')} {what} {when}, so the station went back to "
            f"{status.get('back_to')}, but its database couldn’t be restored. The backup made just before the update is safe. "
            f"Restore {copy or 'the backup made before the update'}.",
            link=("/station/settings/backups", "Backups"),
        )
    if state == "rolled back":
        text = (
            f"Version {status.get('version')} {what} {when}, so the station went back to "
            f"{status.get('back_to')}. You didn’t lose anything."
        )
        if status.get("old_too"):
            again = (
                "Wrennie will try the update again overnight."
                if settings.updates.check and settings.updates.automatic
                else "You can try the update again from the Station page."
            )
            text += f" {status.get('back_to')} didn’t get any sound then either, so the update isn’t the cause. {again}"
        return _item("software", "The last update", "look", text)
    if state == "failed":
        return _item(
            "software",
            "The last update",
            "look",
            f"It didn’t happen ({status.get('error') or 'no reason given'}). The station is still working as before.",
        )
    return None


def _update_looks(con: sqlite3.Connection, now_ms: int, tz: ZoneInfo) -> dict | None:
    """The nightly look for a newer version, once it has not worked for a week. (One night without
    the internet is nothing to see to, and the Station page says of each look how it went.)"""
    from . import releases

    found = releases.state(con)
    since = found.get("failing_since_utc_ms")
    if not found.get("error") or not since or now_ms - since < releases.FAILING_FOR_MS:
        return None
    return _item(
        "updates",
        "Looking for updates",
        "look",
        f"The station hasn’t been able to check for updates since {_day(since, now_ms, tz)}: "
        f"{found['error']}",
        link=("/station#software", "Updates"),
    )


def run(
    con: sqlite3.Connection,
    data: DataDir,
    settings: Settings,
    *,
    now_ms: int,
    tz: ZoneInfo,
    details: dict | None = None,
    power_ready: bool = False,
    beside: bool | None = None,
    theirs: bool = False,
    listens_soon: bool = False,
    works_soon: bool = False,
) -> dict:
    """The whole check-up. ``details`` is what the computer says of itself (``system.info``),
    passed in so a test can stand in for the machine; ``power_ready`` whether the station can be
    asked to restart Wrennie and set its clock; ``beside`` whether a BirdNET-Pi is on the same
    computer (None: as the service was told), and ``theirs`` whether it is what runs the station.
    ``listens_soon`` and ``works_soon``: Wrennie started a moment ago, so its listening, or its
    background work, may still be on its way."""
    from . import releases

    details = details if details is not None else system.info()
    beside = beside_birdnet_pi() if beside is None else beside
    state, status = engine_state(con, now_ms)
    items: list[dict] = []
    items += _listening(state, status, now_ms, tz, settings, beside, listens_soon)
    items.append(_birdnet(settings, data))
    items.append(_last_bird(con, state, status, now_ms, tz))
    items.append(_disk(settings, data, theirs))
    items.append(_clock(details, power_ready))
    items += [i for i in (_heat(details), _power(details), _memory(details)) if i is not None]
    items.append(_background(con, now_ms, updating=releases.underway(data), soon=works_soon))
    items.append(_backup(data, now_ms, tz))
    items += _weather(con, settings, now_ms, tz)
    items.append(_photos(con, settings))
    items.append(_alerts(con, now_ms, data))
    items.append(_place(settings))
    items += [
        i for i in (_software(data, settings, now_ms, tz), _update_looks(con, now_ms, tz)) if i is not None
    ]
    if not power_ready:  # nothing to restart Wrennie with: leave the offer out
        for item in items:
            if item["fix"] and item["fix"]["name"] == "restart-wrennie":
                item["fix"] = None
    counts = {s: sum(i["state"] == s for i in items) for s in ("ok", "look", "problem", "off")}
    return {"checked_utc_ms": now_ms, "items": items, "counts": counts}


def summary(result: dict) -> str:
    """The check-up in one line."""
    counts = result["counts"]
    if counts["problem"]:
        n = counts["problem"]
        return f"{n} thing{'s' if n != 1 else ''} need{'s' if n == 1 else ''} attention"
    # A station whose listening engine was never started isn't at fault, and isn't "working" either:
    # the Station page says "Not listening yet", and so does this.
    idle = any(i["key"] == "listening" and i["state"] == "off" for i in result["items"])
    if counts["look"]:
        n = counts["look"]
        return f"{'Not listening yet' if idle else 'Working'}, with {n} thing{'s' if n != 1 else ''} worth a look"
    return "Not listening yet. Everything else is working" if idle else "Everything is working"
