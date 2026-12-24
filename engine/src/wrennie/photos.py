"""A photo of each bird, from Wikipedia and Wikimedia Commons, with its credit.

For each bird the station knows (counted ones first, then possible birds, whose photo helps
decide whether they're really here, then birds it has never heard: the ones "Listen for next"
names, the ones someone looked up, and the ones with a rule), Wrennie asks Wikipedia for the
picture on the bird's article
(by scientific name, then common name), accepting only freely licensed ones, then asks Wikimedia
Commons who took it, under which license, and for two of its standard thumbnail sizes. Only
photographs under CC0, public domain, CC BY or CC BY-SA are kept, never SVG or other formats a
browser could run. Each photo is fetched once, its details looked up again every few months, and
"Wrong photo?" moves on to the next candidate (or to no photo at all: the status a bird then has
is still called ``drawing``, from when a drawing stood in for it).

Nothing here runs unless the station's ``photos`` setting is on.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

from . import PRODUCT, __version__
from .settings import DataDir

log = logging.getLogger("wrennie.photos")

USER_AGENT = f"{PRODUCT}/{__version__} (bird-sound station; https://zach7036.github.io/wrennie/)"
WIKIPEDIA = "https://en.wikipedia.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
SIZES = {"small": 120, "large": 500}  # two of Wikimedia's standard thumbnail widths
RASTER = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
MAX_BYTES = 3_000_000
PER_RUN = 12  # birds looked at each time the job runs
PAUSE_S = 1.0  # between birds, to be gentle with Wikimedia
FOLLOW_ON_MS = 5_000  # with more birds waiting, the next few go this soon after (not 10 minutes)
REFRESH_MS = 90 * 86_400_000  # look a photo's credit up again this often
NONE_RETRY_MS = 30 * 86_400_000  # a bird without a free photo is looked for again (articles improve)
RETRY_MS = (3_600_000, 6 * 3_600_000, 86_400_000, 7 * 86_400_000)  # after failures

Opener = Callable[..., object]


class PhotoError(RuntimeError):
    """Something went wrong reaching Wikimedia or with what came back."""


@dataclass
class Photo:
    title: str  # the file's name on Commons
    source_url: str
    author: str
    license: str
    license_url: str | None
    width: int
    height: int
    urls: dict[str, str]  # size name -> thumbnail address


# -- asking Wikipedia and Commons --------------------------------------------------------------


def _get_json(opener: Opener, base: str, params: dict) -> dict:
    query = urlencode({**params, "format": "json", "formatversion": 2})
    request = urllib.request.Request(f"{base}?{query}", headers={"User-Agent": USER_AGENT})
    with opener(request, timeout=20) as response:
        return json.loads(response.read())


def page_image(opener: Opener, title: str) -> str | None:
    """The freely licensed picture on the English Wikipedia article ``title``, by file name."""
    data = _get_json(
        opener,
        WIKIPEDIA,
        {
            "action": "query",
            "prop": "pageimages",
            "piprop": "name",
            "pilicense": "free",
            "redirects": 1,
            "titles": title,
        },
    )
    for page in data.get("query", {}).get("pages", []):
        if page.get("pageimage"):
            return page["pageimage"]
    return None


def commons_search(opener: Opener, sci: str, limit: int = 8) -> list[str]:
    """More photos of the bird on Commons, by file name, for "Wrong photo?"."""
    data = _get_json(
        opener,
        COMMONS,
        {
            "action": "query",
            "list": "search",
            "srnamespace": 6,
            "srsearch": f'"{sci}" filetype:bitmap',
            "srlimit": limit,
        },
    )
    return [hit["title"].removeprefix("File:") for hit in data.get("query", {}).get("search", [])]


def candidates(opener: Opener, sci: str, common: str | None) -> list[str]:
    """Photos to try, best first: the article's own picture, then others on Commons."""
    found: list[str] = []
    for name in (page_image(opener, sci), page_image(opener, common) if common else None):
        if name and name not in found:
            found.append(name)
    for name in commons_search(opener, sci):
        if name not in found:
            found.append(name)
    return found


_CC = re.compile(r"cc[ -]by(?P<sa>[ -]sa)?(?:[ -](?P<version>\d(?:\.\d)?))?(?P<port>(?:[ -][a-z]{2,3})?)")


def free_license(short: str | None) -> str | None:
    """The license, tidied, when it's one Wrennie keeps photos under; None otherwise (NC, ND, GFDL
    only...)."""
    if not short:
        return None
    low = " ".join(short.lower().split())
    words = set(re.split(r"[^a-z0-9.]+", low))
    if words & {"nc", "nd"} or "noncommercial" in low or "no derivatives" in low:
        return None
    if low.startswith("cc0") or low.startswith("cc-zero"):
        return "CC0"
    if low.startswith("public domain") or re.match(r"pd\b|pd-", low):
        return "Public domain"
    match = _CC.fullmatch(low)
    if not match:
        return None
    name = "CC BY-SA" if match["sa"] else "CC BY"
    version = f" {match['version']}" if match["version"] else ""
    port = f" {match['port'].strip()}" if match["port"].strip() else ""
    return f"{name}{version}{port}"


def plain_text(value: str | None, limit: int = 120) -> str:
    """Commons' credit fields are HTML: keep the words."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _meta(meta: dict, key: str) -> str | None:
    field = meta.get(key)
    return field.get("value") if isinstance(field, dict) else None


def _thumb(url: str, width: int) -> str:
    """The same thumbnail at another width (Commons thumbnail addresses end in /<width>px-<name>)."""
    return re.sub(r"/\d+px-([^/]+)$", rf"/{width}px-\1", url)


def describe(opener: Opener, file_name: str) -> Photo | None:
    """Who took ``file_name``, its license and thumbnail addresses; None when it's not a freely
    licensed photograph on Commons (a local non-free file, an SVG, an NC license...)."""
    data = _get_json(
        opener,
        COMMONS,
        {
            "action": "query",
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": SIZES["large"],
            "iiextmetadatafilter": "Artist|LicenseShortName|LicenseUrl",
            "titles": f"File:{file_name}",
        },
    )
    pages = data.get("query", {}).get("pages", [])
    if not pages or not pages[0].get("imageinfo"):
        return None  # not on Commons: a local file, possibly not free
    info = pages[0]["imageinfo"][0]
    if info.get("mime") not in RASTER:
        return None
    meta = info.get("extmetadata") or {}
    license_ = free_license(_meta(meta, "LicenseShortName"))
    if license_ is None:
        return None
    large = info.get("thumburl") or info.get("url")
    if not large:
        return None
    small = _thumb(large, SIZES["small"]) if "/thumb/" in large else large
    return Photo(
        title=file_name,
        source_url=info.get("descriptionurl") or f"https://commons.wikimedia.org/wiki/File:{file_name}",
        author=plain_text(_meta(meta, "Artist")) or "Unknown photographer",
        license=license_,
        license_url=_meta(meta, "LicenseUrl"),
        width=int(info.get("thumbwidth") or info.get("width") or 0),
        height=int(info.get("thumbheight") or info.get("height") or 0),
        urls={"small": small, "large": large},
    )


def download(opener: Opener, url: str) -> tuple[bytes, str]:
    """An image's bytes and file extension, refusing anything but a modest raster image."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with opener(request, timeout=30) as response:
        kind = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if kind not in RASTER:
            raise PhotoError(f"expected a photo, got {kind or 'something else'}")
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise PhotoError("the photo is larger than expected")
    return body, RASTER[kind]


# -- on the station ----------------------------------------------------------------------------


def _save(folder: Path, files: dict[str, tuple[bytes, str]]) -> dict[str, str]:
    """Write each size (replacing what was there) and return {size: file name}."""
    folder.mkdir(parents=True, exist_ok=True)
    names = {}
    for size, (body, ext) in files.items():
        name = f"{size}.{ext}"
        tmp = folder / (name + ".tmp")
        tmp.write_bytes(body)
        os.replace(tmp, folder / name)
        names[size] = name
    for old in folder.iterdir():
        if old.name not in names.values():
            old.unlink(missing_ok=True)
    return names


def _clear(folder: Path) -> None:
    if folder.is_dir():
        for old in folder.iterdir():
            old.unlink(missing_ok=True)
        folder.rmdir()


def fetch(
    con: sqlite3.Connection,
    data: DataDir,
    species_id: int,
    *,
    start: int = 0,
    opener: Opener = urllib.request.urlopen,
    now_ms: int | None = None,
) -> str:
    """Find and keep a photo for one bird, beginning with candidate ``start``. Returns the bird's
    photo status ('ok' or 'none'); raises PhotoError (or a network error) when Wikimedia can't be asked."""
    now = now_ms if now_ms is not None else round(time.time() * 1000)
    row = con.execute("SELECT sci_name, common_name FROM species WHERE id = ?", (species_id,)).fetchone()
    if row is None:
        raise PhotoError("no such bird")
    names = candidates(opener, row[0], row[1])
    order = list(range(start, len(names))) + list(range(0, min(start, len(names))))  # wrap around
    old = con.execute("SELECT title, version FROM photos WHERE species_id = ?", (species_id,)).fetchone()
    for index in order:
        photo = describe(opener, names[index])
        if photo is None:
            continue
        files = None
        if not (old and old[0] == photo.title and (data.photos / str(species_id)).is_dir()):
            files = _save(
                data.photos / str(species_id),
                {size: download(opener, url) for size, url in photo.urls.items()},
            )
        con.execute(
            "INSERT INTO photos (species_id, status, candidate, title, source_url, author, license, license_url, "
            "width, height, files, version, attempts, checked_utc_ms, next_utc_ms, error) "
            "VALUES (?, 'ok', ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?, NULL, NULL) "
            "ON CONFLICT (species_id) DO UPDATE SET status = 'ok', candidate = excluded.candidate, "
            "title = excluded.title, source_url = excluded.source_url, author = excluded.author, "
            "license = excluded.license, license_url = excluded.license_url, width = excluded.width, "
            "height = excluded.height, files = coalesce(excluded.files, photos.files), "
            "version = photos.version + (excluded.files IS NOT NULL), attempts = 0, "
            "checked_utc_ms = excluded.checked_utc_ms, next_utc_ms = NULL, error = NULL",
            (
                species_id,
                index,
                photo.title,
                photo.source_url,
                photo.author,
                photo.license,
                photo.license_url,
                photo.width,
                photo.height,
                json.dumps(files) if files else None,
                now,
            ),
        )
        return "ok"
    con.execute(
        "INSERT INTO photos (species_id, status, checked_utc_ms, next_utc_ms) VALUES (?, 'none', ?, ?) "
        "ON CONFLICT (species_id) DO UPDATE SET status = 'none', title = NULL, files = NULL, "
        "checked_utc_ms = excluded.checked_utc_ms, next_utc_ms = excluded.next_utc_ms, attempts = 0, error = NULL",
        (species_id, now, now + NONE_RETRY_MS),
    )
    _clear(data.photos / str(species_id))
    return "none"


def _failed(con: sqlite3.Connection, species_id: int, now: int, error: str) -> None:
    attempts = (
        con.execute("SELECT attempts FROM photos WHERE species_id = ?", (species_id,)).fetchone() or [0]
    )[0]
    wait = RETRY_MS[min(attempts, len(RETRY_MS) - 1)]
    # A bird that already has a photo keeps it; only the next look-up is put off.
    con.execute(
        "INSERT INTO photos (species_id, status, attempts, next_utc_ms, error) VALUES (?, 'failed', 1, ?, ?) "
        "ON CONFLICT (species_id) DO UPDATE SET attempts = photos.attempts + 1, next_utc_ms = excluded.next_utc_ms, "
        "error = excluded.error, status = CASE WHEN photos.status = 'ok' THEN 'ok' ELSE 'failed' END",
        (species_id, now + wait, error[:300]),
    )


def due(con: sqlite3.Connection, now_ms: int, limit: int = PER_RUN) -> list[int]:
    """Birds whose photo needs looking for, or looking at again: ones never looked at first; counted
    birds before possible ones (heard, never counted) and those before birds never heard here (a
    bird someone looked up, or one to listen for next); the most heard first."""
    rows = con.execute(
        """
        SELECT s.id FROM species s
        LEFT JOIN (SELECT species_id, sum(events) AS heard FROM daily_species GROUP BY species_id) d
          ON d.species_id = s.id
        LEFT JOIN photos p ON p.species_id = s.id
        WHERE s.kind = 'bird'
          AND (p.species_id IS NULL
               OR (p.status != 'drawing' AND p.next_utc_ms IS NOT NULL AND p.next_utc_ms <= ?)
               OR (p.status = 'ok' AND p.next_utc_ms IS NULL AND coalesce(p.checked_utc_ms, 0) <= ?))
        ORDER BY p.species_id IS NOT NULL, d.heard IS NULL,
                 (d.heard IS NULL AND NOT EXISTS (SELECT 1 FROM events e WHERE e.species_id = s.id)),
                 d.heard DESC, s.id
        LIMIT ?
        """,
        (now_ms, now_ms - REFRESH_MS, limit),
    ).fetchall()
    return [r[0] for r in rows]


def run(
    data: DataDir,
    *,
    opener: Opener = urllib.request.urlopen,
    now_ms: Callable[[], int] = lambda: round(time.time() * 1000),
    pause_s: float = PAUSE_S,
) -> str:
    """The job: fetch or refresh photos for a few birds, and when more are waiting (photos just
    turned on, or a station full of new birds), ask to run again in a few seconds, so every bird has
    its photo within minutes while other work still gets its turn. Does nothing while photos are off."""
    from .jobs.runner import poke
    from .store import connect

    if not data.load().photos:
        return "photos are off"
    con = connect(data.db_path)
    counts = {"ok": 0, "none": 0, "failed": 0}
    unreachable = 0  # connection failures in a row: the station is probably offline
    more = False
    try:
        batch = due(con, now_ms(), PER_RUN)
        for i, species_id in enumerate(batch):
            if unreachable >= 2:
                break  # the rest wait for the next run rather than each failing in turn
            if i:
                time.sleep(pause_s)
            start = (
                con.execute("SELECT candidate FROM photos WHERE species_id = ?", (species_id,)).fetchone()
                or [0]
            )[0]
            try:
                counts[fetch(con, data, species_id, start=start, opener=opener, now_ms=now_ms())] += 1
                unreachable = 0
            except Exception as exc:  # the network, or Wikimedia saying no: try again later
                counts["failed"] += 1
                offline = isinstance(exc, OSError) and not isinstance(exc, urllib.error.HTTPError)
                unreachable = unreachable + 1 if offline else 0
                _failed(con, species_id, now_ms(), str(exc))
                log.info("photo for bird %s: %s", species_id, exc)
        more = unreachable < 2 and len(batch) == PER_RUN and bool(due(con, now_ms(), 1))
        if more:
            poke(con, "photos", now_ms() + FOLLOW_ON_MS)
    finally:
        con.close()
    if not any(counts.values()):
        return "every bird has its photo"
    if unreachable >= 2 and not counts["ok"]:
        return "Wikimedia couldn't be reached; trying again later"
    parts = [f"{counts['ok']} photos fetched"]
    if counts["none"]:
        parts.append(f"{counts['none']} birds without a free photo")
    if counts["failed"]:
        parts.append(f"{counts['failed']} to try again")
    if more:
        parts.append("more on the way")
    return ", ".join(parts)


def waiting(con: sqlite3.Connection) -> list[str]:
    """The birds whose photo hasn't been looked for yet, by scientific name: the app shows theirs
    as on its way. (Looked for once, a bird is no longer waiting, found or not.)"""
    rows = con.execute(
        """
        SELECT s.sci_name FROM species s
        WHERE s.kind = 'bird'
          AND NOT EXISTS (SELECT 1 FROM photos p WHERE p.species_id = s.id)
        ORDER BY s.sci_name
        """
    ).fetchall()
    return [r[0] for r in rows]


def gallery(con: sqlite3.Connection) -> dict[str, dict]:
    """Every bird's photo and credit, by scientific name, for the app."""
    out = {}
    for row in con.execute(
        "SELECT s.id, s.sci_name, p.title, p.source_url, p.author, p.license, p.license_url, p.version, "
        "p.width, p.height FROM photos p JOIN species s ON s.id = p.species_id "
        "WHERE p.status = 'ok' AND p.files IS NOT NULL"
    ):
        out[row[1]] = {
            "id": row[0],
            "v": row[7],
            "title": row[2],
            "source_url": row[3],
            "author": row[4],
            "license": row[5],
            "license_url": row[6],
            "width": row[8],
            "height": row[9],
        }
    return out


def photo_file(con: sqlite3.Connection, data: DataDir, species_id: int, size: str) -> Path | None:
    row = con.execute(
        "SELECT files FROM photos WHERE species_id = ? AND status = 'ok'", (species_id,)
    ).fetchone()
    if row is None or not row[0]:
        return None
    name = json.loads(row[0]).get(size)
    path = data.photos / str(species_id) / name if name else None
    return path if path is not None and path.is_file() else None


def choose(con: sqlite3.Connection, data: DataDir, species_id: int, action: str, **kwargs) -> str:
    """For "Wrong photo?": 'another' fetches the next candidate now, 'drawing' shows the bird with
    no photo, 'photo' goes back to photos. Returns the bird's photo status."""
    if action == "drawing":
        con.execute(
            "INSERT INTO photos (species_id, status) VALUES (?, 'drawing') "
            "ON CONFLICT (species_id) DO UPDATE SET status = 'drawing', files = NULL, title = NULL",
            (species_id,),
        )
        _clear(data.photos / str(species_id))
        return "drawing"
    row = con.execute("SELECT candidate, status FROM photos WHERE species_id = ?", (species_id,)).fetchone()
    start = 0 if row is None or action == "photo" else row[0] + (1 if row[1] == "ok" else 0)
    return fetch(con, data, species_id, start=start, **kwargs)
