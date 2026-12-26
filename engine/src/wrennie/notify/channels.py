"""Getting a message to a target: a phone with the ntfy app, email from someone's own account, a
signed webhook, Apprise (chat apps and many others), MQTT for Home Assistant, and uploads to
BirdWeather. Each raises ChannelError in plain words when it can't."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import re
import smtplib
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

from .. import USER_AGENT
from ..config import redact

BIRDWEATHER = "https://app.birdweather.com/api/v1/stations"
NTFY = "https://ntfy.sh"
NTFY_TITLE_MAX, NTFY_BODY_MAX = 800, 3900  # bytes: it takes 1,024 and 4,096, and makes a file of more
# Who an email account is with, as its own people say it.
MAIL_NAMES = {
    "smtp.gmail.com": "Gmail",
    "smtp.mail.yahoo.com": "Yahoo",
    "smtp.aol.com": "AOL",
    "smtp.mail.me.com": "iCloud",
}

# Apprise's addresses, as Apprise reads its own text config (BirdNET-Pi's apprise.txt is one): one
# or more a line, "tag1, tag2=" before an address naming its tags, lines starting with # or ; left
# for comments. An address runs until the next one starts, so the commas inside one
# (mailto://…?to=a@x.com,b@y.com, ntfy://…?tags=bird,owl) stay in it.
_SCHEME = r"[a-z][a-z0-9+.-]{0,31}://"
_TAGS = re.compile(rf"^[a-z0-9,\s_-]*=\s*(?={_SCHEME})", re.I)
_NEXT = re.compile(rf"[\s,]+(?={_SCHEME})", re.I)
_ADDRESS = re.compile(rf"^{_SCHEME}\S", re.I)
# Apprise's YAML config (version:, urls:, include:) is handed to Apprise whole, as BirdNET-Pi did.
_YAML = re.compile(r"^\s*(version|urls|include)\s*:", re.I | re.M)

Opener = Callable[..., object]


class ChannelError(RuntimeError):
    """Why a message didn't go, in words for the Notifications page (secrets taken out)."""


class NotYet(ChannelError):
    """This message can't go yet, for a reason of its own; nothing is wrong with where it goes."""


class NoOne(ChannelError):
    """There is nobody to send it to."""


def signature(key: str, timestamp: str, body: bytes) -> str:
    """What a webhook receiver recomputes to know a message came from this station:
    HMAC-SHA256 of ``<timestamp>.<body>`` with the target's signing key, as ``sha256=<hex>``."""
    digest = hmac.new(key.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _plain(exc: Exception, what: str) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (401, 403):
            return f"{what} turned the station away ({exc.code}): check its token or password."
        if exc.code == 404:
            return f"{what} doesn't know that address (404)."
        return f"{what} answered with an error ({exc.code})."
    text = str(exc).lower()
    if any(
        s in text for s in ("getaddrinfo", "name resolution", "nodename", "no address", "name or service")
    ):
        return f"{what}'s address couldn't be found. Check it, and the station's internet connection."
    if "timed out" in text or "timeout" in text:
        return f"{what} didn't answer in time."
    if "refused" in text:
        return f"{what} refused the connection. Is it running?"
    return redact(f"{what} couldn't be reached: {exc}")


def webhook(target, message: dict, *, station: str, opener: Opener = urllib.request.urlopen) -> None:
    body = json.dumps({"station": station, **message}, separators=(",", ":")).encode()
    stamp = str(int(time.time()))
    request = urllib.request.Request(
        target.secret["url"],
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            "X-Wrennie-Timestamp": stamp,
            "X-Wrennie-Signature": signature(target.secret.get("signing_key", ""), stamp, body),
        },
    )
    try:
        with opener(request, timeout=15) as response:
            status = getattr(response, "status", 200)
            if status >= 300:
                raise ChannelError(f"The webhook answered {status}.")
    except ChannelError:
        raise
    except Exception as exc:
        raise ChannelError(_plain(exc, "The webhook")) from exc


def ping(target, *, opener: Opener = urllib.request.urlopen) -> None:
    """Tell an uptime monitor the station is listening: a plain GET of its address."""
    request = urllib.request.Request(target.secret["url"], headers={"User-Agent": USER_AGENT})
    try:
        with opener(request, timeout=10) as response:
            status = getattr(response, "status", 200)
            if status >= 300:
                raise ChannelError(f"The monitor answered {status}.")
    except ChannelError:
        raise
    except Exception as exc:
        raise ChannelError(_plain(exc, "The monitor")) from exc


def _cut(text: str, limit: int) -> str:
    """``text`` in at most ``limit`` bytes, ending in an ellipsis where it was cut."""
    raw = text.encode()
    return text if len(raw) <= limit else raw[: limit - 3].decode(errors="ignore").rstrip() + "…"


def phone(
    target, message: dict, *, picture: Path | None = None, opener: Opener = urllib.request.urlopen
) -> None:
    """To a phone, through the free ntfy app: whoever has added the station's channel there gets it.
    Tapping it opens the bird, once the station knows its web address."""
    topic = target.secret["topic"]
    told = {"title": _cut(message["title"], NTFY_TITLE_MAX), "message": _cut(message["body"], NTFY_BODY_MAX)}
    if message.get("url"):
        told["click"] = message["url"]

    def send(address: str, data: bytes, method: str) -> None:
        headers = {"User-Agent": USER_AGENT, "Content-Type": "application/octet-stream"}
        request = urllib.request.Request(address, data=data, method=method, headers=headers)
        with opener(request, timeout=20) as response:
            response.read()

    try:
        if picture is not None:
            words = urllib.parse.urlencode({**told, "filename": f"bird{picture.suffix}"})
            try:
                return send(f"{NTFY}/{topic}?{words}", picture.read_bytes(), "PUT")
            except (urllib.error.HTTPError, OSError):
                pass  # (it takes only so many pictures a day: the words matter more)
        send(NTFY, json.dumps({"topic": topic, **told}).encode(), "POST")
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise ChannelError("ntfy.sh has taken all the alerts it will from here for now.") from exc
        raise ChannelError(_plain(exc, "ntfy.sh")) from exc
    except Exception as exc:
        raise ChannelError(_plain(exc, "ntfy.sh")) from exc


def _mailer(host: str, port: int):
    """A connection to a mail server that nobody on the way can read: from the first byte on port
    465, and before anything is said on any other."""
    context = ssl.create_default_context()
    if port == 465:
        return smtplib.SMTP_SSL(host, port, timeout=20, context=context)
    server = smtplib.SMTP(host, port, timeout=20)
    try:
        server.starttls(context=context)
    except Exception:
        server.close()
        raise
    return server


def _mail_trouble(exc: Exception, host: str) -> str:
    who = MAIL_NAMES.get(host, "The mail server")
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return f"{who} didn't accept the password. It takes an app password, not the one you sign in with."
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return f"{who} wouldn't send to that address. Check how it's spelled."
    if isinstance(exc, smtplib.SMTPResponseException):
        return f"{who} wouldn't take the message ({exc.smtp_code})."
    if isinstance(exc, (ssl.SSLError, smtplib.SMTPNotSupportedError)):
        return f"{who} didn't offer a secure connection. Check its address and port."
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return f"{who} hung up. Check its address and port."
    return _plain(exc, who)


def email(target, message: dict, *, station: str, picture: Path | None = None, mailer=_mailer) -> None:
    """By email, sent from someone's own account with an app password (or whatever their mail
    server takes), to themselves or whoever they named."""
    config = target.config
    sender, host = config["address"], config["host"]
    mail = EmailMessage()
    mail["Subject"] = " ".join(message["title"].split())
    mail["From"] = formataddr((" ".join(station.split()), sender))
    mail["To"] = config.get("to") or sender
    mail["Date"] = formatdate()
    mail["Message-ID"] = make_msgid(domain=sender.rsplit("@", 1)[1])
    mail["Auto-Submitted"] = "auto-generated"  # so nothing answers it with "I'm away"
    link = message.get("url")
    mail.set_content(message["body"] + (f"\n\n{link}" if link and link not in message["body"] else "") + "\n")
    if picture is not None:
        kind = {".webp": "webp", ".png": "png"}.get(picture.suffix.lower(), "jpeg")
        mail.add_attachment(
            picture.read_bytes(), maintype="image", subtype=kind, filename=f"bird{picture.suffix}"
        )
    try:
        with mailer(host, int(config.get("port") or 465)) as server:
            server.login(config.get("username") or sender, target.secret["password"])
            server.send_message(mail)
    except Exception as exc:
        raise ChannelError(_mail_trouble(exc, host)) from exc


def is_apprise_yaml(text: str) -> bool:
    """Whether what was given for Apprise is its YAML config rather than addresses."""
    return bool(_YAML.search(text or ""))


def apprise_addresses(text: str) -> tuple[list[str], list[str]]:
    """The addresses in what was given for Apprise, as Apprise reads them (see ``_SCHEME``), and
    the lines left out: an ``include`` (which would read another file or address) and anything
    that isn't an address. Comments and blank lines are neither."""
    addresses: list[str] = []
    left_out: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        line = _TAGS.sub("", line, count=1)
        parts = [p for p in (p.strip(", ") for p in _NEXT.split(line)) if p]
        if parts and all(_ADDRESS.match(p) for p in parts):
            addresses.extend(parts)
        else:
            left_out.append(line)
    return addresses, left_out


def scheme_of(address: str) -> str:
    """An address as it can be shown: only its kind, never what follows (tokens, passwords)."""
    return redact(address.split("://", 1)[0] + "://…")


def _notifier():
    try:
        import apprise as apprise_module
    except ImportError as exc:
        raise ChannelError(
            "Apprise isn't installed on the station (install Wrennie with its 'notify' extra)."
        ) from exc
    return apprise_module


def apprise_unknown(text: str) -> list[str] | None:
    """The addresses Apprise wouldn't know what to do with (a misspelt kind, or one of BirdNET-Pi's
    own Apprise plugins, which Wrennie doesn't run), shown by their kind only; None when Apprise
    isn't installed here to ask."""
    try:
        module = _notifier()
    except ChannelError:
        return None
    if is_apprise_yaml(text):
        config = module.AppriseConfig()
        return [] if config.add_config(text, format="yaml") and module.Apprise().add(config) else ["YAML"]
    addresses, _ = apprise_addresses(text)
    return [scheme_of(a) for a in addresses if not module.Apprise().add(a)]


def apprise(target, message: dict, *, station: str, notifier=None, attach=None) -> None:
    """Send through Apprise to every address it knows; the ones it doesn't are left out (and named,
    should none be left). YAML config goes to Apprise whole."""
    text = target.secret.get("urls", "")
    yaml = is_apprise_yaml(text)
    if notifier is None:
        module = _notifier()
        notifier = module.Apprise()
        if yaml:
            config = module.AppriseConfig()
            if not config.add_config(text, format="yaml") or not notifier.add(config):
                raise ChannelError(
                    "Apprise couldn't read the YAML it was given. Check it in Apprise's format."
                )
    if not yaml:
        addresses, _ = apprise_addresses(text)
        if not addresses:
            raise ChannelError(
                "There's no address to send to. Add one in Apprise's format, like ntfy://mytopic."
            )
        unknown = [scheme_of(a) for a in addresses if not notifier.add(a)]
        if len(unknown) == len(addresses):
            raise ChannelError(f"Apprise doesn't recognize the address {', '.join(unknown)}.")
    # The bird's photo goes along where the service takes pictures (others just leave it out).
    extra = {"attach": str(attach)} if attach is not None else {}
    if not notifier.notify(title=message["title"], body=message["body"], **extra):
        raise ChannelError("The service didn't accept the message. Check the address in Apprise's format.")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "wrennie"


def mqtt(target, message: dict, *, station: str, client_factory=None) -> None:
    """Publish to ``<topic>/detection`` (and Home Assistant's discovery topic, if asked)."""
    if client_factory is None:
        try:
            import paho.mqtt.client as paho
        except ImportError as exc:
            raise ChannelError(
                "MQTT isn't installed on the station (install Wrennie with its 'mqtt' extra)."
            ) from exc

        def client_factory():
            return paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=f"wrennie-{_slug(station)}")

    config = target.config
    base = (config.get("topic") or f"wrennie/{_slug(station)}").rstrip("/")
    client = client_factory()
    try:
        if config.get("username"):
            client.username_pw_set(config["username"], target.secret.get("password") or None)
        if config.get("tls"):
            client.tls_set()
        client.connect(config["host"], int(config.get("port") or 1883), keepalive=30)
        client.loop_start()
        if config.get("discovery"):
            client.publish(
                f"homeassistant/sensor/wrennie_{_slug(station)}/last_bird/config",
                json.dumps(
                    {
                        "name": f"{station} last bird",
                        "unique_id": f"wrennie_{_slug(station)}_last_bird",
                        "state_topic": f"{base}/detection",
                        "value_template": "{{ value_json.title }}",
                        "json_attributes_topic": f"{base}/detection",
                        "icon": "mdi:bird",
                    }
                ),
                qos=1,
                retain=True,
            ).wait_for_publish(timeout=10)
        info = client.publish(
            f"{base}/detection", json.dumps({"station": station, **message}), qos=1, retain=True
        )
        info.wait_for_publish(timeout=10)
        if not info.is_published():
            raise ChannelError("The MQTT broker didn't take the message in time.")
    except ChannelError:
        raise
    except Exception as exc:
        raise ChannelError(_plain(exc, "The MQTT broker")) from exc
    finally:
        try:
            client.loop_stop()
            client.disconnect()
        except Exception:
            pass


def flac_of(path: Path) -> bytes:
    """A clip as FLAC, which BirdWeather takes."""
    import soundfile as sf

    data, rate = sf.read(str(path), dtype="float32")
    buffer = io.BytesIO()
    sf.write(buffer, data, rate, format="FLAC")
    return buffer.getvalue()


def birdweather(
    target,
    upload: dict,
    *,
    clip: Path,
    remember: Callable[[int], None],
    opener: Opener = urllib.request.urlopen,
) -> None:
    """Send one detection with its recording. The recording goes first, as a "soundscape"; its id
    is remembered (``remember``) so a retry sends only the detection."""
    token = target.secret["token"]
    try:
        soundscape = upload.get("soundscape_id")
        if soundscape is None:
            request = urllib.request.Request(
                f"{BIRDWEATHER}/{token}/soundscapes?timestamp={upload['clip_iso']}",
                data=flac_of(clip),
                method="POST",
                headers={"Content-Type": "audio/flac", "User-Agent": USER_AGENT},
            )
            with opener(request, timeout=30) as response:
                answer = json.loads(response.read() or b"{}")
            if not answer.get("success"):
                raise ChannelError(
                    f"BirdWeather didn't take the recording: {answer.get('message') or 'no reason given'}."
                )
            soundscape = answer["soundscape"]["id"]
            remember(soundscape)
        detection = {
            "timestamp": upload["iso"],
            "lat": upload["lat"],
            "lon": upload["lon"],
            "soundscapeId": soundscape,
            "soundscapeStartTime": upload["start_s"],
            "soundscapeEndTime": upload["end_s"],
            "commonName": upload["common_name"],
            "scientificName": upload["sci_name"],
            "algorithm": "2p4",
            "confidence": upload["confidence"],
        }
        request = urllib.request.Request(
            f"{BIRDWEATHER}/{token}/detections",
            data=json.dumps(detection).encode(),
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        with opener(request, timeout=20) as response:
            response.read()
    except ChannelError:
        raise
    except Exception as exc:
        raise ChannelError(_plain(exc, "BirdWeather").replace(token, "***")) from exc
