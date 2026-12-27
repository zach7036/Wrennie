"""Alerts to browsers and phones (Web Push), with the station's own VAPID keys.

A browser that asks for alerts gives the station an address at its push service (Google's,
Mozilla's, Apple's) and two keys; the station encrypts each alert to that browser and signs the
request with its VAPID key, so only that browser can read it and only this station could have sent
it. The keys are made the first time they're needed and kept in secrets.json. Needs the ``push``
extra (pywebpush). A browser only offers push over https or on the station itself: opened at a plain
http address at home, a computer is asked by a page of Wrennie's website instead (alerts.html there,
over https), which hands what the browser answers straight to the station's own page. A phone is asked
by another page there (phone.html; phones.py has how its answer comes back), and is a place of its
own among the targets.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import logging
import sqlite3
import time
from collections.abc import Callable
from urllib.parse import urlsplit

from ..config import SecretStore
from .channels import ChannelError, NoOne

log = logging.getLogger("wrennie.notify")

# Push services want to know who to ask about a sender, and Apple's turns away one that isn't a real
# address: this is where Wrennie's makers are, and says nothing about the station.
CONTACT = "https://zach7036.github.io"
# A push service carries about 4,000 bytes once encrypted; this leaves room for that wrapping.
PAYLOAD_MAX = 3000
TIMEOUT_S = 15  # for one browser's push service: everything the station sends or fetches takes turns
KEPT_S = 6 * 3600  # how long a push service holds an alert for a phone or computer that is off
GONE = (404, 410)  # what a push service says of a browser that doesn't take alerts any more
# Google's says it of a browser that has only just asked, too: of about one in five, for up to ten
# seconds (tried in December 2026). So a new one is asked about again before it is believed.
NEW_MS = 10 * 60_000
NEW_WAITS_S = (1, 2, 3, 4, 6, 8)
# Whose push service an address is at, as people say it.
SERVICES = {
    "push.apple.com": "Apple",
    "googleapis.com": "Google",
    "mozilla.com": "Mozilla",
    "windows.com": "Microsoft",
}


def available() -> bool:
    return importlib.util.find_spec("pywebpush") is not None


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def keys(secrets: SecretStore) -> dict:
    """The station's VAPID keys: {"private": PEM, "public": base64url}, made on first use."""
    stored = secrets.load()
    vapid = stored.get("vapid")
    if vapid and vapid.get("private") and vapid.get("public"):
        return vapid
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    private = ec.generate_private_key(ec.SECP256R1())
    vapid = {
        "private": private.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ).decode(),
        "public": _b64url(
            private.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
            )
        ),
    }
    stored = secrets.load()  # again, in case something else saved meanwhile
    stored["vapid"] = vapid
    secrets.save(stored)
    return vapid


def _signing_key(pem: str) -> str:
    """The station's private key the way pywebpush takes one: the bare 32 bytes, in base64url. (Given
    the PEM it is kept as, it says "Could not deserialize key data" and sends nothing.)"""
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    number = load_pem_private_key(pem.encode(), None).private_numbers().private_value
    return _b64url(number.to_bytes(32, "big"))


def subscribe(
    con: sqlite3.Connection, user_id: int | None, endpoint: str, p256dh: str, auth: str, now_ms: int
) -> None:
    con.execute(
        "INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth, created_utc_ms) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT (endpoint) DO UPDATE SET user_id = excluded.user_id, p256dh = excluded.p256dh, auth = excluded.auth",
        (user_id, endpoint, p256dh, auth, now_ms),
    )


def unsubscribe(con: sqlite3.Connection, endpoint: str) -> bool:
    return con.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint,)).rowcount > 0


def known(con: sqlite3.Connection, endpoint: str) -> bool:
    """Whether the browser at ``endpoint`` is one that gets alerts."""
    return (
        con.execute("SELECT 1 FROM push_subscriptions WHERE endpoint = ?", (endpoint,)).fetchone() is not None
    )


def devices(con: sqlite3.Connection) -> int:
    """How many browsers get alerts (but none of a person whose account is disabled)."""
    return con.execute(
        "SELECT count(*) FROM push_subscriptions p LEFT JOIN users u ON u.id = p.user_id "
        "WHERE coalesce(u.disabled, 0) = 0"
    ).fetchone()[0]


def fitted(told: dict, limit: int = PAYLOAD_MAX) -> str:
    """``told`` as the JSON a browser gets, its body shortened until the whole fits what a push
    service will carry (a long message of someone's own wording, or a very busy dawn)."""
    told = dict(told)
    told["title"] = told["title"][:200]
    body = json.dumps(told)
    while len(body) > limit and len(told["body"]) > 1:
        told["body"] = told["body"][: max(1, len(told["body"]) * 3 // 4)].rstrip() + "…"
        body = json.dumps(told)
    return body


def _teller(
    secrets: SecretStore, message: dict, webpush: Callable | None, url: str | None = None
) -> Callable[..., None]:
    """Sends ``message`` to one browser, given its address and its two keys. ``url`` is where a press
    on it leads, when that isn't ``path`` at the address the browser already knows. ``new``: whether
    the browser asked only minutes ago."""
    if webpush is None:
        if not available():
            raise ChannelError("Push isn't installed on the station (install Wrennie with its 'push' extra).")
        from pywebpush import webpush as send_one

        webpush = send_one
    key = _signing_key(keys(secrets)["private"])
    told = {"title": message["title"], "body": message["body"], "path": message.get("path", "/")}
    if url:
        told["url"] = url
    if message.get("image"):
        told["image"] = message["image"]  # the bird's photo, fetched from the station itself
    body = fitted(told)

    def tell(endpoint: str, p256dh: str, auth: str, new: bool) -> None:
        for wait in (*NEW_WAITS_S, None) if new else (None,):
            try:
                webpush(
                    subscription_info={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
                    data=body,
                    vapid_private_key=key,
                    vapid_claims={"sub": CONTACT},
                    ttl=KEPT_S,
                    timeout=TIMEOUT_S,
                    headers={"Urgency": "high"},  # now, and not when the phone next wakes up by itself
                )
                return
            except Exception as exc:
                if wait is None or _status(exc) not in GONE:
                    raise
                time.sleep(wait)

    return tell


def _status(exc: Exception) -> int | None:
    return getattr(getattr(exc, "response", None), "status_code", None)


def _why(exc: Exception, endpoint: str) -> str:
    """Why an alert didn't go, in plain words; the station's log has the rest."""
    host = urlsplit(endpoint).hostname or ""
    maker = next((name for end, name in SERVICES.items() if host == end or host.endswith(f".{end}")), None)
    service = f"{maker}'s alert service" if maker else "The browser's alert service"
    if status := _status(exc):
        log.warning("%s answered %s: %s", host, status, str(exc)[:300])
        return f"{service} didn't take the alert ({status})."
    log.warning("no alert to %s: %s", host, type(exc).__name__, exc_info=exc)
    if isinstance(exc, OSError):  # (every way requests has of not getting through is one)
        return f"{service} couldn't be reached. Check the station's internet connection."
    return "The station couldn't prepare the alert. Check its logs for details."


def to_phone(
    secrets: SecretStore,
    phone: dict | None,
    message: dict,
    *,
    new: bool = False,
    webpush: Callable | None = None,
) -> None:
    """Send ``message`` to one phone: ``phone`` is what its browser answered, {endpoint, p256dh, auth}.
    A press on it opens the station at its web address, where it has one: a phone is often not at home."""
    if not phone:  # (one from a trial version, which used another app)
        raise ChannelError("Phones are now set up in a different way. Remove this one, then set it up again.")
    tell = _teller(secrets, message, webpush, message.get("url"))
    try:
        tell(phone["endpoint"], phone["p256dh"], phone["auth"], new)
    except Exception as exc:
        if _status(exc) in GONE:
            raise ChannelError(
                "This phone stopped accepting alerts. Remove it here, then set it up again."
            ) from exc
        raise ChannelError(_why(exc, phone["endpoint"])) from exc


def send(
    con: sqlite3.Connection,
    secrets: SecretStore,
    message: dict,
    *,
    now_ms: int,
    webpush: Callable | None = None,
) -> int:
    """Send ``message`` to every browser that asked (but none of a person whose account is disabled).
    Returns how many it reached; browsers whose subscription has ended are forgotten. Raises NoOne
    when there is none to send to, and ChannelError when none of them could be reached."""
    rows = con.execute(
        "SELECT p.id, p.endpoint, p.p256dh, p.auth, p.created_utc_ms FROM push_subscriptions p "
        "LEFT JOIN users u ON u.id = p.user_id WHERE coalesce(u.disabled, 0) = 0"
    ).fetchall()
    if not rows:
        raise NoOne("No phone or browser has alerts turned on.")
    tell = _teller(secrets, message, webpush)
    reached = 0
    errors = []
    for sub_id, endpoint, p256dh, auth, since in rows:
        try:
            tell(endpoint, p256dh, auth, now_ms - since < NEW_MS)
        except Exception as exc:
            if _status(exc) in GONE:  # the browser unsubscribed, or the app was removed
                con.execute("DELETE FROM push_subscriptions WHERE id = ?", (sub_id,))
            else:
                con.execute("UPDATE push_subscriptions SET failures = failures + 1 WHERE id = ?", (sub_id,))
                errors.append(_why(exc, endpoint))
            continue
        con.execute(
            "UPDATE push_subscriptions SET last_used_utc_ms = ?, failures = 0 WHERE id = ?", (now_ms, sub_id)
        )
        reached += 1
    if not reached and not errors:
        raise NoOne("No phone or browser has alerts turned on.")
    if not reached:
        raise ChannelError(errors[0])
    return reached
