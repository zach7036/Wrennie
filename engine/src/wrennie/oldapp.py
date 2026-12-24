"""What the app a station moved from is called.

BirdNET is the model that names the birds: in BirdNET-Pi, in BirdNET-Pi Enhanced (a version of
BirdNET-Pi with a good deal added) and in Wrennie alike. The names are close enough to be taken
for each other, so the app is always called by its full name, and by the one its owner knows it
by: someone coming from Enhanced reads "BirdNET-Pi Enhanced", never a bare "BirdNET-Pi".

Wrennie's own words are written with "BirdNET-Pi" (what both are, and what everything read from
them is laid out as). ``named`` sets them for a station whose old app is known to be Enhanced.
"""

from __future__ import annotations

import re
from pathlib import Path

PLAIN, ENHANCED = "BirdNET-Pi", "BirdNET-Pi Enhanced"

# "BirdNET-Pi" as a name in a sentence: not part of a path or of a longer name (a folder called
# BirdNET-Pi, the repository BirdNET-Pi-Enhanced-Version), and not already followed by "Enhanced".
_IN_A_SENTENCE = re.compile(r"(?<![\w/\\-])BirdNET-Pi(?![\w/\\-]| Enhanced)")


def named(text: str, name: str) -> str:
    """``text`` with the old app called ``name`` wherever it says "BirdNET-Pi"."""
    if not text or name == PLAIN:
        return text
    return _IN_A_SENTENCE.sub(name, text)


def named_all(value, name: str):
    """An answer (words, or lists and tables of them, however deep) with the old app called
    ``name`` in every sentence. Numbers, switches and the keys of a table are left as they are."""
    if name == PLAIN:
        return value
    if isinstance(value, str):
        return named(value, name)
    if isinstance(value, dict):
        return {key: named_all(inner, name) for key, inner in value.items()}
    if isinstance(value, (list, tuple)):
        return [named_all(inner, name) for inner in value]
    return value


def name_of(home: Path | None) -> str:
    """What the BirdNET-Pi in the folder ``home`` is known as by its owner: "BirdNET-Pi Enhanced"
    when it is that version (it has Enhanced's own page for checking for a release, or was fetched
    from Enhanced's repository), "BirdNET-Pi" otherwise, and whenever that can't be told. Its files
    are only looked at: a little of one is read, and nothing of it is run."""
    if home is None:
        return PLAIN
    try:
        if (home / "scripts" / "release_updates.php").is_file():
            return ENHANCED
        fetched = home / ".git" / "config"
        if fetched.is_file():
            with fetched.open("rb") as f:
                if b"birdnet-pi-enhanced" in f.read(64 * 1024).lower():
                    return ENHANCED
    except OSError:  # (a folder Wrennie may not look into says nothing)
        pass
    return PLAIN
