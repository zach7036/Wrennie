"""Field guides elsewhere that a bird's page links to, and where each keeps a bird.

Every address is built from the bird's own names, so no table of another site's codes has to be
kept up to date: All About Birds files a bird under its English name, Wikipedia and xeno-canto
find it by its scientific name. Which of them a station shows is its own choice (Settings →
Appearance & units).
"""

from __future__ import annotations

import re
from urllib.parse import quote

LABELS = {"allaboutbirds": "All About Birds", "wikipedia": "Wikipedia", "xenocanto": "xeno-canto"}
# Bird-name languages whose Wikipedia isn't at the same code.
WIKIPEDIAS = {"zh_CN": "zh", "zh_TW": "zh"}
AMERICAS_EAST = -30.0  # the longitude the Americas lie west of


def links(
    sci_name: str,
    english_name: str | None,
    *,
    language: str = "en",
    longitude: float | None = None,
    chosen: list[str] | tuple[str, ...] = tuple(LABELS),
) -> list[dict]:
    """The guides to link to for one bird, in the order a station chose them."""
    out = []
    for guide in chosen:
        href = _address(guide, sci_name, english_name, language, longitude)
        if href:
            out.append({"key": guide, "label": LABELS[guide], "href": href})
    return out


def _address(
    guide: str, sci_name: str, english_name: str | None, language: str, longitude: float | None
) -> str | None:
    if guide == "allaboutbirds":
        # The Cornell Lab's guide covers the birds of the Americas, each under its English name
        # (without apostrophes): elsewhere, or without that name, the link would lead nowhere.
        if not english_name or longitude is None or longitude >= AMERICAS_EAST:
            return None
        slug = english_name.replace("'", "").replace("’", "").replace(" ", "_")
        return "https://www.allaboutbirds.org/guide/" + quote(slug)
    if guide == "wikipedia":
        site = WIKIPEDIAS.get(language, language).lower()
        if site == "en" or not re.fullmatch(r"[a-z]{2,3}", site):
            return "https://en.wikipedia.org/wiki/" + quote(sci_name.replace(" ", "_"))
        # In the language the station names its birds in. Not every Wikipedia files a bird under
        # its scientific name, so ask for it: that opens the article where there is one, and a
        # search where there isn't.
        return f"https://{site}.wikipedia.org/wiki/Special:Search?search={quote(sci_name)}&go=Go"
    if guide == "xenocanto":
        return "https://xeno-canto.org/species/" + quote(sci_name.replace(" ", "-"))
    return None
