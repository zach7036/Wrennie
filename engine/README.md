# Wrennie engine

> **This page is for people working on Wrennie's code.** To use Wrennie, see
> [what it does](https://zach7036.github.io/wrennie/) or [how to install it](https://zach7036.github.io/wrennie/install.html).

The listening engine, data store and API for Wrennie.

```
audio source ─► ring buffer ─► 3 s windows (1.5 s hop) ─► classifier ─► privacy gate
   ─► species rules and range filter ─► event builder ─► SQLite (WAL) + Opus clip ─► API / live stream
```

## Quick start (development)

The project uses [uv](https://docs.astral.sh/uv/). From this folder:

```bash
uv sync --group dev          # add --extra tflite for the real BirdNET runtime (LiteRT: Linux, macOS, Windows)
                             # and --extra ffmpeg for streams on a computer without ffmpeg;
                             # --extra notify (Apprise) and --extra mqtt for those alerts
uv run wrennie demo --live --data ../.data/demo
```

Then open <http://localhost:8390> for the app (build it first in `web/`) or
<http://localhost:8390/api/docs> for the interactive API. `demo --live` feeds the real engine from a
simulated microphone; plain `wrennie demo` only creates the station, and `wrennie serve` opens it
without listening.

A real station runs `wrennie up`: capture, detection and the app in one process. That is also what
lets the Live page stream the microphone (Settings → Listening turns it off). The app's server also
runs the background jobs: it works out the Insights pages every 15 minutes (`wrennie snapshot` does
the same by hand) and tidies the database each night.

Admins change everything in the app, under Station → Settings: the station's name and place,
microphones and streams (each with a three-second listening test), how sure the station must be
before counting a bird, recordings, people and sharing. Settings live in `<data>/wrennie.json`;
passwords for streams are kept apart in `<data>/secrets.json`, readable only by the station's user,
and never sent back to the app. A running station picks up a change within a couple of seconds, with
no restart: only what changed is redone (a new stream starts while the others keep listening).

Everyone signs in. A new station prints a setup code when it starts; the first person to open it
enters the code to create the admin account. On the station itself, `wrennie user add NAME --role
member` adds someone, `wrennie user passwd NAME` sets a new password, and `wrennie user list` shows who
can sign in. The demo station's account is `demo`, password `maple-lane`.

A station listens with BirdNET once its files are there: the setup wizard (or Settings → Advanced)
fetches them, or on the station itself:

```bash
uv run wrennie models            # what's here and what's missing
uv run wrennie models install    # fetch the rest (41 MB, from a pinned copy, each file checked)
```

Until then `wrennie up` serves the app and reports what it's waiting for, and starts listening by
itself as soon as BirdNET can run.

Backups are made every night; by hand:

```bash
uv run wrennie backup              # now (add --secrets to include stream passwords and tokens)
uv run wrennie backup list
uv run wrennie backup restore wrennie-manual-20260929-210536.tar.gz   # with Wrennie stopped
```

Analyze a recording (needs the BirdNET model files in `<data>/models` or `$WRENNIE_MODEL_DIR`):

```bash
uv run wrennie analyze path/to/recording.wav --data ../.data/station
```

Import a BirdNET-Pi or Enhanced station (open a *copy* of `birds.db`; the original is only read):

```bash
uv run wrennie import-birdnetpi --db birds-copy.db --tz America/Chicago --data ../.data/station
```

With `--clips` (BirdNET-Pi's `Extracted` folder) each event's clearest recording is linked where it
lies, and with `--adopt` moved into the station's own folder instead (for a copy of that folder).
`uv run wrennie keep-recordings` copies linked recordings in for good, for when the BirdNET-Pi is
removed.

Admins bring a station over from the app (Settings → Advanced → Coming from BirdNET-Pi, or the
setup wizard): the backup BirdNET-Pi's own tool makes, sent whole (history, settings and
recordings); a BirdNET-Pi on the same computer, read where it is; or a copy of `birds.db` and its
settings files one at a time. The same import runs in the background, and its settings are only
ever proposed, to be looked through first. What BirdNET-Pi counted counts here, and reviews from
the old station carry over. Scores are converted from BirdNET-Pi's sensitivity to Wrennie's scale,
and a visit the station's own detection rule wouldn't have counted is marked as counting on
BirdNET-Pi's word: it stays counted, but doesn't make its bird known here, so what Wrennie hears
from then on is held to Wrennie's rule (see
[How Wrennie measures](../docs/INSIGHTS.md#imported-history)). The birds only ever heard that way
are marked on Your list, for a listen. `wrennie import-birdnetpi --rejudge` judges the history by
the station's rule instead, leaving the weaker visits unconfirmed.

## Layout

| Module | Responsibility |
|---|---|
| `audio/` | Sources (files, ALSA microphones, RTSP and network streams), the ring buffer, resampling, clip files, the listening test; lowering the pitch (of a recording, or of sound as it arrives) and the microphone as MP3 for other apps |
| `models/` | The classifier interface, BirdNET+ V3.0 and its location model (`birdnet3.py`), a tone-based fake for tests, and fetching and checking BirdNET's files (`install.py`) |
| `detect/` | Windowing, the privacy gate, which birds count (never, always, only these, a bird's own score), other sounds, merging hits into events, and cutting each recording from scored, voice-free audio |
| `store/` | Schema and migrations, writes (`repo.py`), the queries behind each screen (`queries.py`, `library.py` for recordings, `reviewing.py` for Review) and a connection pool |
| `engine.py` | Wires sources, detection and storage together; live capture with automatic restarts |
| `runtime.py` | Builds a station from its settings: the store, the model, the engine and its sources |
| `settings.py`, `config.py` | The settings and their checks; saving them with a revision, stream passwords kept apart, and what a change needs redone |
| `importers/` | Coming from BirdNET-Pi or Enhanced: its history (`birdnetpi.py`), its settings as proposals to look through (`settings.py`), its backup read as it is uploaded (`oldbackup.py`), a BirdNET-Pi on the same computer (`beside.py`), and running the import for the app (`job.py`) |
| `insights/` | Every Insights topic, reports for a week, month or year (`reports.py`), the year in birds (`year.py`), and the snapshots that keep the topics worked out ahead (`snapshots.py`) |
| `jobs/` | The background job runner (one process at a time) and the station's jobs |
| `photos.py` | Birds' photos from Wikipedia and Wikimedia Commons: freely licensed, credited, fetched once |
| `about.py` | A sentence or two about each bird from the opening of its Wikipedia article: quoted as written, credited (CC BY-SA 4.0), fetched with the photos |
| `notify/` | Alerts: what counts as news, where alerts go and in whose words, queuing and sending them (webhooks, Apprise, MQTT, Web Push, BirdWeather), and telling uptime monitors the station is listening |
| `guides.py` | Field guides elsewhere that a bird's page links to, each found by the bird's own names |
| `backup.py`, `retention.py` | Backups (made, checked, kept, restored); keeping recordings in check: tidying old ones, a limit for each bird, making room when the disk is nearly full |
| `fullbackup.py` | The full backup, with recordings: one .tar written as it is downloaded, and read back, checked and staged as it is uploaded |
| `recordings.py` | What people can do with recordings: delete (with thirty days to change your mind), other formats, lowered pitch, several in a ZIP |
| `picture.py` | The station's picture on its Today page: a photo someone uploaded, or a still it fetches from a camera on its own network |
| `weather.py` | The station's hourly weather: Open-Meteo's, and its own sensors' through Home Assistant, which Open-Meteo never writes over |
| `update.py`, `releases.py` | Updating an installed station, and going back when an update doesn't come up healthy; the nightly look for a newer version |
| `system.py`, `checkup.py`, `logs.py` | What the computer says of itself; the check-up and its fixes; logs kept where the app can show them |
| `power.py`, `asroot.py`, `units/` | The helper that restarts, shuts down or sets the clock as root, and only that; reading and writing in the station's folder as root without trusting it; the systemd units, which come with the code |
| `startover.py` | Starting over: everything heard removed, the station kept |
| `auth/` | Accounts, sessions, share links and tokens; the route list and the middleware that checks it |
| `api/` | The `/api/v2` HTTP API: routes by part of the app (`routes/`), the shared live event reader, middleware |
| `demo.py`, `songs.py` | The Maple Lane demo station and its synthesized clips |
| `demo_live.py` | A simulated microphone that sings the demo species in real time, for `wrennie demo --live` |

## Tests

```bash
uv run pytest            # fast suite; runs anywhere
uv run pytest -m golden  # real BirdNET inference; needs WRENNIE_V3_MODEL_DIR and WRENNIE_GOLDEN_WAV
uv run python scripts/bench.py [--years 5 | --data <station>] [--check]   # speed against the Pi budgets
```

The golden test plays BirdNET-Pi's reference recording to BirdNET+ V3.0, in both of its builds: a
Eurasian Magpie calls in three of its ten windows, and V3.0 hears it in those three and nothing else.
`scripts/fetch_test_assets.sh` fetches what it needs.
