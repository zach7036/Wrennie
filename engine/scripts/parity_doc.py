"""Write docs/BIRDNET_PI_PARITY.md from web/src/lib/data/birdnetpi.json.

The file lists what BirdNET-Pi called each setting, page, feature and tool, and where it is in
Wrennie (or why it was left out and what to use instead). The app's "Search everything" reads the same
file, so the guide and the search can't disagree. What becomes of each setting when a station
moves over comes from the importer's own table (``wrennie.importers.settings.MOVING``), so the guide
can't promise what the code doesn't do. After changing either, run:

    python engine/scripts/parity_doc.py

``python engine/scripts/parity_doc.py --check`` only says whether the guide is up to date (the tests
do the same).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "web" / "src" / "lib" / "data" / "birdnetpi.json"
GUIDE = REPO / "docs" / "BIRDNET_PI_PARITY.md"

MOVING_OVER = """\
## Moving over

Your birds are still named by BirdNET. BirdNET is the model; BirdNET-Pi and Wrennie are two apps
around it, and Wrennie listens with BirdNET+ V3.0, the newer version of the model your BirdNET-Pi
uses.

Installing Wrennie on the computer your BirdNET-Pi runs on moves the station in the one go: what
your BirdNET-Pi heard comes in, its recordings play, BirdNET-Pi is stopped, and Wrennie takes the
microphone and the address you already use for the station. BirdNET-Pi is never removed, and
nothing of it is changed: **Go back to BirdNET-Pi** starts it again as it was, whenever you like.
That, and everything else about the move, is in **Settings → Advanced → Coming from BirdNET-Pi**,
and in the setup wizard:

- **On the same computer.** Wrennie reads your BirdNET-Pi where it is (the installer shows it
  BirdNET-Pi's own folder and its recordings, to read and never to change).
  “Bring in what it heard” reads a copy of its history, its recordings play from its own folder,
  and “Look through its settings” lists what each would become. Before you remove BirdNET-Pi one
  day, press “Keep copies here” under Its recordings, so they stay.
- **From its backup.** In BirdNET-Pi, Tools → System Controls → Backup data downloads one file with
  its history, its settings and its recordings. Choose that file in Wrennie: the recordings become
  the station's own (uncheck “Bring its recordings too” to leave them behind), and the settings are
  listed for you to look through. BirdNET-Pi's backup leaves out two of its files: its whitelist
  (`whitelist_species_list.txt`) and its front-page note (`custom_info.html`). If you had either,
  add it from BirdNET-Pi's folder as a file of its own.
- **A file at a time.** A copy of `birds.db` for what it heard; `birdnet.conf` and its other
  settings files for how it was set up.

With what it heard come your reviews, favorites, notes, each bird's alerts and the weather it
recorded. Its settings are only ever proposed: each line shows what BirdNET-Pi had, what Wrennie
would set and what the station has now, and only what you leave checked is taken. Passwords are
never brought over (the web page's, a stream's, Home Assistant's token): the list says where to
type each again. Doing any of it again adds only what is new, and leaves alone what you have
changed here since. The last column of the Settings table says what becomes of each setting.

## What works differently

Most of what you set comes over as it was. These work differently in Wrennie, on purpose:

- **Quiet hours** hold alerts until they end, then send them together; BirdNET-Pi dropped them.
- **The weekly report** comes on Sunday evening, for Monday to Sunday (BirdNET-Pi's came on Monday
  at 1 AM, for the week that had just begun).
- **Alerts** come once a visit at most, and a burst of birds comes as one message unless a place
  asks for a message for each bird. Times follow the station's clock (without seconds),
  confidences have two decimals, and the station's place is given to about a kilometer.
  `{min_confidence}`, `{sensitivity}` and `{overlap}` say Wrennie's own settings.
- **BirdWeather** gets each counted detection once (a song, however many seconds it lasts), with
  its own recording; BirdNET-Pi sent every three seconds of it, with the whole recording, voices
  and all.
- **The uptime monitor** is told every few minutes while the station hears sound (BirdNET-Pi told
  it after each recording, every 15 seconds or so): give the monitor a grace period longer than
  that.
- **The eBird checklist** holds only the birds a person confirmed.
- **While both run** on one computer, BirdNET-Pi goes on sending its own alerts, BirdWeather
  uploads and heartbeat: turn them off there (or leave them off here) so nothing comes twice.

## Programs that called BirdNET-Pi

BirdNET-Pi's `/api/v1` answered anyone on the network without signing in. Wrennie's API is
`/api/v2`, and a program calls it with a token made in Settings → People & sharing → Tokens (a
read token is enough to look). Once Wrennie answers at BirdNET-Pi's address, `/api/v1` says where
to look instead, a link from an old alert (`/?filename=…`) or a recording's address (`/By_Date/…`)
opens that detection's page, and `/stream` says where the live sound went: Live → Play in other
apps makes an address for VLC, Home Assistant or a speaker.

| BirdNET-Pi `/api/v1/…` | Wrennie `/api/v2/…` |
|---|---|
| `system/health` | `health` |
| `weather/current` | `station` (its `weather`) |
| `dashboard/now` | `now` |
| `detections/recent` (and `?format=csv`) | `events?counted=true`; `stream` as they come; `export/detections.csv` |
| `detections/visits`, `detections/timeline` | `species/{id}/visits`, `days/{date}` |
| `species/list`, `species/search`, `species/detail` | `species`, `birds/heard`, `birds/search`, `species/{id}` |
| `analytics/…` | `insights`, `insights/{topic}`, `explore` (and `explore.csv`) |
| `reviews/…` | `review/queue`, `review/waiting`, `reviews` |
| `station/doctor` | `checkup` |
| `exports/ebird/preview` | `export/ebird` |
| `image/{sci_name}` | `photos`, `species/{id}/photo` |
| `notes` | in `species/{id}`; `species/{id}/notes` to add one |
| `system/updates` | `update` |
| `species/prefs` (POST) | `species/{id}/prefs` |
"""

KINDS = {
    "setting": ("Settings", "Every setting BirdNET-Pi had, in `birdnet.conf` and its other files."),
    "page": ("Pages", "The pages of BirdNET-Pi's menu."),
    "feature": ("Features", "Things those pages could do."),
    "tool": ("Tools", "The Tools menu and what ran behind it."),
}
STATUSES = ("here", "planned", "dropped")


def load() -> list[dict]:
    return json.loads(SOURCE.read_text(encoding="utf-8"))


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _names(entry: dict) -> str:
    return ", ".join(f"`{name}`" if name.isupper() or "_" in name else name for name in entry["old"])


def moving_table() -> dict[str, str]:
    """What moving over does with each of BirdNET-Pi's settings: the importer's own word."""
    sys.path.insert(0, str(REPO / "engine" / "src"))
    try:
        from wrennie.importers.settings import MOVING
    finally:
        sys.path.pop(0)
    return MOVING


def _moved(entry: dict, moving: dict[str, str]) -> str:
    """What becomes of a row's settings when a station moves over."""
    by_word: dict[str, list[str]] = {}
    for name in entry["old"]:
        if name in moving:
            by_word.setdefault(moving[name], []).append(name)
    if len(by_word) <= 1:
        return next(iter(by_word), None) or ("Brought over." if by_word else "")
    said = ["Brought over."] if "" in by_word else []
    said += [f"{', '.join(f'`{name}`' for name in names)}: {word}" for word, names in by_word.items() if word]
    return " ".join(said)


def render(entries: list[dict]) -> str:
    counts = {status: sum(e["status"] == status for e in entries) for status in STATUSES}
    moving = moving_table()
    lines = [
        "# Coming from BirdNET-Pi",
        "",
        "Where everything you knew in BirdNET-Pi is in Wrennie. In the app, press Ctrl/⌘K and type the old",
        "name (“Apprise”, “Species Stats”, `SF_THRESH`) to be taken there.",
        "",
        "This page is written from `web/src/lib/data/birdnetpi.json` by `engine/scripts/parity_doc.py`;",
        "the app's search reads the same file.",
        "",
        f"**{len(entries)} things:** {counts['here']} in Wrennie now, {counts['planned']} on the way, "
        f"{counts['dropped']} left out on purpose (each with what to use instead).",
        "",
        *MOVING_OVER.splitlines(),
        "",
    ]
    for kind, (title, about) in KINDS.items():
        rows = [e for e in entries if e["kind"] == kind]
        if not rows:
            continue
        settings = kind == "setting"  # (only settings are things a station brings with it)
        lines += [
            f"## {title}",
            "",
            about,
            "",
            "| In BirdNET-Pi | In Wrennie | Where, or why not |"
            + (" When you move over |" if settings else ""),
            "|---|---|---|" + ("---|" if settings else ""),
        ]
        for e in rows:
            if e["status"] == "here":
                what, where = e["title"], e["now"]
            elif e["status"] == "planned":
                what, where = f"{e['title']} *(on the way, phase {e['phase']})*", e["now"]
            else:
                what, where = "*Left out*", e["now"]
            row = f"| {_cell(_names(e))} | {_cell(what)} | {_cell(where)} |"
            lines.append(row + (f" {_cell(_moved(e, moving))} |" if settings else ""))
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    text = render(load())
    if "--check" in sys.argv:
        current = GUIDE.read_text(encoding="utf-8") if GUIDE.exists() else ""
        if current.replace("\r\n", "\n") != text:
            print("docs/BIRDNET_PI_PARITY.md is out of date: run python engine/scripts/parity_doc.py")
            return 1
        return 0
    GUIDE.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {GUIDE.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
