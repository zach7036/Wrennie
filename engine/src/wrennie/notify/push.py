"""Alerts to browsers and installed apps (Web Push), with the station's own VAPID keys.

A browser that asks for alerts gives the station an address at its push service (Google's,
Mozilla's, Apple's) and two keys; the station encrypts each alert to that browser and signs the
request with its VAPID key, so only that browser can read it and only this station could have sent
it. The keys are made the first time they're needed and kept in secrets.json. Needs the ``push``
extra (pywebpush). A browser only offers push over https or on the station itself: opened at a plain
http address at home, a computer is asked by a page of Wrennie's website instead (alerts.html there,
over https), which hands what the browser answers straight to the station's own page.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import sqlite3
from collections.abc import Callable

from ..config import SecretStore
from .channels import ChannelError, NoOne

# Push services want to know who to ask about a sender, and Apple's turns away one that isn't a real
# address: this is where Wrennie's makers are, and says nothing about the station.
CONTACT = "https://zach7036.github.io"
# A push service carries about 4,000 bytes once encrypted; this leaves room for that wrapping.
PAYLOAD_MAX = 3000
TIMEOUT_S = 15  # for one browser's push service: everything the station sends or fetches takes turns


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
        "SELECT p.id, p.endpoint, p.p256dh, p.auth FROM push_subscriptions p "
        "LEFT JOIN users u ON u.id = p.user_id WHERE coalesce(u.disabled, 0) = 0"
    ).fetchall()
    if not rows:
        raise NoOne("No phone or browser has alerts turned on.")
    if webpush is None:
        if not available():
            raise ChannelError("Push isn't installed on the station (install Wrennie with its 'push' extra).")
        from pywebpush import webpush as send_one

        webpush = send_one
    vapid = keys(secrets)
    told = {"title": message["title"], "body": message["body"], "path": message.get("path", "/")}
    if message.get("image"):
        told["image"] = message["image"]  # the bird's photo, fetched from the station itself
    body = fitted(told)
    reached = 0
    errors = []
    for sub_id, endpoint, p256dh, auth in rows:
        try:
            webpush(
                subscription_info={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
                data=body,
                vapid_private_key=vapid["private"],
                vapid_claims={"sub": CONTACT},
                ttl=6 * 3600,
                timeout=TIMEOUT_S,
            )
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (404, 410):  # the browser unsubscribed, or the app was removed
                con.execute("DELETE FROM push_subscriptions WHERE id = ?", (sub_id,))
            else:
                con.execute("UPDATE push_subscriptions SET failures = failures + 1 WHERE id = ?", (sub_id,))
                errors.append(str(exc)[:120])
            continue
        con.execute(
            "UPDATE push_subscriptions SET last_used_utc_ms = ?, failures = 0 WHERE id = ?", (now_ms, sub_id)
        )
        reached += 1
    if not reached and not errors:
        raise NoOne("No phone or browser has alerts turned on.")
    if not reached:
        raise ChannelError(f"No phone or browser could be reached: {errors[0]}")
    return reached
