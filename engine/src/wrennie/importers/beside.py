"""A BirdNET-Pi on the same computer.

Installed beside one, Wrennie is shown two of its folders, read-only: BirdNET-Pi's own (its settings
files and its history are there) and its recordings. The installer says where they are through the
service's environment, and what the service can see of them is the unit's doing
(``BindReadOnlyPaths``, see ``wrennie.units``). Nothing of BirdNET-Pi's is ever written, moved or
run from here: its files are read as text, its database through a copy, and its recordings are
played where they lie (or copied, when someone asks for copies to be kept).

Its settings are read where BirdNET-Pi itself reads them, ``/etc/birdnet/birdnet.conf``: normally a
link to the ``birdnet.conf`` in its own folder, but an update of BirdNET-Pi's could leave a copy
there instead, with the old file in its folder no longer read. (The service sees ``/etc`` as it
is, read-only.)
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ..oldapp import PLAIN, name_of
from .settings import FILES, largest

HOME = "WRENNIE_BIRDNET_PI"  # BirdNET-Pi's own folder (holding birdnet.conf and scripts/birds.db)
RECORDINGS = "WRENNIE_BIRDNET_PI_RECORDINGS"  # the folder holding By_Date
SETTINGS = Path("/etc/birdnet/birdnet.conf")  # where BirdNET-Pi reads its settings
# Where BirdNET-Pi keeps each of its settings files, from its own folder: the first of these that is
# there. (Its pages write the lists in scripts/, which a station installed since mid-2024 links to
# the ones beside it; an older one has its whitelist and its confirmed birds there alone.)
WHERE = {name: (name,) for name in FILES} | {
    "disk_check_exclude.txt": ("scripts/disk_check_exclude.txt",),
    "whitelist_species_list.txt": ("whitelist_species_list.txt", "scripts/whitelist_species_list.txt"),
    "confirmed_species_list.txt": ("confirmed_species_list.txt", "scripts/confirmed_species_list.txt"),
}
NAMES_MAX = 2 * 1024 * 1024  # a language's bird names are a few hundred kilobytes


def _is(path: Path, kind: str) -> bool:
    try:
        return path.is_dir() if kind == "folder" else path.is_file()
    except OSError:  # (a folder Wrennie may not look into is as good as not there)
        return False


@dataclass(frozen=True)
class Beside:
    """Where a BirdNET-Pi on this computer keeps its things, as far as Wrennie was told."""

    home: Path | None = None
    recordings: Path | None = None
    settings: Path | None = None  # the birdnet.conf BirdNET-Pi itself reads (SETTINGS), when it is that one's

    @classmethod
    def here(cls, env: Mapping[str, str] | None = None) -> Beside:
        env = os.environ if env is None else env

        def folder(name: str) -> Path | None:
            value = (env.get(name) or "").strip()
            return Path(value) if value and Path(value).is_absolute() else None

        home = folder(HOME)
        return cls(home, folder(RECORDINGS), SETTINGS if home is not None else None)

    @property
    def found(self) -> bool:
        return self.home is not None and _is(self.home, "folder")

    @property
    def name(self) -> str:
        """What its owner knows it as: "BirdNET-Pi Enhanced" when it is that version of BirdNET-Pi
        (it was fetched from Enhanced's repository, or has Enhanced's own page for checking for a
        release), "BirdNET-Pi" otherwise. BirdNET is the model both use: calling the app by its
        full name keeps the two apart."""
        return name_of(self.home) if self.found else PLAIN

    @property
    def database(self) -> Path | None:
        """Its ``birds.db``, when it can be read from here."""
        if self.home is None:
            return None
        path = self.home / "scripts" / "birds.db"
        return path if _is(path, "file") and os.access(path, os.R_OK) else None

    @property
    def clips(self) -> Path | None:
        """Where its recordings are (the folder holding ``By_Date``), when they can be read from here."""
        if self.recordings is None or not _is(self.recordings / "By_Date", "folder"):
            return None
        return self.recordings if os.access(self.recordings / "By_Date", os.R_OK | os.X_OK) else None

    def _read(self, path: Path, most: int) -> str | None:
        """A plain file of BirdNET-Pi's as text, if it is one: inside its own folder (or its settings
        where it reads them), and no larger than ``most``."""
        try:
            root, real = self.home.resolve(), path.resolve()
            settings = self.settings is not None and path == self.settings
            if root not in real.parents and not (settings and real.parent == path.parent.resolve()):
                return None
            if not real.is_file() or real.stat().st_size > most:
                return None
            return real.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            return None

    def files(self) -> dict[str, str]:
        """Its settings files that are there and can be read, as text. Only plain files inside its
        own folder (and its settings where it reads them), none larger than a settings file ever is."""
        out: dict[str, str] = {}
        if not self.found:
            return out
        for name, places in WHERE.items():
            paths = [self.home / place for place in places]
            if name == "birdnet.conf" and self.settings is not None:
                paths.insert(0, self.settings)
            for path in paths:
                if (text := self._read(path, largest(name))) is not None:
                    out[name] = text
                    break
        return out

    def unread(self) -> frozenset[str]:
        """Of its files, those BirdNET-Pi never went by where they are: a whitelist an older station
        keeps in scripts/, where its pages wrote it and its listening never looked."""
        if not self.found:
            return frozenset()
        name = "whitelist_species_list.txt"
        alone = not _is(self.home / name, "file") and _is(self.home / "scripts" / name, "file")
        return frozenset({name} if alone else ())

    def bird_names(self, language: str) -> dict[str, str]:
        """BirdNET-Pi's own names for the birds in ``language`` (scientific name to common name), or
        nothing when it hasn't them."""
        if not self.found or not re.fullmatch(r"[a-z]{2}(_[A-Z]{2})?", language):
            return {}
        text = self._read(self.home / "model" / "l18n" / f"labels_{language}.json", NAMES_MAX)
        try:
            names = json.loads(text) if text else {}
        except ValueError:
            return {}
        if not isinstance(names, dict):
            return {}
        return {
            sci: common for sci, common in names.items() if isinstance(sci, str) and isinstance(common, str)
        }
