"""From a detection to someone's phone.

The follower reads new detections past a saved cursor (imported history never alerts), works out
their news, and queues one outbox row per target that wants it, never twice (each row has a key):
a bird once a visit at most, and at most once in the target's own while. The worker sends what's
due: a target's alerts go together as one message (or one a bird, where the target asks), wait out
quiet hours, are limited to 20 messages an hour, and are tried again with growing pauses for up to a
day. What its owner said no to while it waited isn't sent. Uploads to BirdWeather aren't alerts: they
go as they come, a few at a time, with no hourly limit. A target that can't be reached is tried again
every few minutes, and what waited goes as soon as one message gets through; one that has failed for
an hour is paused for longer, and says why on the Notifications page.

An uptime monitor is a target too, of another sort: nothing is queued for it. While the station
is listening it is told so every few minutes, and its own silence says the station has stopped.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3
import time
from collections.abc import Callable
from zoneinfo import ZoneInfo

from .. import fmt
from ..config import SecretStore, redact
from ..settings import Counting
from ..timeutil import from_utc_ms, local_to_utc_ms
from . import channels, compose
from .news import COUNTED, classify, possible, wanted
from .targets import GAP_MINUTES, MONITOR_MINUTES, SET_UP_AGAIN, Target, Targets

log = logging.getLogger("wrennie.notify")

CURSOR = "notify.cursor"
PER_HOUR = 20  # messages, however many birds each carries
UPLOADS_PER_RUN = 12  # BirdWeather: at most this many each time the worker runs (every 10 s)
HEALTHY_MS = 90_000  # the engine's last word is this fresh while it is listening
HEARD_MS = 60_000  # and a microphone or stream it listens to gave sound this recently
EXPIRES_MS = 24 * 3_600_000
LEASE_MS = 120_000
BACKOFF_MS = (30_000, 120_000, 600_000, 1_800_000, 3_600_000, 3 * 3_600_000, 6 * 3_600_000)
HOLD_AFTER = 3  # failed sends in a row: probably an outage, so the target is left for a minute,
HOLD_MAX_MS = 5 * 60_000  # then two, and never longer than this between tries
PAUSE_AFTER = 10  # failed sends in a row,
PAUSE_AFTER_MS = 3_600_000  # and none through for this long: paused
PAUSE_MS = 6 * 3_600_000


# -- the follower --------------------------------------------------------------------------------


def _meta(con: sqlite3.Connection, key: str) -> str | None:
    row = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def _set_meta(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def enqueue(
    con: sqlite3.Connection,
    target_id: int,
    kind: str,
    key: str,
    payload: dict,
    now_ms: int,
    *,
    species_id: int | None = None,
    event_id: int | None = None,
    due_ms: int | None = None,
) -> bool:
    """Queue something for a target; False when it was queued before (same key)."""
    cur = con.execute(
        "INSERT INTO outbox (target_id, kind, dedupe_key, species_id, event_id, payload, next_attempt_utc_ms, "
        "expires_utc_ms, created_utc_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (dedupe_key) DO NOTHING",
        (
            target_id,
            kind,
            key,
            species_id,
            event_id,
            json.dumps(payload),
            due_ms if due_ms is not None else now_ms,
            now_ms + EXPIRES_MS,
            now_ms,
        ),
    )
    return cur.rowcount > 0


def _recently_told(
    con: sqlite3.Connection, target_id: int, species_id: int, since_ms: int, until_ms: int
) -> bool:
    """Whether the target already has an alert about this bird singing between the two times."""
    return (
        con.execute(
            "SELECT 1 FROM outbox WHERE target_id = ? AND species_id = ? AND kind = 'news' "
            "AND status != 'skipped' AND json_extract(payload, '$.utc_ms') BETWEEN ? AND ? LIMIT 1",
            (target_id, species_id, since_ms, until_ms),
        ).fetchone()
        is not None
    )


def _same_visit(con: sqlite3.Connection, event_id: int, species_id: int, utc_ms: int, gap_ms: int) -> bool:
    """Whether the bird was heard (and counted) no more than a visit's gap before this detection:
    then it is the same visit, which was told about already, or wasn't news then either."""
    return (
        con.execute(
            f"SELECT 1 FROM events WHERE species_id = ? AND id != ? AND status IN {COUNTED} "
            "AND start_utc_ms <= ? AND end_utc_ms >= ? LIMIT 1",
            (species_id, event_id, utc_ms, utc_ms - gap_ms),
        ).fetchone()
        is not None
    )


def _upload(con: sqlite3.Connection, event_id: int, tz: ZoneInfo, lat: float, lon: float) -> dict | None:
    row = con.execute(
        "SELECT e.start_utc_ms, e.end_utc_ms, e.max_conf, s.sci_name, s.common_name, c.start_offset_ms, c.duration_ms "
        "FROM events e JOIN species s ON s.id = e.species_id JOIN clips c ON c.event_id = e.id WHERE e.id = ? "
        "ORDER BY c.id LIMIT 1",
        (event_id,),
    ).fetchone()
    if row is None:
        return None
    start, end, conf, sci, common, offset, duration = row
    in_clip = max(0, -offset)
    return {
        "event_id": event_id,
        "iso": from_utc_ms(start, tz).isoformat(timespec="seconds"),
        "clip_iso": from_utc_ms(start + offset, tz).isoformat(timespec="seconds"),
        "start_s": round(in_clip / 1000, 2),
        "end_s": round(min(duration, in_clip + (end - start)) / 1000, 2),
        "confidence": round(conf, 4),
        "sci_name": sci,
        "common_name": common,
        "lat": round(lat, 2),  # to about a kilometre, as everything the station shares
        "lon": round(lon, 2),
    }


def follow(
    con: sqlite3.Connection,
    targets: list[Target],
    now_ms: int,
    tz: ZoneInfo,
    location,
    counting=None,
    *,
    listed_only: bool = False,
    min_hits: int = 2,
    single_hit_conf: float = 0.85,
) -> int:
    """Queue alerts and uploads for detections since the cursor. Returns how many were queued.
    ``counting`` is the station's meaning of "back" and "rare" (``settings.counting``);
    ``listed_only`` keeps alerts to the birds on the station's list (``settings.alerts``); the last
    two are the station's bar for counting a bird, to tell a possible new bird from a faint one."""
    cursor = _meta(con, CURSOR)
    active = [t for t in targets if t.enabled and t.kind != "monitor"]
    if cursor is None or not active:  # the first time, or no one to tell: start from now, never from history
        newest = con.execute("SELECT coalesce(max(id), 0) FROM events").fetchone()[0]
        _set_meta(con, CURSOR, str(newest))
        return 0
    rows = con.execute(
        "SELECT id, species_id, origin, status, flags FROM events WHERE id > ? ORDER BY id LIMIT 1000",
        (int(cursor),),
    ).fetchall()
    asking = [t for t in active if t.kind != "birdweather" and t.config.get("possible")]
    queued = 0
    for event_id, species_id, origin, status, flags in rows:
        if origin != "live" or "restored" in (flags or "").split(","):
            continue  # history, or put back from Recently deleted under a new number: old news
        pref = con.execute(
            "SELECT alerts, alert_listed FROM species_prefs WHERE species_id = ?", (species_id,)
        ).fetchone()
        bird_alerts, listed = (pref[0], bool(pref[1])) if pref else ("unusual", False)
        told = not (listed_only and not listed)  # whether anyone is told about this bird at all
        if status == "unconfirmed":
            # A bird that waits for a yes: those who asked are told once a day per bird, so they
            # can listen and say.
            if not asking or not told or bird_alerts == "never":
                continue
            maybe = possible(con, event_id, min_hits=min_hits, single_hit_conf=single_hit_conf)
            if maybe is None:
                continue
            for target in asking:
                queued += enqueue(
                    con,
                    target.id,
                    "news",
                    f"possible:{target.id}:{species_id}:{maybe.local_date}",
                    maybe.as_dict(),
                    now_ms,
                    species_id=species_id,
                    event_id=event_id,
                )
            continue
        if status not in ("confirmed", "verified"):
            continue
        news = classify(con, event_id, counting)
        if news is None:
            continue
        for target in active:
            if target.kind == "birdweather":
                if location.is_set and (
                    upload := _upload(con, event_id, tz, location.latitude, location.longitude)
                ):
                    queued += enqueue(
                        con,
                        target.id,
                        "upload",
                        f"bw:{target.id}:{event_id}",
                        upload,
                        now_ms,
                        event_id=event_id,
                    )
                continue
            if not told or not wanted(target.level, bird_alerts, news):
                continue
            # A bird once a visit: a visit's first detection carries it (and a day's first is
            # always a visit's first).
            if news.kind == "repeat" and _same_visit(
                con, event_id, species_id, news.utc_ms, (counting or Counting()).visit_gap_ms
            ):
                continue
            # The same bird, to the same target, at most once in a while (unless it's news).
            gap_ms = int(target.config.get("gap_minutes", GAP_MINUTES)) * 60_000
            if (
                gap_ms
                and not news.unusual
                and _recently_told(con, target.id, species_id, news.utc_ms - gap_ms, news.utc_ms)
            ):
                continue
            queued += enqueue(
                con,
                target.id,
                "news",
                f"news:{target.id}:{event_id}",
                news.as_dict(),
                now_ms,
                species_id=species_id,
                event_id=event_id,
            )
    if rows:
        _set_meta(con, CURSOR, str(rows[-1][0]))
    return queued


# -- the day's summary and the week's report -----------------------------------------------------


def summaries(
    con: sqlite3.Connection,
    targets: list[Target],
    now_ms: int,
    tz: ZoneInfo,
    station: str,
    counting: Counting | None = None,
    place: tuple[float | None, float | None] = (None, None),
    *,
    day: dt.date | None = None,
) -> int:
    """Queue today's summary (and on Sundays, the week's report) for targets that want them, or those
    of ``day``."""
    today = day or from_utc_ms(now_ms, tz).date()
    queued = 0
    daily = weekly = None
    for target in targets:
        if not target.enabled or target.kind in ("birdweather", "push", "monitor"):
            continue
        if target.daily_summary:
            daily = daily or compose.daily_summary(
                con, station, tz, today.isoformat(), counting=counting, place=place
            )
            if daily:
                queued += enqueue(con, target.id, "summary", f"summary:{target.id}:{today}", daily, now_ms)
        if target.weekly_report and today.weekday() == 6:
            weekly = weekly or compose.weekly_report(con, station, tz, today.isoformat(), counting=counting)
            if weekly:
                year, week, _ = today.isocalendar()
                queued += enqueue(
                    con, target.id, "weekly", f"weekly:{target.id}:{year}-{week}", weekly, now_ms
                )
    return queued


# -- the worker ----------------------------------------------------------------------------------


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def quiet_until(target: Target, now_ms: int, tz: ZoneInfo) -> int | None:
    """When the target's quiet hours end, if they're on now. Hours that end when they start are
    none at all."""
    if not target.quiet_from or not target.quiet_to or target.quiet_from == target.quiet_to:
        return None
    local = from_utc_ms(now_ms, tz)
    now_min = local.hour * 60 + local.minute
    start, end = _minutes(target.quiet_from), _minutes(target.quiet_to)
    inside = start <= now_min < end if start < end else now_min >= start or now_min < end
    if not inside:
        return None
    day = local.date() + dt.timedelta(days=1 if start > end and now_min >= start else 0)
    return local_to_utc_ms(day.isoformat(), target.quiet_to + ":00", tz)


Sender = Callable[[Target, dict], None]


def taken_back(con: sqlite3.Connection, event_id: int | None, payload: dict) -> bool:
    """Whether what an alert or upload says no longer holds: while it waited (quiet hours, an outage)
    its detection was answered No, moved to another bird, deleted, or stopped counting. One about a
    bird that waits for a yes is over once it has had its answer."""
    if event_id is None:
        return False
    row = con.execute(
        "SELECT e.status, s.sci_name FROM events e JOIN species s ON s.id = e.species_id WHERE e.id = ?",
        (event_id,),
    ).fetchone()
    if row is None or row[1] != payload.get("sci_name"):
        return True
    asks = payload.get("kind") == "possible"
    return row[0] not in (("unconfirmed",) if asks else ("confirmed", "verified"))


def _pause_ms(failures: int, down_ms: int) -> int | None:
    """How long to leave a target that just failed again, or None to try its next message now."""
    if failures >= PAUSE_AFTER and down_ms >= PAUSE_AFTER_MS:
        return PAUSE_MS
    if failures >= HOLD_AFTER:
        return min(HOLD_MAX_MS, 60_000 * (failures - HOLD_AFTER + 1))
    return None


def deliver(
    con: sqlite3.Connection,
    targets: list[Target],
    now_ms: int,
    tz: ZoneInfo,
    send: Callable[[Target, str, dict, int], None],
) -> dict:
    """Send what's due. ``send(target, kind, payload, outbox_id)`` delivers one message and raises
    ChannelError when it can't (``NotYet`` when only that message can't go yet, ``NoOne`` when there
    is nobody to send it to). Returns counts of what happened."""
    con.execute(
        "UPDATE outbox SET status = 'expired' WHERE status = 'pending' AND expires_utc_ms <= ?", (now_ms,)
    )
    con.execute(
        "UPDATE outbox SET status = 'pending' WHERE status = 'sending' AND lease_until_utc_ms <= ?", (now_ms,)
    )  # a send that never finished (the station stopped): try again
    counts = {"sent": 0, "failed": 0, "waiting": 0}
    for target in targets:
        if not target.enabled or not target.set_up or (target.paused_until_utc_ms or 0) > now_ms:
            continue
        due = con.execute(
            "SELECT id, kind, payload, attempts, event_id FROM outbox WHERE target_id = ? AND status = 'pending' "
            "AND next_attempt_utc_ms <= ? ORDER BY created_utc_ms, id",
            (target.id, now_ms),
        ).fetchall()
        if not due:
            continue
        if (until := quiet_until(target, now_ms, tz)) is not None and target.kind != "birdweather":
            con.execute(
                "UPDATE outbox SET next_attempt_utc_ms = ? WHERE target_id = ? AND status = 'pending' "
                "AND next_attempt_utc_ms <= ?",
                (until, target.id, now_ms),
            )
            counts["waiting"] += len(due)
            continue
        gone = {r[0] for r in due if r[1] in ("news", "upload") and taken_back(con, r[4], json.loads(r[2]))}
        con.executemany("UPDATE outbox SET status = 'skipped' WHERE id = ?", [(i,) for i in gone])
        due = [r for r in due if r[0] not in gone]
        if target.kind == "birdweather":
            room = UPLOADS_PER_RUN  # uploads aren't alerts: no hourly limit, only a few at a time
        else:
            sent_hour = con.execute(
                "SELECT count(DISTINCT coalesce(sent_with, id)) FROM outbox "
                "WHERE target_id = ? AND status = 'sent' AND sent_utc_ms > ?",
                (target.id, now_ms - 3_600_000),
            ).fetchone()[0]
            room = PER_HOUR - sent_hour
        if room <= 0:
            counts["waiting"] += len(due)
            continue
        # A target's alerts go as one message (or one a bird, where it asks for that); summaries,
        # reports and uploads go one by one.
        news = [r for r in due if r[1] == "news"]
        each = target.config.get("one_per_bird") or not news
        batches = [[r] for r in news] if each else [news]
        batches += [[r] for r in due if r[1] != "news"]
        counts["waiting"] += sum(len(b) for b in batches[room:])
        for batch in batches[:room]:
            ids = [r[0] for r in batch]
            marks = ",".join("?" * len(ids))
            con.execute(
                f"UPDATE outbox SET status = 'sending', lease_until_utc_ms = ? WHERE id IN ({marks})",
                [now_ms + LEASE_MS, *ids],
            )
            kind = batch[0][1]
            payload = [json.loads(r[2]) for r in batch] if kind == "news" else json.loads(batch[0][2])
            try:
                send(target, kind, payload, ids[0])
            except channels.NoOne as exc:  # nobody to tell: not a failure, and nothing to try again
                con.execute(
                    f"UPDATE outbox SET status = 'skipped', lease_until_utc_ms = NULL WHERE id IN ({marks})",
                    ids,
                )
                con.execute(
                    "UPDATE notify_targets SET last_error = ? WHERE id = ?", (str(exc)[:300], target.id)
                )
                continue
            except Exception as exc:
                message = redact(str(exc)) if isinstance(exc, channels.ChannelError) else redact(f"{exc}")
                attempts = max(r[3] for r in batch) + 1
                wait = BACKOFF_MS[min(attempts - 1, len(BACKOFF_MS) - 1)]
                con.execute(
                    f"UPDATE outbox SET status = 'pending', attempts = attempts + 1, next_attempt_utc_ms = ?, "
                    f"last_error = ?, lease_until_utc_ms = NULL WHERE id IN ({marks})",
                    [now_ms + wait, message[:300], *ids],
                )
                counts["failed"] += len(batch)
                log.info("sending to %s failed: %s", target.name, message)
                if isinstance(exc, channels.NotYet):
                    continue  # this one's own trouble, not the target's
                target.failures += 1
                target.failing_since_utc_ms = target.failing_since_utc_ms or now_ms
                pause = _pause_ms(target.failures, now_ms - target.failing_since_utc_ms)
                con.execute(
                    "UPDATE notify_targets SET failures = ?, failing_since_utc_ms = ?, last_error = ?, "
                    "paused_until_utc_ms = ? WHERE id = ?",
                    (
                        target.failures,
                        target.failing_since_utc_ms,
                        message[:300],
                        now_ms + pause if pause else None,
                        target.id,
                    ),
                )
                if pause:
                    break
                continue
            con.execute(
                f"UPDATE outbox SET status = 'sent', sent_utc_ms = ?, sent_with = ?, lease_until_utc_ms = NULL, "
                f"last_error = NULL WHERE id IN ({marks})",
                [now_ms, ids[0], *ids],
            )
            if target.failures >= HOLD_AFTER:  # an outage is over: what waited needn't wait any longer
                con.execute(
                    "UPDATE outbox SET next_attempt_utc_ms = ? WHERE target_id = ? AND status = 'pending' "
                    "AND attempts > 0 AND next_attempt_utc_ms > ?",
                    (now_ms, target.id, now_ms),
                )
            target.failures, target.failing_since_utc_ms = 0, None
            con.execute(
                "UPDATE notify_targets SET failures = 0, failing_since_utc_ms = NULL, last_error = NULL, "
                "paused_until_utc_ms = NULL, last_sent_utc_ms = ? WHERE id = ?",
                (now_ms, target.id),
            )
            counts["sent"] += len(batch)
    return counts


def context(settings, con: sqlite3.Connection | None = None) -> compose.Context:
    """What a message can say about this station (and, with ``con``, where each bird's picture is)."""
    loc, det = settings.location, settings.detection
    return compose.Context(
        station=settings.station_name,
        tz=ZoneInfo(loc.timezone),
        web_address=settings.web_address,
        latitude=round(loc.latitude, 2) if loc.latitude is not None else None,
        longitude=round(loc.longitude, 2) if loc.longitude is not None else None,
        min_conf=det.min_conf,
        slope=det.slope,
        hop_seconds=det.hop_seconds,
        photo=compose.photo_address(con) if con is not None and settings.photos else None,
    )


def sender(
    data,
    station: str,
    tz: ZoneInfo,
    *,
    formats: fmt.Formats | None = None,
    settings=None,
    opener=None,
    notifier=None,
    mqtt_client=None,
    webpush=None,
    mailer=None,
):
    """The real ``send`` for deliver(): composes messages (in the target's own words, where it has
    any) and hands them to each kind's channel, with times and numbers written the station's way
    (``formats``; worked out from its settings when not given)."""
    extra = {} if opener is None else {"opener": opener}
    settings = settings or data.load()
    formats = formats or fmt.station_formats(settings)

    def news(target: Target, items: list[dict]) -> tuple[dict, object]:
        """The message for these birds, and the picture to send along (a file, or None)."""
        from .. import photos
        from ..store import connect

        con = connect(data.db_path)
        try:
            ctx = context(settings, con)
            message = compose.news_message(
                items,
                station,
                tz,
                context=ctx,
                templates={k: target.config.get(k) for k in compose.TEMPLATE_FIELDS},
            )
            picture = None
            if target.config.get("photo") and settings.photos and len(items) == 1:
                picture = photos.photo_file(con, data, items[0]["species_id"], "large")
        finally:
            con.close()
        return message, picture

    def send(target: Target, kind: str, payload, outbox_id: int) -> None:
        if kind == "upload":
            from ..store import connect

            clip = _clip_path(data, payload["event_id"])
            if clip is None:
                raise channels.NotYet("The recording isn't there yet.")

            def remember(soundscape_id: int) -> None:
                con = connect(data.db_path)
                try:
                    payload["soundscape_id"] = soundscape_id
                    con.execute(
                        "UPDATE outbox SET payload = ? WHERE id = ?", (json.dumps(payload), outbox_id)
                    )
                finally:
                    con.close()

            channels.birdweather(target, payload, clip=clip, remember=remember, **extra)
            return
        if target.kind == "monitor":
            channels.ping(target, **extra)
            return
        message, picture = news(target, payload) if kind == "news" else (payload, None)
        message = fmt.fill_deep(message, formats)
        if target.kind == "phone":
            from . import push

            new = time.time() * 1000 - target.created_utc_ms < push.NEW_MS
            phone = target.secret.get("push")
            push.to_phone(SecretStore(data.root), phone, message, new=new, webpush=webpush)
        elif target.kind == "email":
            how = {} if mailer is None else {"mailer": mailer}
            channels.email(target, message, station=station, picture=picture, **how)
        elif target.kind == "webhook":
            channels.webhook(target, message, station=station, **extra)
        elif target.kind == "apprise":
            channels.apprise(target, message, station=station, notifier=notifier, attach=picture)
        elif target.kind == "mqtt":
            channels.mqtt(target, message, station=station, client_factory=mqtt_client)
        elif target.kind == "push":
            from ..store import connect
            from . import push

            if picture is not None:  # the browser fetches it from the station, as the app does
                message = {**message, "image": f"/api/v2/species/{payload[0]['species_id']}/photo?size=large"}
            con = connect(data.db_path)
            try:
                push.send(
                    con, SecretStore(data.root), message, now_ms=int(time.time() * 1000), webpush=webpush
                )
            finally:
                con.close()
        else:
            raise channels.ChannelError(f"{target.kind} isn't ready yet.")

    return send


def last_sound(status: dict) -> int | None:
    """When a microphone or stream the engine listens to last gave it sound, by the engine's own last
    word (``engine.status``). None when none of them is giving any."""
    heard = (s.get("last_audio_utc_ms") for s in status.get("sources") or [] if s.get("state") == "running")
    return max((int(ms) for ms in heard if ms is not None), default=None)


def listening(con: sqlite3.Connection, now_ms: int) -> bool:
    """Whether the engine is up and doing as it was told, by its own last word: hearing sound from
    at least one microphone or stream (a station whose only stream has gone quiet hears nothing,
    and that is the alarm), or holding off because someone paused it from the app (a pause that
    was asked for is no alarm)."""
    row = con.execute("SELECT value FROM meta WHERE key = 'engine.status'").fetchone()
    if row is None:
        return False
    try:
        status = json.loads(row[0])
    except ValueError:
        return False
    fresh = now_ms - int(status.get("updated_utc_ms") or 0) < HEALTHY_MS
    if not (status.get("running") and fresh and not status.get("waiting")):
        return False
    if (status.get("paused") or {}).get("by") == "pause":
        return True  # (with nothing to listen to, or every microphone turned off, it hears nothing: an alarm)
    heard = last_sound(status)
    return heard is not None and now_ms - heard < HEARD_MS


def tell_monitors(con: sqlite3.Connection, targets: list[Target], now_ms: int, *, opener=None) -> int:
    """Tell each uptime monitor the station is listening, when its time has come round again.
    Nothing is said while the station isn't listening: that silence is the alarm."""
    due = [
        t
        for t in targets
        if t.kind == "monitor"
        and t.enabled
        and t.set_up
        and now_ms - (t.last_sent_utc_ms or 0)
        >= int(t.config.get("every_minutes", MONITOR_MINUTES)) * 60_000 - 5_000
    ]
    if not due or not listening(con, now_ms):
        return 0
    told = 0
    extra = {} if opener is None else {"opener": opener}
    for target in due:
        try:
            channels.ping(target, **extra)
        except channels.ChannelError as exc:
            con.execute(
                "UPDATE notify_targets SET failures = failures + 1, last_error = ? WHERE id = ?",
                (redact(str(exc))[:300], target.id),
            )
            continue
        con.execute(
            "UPDATE notify_targets SET failures = 0, last_error = NULL, last_sent_utc_ms = ? WHERE id = ?",
            (now_ms, target.id),
        )
        told += 1
    return told


def _clip_path(data, event_id: int):
    from ..store import connect

    con = connect(data.db_path)
    try:
        row = con.execute(
            "SELECT path FROM clips WHERE event_id = ? ORDER BY id LIMIT 1", (event_id,)
        ).fetchone()
    finally:
        con.close()
    if row is None:
        return None
    path = data.clips / row[0]
    return path if path.is_file() else None


def run(data, *, now_ms: Callable[[], int], send=None, summaries_due: bool = False, opener=None) -> str:
    """The notify job: follow new detections, then send what's due."""
    from ..store import connect

    settings = data.load()
    tz = ZoneInfo(settings.location.timezone)
    con = connect(data.db_path)
    try:
        targets = Targets(con, SecretStore(data.root)).all()
        now = now_ms()
        queued = follow(
            con,
            targets,
            now,
            tz,
            settings.location,
            settings.counting,
            listed_only=settings.alerts.birds == "listed",
            min_hits=settings.detection.min_hits,
            single_hit_conf=settings.detection.single_hit_conf,
        )
        if summaries_due:
            queued += summaries(
                con,
                targets,
                now,
                tz,
                settings.station_name,
                settings.counting,
                (settings.location.latitude, settings.location.longitude),
            )
        if not any(t.enabled for t in targets):
            return "no one to tell"
        formats = fmt.station_formats(settings)
        counts = deliver(
            con,
            targets,
            now,
            tz,
            send or sender(data, settings.station_name, tz, formats=formats, settings=settings),
        )
        monitors = tell_monitors(con, targets, now, opener=opener)
    finally:
        con.close()
    parts = []
    if monitors:
        parts.append("the uptime monitor told")
    if queued:
        parts.append(f"{queued} queued")
    if counts["sent"]:
        parts.append(f"{counts['sent']} sent")
    if counts["failed"]:
        parts.append(f"{counts['failed']} to try again")
    if counts["waiting"]:
        parts.append(f"{counts['waiting']} waiting (quiet hours or the hourly limit)")
    return ", ".join(parts) or "nothing new"


def send_test(data, target: Target, station: str, tz: ZoneInfo, **channel_kwargs) -> None:
    """Send a test straight away (for the Test button); raises ChannelError when it doesn't go."""
    if not target.set_up:
        raise channels.ChannelError(SET_UP_AGAIN)
    if target.kind == "birdweather":
        raise channels.ChannelError(
            "BirdWeather only accepts real detections. The next one will show up there."
        )
    send = sender(data, station, tz, **channel_kwargs)
    if any((target.config.get(k) or "").strip() for k in compose.TEMPLATE_FIELDS):
        # It has wording of its own: send a bird in those words, so the test shows what will come.
        from ..store import connect

        con = connect(data.db_path)
        try:
            sample = compose.sample_item(con)
        finally:
            con.close()
        send(target, "news", [sample], 0)
        return
    send(target, "test", compose.test_message(station), 0)


def last_evening(now_ms: int, tz: ZoneInfo, at: tuple[int, int]) -> dt.date:
    """The day whose evening, from this hour and minute, was the last to begin."""
    now = from_utc_ms(now_ms, tz)
    return now.date() - dt.timedelta(days=int((now.hour, now.minute) < at))


def queue_summaries(data, *, now_ms: int, at: tuple[int, int]) -> str:
    """The evening job: queue the day's summary (and on Sundays the week's report) for delivery. A
    station that was off that evening does it when it is on again: it is then still that day's
    summary, never one of the few hours since midnight."""
    from ..store import connect

    settings = data.load()
    tz = ZoneInfo(settings.location.timezone)
    con = connect(data.db_path)
    try:
        targets = Targets(con, SecretStore(data.root)).all()
        queued = summaries(
            con,
            targets,
            now_ms,
            tz,
            settings.station_name,
            settings.counting,
            (settings.location.latitude, settings.location.longitude),
            day=last_evening(now_ms, tz, at),
        )
    finally:
        con.close()
    return f"{queued} summaries queued" if queued else "no summaries wanted"
