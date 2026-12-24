"""The things BirdNET can hear that aren't birds, in a person's words: its sixteen sounds of people's
making and the like, and the mammals that are better known by a shorter name than the lists have."""

from __future__ import annotations

import re
from collections.abc import Mapping

OTHERS = {
    "Aircraft": "an aircraft",
    "Boat": "a boat",
    "Chainsaw": "a chainsaw",
    "Engine": "an engine",
    "Explosion": "a bang",
    "Fire": "a fire",
    "Fireworks": "fireworks",
    "Gun": "a gunshot",
    "Hammer": "a hammer",
    "Motor vehicle": "a vehicle",
    "Music": "music",
    "Power tool": "a power tool",
    "Sawing": "sawing",
    "Siren": "a siren",
    "Train": "a train",
    "Vehicle horn": "a car horn",
    "Homo sapiens": "a person",
    "Canis familiaris": "a dog",
    "Felis catus": "a cat",
    "Bos taurus": "a cow",
    "Equus caballus": "a horse",
    "Equus asinus": "a donkey",
    "Capra hircus": "a goat",
    "Ovis aries": "a sheep",
}


# How a name is begun when it is spoken: "a Eurasian Beaver", "a Utah Prairie Dog", "an Eastern Chipmunk"
# (as ``aBird`` in web/src/lib/text.ts).
_AN = re.compile(r"[aio]|e(?!u)|u(?!ni|inta|ral|s[aeiu]|t[aeiou])", re.IGNORECASE)


def words(name: str, names: Mapping[str, str]) -> str:
    """A sound, or a mammal, as a person would say it: "an engine", "a dog", "an Eastern Chipmunk".
    ``names`` has the station's common names for animals, by their scientific ones."""
    if name in OTHERS:
        return OTHERS[name]
    called = names.get(name) or name
    return f"{'an' if _AN.match(called) else 'a'} {called}"
