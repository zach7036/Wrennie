"""BirdNET's files: fetched once from a pinned copy, and checked before they're used.

BirdNET+ V3.0 (the model a station runs) comes from the release its makers published on Zenodo:
the model, its labels (which name every bird in each language) and the terms they are given under.
The location model is a newer one than that release has, from its makers' own on GitHub.

The same bytes arrive every time: a download is checked against its size and hash
before it replaces anything, and thrown away if it doesn't match. Files already on the station
are checked the same way instead of being fetched again.

They are made by the K. Lisa Yang Center for Conservation Bioacoustics (Cornell Lab of
Ornithology) and Chemnitz University of Technology, and licensed Apache 2.0.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import logging
import os
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

log = logging.getLogger("wrennie.models")

MAKERS = "the K. Lisa Yang Center for Conservation Bioacoustics (Cornell Lab of Ornithology) and Chemnitz University of Technology"
ABOUT = {
    "origin": "its makers' own releases on Zenodo (doi.org/10.5281/zenodo.24362980) and GitHub",
    "license": "Apache 2.0",
    "makers": MAKERS,
}
RECORD = "wrennie-models.json"  # in the model folder: each file Wrennie checked, with its size and hash
CHUNK = 1 << 16
# How much of a download is put on the card at a time. Left to itself the system gathers hundreds of
# megabytes and then writes them all at once, and whoever saves something meanwhile (a detection, the
# sound check) waits for the whole of it.
SETTLE_EVERY = 8 << 20
USER_AGENT = "Wrennie (fetching the BirdNET model)"


class InstallError(RuntimeError):
    """Something a person can act on (no network, a file that didn't match), in plain words."""


@dataclass(frozen=True)
class ModelFile:
    path: str  # inside the model folder
    size: int
    sha256: str  # the file's own hash: what it is checked by
    address: str  # where it comes from


# -- BirdNET+ V3.0, from its makers' release (version 3.0.1 of the record, 2026-11-19)
V3_SOURCE = "https://zenodo.org/records/24362980/files/"


def _v3(name: str) -> str:
    return V3_SOURCE + quote(name) + "?download=1"


V3_AUDIO = {
    "full": ModelFile(
        "BirdNET+_V3.0_Global_12K_FP16.tflite",
        172_332_864,
        sha256="5f6d77917dc461414469b3d6ef78df2ec3651c4268c384592eb47760d7354106",
        address=_v3("BirdNET+_V3.0_Global_12K_FP16.tflite"),
    ),
    "light": ModelFile(
        "BirdNET+_V3.0_Global_12K_FP16_pruned.tflite",
        70_887_084,
        sha256="26eaf4c1fabfed48dfb849e460ae67a3856af5b82c989e55c806d479c3a771ba",
        address=_v3("BirdNET+_V3.0_Global_12K_FP16_pruned.tflite"),
    ),
}
V3_LABELS = ModelFile(
    "BirdNET+_V3.0_Global_12K_Labels.csv",
    8_007_144,
    sha256="88d976477fac81127ac8ac4c215c37749d0a6537944112ea606d321317cb7640",
    address=_v3("BirdNET+_V3.0_Global_12K_Labels.csv"),
)
# The location model: Geomodel V4.1 (released 2026-12-10), under the same terms.
_GEO = "BirdNET+_Geomodel_V4.1_Global_17K"
GEO_SOURCE = "https://github.com/birdnet-team/geomodel/releases/download/v4.1/"
GEO = (
    ModelFile(
        f"{_GEO}_FP16.tflite",
        18_885_188,
        sha256="e7367740c0505a66d52ca9b3db0c5eeddbff3a97cb6e9b580307aa692cbf2783",
        address=GEO_SOURCE + quote(f"{_GEO}_FP16.tflite"),
    ),
    ModelFile(
        f"{_GEO}_Labels.txt",
        851_671,
        sha256="d29ac5169565bc26c89ec406bc969937622f0e41500ef9a40b959a1ec5e83615",
        address=GEO_SOURCE + quote(f"{_GEO}_Labels.txt"),
    ),
)
# What the models are given under, kept beside them on the station.
V3_TERMS = (
    ModelFile(
        "MODEL_LICENSE.txt",
        11_836,
        sha256="42ee5f54ac7992463b34c9b4676923f955a3ce86c187fcf35ec8f009cc278dbc",
        address=_v3("MODEL_LICENSE.txt"),
    ),
    ModelFile(
        "ACCEPTABLE_USE.txt",
        2_986,
        sha256="4495ebf9a088a83f902bbbef95ec17f635b51c94ade5d95b5d248646ea70a04e",
        address=_v3("ACCEPTABLE_USE.txt"),
    ),
)

# Files an earlier version fetched and nothing uses any more: the station lets them go by itself.
# (Perch 2, 408 MB, was a second listener for the sound check in one trial version.)
RETIRED = ("perch2/labels.csv", "perch2/perch_v2_ebird_classes.csv", "perch2/perch_v2.tflite")


def clear_retired(model_dir: Path) -> int:
    """Take the files nothing uses any more off the station, and the folder they had to themselves.
    Returns how much room that made. (Nothing is written where there are none, which is nearly
    always: this is asked every hour.)"""
    freed, gone = 0, False
    for name in RETIRED:
        path = model_dir / name
        for each in (path, path.with_name(path.name + ".partial")):
            try:
                size = each.stat().st_size
                each.unlink()
            except FileNotFoundError:
                continue
            except OSError as exc:
                log.warning("could not remove %s, which nothing uses any more: %s", each, exc)
                continue
            freed += size
            gone = True
        with contextlib.suppress(OSError):  # (something else is in it, or it is gone)
            path.parent.rmdir()
    if gone:
        record = _load_record(model_dir)
        if kept := {name: what for name, what in record.items() if name not in RETIRED}:
            _save_record(model_dir, kept)
        log.info("removed %.0f MB of model files that nothing uses any more", freed / 1e6)
    return freed


def core(settings) -> list[ModelFile]:
    """The files the station can't listen without: the model and its labels."""
    return [V3_AUDIO[settings.detection.model_size], V3_LABELS]


def wanted(settings) -> list[ModelFile]:
    """The files a station with these settings uses: the model, its labels, the location model, and
    the terms they are given under."""
    return [*core(settings), *GEO, *V3_TERMS]


def recorded_sha256(model_dir: Path, f: ModelFile) -> str | None:
    """The hash of a file that was checked and hasn't changed since, without reading it again."""
    return f.sha256 if file_state(model_dir, f) == "ready" else None


def runtime_available() -> bool:
    """Whether a TFLite runtime is installed to run the model (without loading one)."""
    return any(
        importlib.util.find_spec(name) is not None
        for name in ("ai_edge_litert", "tflite_runtime", "tensorflow")
    )


# -- what's on the station ---------------------------------------------------------------------


def _load_record(model_dir: Path) -> dict[str, dict]:
    try:
        record = json.loads((model_dir / RECORD).read_text(encoding="utf-8"))
        return record if isinstance(record, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def _save_record(model_dir: Path, record: dict[str, dict]) -> None:
    tmp = model_dir / (RECORD + ".tmp")
    tmp.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, model_dir / RECORD)


def _stamp(path: Path) -> dict | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return {"size": st.st_size, "mtime_ns": st.st_mtime_ns}


def file_state(model_dir: Path, f: ModelFile, record: dict[str, dict] | None = None) -> str:
    """'ready' (here and checked), 'unchecked' (here, the right size, not checked yet), 'wrong'
    (here but not this file) or 'missing'."""
    stamp = _stamp(model_dir / f.path)
    if stamp is None:
        return "missing"
    if stamp["size"] != f.size:
        return "wrong"
    seen = (record if record is not None else _load_record(model_dir)).get(f.path)
    if seen and seen.get("size") == stamp["size"] and seen.get("mtime_ns") == stamp["mtime_ns"]:
        return "ready"
    return "unchecked"


def status(model_dir: Path, files: list[ModelFile]) -> dict:
    """What's on the station, what's missing and how much there is to fetch. (A station on the
    demo's make-believe model is told about the model it would run.)"""
    record = _load_record(model_dir)
    items = [{"path": f.path, "size": f.size, "state": file_state(model_dir, f, record)} for f in files]
    fetch = sum(i["size"] for i in items if i["state"] in ("missing", "wrong"))
    return {
        "ready": all(i["state"] == "ready" for i in items),
        "files": items,
        "total_bytes": sum(f.size for f in files),
        "download_bytes": fetch,
        "runtime": runtime_available(),
        **ABOUT,
    }


def ready(model_dir: Path, files: list[ModelFile]) -> bool:
    record = _load_record(model_dir)
    return all(file_state(model_dir, f, record) == "ready" for f in files)


# -- checking and fetching ---------------------------------------------------------------------


def _check_file(path: Path, f: ModelFile, progress: Callable[[int], None]) -> str | None:
    """The file's sha256 if it is ``f``, otherwise None."""
    sha256 = hashlib.sha256()
    size = 0
    with open(path, "rb") as fh:
        while chunk := fh.read(CHUNK):
            size += len(chunk)
            sha256.update(chunk)
            progress(len(chunk))
    digest = sha256.hexdigest()
    return digest if size == f.size and digest == f.sha256 else None


Opener = Callable[..., object]


def _ask(url: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers={"User-Agent": USER_AGENT})


def _fetch(
    f: ModelFile, dest: Path, progress: Callable[[int], None], opener: Opener, stop: threading.Event
) -> str:
    """Download ``f`` beside ``dest``, check it, then move it into place. Returns its sha256."""
    part = dest.with_name(dest.name + ".partial")
    sha256 = hashlib.sha256()
    size = unsettled = 0
    try:
        with opener(_ask(f.address), timeout=30) as response, open(part, "wb") as out:
            while chunk := response.read(CHUNK):
                if stop.is_set():
                    raise InstallError("Stopped before it finished.")
                size += len(chunk)
                if size > f.size:
                    raise InstallError(f"{f.path} is larger than it should be; it wasn't used.")
                out.write(chunk)
                sha256.update(chunk)
                progress(len(chunk))
                unsettled += len(chunk)
                if unsettled >= SETTLE_EVERY:
                    out.flush()
                    os.fsync(out.fileno())
                    unsettled = 0
            out.flush()
            os.fsync(out.fileno())
        if size < f.size:  # (a connection that is cut ends like a file does: another try gets the rest)
            raise OSError(f"it stopped after {size / 1e6:,.0f} of {f.size / 1e6:,.0f} MB")
        digest = sha256.hexdigest()
        if digest != f.sha256:
            raise InstallError(
                f"{f.path} didn't match the expected file, so it wasn't used. Try again later."
            )
        os.replace(part, dest)
        return digest
    finally:
        part.unlink(missing_ok=True)


def _plain(exc: Exception) -> str:
    if isinstance(exc, InstallError):
        return str(exc)
    text = str(exc).lower()
    if any(s in text for s in ("getaddrinfo", "name resolution", "nodename", "no address", "unreachable")):
        return (
            "The station couldn't reach the internet to download BirdNET. Check its connection and try again."
        )
    if "timed out" in text or "timeout" in text:
        return "The download took too long to answer. Try again in a little while."
    if "no space" in text or "disk full" in text:
        return "There isn't enough free space on the station for BirdNET's files."
    if "403" in text or "404" in text or "429" in text or "http error" in text:
        return "The place BirdNET's files come from didn't hand them over. Try again later."
    return f"The download failed: {exc}"


def verify(model_dir: Path, files: list[ModelFile]) -> list[ModelFile]:
    """Check the files that are here but not checked yet (never fetching anything); returns the
    files that are still missing or aren't the right ones."""
    record = _load_record(model_dir)
    bad = []
    for f in files:
        state = file_state(model_dir, f, record)
        if state == "unchecked" and (digest := _check_file(model_dir / f.path, f, lambda _n: None)):
            record[f.path] = {"sha256": digest, **(_stamp(model_dir / f.path) or {})}
            _save_record(model_dir, record)
        elif state != "ready":
            bad.append(f)
    return bad


def install(
    model_dir: Path,
    files: list[ModelFile],
    *,
    progress: Callable[[int], None] = lambda _n: None,
    on_file: Callable[[str], None] = lambda _p: None,
    opener: Opener = urllib.request.urlopen,
    stop: threading.Event | None = None,
    attempts: int = 3,
) -> dict[str, str]:
    """Make every file in ``files`` present and checked: files already here are checked, missing or
    wrong ones fetched. Returns what was done to each ({path: 'kept' | 'checked' | 'fetched'}).
    ``progress`` counts each file's size once, whether it was checked or fetched."""
    stop = stop or threading.Event()
    model_dir.mkdir(parents=True, exist_ok=True)
    record = _load_record(model_dir)
    done: dict[str, str] = {}
    for f in files:
        dest = model_dir / f.path
        dest.parent.mkdir(parents=True, exist_ok=True)
        state = file_state(model_dir, f, record)
        on_file(f.path)
        counted = 0

        def tick(n: int) -> None:
            nonlocal counted
            counted += n
            progress(n)

        if state == "ready":
            done[f.path] = "kept"
            tick(f.size)
            continue
        digest = _check_file(dest, f, tick) if state == "unchecked" else None
        if digest:
            done[f.path] = "checked"
        else:
            for attempt in range(1, attempts + 1):
                progress(-counted)  # this file's share of the progress starts again
                counted = 0
                try:
                    digest = _fetch(f, dest, tick, opener, stop)
                    break
                except Exception as exc:
                    if stop.is_set() or attempt == attempts or isinstance(exc, InstallError):
                        progress(-counted)
                        raise InstallError(_plain(exc)) from exc
                    log.warning("fetching %s failed (%s); trying again", f.path, exc)
                    stop.wait(2.0 * attempt)
            done[f.path] = "fetched"
        record[f.path] = {"sha256": digest, **(_stamp(dest) or {})}
        _save_record(model_dir, record)
    return done


class Installer:
    """One install at a time, in the background, with progress the app can show."""

    def __init__(self, opener: Opener = urllib.request.urlopen) -> None:
        self._opener = opener
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._state: dict = {"running": False}

    def state(self) -> dict:
        with self._lock:
            return dict(self._state)

    def start(self, model_dir: Path, files: list[ModelFile]) -> bool:
        """Start installing; False when an install is already under way."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            total = sum(f.size for f in files)
            self._state = {
                "running": True,
                "done_bytes": 0,
                "total_bytes": total,
                "file": None,
                "error": None,
                "started_utc_ms": round(time.time() * 1000),
                "finished_utc_ms": None,
            }
            self._thread = threading.Thread(
                target=self._run, args=(model_dir, files), name="models", daemon=True
            )
            self._thread.start()
            return True

    def wait(self, timeout: float | None = None) -> None:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def _progress(self, n: int) -> None:
        with self._lock:
            self._state["done_bytes"] += n

    def _file(self, path: str) -> None:
        with self._lock:
            self._state["file"] = path

    def _run(self, model_dir: Path, files: list[ModelFile]) -> None:
        error = None
        try:
            install(model_dir, files, progress=self._progress, on_file=self._file, opener=self._opener)
        except Exception as exc:
            error = _plain(exc)
            log.warning("installing BirdNET's files failed: %s", error)
        with self._lock:
            self._state.update(
                running=False,
                error=error,
                file=None,
                finished_utc_ms=round(time.time() * 1000),
            )


def adopt(model_dir: Path, files: list[ModelFile], source: Path) -> dict[str, str]:
    """Copy BirdNET's files from another folder (one they were downloaded to elsewhere) after
    checking each against the list, so nothing needs downloading. Returns what happened to each
    file: 'kept' (already here), 'copied', 'missing' (not there) or 'wrong' (there, but not the file)."""
    import shutil

    model_dir.mkdir(parents=True, exist_ok=True)
    record = _load_record(model_dir)
    done: dict[str, str] = {}
    for f in files:
        if file_state(model_dir, f, record) == "ready":
            done[f.path] = "kept"
            continue
        src = Path(source) / f.path
        dest = model_dir / f.path
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".partial")
        if not src.is_file():
            done[f.path] = "missing"
            continue
        digest = _check_file(src, f, lambda _n: None)
        if digest is None:
            done[f.path] = "wrong"
            continue
        shutil.copyfile(src, part)
        os.replace(part, dest)
        record[f.path] = {"sha256": digest, **(_stamp(dest) or {})}
        _save_record(model_dir, record)
        done[f.path] = "copied"
    return done
