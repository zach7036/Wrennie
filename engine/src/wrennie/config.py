"""Changing the station's settings while it runs.

``SettingsStore`` keeps ``wrennie.json`` with a revision number, so two people saving at once can't
quietly overwrite each other, and says what a change affects (``plan``). ``SecretStore`` keeps what
must never be shown back (a stream's password, later notification keys) in ``secrets.json``,
readable only by the station's user; the API only ever says whether one is set. A password typed
into a stream's address (``rtsp://user:pass@camera``) is moved into the secret store on saving, and
``redact`` takes credentials out of anything the station reports.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import quote, unquote

from pydantic import ValidationError

from .settings import DataDir, Settings

SECRETS_FILE = "secrets.json"

# scheme://user[:password]@ at the start of a URL, or anywhere inside a message. The address's host
# follows its last "@" before the path, as ffmpeg reads it: a password may have an "@" of its own.
_CREDENTIALS = re.compile(
    r"(?P<scheme>\b[a-z][a-z0-9+.-]*://)(?P<user>[^/?#@:\s]+)(?::(?P<password>[^/?#\s]*))?@", re.I
)

# A camera's stream: many take the password in the address itself, as part of the path
# (/user=admin&password=...&channel=1), after a "?", or as one long key. Nothing past the host is said.
_CAMERA = re.compile(
    r"(?P<host>\b(?:rtsps?|rtmps?|rtp|srt|mms)://(?:\*\*\*@)?(?:\[[^\]\s]*\]|[^/?#\s:'\"]+)(?::\d+)?)[/?#][^\s'\"]*",
    re.I,
)
# The same, in any other kind of address: what follows a name like these.
_IN_ADDRESS = re.compile(
    r"(?P<name>[/?&;](?:user(?:name)?|usr|login|pass(?:word|wd)?|pwd|psw|secret|token|auth|(?:api_?)?key|sig(?:nature)?)=)"
    r"[^&;/#\s'\"]*",
    re.I,
)

# Where something is, in whatever the station says of it: what follows a URL's kind, an e-mail address,
# a computer's number, a name that couldn't be looked up. (This computer's own says nothing.)
_HERE = r"(?!(?:localhost|127\.0\.0\.1|0\.0\.0\.0)(?![\w.-]))"
_WHERE = (
    (re.compile(rf"(\b[a-z][a-z0-9+.-]*://){_HERE}[^\s'\"<>]+", re.I), r"\1…"),
    (re.compile(r"[^\s'\"<>:,;()\[\]]+@[\w-]+(?:\.[\w-]+)+"), "…"),
    (re.compile(rf"(?<![\w.]){_HERE}\d{{1,3}}(?:\.\d{{1,3}}){{3}}(?![\w.]*\w)"), "…"),
    (re.compile(r"(\bhostname )[^\s:;,]+", re.I), r"\1…"),
)


def redact(text: str) -> str:
    """``text`` with what's private in any address left out: a user name and password in front of the
    host, a password among what follows it, and everything past a camera's host."""
    if not text or "://" not in text:
        return text
    text = _CREDENTIALS.sub(lambda m: f"{m.group('scheme')}***@", text)
    # (ffmpeg ends an address with a colon when its reason follows.)
    text = _CAMERA.sub(lambda m: f"{m.group('host')}/…{':' if m.group(0).endswith(':') else ''}", text)
    return re.sub(
        r"\b[a-z][a-z0-9+.-]*://[^\s'\"]+",
        lambda m: _IN_ADDRESS.sub(lambda p: f"{p.group('name')}***", m.group(0)),
        text,
        flags=re.I,
    )


def without_addresses(text: str, hosts: Iterable[str] = ()) -> str:
    """``text`` with every address in it left out, and wherever one of ``hosts`` is named alone: for
    whoever may know how the station does, but not where its cameras and the rest of it are."""
    for pattern, kept in _WHERE:
        text = pattern.sub(kept, text)
    for host in sorted(set(hosts), key=len, reverse=True):
        text = re.sub(rf"(?<![\w.-]){re.escape(host)}(?![\w-])", "…", text, flags=re.I)
    return text


def split_credentials(url: str) -> tuple[str, str | None, str | None]:
    """(the URL without credentials, the user name, the password) for ``rtsp://user:pass@host/...``."""
    m = _CREDENTIALS.match(url.strip())
    if not m:
        return url.strip(), None, None
    user = unquote(m.group("user"))
    password = unquote(m.group("password")) if m.group("password") is not None else None
    return m.group("scheme") + url.strip()[m.end() :], user, password


def with_credentials(url: str, username: str | None, password: str | None) -> str:
    """The URL with the user name and password put back in (for handing to ffmpeg)."""
    if not username:
        return url
    clean, _, _ = split_credentials(url)
    scheme, sep, rest = clean.partition("://")
    if not sep:
        return clean
    auth = quote(username, safe="") + (f":{quote(password, safe='')}" if password else "")
    return f"{scheme}://{auth}@{rest}"


class SecretStore:
    """``<data>/secrets.json``: ``{"sources": {"<name>": {"username": ..., "password": ...}},
    "targets": {"<id>": {...}}}``."""

    def __init__(self, root: Path) -> None:
        self.path = Path(root) / SECRETS_FILE

    def load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        tmp.replace(self.path)

    def source(self, name: str) -> dict:
        return self.load().get("sources", {}).get(name, {})

    def camera(self) -> dict:
        """The user name and password of the camera whose still is the station's picture."""
        return self.load().get("camera", {})

    def listening(self) -> dict:
        """The listening address other apps play the microphone from: the hash of its key and when
        it was made (``{}`` when there is none). The key itself is never kept."""
        return self.load().get("listening", {})

    def set_listening(self, values: dict | None) -> None:
        data = self.load()
        if values:
            data["listening"] = values
        else:
            data.pop("listening", None)
        self.save(data)

    def home_assistant(self) -> dict:
        """What Home Assistant needs that mustn't be shown: ``{"token": ...}``."""
        return self.load().get("home_assistant", {})

    def target(self, target_id: int) -> dict:
        """A notification target's secrets (a webhook's address and key, a token, a password)."""
        return self.load().get("targets", {}).get(str(target_id), {})

    def set_target(self, target_id: int, values: dict | None) -> None:
        """Replace a target's secrets (None forgets them)."""
        data = self.load()
        targets = data.setdefault("targets", {})
        if values:
            targets[str(target_id)] = values
        else:
            targets.pop(str(target_id), None)
        self.save(data)

    def mtime(self) -> float:
        try:
            return self.path.stat().st_mtime
        except FileNotFoundError:
            return 0.0


class StaleSettings(Exception):
    """Someone saved the settings since these were loaded."""


TOKEN_MAX = 2000  # a long-lived access token is a few hundred characters


class SettingsRejected(ValueError):
    """The settings don't validate; ``errors`` says which fields, in plain words."""

    def __init__(self, errors: list[dict]) -> None:
        super().__init__("Some settings need fixing.")
        self.errors = errors


# What a change to each setting affects, most specific first (see plan()).
EFFECTS: list[tuple[str, str]] = [
    ("station_name", "api"),
    ("live_audio", "api"),
    ("photos", "api"),
    ("weather", "api"),
    ("sound_check", "api"),
    ("classic_url", "api"),
    ("demo", "api"),
    ("appearance", "api"),
    ("alerts", "api"),
    ("review", "api"),
    ("updates", "api"),
    ("detailed_logs", "api"),
    ("pause", "sources"),
    ("home_assistant", "api"),
    ("front_page", "api"),
    ("web_address", "api"),
    ("location", "location"),
    ("counting", "counting"),
    ("storage.clip_codec", "clips"),
    ("storage.clip_seconds", "detector"),
    ("storage", "api"),
    ("detection.language", "names"),
    ("detection.min_conf", "detector"),
    ("detection.hop_seconds", "detector"),
    ("detection.gap_seconds", "detector"),
    ("detection.min_hits", "detector"),
    ("detection.single_hit_conf", "detector"),
    ("detection.privacy_threshold", "detector"),
    ("detection.other_sounds", "detector"),
    ("detection.counts_from", "lines"),
    ("detection.aside_under", "lines"),
    ("detection.leave_out_absent", "leaves_out"),
    ("detection", "model"),  # the model itself, its slope and threads
    ("model_dir", "model"),
    ("sources", "sources"),
]
WHAT = {
    "api": "The app shows the change at once.",
    "location": "Sunrise times, local dates and the birds expected here are worked out again.",
    "counting": "Visits, returns and rarities are counted the new way everywhere; Insights are worked out again.",
    "clips": "New recordings are saved in the new format.",
    "names": "Bird names switch language for new detections.",
    "detector": "Listening carries on with the new thresholds.",
    "lines": "What the station has heard is gone through again: some birds may start or stop counting.",
    "leaves_out": "Which birds the station listens for changes from now on. Nothing already heard changes.",
    "model": "The station loads the model again (the old one stays if the new one can't load).",
    "sources": "Changed microphones and streams restart; the others keep listening.",
}


def _flat(value, prefix: str = "") -> dict[str, object]:
    if isinstance(value, dict):
        out: dict[str, object] = {}
        for k, v in value.items():
            out.update(_flat(v, f"{prefix}{k}."))
        return out
    return {prefix.rstrip("."): value}


def changed_fields(old: Settings, new: Settings) -> list[str]:
    a = _flat({k: v for k, v in old.model_dump(mode="json").items() if k != "revision"})
    b = _flat({k: v for k, v in new.model_dump(mode="json").items() if k != "revision"})
    return sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))


def plan(old: Settings, new: Settings, *, secrets_changed: bool = False) -> list[str]:
    """What applying ``new`` over ``old`` involves: some of api, location, counting, clips, names,
    detector, lines, model and sources (in that order)."""
    effects: set[str] = set()
    for field in changed_fields(old, new):
        for prefix, effect in EFFECTS:
            if field == prefix or field.startswith(prefix + "."):
                effects.add(effect)
                break
    if secrets_changed:
        effects.add("sources")
    order = [
        "api",
        "location",
        "counting",
        "clips",
        "names",
        "detector",
        "lines",
        "leaves_out",
        "model",
        "sources",
    ]
    return [e for e in order if e in effects]


def _plain_errors(exc: ValidationError) -> list[dict]:
    out = []
    for err in exc.errors():
        field = ".".join(str(p) for p in err["loc"])
        message = err["msg"].removeprefix("Value error, ")
        out.append({"field": field, "message": message[:1].upper() + message[1:]})
    return out


class SettingsStore:
    def __init__(self, data: DataDir, secrets: SecretStore | None = None) -> None:
        self.data = data
        self.secrets = secrets or SecretStore(data.root)

    def current(self) -> Settings:
        return self.data.load()

    def mtime(self) -> float:
        try:
            return self.data.settings_path.stat().st_mtime
        except FileNotFoundError:
            return 0.0

    def set(self, **fields) -> Settings:
        """Change a few settings from one of the app's own actions (pausing listening), as one more
        revision: the listening engine takes it up like any other change."""
        old = self.current()
        new = Settings.model_validate({**old.model_dump(mode="json"), **fields, "revision": old.revision + 1})
        self.data.save(new)
        return new

    def update(self, changes: dict, revision: int) -> tuple[Settings, Settings, list[str], list[str]]:
        """Save ``changes`` (the whole editable settings, as the API sends them) over revision
        ``revision``. Returns (old, new, effects, changed fields). Stream passwords go to the secret
        store: ``password`` None keeps the one set, "" clears it, anything else sets it."""
        old = self.current()
        if revision != old.revision:
            raise StaleSettings
        body = {k: v for k, v in changes.items() if k not in ("revision", "applied_revision")}
        secrets = self.secrets.load()
        stored = secrets.get("sources", {})
        kept: dict[str, dict] = {}
        # A stream given another name is known by its address: its password stays its own.
        names = {str(src.get("name", "")) for src in body.get("sources", []) or []}
        renamed = {s.url: stored[s.name] for s in old.sources if s.name in stored and s.name not in names}
        sources = []
        for src in body.get("sources", []) or []:
            src = dict(src)
            username, password = src.pop("username", None), src.pop("password", None)
            src.pop("password_set", None)
            if src.get("kind") == "stream" and src.get("url"):
                clean, url_user, url_password = split_credentials(src["url"])
                src["url"] = clean
                username = username or url_user
                password = url_password if url_password is not None else password
            name = str(src.get("name", ""))
            previous = stored.get(name) or renamed.get(src.get("url"), {})
            entry = {
                "username": (username if username is not None else previous.get("username")) or None,
                "password": previous.get("password") if password is None else (password or None),
            }
            if entry["username"] or entry["password"]:
                kept[name] = entry
            sources.append(src)
        body["sources"] = sources
        # Home Assistant's token, the same way: None keeps the one set, "" forgets it.
        assistant = dict(body.get("home_assistant") or {})
        token = assistant.pop("token", None)
        assistant.pop("token_set", None)
        if "home_assistant" in body:
            body["home_assistant"] = assistant
        had = (secrets.get("home_assistant") or {}).get("token") or None
        if token is not None and (not isinstance(token, str) or len(token) > TOKEN_MAX):
            raise SettingsRejected(
                [{"field": "home_assistant.token", "message": "That doesn’t look like an access token."}]
            )
        has = had if token is None else (token.strip() or None)
        # The camera's user name and password, like a stream's: typed apart or inside the address;
        # a password of None keeps the one set, "" forgets it.
        front = dict(body.get("front_page") or {})
        cam_user, cam_password = front.pop("camera_username", None), front.pop("camera_password", None)
        front.pop("camera_password_set", None)
        if front.get("camera_url"):
            clean, url_user, url_password = split_credentials(str(front["camera_url"]))
            front["camera_url"] = clean
            cam_user = cam_user or url_user
            cam_password = url_password if url_password is not None else cam_password
        if "front_page" in body:
            body["front_page"] = front
        cam_had = {k: v for k, v in (secrets.get("camera") or {}).items() if v}
        cam_has = {
            "username": (cam_user if cam_user is not None else cam_had.get("username")) or None,
            "password": cam_had.get("password") if cam_password is None else (cam_password or None),
        }
        cam_has = {k: v for k, v in cam_has.items() if v} if "front_page" in body else cam_had
        try:
            new = Settings.model_validate({**body, "revision": old.revision + 1})
        except ValidationError as exc:
            raise SettingsRejected(_plain_errors(exc)) from exc
        if not new.front_page.camera_url:
            cam_has = {}  # no camera: nothing of its to keep
        secrets_changed = kept != stored
        effects = plan(old, new, secrets_changed=secrets_changed)
        fields = changed_fields(old, new) + (["sources.credentials"] if secrets_changed else [])
        if has != had:
            fields.append("home_assistant.token")
            effects = effects or ["api"]
        if cam_has != cam_had:
            fields.append("front_page.camera_credentials")
            effects = effects or ["api"]
        if secrets_changed or has != had or cam_has != cam_had:
            saved = {**secrets, "sources": kept}
            if has:
                saved["home_assistant"] = {"token": has}
            else:
                saved.pop("home_assistant", None)
            if cam_has:
                saved["camera"] = cam_has
            else:
                saved.pop("camera", None)
            self.secrets.save(saved)
        self.data.save(new)
        return old, new, effects, fields


def public_settings(settings: Settings, secrets: SecretStore, *, applied_revision: int | None) -> dict:
    """Everything an admin can edit, with secrets replaced by whether they're set."""
    body = settings.model_dump(mode="json")
    stored = secrets.load().get("sources", {})
    sources = []
    for src in body["sources"]:
        # A password written into the address by hand is never shown either.
        clean, url_user, url_password = split_credentials(src.get("url", ""))
        saved = stored.get(src["name"], {})
        sources.append(
            {
                **src,
                "url": clean,
                "username": saved.get("username") or url_user,
                "password_set": bool(saved.get("password") or url_password),
            }
        )
    body["sources"] = sources
    body["home_assistant"]["token_set"] = bool((secrets.load().get("home_assistant") or {}).get("token"))
    camera = secrets.load().get("camera") or {}
    body["front_page"]["camera_username"] = camera.get("username")
    body["front_page"]["camera_password_set"] = bool(camera.get("password"))
    body["applied_revision"] = applied_revision
    return body
