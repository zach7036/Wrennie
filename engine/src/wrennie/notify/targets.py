"""Where alerts and uploads go: a phone, email, pop-ups in browsers, chat apps and others through
Apprise, a webhook, MQTT (Home Assistant), BirdWeather, and an uptime monitor that hears from the
station while it is listening.
What's secret about each lives in secrets.json, never in the database or the app.

Each place that gets alerts can word them its own way and choose a few things for itself (kept in
``config``): the title and message, how often it hears about the same bird, whether several birds
at once come as one message or one each, whether the bird's photo comes along, and whether it
hears of possible rarities.
"""

from __future__ import annotations

import json
import re
import secrets as tokens
import sqlite3
from dataclasses import dataclass, field

from ..config import SecretStore
from .channels import apprise_addresses, is_apprise_yaml
from .compose import TEMPLATE_FIELDS, TEMPLATE_MAX, unknown

KINDS = ("phone", "email", "push", "apprise", "mqtt", "webhook", "birdweather", "monitor")
# reports: no alerts about birds, only the summary and report it asks for (a bird's own choice
# still counts); unusual: new, rare and returning birds; firsts: those and each bird's first of the
# day; everything: every visit.
LEVELS = ("reports", "unusual", "firsts", "everything")
# Which settings are secret for each kind (the app only learns whether they're set).
SECRET_FIELDS = {
    "phone": ("push",),  # what its browser answered: {endpoint, p256dh, auth}
    "email": ("password",),
    "webhook": ("url", "signing_key"),  # a webhook's address often is its password (Home Assistant's is)
    "apprise": ("urls",),
    "mqtt": ("password",),
    "birdweather": ("token",),
    "push": (),
    "monitor": ("url",),  # an uptime monitor's address is its password too
}
# What each place that gets alerts may choose for itself: its wording (see compose.PLACEHOLDERS),
# the least time between two alerts about the same bird, a message for each bird when several come
# at once (for automations that read one bird a message), the bird's photo, possible rarities.
ALERT_FIELDS = (*TEMPLATE_FIELDS, "gap_minutes", "one_per_bird", "photo", "possible")
CONFIG_FIELDS = {
    "phone": ALERT_FIELDS,
    "email": ("address", "to", "host", "port", "username", *ALERT_FIELDS),
    "webhook": ALERT_FIELDS,
    "apprise": ALERT_FIELDS,
    "mqtt": ("host", "port", "username", "topic", "tls", "discovery", *ALERT_FIELDS),
    "birdweather": (),
    "push": ALERT_FIELDS,
    "monitor": ("every_minutes",),
}
GAP_MINUTES = 30  # unless the target says otherwise
MONITOR_MINUTES = 5
NO_ALERTS = ("birdweather", "monitor")  # these hear of no birds: they have none of the choices above
# A program reads what these are sent, so their wording is made for it: never passed on, or taken over.
AUTOMATIONS = ("webhook", "mqtt")
PICTURED = ("email", "push", "apprise")  # where the bird's photo can go along
# What a place can't be sent to without. (MQTT's password is up to its broker.) It is missing when a
# backup without passwords was restored: the station then keeps only those that still fit.
NEEDED = {
    "phone": "push",
    "email": "password",
    "webhook": "url",
    "apprise": "urls",
    "birdweather": "token",
    "monitor": "url",
}
SET_UP_AGAIN = "The station doesn’t have the password or address for this. Remove it, then add it again."
_ADDRESS = re.compile(r"^[!-?A-~]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")  # (plain characters, one @)
_HOST = re.compile(r"^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*$")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_PUSH = {"endpoint": r"https://[^\s/]+/\S{1,950}", "p256dh": r"[\w-]{80,100}=*", "auth": r"[\w-]{16,40}=*"}


class TargetRejected(ValueError):
    """A target's settings don't make sense, in plain words."""


@dataclass
class Target:
    id: int
    kind: str
    name: str
    enabled: bool
    level: str
    daily_summary: bool
    weekly_report: bool
    quiet_from: str | None
    quiet_to: str | None
    config: dict
    failures: int
    paused_until_utc_ms: int | None
    last_error: str | None
    last_sent_utc_ms: int | None
    created_utc_ms: int
    failing_since_utc_ms: int | None = None
    secret: dict = field(default_factory=dict, repr=False)

    @property
    def set_up(self) -> bool:
        """Whether the station has what it takes to send there (see NEEDED)."""
        need = NEEDED.get(self.kind)
        return need is None or bool(self.secret.get(need))

    def public(self) -> dict:
        """For the app: everything but the secrets, which become ``<name>_set``."""
        out = {k: v for k, v in self.__dict__.items() if k != "secret"}
        out["set_up"] = self.set_up
        for name in SECRET_FIELDS[self.kind]:
            out[f"{name}_set"] = bool(self.secret.get(name))
        return out


def _clean_time(value: str | None, label: str) -> str | None:
    if value in (None, ""):
        return None
    if not _TIME.match(value):
        raise TargetRejected(f"{label} should be a time like 22:00.")
    return value


def _quiet(quiet_from: str | None, quiet_to: str | None) -> tuple[str | None, str | None]:
    """Quiet hours as kept: both times or neither. Hours that end when they start are none at all
    (as BirdNET-Pi had them), never a whole day of quiet."""
    quiet_from, quiet_to = _clean_time(quiet_from, "Quiet hours"), _clean_time(quiet_to, "Quiet hours")
    if quiet_from is None or quiet_to is None or quiet_from == quiet_to:
        return None, None
    return quiet_from, quiet_to


def _check(kind: str, config: dict, secret: dict) -> None:
    if kind == "phone":
        told = secret.get("push")
        whole = isinstance(told, dict) and set(told) == set(_PUSH)
        if not whole or not all(re.fullmatch(form, str(told[n]), re.A) for n, form in _PUSH.items()):
            raise TargetRejected("Your phone's answer didn't come through. Start again.")
    elif kind == "email":
        for name in ("address", "to"):
            if (name == "address" or config.get(name)) and not _ADDRESS.match(str(config.get(name) or "")):
                raise TargetRejected("That isn't a whole email address, like name@gmail.com.")
        if not _HOST.match(str(config.get("host") or "")):
            raise TargetRejected("Email needs the mail server's address, like smtp.gmail.com.")
        port = config.get("port", 465)
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise TargetRejected("The mail server's port should be a number like 465.")
        if not secret.get("password"):
            raise TargetRejected("Email needs the app password from your email account.")
    elif kind == "webhook":
        url = secret.get("url", "")
        if not re.match(r"^https?://[^\s/]+", url):
            raise TargetRejected("A webhook needs an address starting with http:// or https://.")
    elif kind == "apprise":
        urls = secret.get("urls") or ""
        if not (is_apprise_yaml(urls) or apprise_addresses(urls)[0]):
            raise TargetRejected(
                "Add at least one Apprise address, like ntfy://mytopic or tgram://token/chat."
            )
    elif kind == "mqtt":
        if not str(config.get("host") or "").strip():
            raise TargetRejected("MQTT needs the broker's address, like homeassistant.local.")
        port = config.get("port") or 1883
        if not isinstance(port, int) or not 1 <= port <= 65535:
            raise TargetRejected("MQTT's port should be a number like 1883.")
    elif kind == "birdweather":
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,100}", secret.get("token") or ""):
            raise TargetRejected("BirdWeather needs the station token from your BirdWeather account.")
    elif kind == "monitor":
        if not re.match(r"^https?://[^\s/]+", secret.get("url") or ""):
            raise TargetRejected("An uptime monitor needs its address, starting with http:// or https://.")
        every = config.get("every_minutes", MONITOR_MINUTES)
        if not isinstance(every, int) or isinstance(every, bool) or not 1 <= every <= 1440:
            raise TargetRejected("How often to tell the monitor should be between 1 minute and a day.")
    if kind not in ("birdweather", "monitor"):
        _check_alerts(config)


def _check_alerts(config: dict) -> None:
    """The wording and choices a place that gets alerts may make for itself."""
    for name in TEMPLATE_FIELDS:
        text = config.get(name)
        if text in (None, ""):
            continue
        if not isinstance(text, str):
            raise TargetRejected("A title or message should be text.")
        if len(text) > TEMPLATE_MAX[name]:
            raise TargetRejected(f"That’s too long. Keep it under {TEMPLATE_MAX[name]} characters.")
        if strangers := unknown(text):
            raise TargetRejected(
                f"{{{strangers[0]}}} isn’t one of the available placeholders. Choose one from the list, or remove the "
                "braces."
            )
    gap = config.get("gap_minutes", GAP_MINUTES)
    if not isinstance(gap, int) or isinstance(gap, bool) or not 0 <= gap <= 1440:
        raise TargetRejected(
            "The time between alerts about the same bird should be between 0 minutes and a day."
        )
    for name in ("one_per_bird", "photo", "possible"):
        if not isinstance(config.get(name, False), bool):
            raise TargetRejected("Choose yes or no.")


class Targets:
    def __init__(self, con: sqlite3.Connection, secrets: SecretStore) -> None:
        self.con = con
        self.secrets = secrets

    def _target(self, row: sqlite3.Row | tuple, stored: dict) -> Target:
        (
            id_,
            kind,
            name,
            enabled,
            level,
            daily,
            weekly,
            qf,
            qt,
            config,
            failures,
            paused,
            error,
            sent,
            created,
            failing,
        ) = row
        return Target(
            id_,
            kind,
            name,
            bool(enabled),
            level,
            bool(daily),
            bool(weekly),
            qf,
            qt,
            json.loads(config or "{}"),
            failures,
            paused,
            error,
            sent,
            created,
            failing,
            stored.get(str(id_), {}),
        )

    _COLUMNS = (
        "id, kind, name, enabled, level, daily_summary, weekly_report, quiet_from, quiet_to, config, failures, "
        "paused_until_utc_ms, last_error, last_sent_utc_ms, created_utc_ms, "
        "failing_since_utc_ms"
    )

    def all(self) -> list[Target]:
        stored = self.secrets.load().get("targets", {})
        rows = self.con.execute(f"SELECT {self._COLUMNS} FROM notify_targets ORDER BY id").fetchall()
        return [self._target(tuple(r), stored) for r in rows]

    def get(self, target_id: int) -> Target | None:
        row = self.con.execute(
            f"SELECT {self._COLUMNS} FROM notify_targets WHERE id = ?", (target_id,)
        ).fetchone()
        return self._target(tuple(row), self.secrets.load().get("targets", {})) if row else None

    def phone_at(self, endpoint: str) -> Target | None:
        """The phone whose browser has this address at its push service, if it is a place already."""
        phones = (t for t in self.all() if t.kind == "phone")
        return next((t for t in phones if (t.secret.get("push") or {}).get("endpoint") == endpoint), None)

    def shared(self, kind: str) -> dict:
        """What a new place of this kind starts with (for ``add``): whatever the places there are have
        all set the same, so that settings made for all of them hold for the next one too. Where they
        differ, it starts with Wrennie's own. A place that hears of no birds, only the reports, isn't
        gone by: a new phone would never say anything, and nobody would know why."""
        if kind in NO_ALERTS:
            return {}
        from .push import devices

        others = [
            t
            for t in self.all()
            if t.kind not in NO_ALERTS and t.level != "reports" and (t.kind != "push" or devices(self.con))
        ]

        def same(places: list[Target], read):
            values = [read(t) for t in places]
            return values[0] if values and all(v == values[0] for v in values) else None

        start: dict = {}
        if level := same(others, lambda t: t.level):
            start["level"] = level
        if quiet := same(others, lambda t: (t.quiet_from, t.quiet_to)):
            start["quiet_from"], start["quiet_to"] = quiet
        if kind != "push":  # (a pop-up is too short for the summary and the report)
            readers = [t for t in others if t.kind != "push"]
            if same(readers, lambda t: t.daily_summary):
                start["daily_summary"] = True
            if same(readers, lambda t: t.weekly_report):
                start["weekly_report"] = True
        config = {}
        gap = same(others, lambda t: t.config.get("gap_minutes", GAP_MINUTES))
        if gap not in (None, GAP_MINUTES):
            config["gap_minutes"] = gap
        if same(others, lambda t: t.config.get("possible", False)):
            config["possible"] = True
        if kind in PICTURED and same(
            [t for t in others if t.kind in PICTURED], lambda t: t.config.get("photo", False)
        ):
            config["photo"] = True
        if kind not in AUTOMATIONS:
            names = (*TEMPLATE_FIELDS, "one_per_bird")
            people = [t for t in others if t.kind not in AUTOMATIONS]
            wording = same(people, lambda t: {n: t.config[n] for n in names if t.config.get(n)})
            config |= wording or {}
        return {**start, "config": config} if config else start

    def add(
        self,
        kind: str,
        name: str,
        *,
        now_ms: int,
        level: str = "unusual",
        daily_summary: bool = False,
        weekly_report: bool = False,
        quiet_from: str | None = None,
        quiet_to: str | None = None,
        config: dict | None = None,
        secret: dict | None = None,
    ) -> int:
        if kind not in KINDS:
            raise TargetRejected("Choose where the alerts should go.")
        if level not in LEVELS:
            raise TargetRejected("Choose which birds to hear about.")
        config = {k: v for k, v in (config or {}).items() if k in CONFIG_FIELDS[kind]}
        secret = {k: v for k, v in (secret or {}).items() if k in SECRET_FIELDS[kind] and v not in (None, "")}
        if kind == "webhook" and not secret.get("signing_key"):
            secret["signing_key"] = tokens.token_urlsafe(24)  # so the receiver can check it came from here
        _check(kind, config, secret)
        quiet_from, quiet_to = _quiet(quiet_from, quiet_to)
        cur = self.con.execute(
            "INSERT INTO notify_targets (kind, name, level, daily_summary, weekly_report, quiet_from, quiet_to, "
            "config, created_utc_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                kind,
                name.strip()[:60] or kind.title(),
                level,
                int(daily_summary),
                int(weekly_report),
                quiet_from,
                quiet_to,
                json.dumps(config),
                now_ms,
            ),
        )
        self.secrets.set_target(cur.lastrowid, secret)
        return cur.lastrowid

    def update(self, target_id: int, changes: dict) -> Target:
        """Change a target. In ``changes["secret"]`` a value of None keeps what's stored, "" forgets it."""
        target = self.get(target_id)
        if target is None:
            raise KeyError(target_id)
        fields = {}
        for key in ("name", "enabled", "level", "daily_summary", "weekly_report", "quiet_from", "quiet_to"):
            if key in changes and changes[key] is not None:
                fields[key] = changes[key]
        if "level" in fields and fields["level"] not in LEVELS:
            raise TargetRejected("Choose which birds to hear about.")
        if "quiet_from" in changes or "quiet_to" in changes:
            fields["quiet_from"], fields["quiet_to"] = _quiet(
                changes.get("quiet_from", target.quiet_from), changes.get("quiet_to", target.quiet_to)
            )
        config = dict(target.config)
        for key, value in (changes.get("config") or {}).items():
            if key not in CONFIG_FIELDS[target.kind]:
                continue
            if value is None or (isinstance(value, str) and key in TEMPLATE_FIELDS and not value.strip()):
                config.pop(key, None)  # back to Wrennie's own
            else:
                config[key] = value
        secret = dict(target.secret)
        for key, value in (changes.get("secret") or {}).items():
            if key not in SECRET_FIELDS[target.kind] or value is None:
                continue
            if value == "":
                secret.pop(key, None)
            else:
                secret[key] = value
        _check(target.kind, config, secret)
        if fields.get("enabled"):
            # Turned back on: start afresh.
            fields.update(paused_until_utc_ms=None, failures=0, failing_since_utc_ms=None, last_error=None)
        fields["config"] = json.dumps(config)
        assignments = ", ".join(f"{k} = ?" for k in fields)
        self.con.execute(
            f"UPDATE notify_targets SET {assignments} WHERE id = ?",
            [int(v) if isinstance(v, bool) else v for v in fields.values()] + [target_id],
        )
        if secret != target.secret:
            self.secrets.set_target(target_id, secret)
        return self.get(target_id)

    def afresh(self, target_id: int) -> Target:
        """Forget that a target was failing, and any pause for it: there is reason to think it works."""
        self.con.execute(
            "UPDATE notify_targets SET failures = 0, failing_since_utc_ms = NULL, last_error = NULL, "
            "paused_until_utc_ms = NULL WHERE id = ?",
            (target_id,),
        )
        return self.get(target_id)

    def remove(self, target_id: int) -> bool:
        target = self.get(target_id)
        if target is not None and target.kind == "push":  # every browser that asked goes with it
            self.con.execute("DELETE FROM push_subscriptions")
        removed = self.con.execute("DELETE FROM notify_targets WHERE id = ?", (target_id,)).rowcount > 0
        self.secrets.set_target(target_id, None)
        return removed
