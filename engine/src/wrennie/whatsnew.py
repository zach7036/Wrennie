"""What's new: what changed in each version, said to each person once after it is installed.

The notes are ``whatsnew.json`` beside this file, newest version first: a headline, and a few
changes each said in a line (with, where there is one, the page it is on). They are written for
whoever uses the station, not for whoever builds it, and a release can't be built without one for
its version (a test sees to that).

Each account remembers the version it was last told about. One that has never been told anything
is new. Whoever set the station up is then told all of it, as they first open the app (``so_far``:
Wrennie is new to them, whichever version they start with); anyone added to the station later has
nothing to catch up on, and is taken as having seen this version. After an update
the versions differ, and the notes in between are what that person hasn't read. A trial build of
a version (``0.2.0-test.3``) has that version's notes, and counts as newly installed each time.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from . import __version__

NOTES = Path(__file__).with_name("whatsnew.json")


def numbers(version: str) -> tuple[int, ...]:
    """``v0.2.1-test.3`` → (0, 2, 1): the version itself, without what marks a trial build."""
    core = re.split(r"[-+]", version.strip().removeprefix("v"), maxsplit=1)[0]
    out = []
    for part in core.split("."):
        digits = re.match(r"\d+", part)
        out.append(int(digits.group()) if digits else 0)
    while len(out) > 1 and out[-1] == 0:  # 0.2 and 0.2.0 are the same version
        out.pop()
    return tuple(out)


@lru_cache(maxsize=1)
def notes() -> tuple[dict, ...]:
    """Every version's notes, newest first."""
    said = json.loads(NOTES.read_text(encoding="utf-8"))
    return tuple(sorted(said, key=lambda note: numbers(note["version"]), reverse=True))


def so_far(current: str = __version__, said: tuple[dict, ...] | None = None) -> list[dict]:
    """Every version's notes up to ``current``, for someone new to Wrennie: oldest first, since the
    first version says what Wrennie is, and those after it what became better."""
    said = notes() if said is None else said
    return [note for note in reversed(said) if numbers(note["version"]) <= numbers(current)]


def since(seen: str | None, current: str = __version__, said: tuple[dict, ...] | None = None) -> list[dict]:
    """The notes someone last told about ``seen`` hasn't read, now that ``current`` is installed:
    newest first, and none for someone who is up to date, new, or ahead (an update was undone)."""
    said = notes() if said is None else said
    if not seen or seen == current or numbers(seen) > numbers(current):
        return []
    unread = [note for note in said if numbers(seen) < numbers(note["version"]) <= numbers(current)]
    if not unread:  # another build of the same version: its notes, again
        unread = [note for note in said if numbers(note["version"]) == numbers(current)]
    return unread
