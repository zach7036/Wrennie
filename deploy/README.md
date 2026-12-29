# Installing Wrennie on a station

One line puts Wrennie on a Raspberry Pi (64-bit Raspberry Pi OS Bookworm or newer) or any 64-bit
Debian-based computer:

```bash
curl -fsSL https://zach7036.github.io/wrennie/get.sh | sudo bash
```

It downloads the newest release and its installer, checks that both carry Wrennie's signature, and
runs the installer. The installer checks the computer (Python, the room on the disk, and that the
port is free), shows exactly what it will do, and asks before doing it. What it takes can follow, as
in `… | sudo bash -s -- --beside`; `--help` lists it all.

Its last lines have a link to open, on any computer or phone on the same network. The link has the new
station's setup code in it, so there is no code to copy: only a name and a password to choose. (The code
is also on the station until then: `sudo cat /var/lib/wrennie/setup-code`.)

By hand, with the files of a release downloaded into one folder (`install.sh`, `allowed_signers`, the
bundle and its `.sig`):

```bash
sudo bash install.sh --bundle wrennie-1.0.0.tar.gz
```

## What it does

- Looks at the computer first. BirdNET+ V3.0, the model Wrennie listens with, holds about 1 GB of
  memory (its light build under half that). With less than 1.5 GB of memory (a board sold as 1 GB,
  or smaller) the installer says so and stops, changing nothing. With less than 3 GB (a 2 GB
  Raspberry Pi 4), or on a slower kind of ARM processor (Cortex-A35, A53 or A55: a Raspberry Pi 3
  or Zero 2, and boards like them), a new station starts with the light build, which is a little
  less sure of what it hears; otherwise with the full one. Either can be chosen afterwards in
  Settings → Advanced, and the check-up says when the computer can't keep up with the full one.
  (The numbers are from a PC, not yet from a Raspberry Pi.)
- Installs from Debian's own packages anything missing: `python3-venv`, `ffmpeg`, `alsa-utils`,
  `curl`, `openssh-client`.
- Creates a `wrennie` user (no login, in the `audio` group).
- Installs the release into `/opt/wrennie/releases/<version>` with its own Python environment (its
  packages come from PyPI, each checked against the release's list of hashes) and points
  `/opt/wrennie/current` at it.
- Keeps the station's data in `/var/lib/wrennie` (only the `wrennie` user can read it).
- Runs `wrennie.service`: `wrennie up` on port 8390, restarted if it stops, with systemd's sandboxing
  (it can write only its data folder and can't see anyone's home folder).
- Installs `wrennie-update.path`, so the app's Update button can ask for an update without the web
  app ever running anything as root.
- Installs `wrennie-power.path` the same way, for the few other things only root can do: restart
  Wrennie, restart or shut down the computer, and set a clock the computer isn't keeping right by
  itself. The app can only ask for those four (`wrennie/power.py`), and each is on the station's
  audit log.
- Installs `wrennie-switch.path` the same way, for taking the place of a BirdNET-Pi on the same
  computer and for giving it back (`wrennie/switch.py`; see Taking BirdNET-Pi's place). On a
  computer with no BirdNET-Pi it does nothing.
- Keeps the remover the release brings as `/opt/wrennie/uninstall.sh`, and says so in its last lines
  (see Removing).

No helper trusts what is in the data folder, which belongs to the `wrennie` user and not to
root: a request is read only as a small ordinary file, and what a helper writes there replaces
whatever is in its place instead of being written through it.

The units come with each release (`engine/src/wrennie/units`), so an update also brings any change
to them. To see them as they would be written: `/opt/wrennie/current/venv/bin/python -m wrennie.units show`.

## On a computer with BirdNET-Pi: the station moves, in the one go

When the installer finds a BirdNET-Pi (by reading `/etc/birdnet/birdnet.conf` as text, never running
it), installing Wrennie moves the station to it. Nobody has to open Wrennie's settings afterwards
and switch over: the plan says so, and the one question is "Go ahead, and move this station to
Wrennie?".

1. Wrennie is installed, and BirdNET+ V3.0 downloaded, as on any computer.
2. BirdNET-Pi's history is brought in (a consistent copy of `birds.db` is read), and its recordings
   are linked where they are: they play in Wrennie from BirdNET-Pi's own folder.
3. Wrennie takes over (see Taking BirdNET-Pi's place, below): BirdNET-Pi finishes analyzing what it
   had recorded and is stopped, the microphone is tried, and Wrennie listens to it and answers on
   port 80 too, so the address people already use for the station opens Wrennie. For a few minutes
   meanwhile the station doesn't listen.
4. What BirdNET-Pi heard since its history was read is brought in too, so the birds of those
   minutes aren't missing. (Should that fail, the installer says so; the station has moved.)

Wrennie listens to what the station already has of its own, when it has anything (a station
installed before); otherwise to the sound card BirdNET-Pi recorded from, when its settings name one
that is there (`REC_CARD`), or else to the first microphone there is (one plugged in over USB
first).

Opening Wrennie for the first time is then two things: making an account, and one page that says
what came over (what the station heard, its recordings, what it listens to, how it was set up) and
what didn't, with where each is set in Wrennie. BirdNET-Pi's settings come over by themselves as
the account is made: every one its owner had chosen, each put where it belongs here. (What only
BirdNET-Pi's installer chose stays as Wrennie has it; passwords are never brought over.) The same
summary stays in Settings → Advanced.

This guide says "BirdNET-Pi" for BirdNET-Pi and for BirdNET-Pi Enhanced alike. To the person at
the station, the app is called what they know it as: on a computer whose BirdNET-Pi is Enhanced
(it has Enhanced's page for checking for a release, or was fetched from Enhanced's repository),
the installer, the uninstaller and every screen say "BirdNET-Pi Enhanced" in full, so it is never
taken for BirdNET, the model that identifies the birds in all three.

BirdNET-Pi is stopped, never removed: its programs, its recordings, its database and its settings
stay where they are, and **Go back to BirdNET-Pi** (Settings → Advanced, or
`sudo /opt/wrennie/current/venv/bin/python -m wrennie.switch back`) starts it again as it was.

When Wrennie can't take over, nothing of BirdNET-Pi's is left changed, and Wrennie stays beside it
(next section). The installer says why, and ends with status 4 instead of 0:

- The microphone can't be opened, or gives no sound at all: BirdNET-Pi is started again as it was.
- BirdNET-Pi listens to cameras, not to a microphone: their addresses come over without their
  passwords, so Wrennie can't hear them by itself. (This one is known beforehand: the plan says
  so, and the installer ends with status 0.) Add them in Settings → Listening, then switch over
  in Settings → Advanced.
- No microphone is found on the computer.

## Beside a BirdNET-Pi

With `--beside`, BirdNET-Pi is left running, with Wrennie beside it to try; switching over is then
in Wrennie's Settings → Advanced. This is also how the two stand for the minutes before Wrennie
takes over, and whenever it couldn't. Beside a BirdNET-Pi:

- Wrennie listens to BirdNET-Pi's own live stream (`http://127.0.0.1:8000/stream`), so the two never
  compete for the microphone, and runs at a lower priority, so BirdNET-Pi comes first. It takes the
  stream only when it plays: not while nothing is sent to it, and not while BirdNET-Pi lowers its
  pitch for people's ears ("Freq shift" on its Spectrogram page: BirdNET would hear other birds in
  it). The installer says so, and the stream can be added in Settings → Listening later. With
  several cameras, the stream carries only one of them, and the installer says that too.
- Beside a BirdNET-Pi, Wrennie never takes the microphone by itself: with no stream it doesn't
  listen, and says why (on the Station page and in the check-up). If BirdNET-Pi's stream stops
  (BirdNET-Pi removed, say), the check-up says so and offers to use the microphone, which it does
  only once BirdNET-Pi no longer records.
- It leaves BirdNET-Pi the room it keeps on the disk. BirdNET-Pi deletes its oldest recordings once
  its disk is `PURGE_THRESHOLD` full (95% unless set), so what is free below that mark is
  BirdNET-Pi's: the installer counts only the room beyond it, and Wrennie keeps enough free that it
  never fills the disk that far (it stops keeping new recordings first; detections carry on). On a
  disk BirdNET-Pi has already filled to there, see the next section. It won't take BirdNET-Pi's
  ports (80, 8000, 8080, 8501, 8888), and on a board with less than 3 GB of memory it says that the
  two side by side use most of it.
- BirdNET+ V3.0, the model Wrennie listens with, is a newer version of the BirdNET model BirdNET-Pi
  uses, so BirdNET-Pi's own files aren't it (BirdNET-Pi keeps them, and goes on using them). The
  installer downloads it from its makers' release (about 200 MB, once; each file is checked), so
  Wrennie can identify birds as soon as you open it. With no internet just then, or with `--no-model`,
  the installer carries on without it and Wrennie offers to download it when you open it: until
  it has it, it can't identify any birds, and it starts listening by itself once it does.
- It brings in BirdNET-Pi's history (with `--beside`, it asks first), reading a consistent copy of
  `birds.db` made with SQLite's online backup while BirdNET-Pi carries on. Its recordings are linked where they are:
  they play in Wrennie from BirdNET-Pi's own folder, and Wrennie never tidies, moves or deletes them.
- Wrennie is let read, and never change, BirdNET-Pi's own folder and its recordings (the folder
  holding `By_Date`). The service still sees nothing else of anyone's home folder: those are shown
  to it read-only (`ProtectHome=tmpfs` with `BindReadOnlyPaths`), so that in the app its settings
  can be looked through, its newer history brought in again later, and its recordings played (a
  recording is never followed through a link out of BirdNET-Pi's recordings). If BirdNET-Pi puts a
  new folder in place of one Wrennie is shown (restoring a backup replaces `By_Date`), Wrennie
  restarts to see the new one. If BirdNET-Pi's recordings are closed to other users on the
  computer they are left out (Wrennie is not made a member of anyone's group); bring them in with
  BirdNET-Pi's backup instead.
- Before removing BirdNET-Pi one day, press "Keep copies here" (Settings → Advanced → Coming from
  BirdNET-Pi → Its recordings): the recordings that still play from its folder are copied into
  Wrennie's own. And set up the microphone for Wrennie (the check-up offers it once BirdNET-Pi no
  longer records): with BirdNET-Pi gone, its live stream is gone too. After it is gone the service
  starts as before; it is simply shown nothing there.
- The station's place and time zone come from BirdNET-Pi's settings, and Wrennie's Station page
  links back to the old app.
- Nothing of BirdNET-Pi's is changed: its files, its web server (Caddy on port 80), its services and
  its cron jobs are left alone. Removing Wrennie leaves BirdNET-Pi exactly as it was. (CI installs
  Wrennie beside a made-up BirdNET-Pi and checks exactly this: every file there byte for byte as it
  was, with the same owner and permissions.)
- `--no-import` leaves all of BirdNET-Pi's history, settings and recordings unread: the service is
  shown none of its folders, only told that BirdNET-Pi is there (so it never takes its microphone).

### On a disk BirdNET-Pi keeps nearly full

A BirdNET-Pi that has run for a while has filled its disk to just under that mark, and holds it
there: every five minutes it looks, and once the disk is that full it deletes its oldest
recordings. So there is no room beyond what it keeps, and whatever is put on the disk, BirdNET-Pi
deletes about as much of its oldest recordings again. (Lowering its threshold doesn't change
that: the room it keeps free grows with it.)

What it deletes is the sound: each recording, and that recording's spectrogram picture. It never
deletes what it heard. Every detection stays in BirdNET-Pi's history (`birds.db`) with its counts
and its charts, is still listed there, and can still be brought into Wrennie: one whose recording
was deleted just can't be played any more.

When Wrennie fits on the disk, but only in that room:

- The installer says so before anything is changed: how full BirdNET-Pi keeps the disk, about how
  much of its oldest recordings it will delete at most, as one figure (what Wrennie takes, for
  which the installer allows about 700 MB, and twice the size of `birds.db` for bringing its
  history in, less whatever room is free beyond what BirdNET-Pi keeps), that the recordings
  it protects are never deleted (the ones locked on its Recordings page; on BirdNET-Pi Enhanced
  also pinned ones and each bird's best), that only the sound goes and every detection stays, and
  that the recordings it does delete are gone for good, also once Wrennie is removed. Then it asks
  whether to go ahead, and takes anything but a yes as no.
- `--yes` doesn't answer that question. With no one to ask, add `--share-disk`; without it the
  installer stops there (exit status 3), saying the same and having changed nothing. To leave
  BirdNET-Pi's recordings as they are, make the room it names yourself first, and install before
  new recordings fill it.
- If BirdNET-Pi is set to stop recording when its disk is full (Disk Management: Keep, in its
  Advanced Settings; `FULL_DISK=keep`) the installer refuses, `--share-disk` or not: filling the
  disk would stop BirdNET-Pi listening.
- If Wrennie doesn't fit on the disk at all (about 1 GB), the installer stops, as on any computer.
- When it is done it says what Wrennie takes, as measured, and how full the disk is now.

After that Wrennie leaves BirdNET-Pi's room alone. It keeps recordings of its own only while more
is free than BirdNET-Pi keeps, and half a gigabyte besides ("Always keep free" in Settings →
Recordings & photos), which on such a disk is seldom or never. It counts every bird it hears all
the same, BirdNET-Pi's recordings play in it, and its check-up says the disk is short of room.
Lowering "Always keep free" lets Wrennie keep its own; BirdNET-Pi then deletes as much of its
oldest recordings for each one (the sound only, as above). Leave the choice under it at "Stop keeping new recordings", as it is
installed: set to "Make space by removing old recordings", Wrennie keeps every new recording however
little is free and thins its own old ones, which makes no room that lasts, since BirdNET-Pi fills
it again. Have the installer bring BirdNET-Pi's history in: later, the app brings history in, or
copies recordings over, only with that much free besides. What Wrennie adds as time goes by comes
out of the same room, a little at a time: its database as birds are counted, its backups, and each
update (the release before stays beside the new one, about as much again).

## Taking BirdNET-Pi's place, and going back

The installer does this itself, once Wrennie is installed (above). A station that was put beside
BirdNET-Pi to try, that couldn't take over just then, or that has gone back, does it from the app:
**Settings → Advanced → Coming from BirdNET-Pi → Switch over to Wrennie**. It says what will happen
and asks first. Either way it is the same thing, done by the same helper.

The birds are still identified by BirdNET. BirdNET is the model, and BirdNET-Pi and Wrennie are two
apps around it: what stops is the BirdNET-Pi app, and Wrennie listens with BirdNET+ V3.0, the
newer version of the model BirdNET-Pi uses. Then:

- BirdNET-Pi's recording and its live stream stop, and it is given a few minutes to finish analyzing
  what it had already recorded.
- The microphone is tried, as the user Wrennie runs as. If it can't be opened or gives no sound,
  everything is put back as it was and the app says why.
- Wrennie is set to listen to that microphone (or, with no microphone chosen, to the cameras and
  streams it already has), and BirdNET-Pi's live stream is turned off in its settings.
- The rest of BirdNET-Pi's services (its pages, Caddy, PHP, Icecast, its charts and logs) are
  stopped and masked, so that nothing starts them again, at a restart of the computer or otherwise.
  How each one stood is written down first (`/var/lib/wrennie-switch/state.json`, root's own).
- BirdNET-Pi's scheduled jobs in `/etc/crontab` (the lines under its `#birdnet` marks) are paused:
  each is put behind `#wrennie-paused `, and nothing else in the file is touched.
- One job of BirdNET-Pi's carries on: its tidying (`disk_check.sh`), which keeps its disk from
  filling by deleting its oldest recordings once the disk is `PURGE_THRESHOLD` full. A BirdNET-Pi
  that has run for a while keeps its disk that full, and its recordings are only Wrennie's to
  read: with nothing making room, Wrennie could never keep a recording of its own. So as Wrennie's
  new recordings fill the disk, BirdNET-Pi's oldest ones make room for them, by BirdNET-Pi's own
  rules (locked and pinned ones, and each bird's best, are never deleted). Only the sound goes:
  every detection stays, in BirdNET-Pi's history and in Wrennie's. Wrennie, which beside
  BirdNET-Pi kept more than that free, keeps half of it free from then on (at least 0.5 GB, at
  most what it kept), so its recordings can fill the disk that far. A BirdNET-Pi set never to
  delete recordings ("Keep", in its Disk Management) has this job paused with the rest, and
  nothing is deleted: Wrennie stops keeping new recordings when the disk is nearly full, and says so.
- If nothing else answers on port 80, Wrennie answers there too, so the address people already use
  for the station opens Wrennie. Its own port (8390) keeps working.

Nothing of BirdNET-Pi's is deleted or edited: its programs, its recordings, its database and its
settings stay where they are. **Go back to BirdNET-Pi**, in the same place, undoes it: the jobs are
written as they were, each service is unmasked, linked where it was linked, and started if it was
running, Wrennie gives up port 80, listens to BirdNET-Pi's live stream again, and keeps as much of
the disk free as it did beside BirdNET-Pi. BirdNET-Pi will
have nothing for the time Wrennie stood in for it; Wrennie keeps what it heard. A part that can't
be put back doesn't stop the rest: Wrennie names it, and going back once more finishes it.

From a shell, should the app not be reachable:

```bash
sudo /opt/wrennie/current/venv/bin/python -m wrennie.switch status
sudo /opt/wrennie/current/venv/bin/python -m wrennie.switch back
```

Removing Wrennie goes back to BirdNET-Pi first (see Removing).

## An https address (for the installable app and alerts on your phone)

Browsers only let a site be installed as an app, work offline and send notifications over https.
With [Tailscale](https://tailscale.com) on the station and your phone:

```bash
sudo tailscale serve --bg 8390
```

Wrennie is then at `https://<station>.<your-tailnet>.ts.net`, with a real certificate, at home and
away, and nowhere else. That address is Wrennie's only: after going back to BirdNET-Pi it still
opens Wrennie, and BirdNET-Pi is at `http://<station>.local/` on your home network.

## Updating

From the app (Station → Updates), or by hand:

```bash
sudo /opt/wrennie/current/venv/bin/python -m wrennie.update --bundle wrennie-0.2.0.tar.gz
```

After an update, each person who opens the app is told once what changed, in a few lines
("What's new"); the notes are also on the Station page, under Updates. They are written in
`engine/src/wrennie/whatsnew.json`, and a release can't be built without one for its version.

An update checks the release's signature and files, installs it beside the running version, backs
the station up, switches over and waits for the new version to answer healthy: three minutes, or up to
fifteen for one that is still starting because it has years of history to bring up to date
and, if a microphone or camera was working just before, to get sound from one again. If it doesn't,
the station goes back to the previous version and restores the backup, since a migration may already
have changed the database.

## Restoring a backup by hand

Settings → Backups restores a backup in the app. If the app doesn't open (because the station's database
is damaged, say), do it from a terminal. This stops Wrennie, lists its backups, restores one, and starts
Wrennie again. Put the name of a backup from the list in place of `NAME`:

```bash
sudo systemctl stop wrennie
sudo wrennie backup list
sudo wrennie backup restore NAME
sudo systemctl start wrennie
```

Before a restore replaces the station's database, settings and passwords, Wrennie saves a copy of them
in the station's `backups` folder. Damaged files can't go into a backup, so they're kept there as they
are for 30 days, with names that start with `wrennie-damaged`. If the database is missing, the settings
and passwords are kept the same way. If a copy can't be saved, the restore stops and nothing is replaced.

## Removing

```bash
sudo bash /opt/wrennie/uninstall.sh
```

The remover comes with each release, and the installer keeps it beside the releases, where an
update leaves it (from a checkout: `sudo bash deploy/uninstall.sh`). It finds where Wrennie is from
its service, shows what it will do, and asks before doing it.

- It stops Wrennie, takes its services out of systemd (`wrennie.service`, `wrennie-update` and
  `wrennie-power`, the helper that switches over from BirdNET-Pi, and anything added to them) and
  removes its programs (`/opt/wrennie`).
- The station's data (`/var/lib/wrennie`: its history, recordings, settings and accounts) is kept,
  with the `wrennie` user that owns it, unless you say to delete it. That is asked separately
  ("Also delete the station's data…? It can't be undone."), and anything but a yes is a no. Data
  that was kept is the station's again when Wrennie is next installed. To delete it later, run the
  remover again with `--delete-data`, or: `sudo rm -r /var/lib/wrennie && sudo userdel wrennie`.
- A BirdNET-Pi beside it is left exactly as it is. If Wrennie has taken over from BirdNET-Pi, the
  remover goes back to BirdNET-Pi first (BirdNET-Pi's services and scheduled jobs run again as
  they did), and removes nothing at all if that doesn't work.
- `--yes` doesn't ask, and keeps the station's data. `--yes --delete-data` removes everything: the
  data and the user too. `--root DIR` and `--data DIR` say where Wrennie is, for when its service
  is gone and it isn't in `/opt/wrennie` and `/var/lib/wrennie`.
- It ends by saying what was removed and what was kept. Run a second time, or on a computer
  without Wrennie, it says so and changes nothing.

What it leaves in place: what the installer added from Debian's packages (`ffmpeg` and the others,
which other programs may use; it names them), Wrennie's lines in the system's journal, and whatever
was set up around it by hand, such as a Tailscale address (`tailscale serve`). Recordings that
BirdNET-Pi deleted to make room for Wrennie don't come back; the room does. (Its detections were
never deleted: only the sound of those recordings.)

## Signing releases (for the project)

Releases are signed with an SSH key so a station can tell a real release from anything else:

```bash
ssh-keygen -t ed25519 -C wrennie-release -f wrennie-release    # once, kept safe
```

Add the private key (`wrennie-release`) as the repository secret `RELEASE_SIGNING_KEY`, and put the
public key into `deploy/allowed_signers` as one line:

```
wrennie-release namespaces="wrennie-release" ssh-ed25519 AAAA…
```

`.github/workflows/release.yml` builds, signs and publishes a release for each `v*` tag, with
`install.sh` beside it (the two files a station needs). A tag with a hyphen in it (`v1.1.0-test.1`)
is published as a trial, which is never the release a station is offered (it says which trial it is,
and `install.sh` run with it on a station that is set up installs it as an update): a station looks through
the repository's releases for the newest that is whole (it carries `wrennie-<version>.tar.gz`). Without
the secret a release is unsigned, and the installer asks before installing one.

The project's key (fingerprint
`SHA256:S5eWNqvfrgvX93B+6DtFylD7z11PCbriM/paxdMMEFs`) has its public half in `deploy/allowed_signers` and in `deploy/get.sh`,
and a signed release carries that file beside `install.sh`. An installer with `allowed_signers`
in its own folder holds the release to its signature and never asks about an unsigned one: it
refuses it. So a bundle built by hand from a checkout (`build_release.py` without `--sign`) is
installed from a copy of `install.sh` that hasn't the key beside it, which is what the checks
that build their own bundle do.

## Run for someone, from a page

BirdNET-Pi Enhanced's "Move to Wrennie" page runs this same installer for its owner, who never sees
a terminal. Three things in `install.sh` are there for it (and for anything else that runs it on
someone's behalf):

- `--check` only looks. It answers in one line of JSON (can this computer run Wrennie, which build
  of the model it would use, whether the station would move, whether a disk would be shared and how
  much the old app would delete) and changes nothing. What stops it is an answer too: `"can": false`
  with the reason in `why`, and in a word in `code` (`system`, `memory`, `port`, `disk`).
- `--progress FILE` keeps word of how far it has got in that file, as JSON: `state` (`running`,
  `done`, `beside`, `failed`), `step` (`install`, `setup`, `history`, `model`, `start`, `takeover`,
  `ready`) and `message`. Whatever is in the file already stays, and so does who may read it.
- `WRENNIE_SETUP_CODE` (in the environment, never on the command line) is the setup code the new
  station will ask its owner for. The page holds it and hands it over as it opens Wrennie
  (`/setup#code=…`), so nobody reads one off a terminal. It is taken for a station new here only.

If Wrennie doesn't answer after taking over, the installer starts the old app again before it ends.
A release's `install.sh` is signed like its bundle (`install.sh.sig`), so the page can check it is
Wrennie's before running it as root.
