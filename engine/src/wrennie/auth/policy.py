"""Who may call each API route. Every route is listed; one that isn't needs an admin.

Levels, lowest first: ``public`` (anyone, signed in or not), ``guest`` (a share link's visitor),
``viewer`` (can look), ``member`` (can also review, favourite and note) and ``admin`` (can also change
settings and manage people). ``listen`` is a guest whose link allows the live microphone, or anyone
from viewer up.
"""

from __future__ import annotations

import re

from .store import LEVELS, Identity

# (methods, path pattern, level). The first match wins, so specific patterns come first.
RULES: list[tuple[frozenset[str], re.Pattern[str], str]] = [
    (frozenset(m.split()), re.compile(p), level)
    for m, p, level in [
        # Signing in, and what anyone may know before they have
        ("GET", r"/api/v2/auth/me", "public"),
        ("POST", r"/api/v2/auth/(setup|login|share)", "public"),
        ("GET", r"/api/v2/health", "public"),  # the details only from viewer up
        ("POST", r"/api/v2/auth/logout", "guest"),
        # BirdNET-Pi's old API: gone, and anyone may be told where to look instead
        ("GET POST PUT PATCH DELETE", r"/api/v1(/.*)?", "public"),
        ("GET", r"/api/v2/me/prefs", "guest"),
        ("PUT", r"/api/v2/me/prefs", "viewer"),
        ("GET", r"/api/v2/me/whatsnew", "viewer"),
        ("POST", r"/api/v2/me/whatsnew/seen", "viewer"),
        ("GET", r"/api/v2/me/score-tip", "admin"),
        ("POST", r"/api/v2/me/score-tip/seen", "admin"),
        # Looking
        ("GET", r"/api/v2/live/audio", "listen"),
        # For players that can't sign in: the route itself asks for the listening address's key.
        ("GET", r"/api/v2/live/listen\.mp3", "public"),
        ("GET", r"/api/v2/(station|now|species|movement|events|live|stream|insights|explore)", "guest"),
        ("GET", r"/api/v2/(days|events|clips|insights)/[^/]+", "guest"),
        ("GET", r"/api/v2/days/[^/]+/sounds", "guest"),
        ("GET", r"/api/v2/sounds/\d+/clip", "guest"),
        ("GET", r"/api/v2/species/\d+(/insights|/photo|/visits)?", "guest"),
        ("GET", r"/api/v2/recordings(/birds|/days)?", "guest"),
        ("GET", r"/api/v2/birds/heard", "guest"),
        # Any bird the BirdNET model knows, heard here or not: found by name and opened
        ("GET", r"/api/v2/birds/search", "viewer"),
        ("POST", r"/api/v2/birds/lookup", "viewer"),
        ("GET", r"/api/v2/detections/\d+", "guest"),
        ("GET", r"/api/v2/recordings\.zip", "viewer"),
        ("GET", r"/api/v2/photos", "guest"),
        ("GET", r"/api/v2/station/picture", "guest"),
        ("GET", r"/api/v2/(explore\.csv|export/detections\.csv|review/queue|settings|expected)", "viewer"),
        ("GET", r"/api/(docs(/oauth2-redirect)?|openapi\.json)", "viewer"),
        ("GET", r"/api/v2/system", "viewer"),
        ("GET", r"/api/v2/auth/sessions", "viewer"),
        ("DELETE", r"/api/v2/auth/sessions/\d+", "viewer"),
        ("POST", r"/api/v2/auth/password", "viewer"),
        # Day-to-day use
        ("POST", r"/api/v2/reviews(/\d+/undo)?", "member"),
        ("GET", r"/api/v2/reviews", "member"),
        ("DELETE", r"/api/v2/reviews/\d+", "member"),
        ("GET", r"/api/v2/review/(answers|aside|spot-checks)", "member"),
        ("POST", r"/api/v2/review/aside/\d+", "member"),
        ("PUT DELETE", r"/api/v2/review/left-out/\d+", "member"),
        ("POST", r"/api/v2/species/\d+/(prefs|notes|photo|verdict)", "member"),
        ("POST", r"/api/v2/recordings/pin", "member"),
        ("POST", r"/api/v2/events/\d+/species", "member"),
        ("GET", r"/api/v2/push", "member"),
        ("DELETE", r"/api/v2/species/\d+/verdict", "member"),
        ("POST", r"/api/v2/push/(subscriptions|unsubscribe|here)", "member"),
        ("DELETE", r"/api/v2/notes/\d+", "member"),
        # Running the station
        ("GET POST", r"/api/v2/(people|share-links|tokens)", "admin"),
        ("PATCH DELETE", r"/api/v2/(people|share-links|tokens)/\d+", "admin"),
        ("GET", r"/api/v2/audit", "admin"),
        ("GET POST DELETE", r"/api/v2/live/address", "admin"),
        ("PUT", r"/api/v2/settings", "admin"),
        ("GET", r"/api/v2/settings/microphones", "admin"),
        ("POST", r"/api/v2/settings/(sources|home-assistant|camera)/test", "admin"),
        ("POST DELETE", r"/api/v2/station/picture", "admin"),
        ("GET", r"/api/v2/setup/checklist", "admin"),
        ("POST", r"/api/v2/setup/(checklist|alerts)/put-away", "admin"),
        ("GET", r"/api/v2/(models|import/birdnetpi(/beside|/moved)?)", "admin"),
        ("POST", r"/api/v2/import/birdnetpi/(backup|beside|keep|moved|settings(/apply)?)", "admin"),
        ("GET POST", r"/api/v2/switch", "admin"),
        ("GET POST", r"/api/v2/notify/targets", "admin"),
        ("POST", r"/api/v2/notify/phone", "admin"),
        ("GET", r"/api/v2/notify/phone/[a-z0-9]+", "admin"),
        ("POST", r"/api/v2/notify/phone/[a-z0-9]+", "public"),  # the code in it is what lets a phone in
        ("PATCH DELETE", r"/api/v2/notify/targets/[0-9]+", "admin"),
        ("POST", r"/api/v2/notify/targets/[0-9]+/test", "admin"),
        ("GET", r"/api/v2/notify/recent", "admin"),
        ("POST", r"/api/v2/notify/preview", "admin"),
        ("GET POST", r"/api/v2/notify/birds", "admin"),
        ("POST", r"/api/v2/(detections|recordings)/delete", "admin"),
        ("POST", r"/api/v2/species/\d+/delete", "admin"),
        ("GET", r"/api/v2/deleted", "admin"),
        ("POST", r"/api/v2/deleted/(restore|purge)", "admin"),
        ("POST", r"/api/v2/deleted/recordings/(restore|purge)", "admin"),
        ("GET POST", r"/api/v2/rules", "admin"),
        ("GET POST", r"/api/v2/backups", "admin"),
        ("GET POST", r"/api/v2/storage/tidy", "admin"),
        ("GET POST", r"/api/v2/update", "admin"),
        ("POST", r"/api/v2/update/check", "admin"),
        ("GET", r"/api/v2/(checkup|logs|logs\.txt|diagnostics\.zip|start-over)", "admin"),
        ("POST", r"/api/v2/checkup/fix/[a-z0-9-]+", "admin"),
        ("POST", r"/api/v2/listening/(pause|resume|restart)", "admin"),
        ("POST", r"/api/v2/(power|clock|start-over)", "admin"),
        ("DELETE", r"/api/v2/backups/restore", "admin"),
        ("POST", r"/api/v2/backups/upload", "admin"),
        ("POST", r"/api/v2/backups/restore/again", "admin"),
        ("POST", r"/api/v2/backups/restore/accept", "admin"),
        ("GET", r"/api/v2/backups/[A-Za-z0-9._-]+", "admin"),
        ("POST", r"/api/v2/backups/[A-Za-z0-9._-]+/restore", "admin"),
        ("POST", r"/api/v2/(models/install|import/birdnetpi|setup/finish)", "admin"),
        ("GET POST", r"/api/v2/sound-check", "admin"),
        ("POST", r"/api/v2/sound-check/now", "admin"),
        ("GET", r"/api/v2/sound-check/(next|results|results\.csv)", "admin"),
    ]
]
DEFAULT = "admin"


def required(method: str, path: str) -> str:
    """The level a request needs (HEAD is treated as GET)."""
    method = "GET" if method == "HEAD" else method
    for methods, pattern, level in RULES:
        if method in methods and pattern.fullmatch(path):
            return level
    return DEFAULT


def listed(method: str, path: str) -> bool:
    """Whether a route is listed at all (tests check every route is)."""
    method = "GET" if method == "HEAD" else method
    return any(method in methods and pattern.fullmatch(path) for methods, pattern, _ in RULES)


def allows(identity: Identity, level: str) -> bool:
    if level == "listen":
        return identity.at_least("viewer") or (identity.kind == "guest" and identity.can_listen)
    return identity.level >= LEVELS[level]
