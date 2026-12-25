"""The guides point at things that are there: every link from one file to another, and every
component and file of the web app's that they name."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GUIDES = [
    *REPO.glob("*.md"),
    *REPO.glob("docs/*.md"),
    *(REPO / folder / "README.md" for folder in ("deploy", "design", "engine", "web")),
]
# (GitHub's own pages, from the README as GitHub shows it.)
ON_GITHUB = ("../../issues", "../../discussions")


def _headings(text: str) -> set[str]:
    """A guide's headings, as GitHub makes them into addresses."""
    found = re.findall(r"^#+ (.+)$", text, re.M)
    return {re.sub(r"[^\w\- ]", "", h.lower()).strip().replace(" ", "-") for h in found}


def test_every_link_between_files_leads_somewhere():
    for guide in GUIDES:
        text = guide.read_text(encoding="utf-8")
        links = [a or b for a, b in re.findall(r'\]\(([^)\s]+)\)|(?:src|srcset|href)="([^"]+)"', text)]
        for link in links:
            if link.startswith(("http://", "https://")) or link in ON_GITHUB:
                continue
            path, _, part = link.partition("#")
            there = guide.parent / path if path else guide
            assert there.exists(), f"{guide.name}: {link}"
            if part and there.suffix == ".md":
                assert part in _headings(there.read_text(encoding="utf-8")), f"{guide.name}: {link}"


def test_the_parts_of_the_web_app_they_name_are_there():
    web = [str(p.relative_to(REPO)).replace("\\", "/") for p in (REPO / "web" / "src").rglob("*")]
    for guide in GUIDES:
        named = re.findall(r"`([\w./+\[\]-]+\.svelte(?:\.ts)?)`", guide.read_text(encoding="utf-8"))
        for name in named:
            assert any(f"/{p}".endswith(f"/{name}") for p in web), f"{guide.name} names {name}"
