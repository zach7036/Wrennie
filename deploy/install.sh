#!/usr/bin/env bash
# Install Wrennie on a Raspberry Pi (or any 64-bit Debian-based computer).
#
# It shows what it will do and asks before doing it. It installs into /opt/wrennie (each release in
# its own folder, with /opt/wrennie/current pointing at the running one), keeps the station's data
# in /var/lib/wrennie, runs as its own "wrennie" user, and serves the app on port 8390.
#
# On a computer with BirdNET-Pi it moves the station to Wrennie, all in this one go: BirdNET-Pi's
# history is brought in, then BirdNET-Pi is stopped (never removed: its files, its recordings and
# its settings all stay where they are), and Wrennie takes the microphone and the address
# BirdNET-Pi's pages were at (port 80). The microphone is tried first: when it gives no sound,
# BirdNET-Pi is started again as it was, and Wrennie stays beside it (the installer then ends with
# status 4). Going back to BirdNET-Pi is in Wrennie's Settings → Advanced, whenever its owner likes.
# Wrennie is let read (never change) BirdNET-Pi's own folder and its recordings, so its settings can
# be looked through in the app and its recordings play there.
#
# With --beside, BirdNET-Pi is left running instead, with Wrennie beside it to try: Wrennie then
# listens to BirdNET-Pi's own live stream and never takes the microphone from it (with no stream to
# hear, it waits to be given one), and touches nothing of BirdNET-Pi's: its files, its web server
# (Caddy, port 80), its services and its cron jobs, and BirdNET-Pi keeps priority on the processor.
# Switching over is then in Wrennie's Settings → Advanced. Wrennie is put beside BirdNET-Pi too when
# it would have nothing to listen to by itself (BirdNET-Pi listens to cameras, whose passwords
# aren't brought over; or no microphone is found), and says what to do then.
#
# A BirdNET-Pi that has run for a while keeps its disk nearly full: it deletes its oldest recordings
# to stay under a limit, so anything put on the disk makes it delete as much of them again. There
# the installer says how much that would be, and goes ahead only when you say so (--yes alone
# doesn't say so). Set to stop recording when the disk is full instead, BirdNET-Pi is never pushed
# that far: the installer stops.
#
# To install the newest release: curl -fsSL https://zach7036.github.io/wrennie/get.sh | sudo bash
# (get.sh, beside this, downloads it, checks it and runs this.) By hand:
#
#   sudo ./install.sh --bundle wrennie-1.0.0.tar.gz         # a release (its .sig beside it)
#   sudo ./install.sh --from-source /path/to/Wrennie       # a checkout (web/build built)
#
# It also downloads BirdNET+ V3.0, the model that names the birds, from its makers' release (each
# file is checked), so the station is ready to listen when it is first opened. With no internet
# just then, or with --no-model, the app offers to download it instead.
#
# Options: --yes (don't ask), --port N, --beside (leave BirdNET-Pi running, with Wrennie beside it to
#          try), --no-import (leave BirdNET-Pi's history, settings and recordings unread),
#          --share-disk (on a disk BirdNET-Pi keeps nearly full: yes, it may delete its oldest
#          recordings to make room for Wrennie), --no-model (don't download BirdNET now),
#          --no-systemd (containers and tests), --root DIR (/opt/wrennie), --data DIR (/var/lib/wrennie)
#
# With --check it only looks: it says, as one line of JSON, whether this computer can run Wrennie
# and what installing would do, and changes nothing. That is for whatever asks on someone's behalf
# (BirdNET-Pi Enhanced's "Move to Wrennie" page), which may also hand over the setup code its owner
# will be asked for, in WRENNIE_SETUP_CODE, so nobody is sent to a terminal to read one. With
# --progress FILE, how far the installer has got is kept in that file as JSON while it works (state:
# running, done, beside or failed; the step it is at; and what it has to say), for a page to show.
#
# To remove Wrennie again: sudo bash /opt/wrennie/uninstall.sh
set -euo pipefail
umask 022  # (what it installs is run by Wrennie's own user, however strict the one is of whoever runs this)

ROOT=/opt/wrennie
DATA=/var/lib/wrennie
PORT=8390
BUNDLE=""
SIGNATURE=""
SOURCE=""
YES=0
IMPORT=1
SYSTEMD=1
SHARE_OK=0  # --share-disk: BirdNET-Pi may delete its oldest recordings to make room for Wrennie
BESIDE_ONLY=0  # --beside: leave BirdNET-Pi running, with Wrennie beside it to try
MODEL=1  # --no-model: leave downloading BirdNET to the app
CHECK=0  # --check: only look, and answer as JSON
PROGRESS=""  # --progress FILE: how far it has got, kept there as JSON
SAID_WHY=0  # (it stopped with a reason given)
AGAIN="run this again"  # what to do once something is put right, as said to whoever asked
REASON="" PLANNED=0  # (for --check: why it can't, in a word; and whether the plan was reached)
USER_NAME=wrennie
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Room on the disk, in MB: a release with its Python packages (and room for pip to unpack them),
# BirdNET's files (BirdNET+ V3.0 is 189 MB; downloaded here, or by the app once told to),
# and what is always left free (as the app leaves when it brings history in).
SOFTWARE_MB=500
MODEL_MB=200
SPARE_MB=512

# -- as the station's own user
# What is done in the station's own folder is done as its own user, who can write nowhere else: root
# writing there could be led, by something put in that folder, to write over a file of the system's.
as_station() { ( umask 077; cd / && runuser -u "$USER_NAME" -- "$@" ); }
# The same, able to read any file as well (never to change one): BirdNET-Pi's history lies in its
# user's home, which is closed to everyone else.
as_reader() {
  ( umask 077; cd / && setpriv --reuid "$USER_NAME" --regid "$USER_NAME" --init-groups \
    --inh-caps=+dac_read_search --ambient-caps=+dac_read_search -- "$@" )
}
claimed() {  # claimed -> 0 when someone has set the station up: its first account asks for no setup code
  [[ -e $DATA/wrennie.db ]] || return 1
  as_station python3 - "$DATA/wrennie.db" <<'PY'
import sqlite3
import sys

try:
    con = sqlite3.connect(sys.argv[1], timeout=20)
    accounts = con.execute("SELECT count(*) FROM users").fetchone()[0]
except sqlite3.Error as exc:
    accounts = 0 if "no such table" in str(exc) else 1
sys.exit(0 if accounts else 1)
PY
}

# -- the app already here, by its name
# What its owner knows it as: "BirdNET-Pi Enhanced" when it is that version of BirdNET-Pi (it has
# Enhanced's own page for checking for a release, or was fetched from Enhanced's repository).
# BirdNET is the model both use, and Wrennie too, so the app is always called by its full name.
# Everything said below is written with "BirdNET-Pi", and goes out through `called`.
OLD="BirdNET-Pi"
is_enhanced() {  # is_enhanced FOLDER -> 0 when the BirdNET-Pi there is BirdNET-Pi Enhanced
  [[ -n $1 && -d $1 ]] || return 1
  [[ -f $1/scripts/release_updates.php ]] && return 0
  [[ -f $1/.git/config ]] || return 1
  [[ "$(head -c 65536 "$1/.git/config" 2>/dev/null | tr -d '\0' | tr '[:upper:]' '[:lower:]')" == *birdnet-pi-enhanced* ]]
}
called() {  # called TEXT -> TEXT with that app called by its name (a folder keeps its own)
  local text=$1 slash=/
  if [[ $OLD != BirdNET-Pi ]]; then
    text=${text//BirdNET-Pi/$OLD}
    text=${text//"$OLD Enhanced"/$OLD}
    text=${text//"$slash$OLD"/"${slash}BirdNET-Pi"}
    text=${text//"$OLD$slash"/"BirdNET-Pi$slash"}
    text=${text//"$OLD-"/BirdNET-Pi-}
  fi
  printf '%s' "$text"
}
# (Its own folder is where the settings it reads really are.)
if [[ -f /etc/birdnet/birdnet.conf ]] && is_enhanced "$(dirname "$(readlink -f /etc/birdnet/birdnet.conf)")"; then
  OLD="BirdNET-Pi Enhanced"
fi
# -- saying things
say() { [[ $CHECK == 1 ]] || printf '\n\033[1m%s\033[0m\n' "$(called "$*")"; }
note() { [[ $CHECK == 1 ]] || printf '  %s\n' "$(called "$*")"; }
fail() {
  local why
  why="$(called "$*")"
  if [[ $CHECK == 1 ]]; then checked false "$why"; exit 0; fi  # (an answer, not a failure)
  SAID_WHY=1
  progress failed "" "$*"
  printf '\n\033[31mStopped:\033[0m %s\n' "$why" >&2; exit 1
}
progress() {  # progress STATE STEP [SAYING] : kept in --progress FILE, when one was given
  [[ -n $PROGRESS ]] || return 0
  # (What is in the file already stays, and so does who may read it: whoever made it chose that.)
  P_STATE="$1" P_STEP="$2" P_SAYING="$(called "${3:-}")" P_PORT="$PORT" P_CODE="${EXPECTS--}" python3 - "$PROGRESS" <<'PY' || true
import json
import os
import sys
import time

path, e = sys.argv[1], os.environ
try:
    with open(path, encoding="utf-8") as f:
        now = json.load(f)
except (OSError, ValueError):
    now = {}
now.update(state=e["P_STATE"], message=e["P_SAYING"], port=int(e["P_PORT"]), updated=int(time.time()))
if e["P_STEP"]:
    now["step"] = e["P_STEP"]
if "code" in now and e["P_CODE"] != "-":  # the code Wrennie really expects, once that is known
    now["code"] = e["P_CODE"]
# (The folder it is in may be someone else's: a link waiting there under this name isn't written through.)
new = path + ".new"
if os.path.lexists(new):
    os.unlink(new)
with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
    json.dump(now, f)
    try:
        was = os.stat(path)
        os.chown(f.fileno(), was.st_uid, was.st_gid)
        os.chmod(f.fileno(), was.st_mode & 0o777)
    except OSError:
        os.chmod(f.fileno(), 0o644)
os.replace(new, path)
PY
}
checked() {  # checked true|false WHY : the answer to --check, as one line of JSON
  # (Whatever wasn't worked out before it stopped is left out, or zero.)
  local stays=""
  [[ $PLANNED == 1 ]] && stays="${STAYS:-}"
  C_CAN="$1" C_WHY="$2" C_REASON="$REASON" C_OLD="$OLD" C_BOARD="${BOARD:-}" C_MEMORY="${MEMORY_MB:-0}" \
  C_MODEL="${MODEL_SIZE:-}" C_MODEL_MB="${MODEL_FETCH_MB:-0}" C_MOVE="${MOVE:-0}" C_STAYS="$stays" \
  C_ALREADY="${ALREADY:-0}" C_USES="${USES:-0}" C_DELETES="${DELETES_MB:-0}" \
  C_HISTORY_ROOM="${HISTORY_ROOM:-1}" C_HISTORY_SHORT="${HISTORY_SHORT:-0}" \
  C_PURGE="${PURGE:-95}" C_FULL="${FULL:-purge}" C_FREE="${THEIRS_FREE:-0}" C_PROTECTS="${PROTECTS:-}" \
  C_RECS="${BNP_RECS:-}" C_HOME="${BNP_HOME:-}" C_HOST="${HOST:-}" C_PORT="$PORT" C_CAMERAS="${CAMERAS:-0}" \
  C_HERE="$([[ -x $ROOT/current/venv/bin/python ]] && echo 1 || echo 0)" python3 - <<'PY'
import json
import os

e = os.environ
number = lambda key: int(e.get(key) or 0)  # noqa: E731
uses = e["C_USES"] == "1"
print(json.dumps({
    "check": 1,
    "can": e["C_CAN"] == "true",
    "asked": True,
    "code": e["C_REASON"],
    "why": e["C_WHY"],
    "old": e["C_OLD"],
    "beside": bool(e["C_HOME"]),
    "board": e["C_BOARD"],
    "memory_mb": number("C_MEMORY"),
    "model": e["C_MODEL"],
    "model_mb": number("C_MODEL_MB"),
    "move": e["C_MOVE"] == "1",
    "stays": e["C_STAYS"],
    "already": e["C_ALREADY"] == "1",
    "installed": e["C_HERE"] == "1",
    "share": uses,
    "share_mb": number("C_DELETES") if uses else 0,  # how much of its oldest recordings BirdNET-Pi deletes for it
    "purge": number("C_PURGE"),
    "full": e["C_FULL"],
    "free_mb": number("C_FREE"),
    "protects": e["C_PROTECTS"],
    "history": e["C_HISTORY_ROOM"] == "1",
    "history_short_mb": number("C_HISTORY_SHORT"),
    "recordings": bool(e["C_RECS"]),
    "cameras": number("C_CAMERAS"),
    "host": e["C_HOST"],
    "port": number("C_PORT"),
}))
PY
}
ask() {  # ask "question" -> 0 for yes
  [[ $YES == 1 ]] && return 0
  local answer
  read -r -p "$(called "$1") [y/N] " answer </dev/tty || return 1
  [[ $answer =~ ^[Yy]$ ]]
}

# Where Wrennie is already, as its service says (the remover reads it the same way): installed again with
# nothing said of that, it stays there. It would begin a new, empty station in the usual place otherwise.
says() { sed -nE "/$1/{s//\\1/p;q;}" /etc/systemd/system/wrennie.service 2>/dev/null || true; }
WAS="$(says '^Environment=WRENNIE_INSTALL_ROOT=([^ ]+).*')"; ROOT="${WAS:-$ROOT}"
WAS="$(says '^ExecStart=.* --data ([^ ]+).*')"; DATA="${WAS:-$DATA}"
WAS="$(says '^ExecStart=.* --port ([0-9]+).*')"; PORT="${WAS:-$PORT}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --bundle) BUNDLE="$2"; shift 2 ;;
    --signature) SIGNATURE="$2"; shift 2 ;;
    --from-source) SOURCE="$2"; shift 2 ;;
    --yes) YES=1; shift ;;
    --port) PORT="$2"; shift 2 ;;
    --root) ROOT="$2"; shift 2 ;;
    --data) DATA="$2"; shift 2 ;;
    --no-import) IMPORT=0; shift ;;
    --beside) BESIDE_ONLY=1; shift ;;
    --share-disk) SHARE_OK=1; shift ;;
    --no-model) MODEL=0; shift ;;
    --check) CHECK=1; AGAIN="come back to this page"; shift ;;
    --progress) PROGRESS="$2"; AGAIN="try again"; shift 2 ;;
    --no-systemd) SYSTEMD=0; shift ;;
    -h|--help) sed -n '2,54p' "$0"; exit 0 ;;
    *) fail "unknown option $1 (see --help)" ;;
  esac
done

[[ -n $BUNDLE || -n $SOURCE || $CHECK == 1 ]] || fail "give a release with --bundle, or a checkout with --from-source"
[[ $EUID -eq 0 || $CHECK == 1 ]] || fail "run it with sudo: it creates a user, folders and a service"
[[ $PORT =~ ^[1-9][0-9]{0,4}$ ]] && (( PORT <= 65535 )) || fail "--port takes a number, like --port 8390"
(( PORT >= 1024 )) \
  || fail "Wrennie can't serve on a port below 1024 (it runs as its own user, without root's powers): choose another with --port, like 8390"

# -- what's here -----------------------------------------------------------------------------------

say "Checking this computer"
ARCH="$(uname -m)"
case "$ARCH" in
  aarch64|arm64|x86_64) note "64-bit ($ARCH): good" ;;
  *) REASON=system; fail "Wrennie needs a 64-bit system (on a Raspberry Pi: Raspberry Pi OS 64-bit). This is $ARCH." ;;
esac
REASON=system
command -v python3 >/dev/null || fail "Python 3 isn't installed"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' \
  || fail "Wrennie needs Python 3.11 or newer; this has $(python3 -V 2>&1). Raspberry Pi OS Bookworm has 3.11."
note "$(python3 -V): good"
REASON=""

# Memory and the processor. BirdNET+ V3.0, the model Wrennie listens with, is a large one: loaded,
# it holds about 1 GB of memory, and about a third more for a moment while it starts. Its light
# build, made for small computers, holds under half that. So with under 1.5 GB of memory (the
# boards sold as 1 GB, and smaller) Wrennie can't run, and says so before anything is changed. With
# under 3 GB (the boards sold as 2 GB) it listens with the light build, as it does on the slower
# kinds of ARM processor (Cortex-A35, A53 and A55, as in a Raspberry Pi 3 or Zero 2), where the full
# one may not keep up. Which build it uses can be changed in the app afterwards.
MEMORY_KB="$(awk '/^MemTotal:/ {print $2; exit}' /proc/meminfo 2>/dev/null || true)"
MEMORY_MB=$(( ${MEMORY_KB:-0} / 1024 ))
CORES="$(nproc 2>/dev/null || echo 1)"
BOARD="$( { tr -d '\0' < /proc/device-tree/model; } 2>/dev/null || true)"
SLOW=0
if grep -Eiq '^CPU part[[:space:]]*:[[:space:]]*0x(d03|d04|d05)$' /proc/cpuinfo 2>/dev/null; then SLOW=1; fi
MODEL_SIZE=full MODEL_FETCH_MB=200
if (( MEMORY_MB > 0 && MEMORY_MB < 1536 )); then
  STAYS=""
  if [[ -f /etc/birdnet/birdnet.conf ]]; then STAYS=" BirdNET-Pi carries on as it is."; fi
  REASON=memory
  fail "Wrennie can't run on this computer. ${BOARD:-It} has $MEMORY_MB MB of memory, and BirdNET+ V3.0, the model Wrennie listens with, needs a computer with 2 GB or more (a Raspberry Pi 4 or 5 with 2 GB; 4 GB or more is better). Nothing was changed.$STAYS"
elif (( MEMORY_MB > 0 && MEMORY_MB < 3072 )); then
  MODEL_SIZE=light MODEL_FETCH_MB=99
  note "${BOARD:-This computer}: $MEMORY_MB MB of memory, $CORES processors. That is enough for the light build of"
  note "  BirdNET+ V3.0 (under half the size, and a little less sure of what it hears), which Wrennie will use"
elif [[ $SLOW == 1 ]]; then
  MODEL_SIZE=light MODEL_FETCH_MB=99
  note "${BOARD:-This computer}: $MEMORY_MB MB of memory, $CORES processors of a slower kind. Wrennie will use the"
  note "  light build of BirdNET+ V3.0, which is quicker (and a little less sure of what it hears). If it"
  note "  can't keep up even so, Wrennie's check-up says so"
else
  note "${BOARD:-This computer}: $MEMORY_MB MB of memory, $CORES processors: good"
fi

NEED_APT=()
python3 -c 'import ensurepip, venv' 2>/dev/null || NEED_APT+=(python3-venv)
command -v ffmpeg >/dev/null || NEED_APT+=(ffmpeg)
command -v arecord >/dev/null || NEED_APT+=(alsa-utils)
command -v curl >/dev/null || NEED_APT+=(curl)
command -v ssh-keygen >/dev/null || NEED_APT+=(openssh-client)  # checks releases' signatures

# BirdNET-Pi: read its settings file as text (never run it), and listen whether its stream plays.
BNP_CONF=/etc/birdnet/birdnet.conf
BNP_USER="" BNP_USER_HOME="" BNP_HOME="" BNP_EXTRACTED="" BNP_RECS="" RECS_CLOSED=0 LAT="" LON=""
STREAM="" UNHEARD="" CAMERAS=0 CAMERA=0 PURGE=95 FULL=purge
# (A key its settings don't have is simply empty.)
conf_value() { { grep -E "^$1=" "$BNP_CONF" 2>/dev/null || true; } | tail -n1 | cut -d= -f2- | tr -d "\"'"; }
plain_path() { [[ $1 =~ ^/[A-Za-z0-9._+@/-]+$ && $1 != *..* ]]; }  # what a systemd unit can hold as it is
plays() {  # plays URL -> 0 while the stream there sends sound (Icecast answers 404 while nothing is sent to it)
  python3 - "$1" <<'PY'
import sys
import time
import urllib.request

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
for _ in range(2):  # (a stream that is just starting again has a second chance)
    try:
        with opener.open(sys.argv[1], timeout=3) as answer:
            if answer.status == 200 and answer.read(1):
                sys.exit(0)
    except Exception:
        pass
    time.sleep(2)
sys.exit(1)
PY
}
if [[ -f $BNP_CONF ]]; then
  # Its user (when its settings don't say, whoever owns them), and that user's home, wherever it is.
  BNP_USER="$(conf_value BIRDNET_USER)"
  [[ -n $BNP_USER ]] || BNP_USER="$(stat -L -c %U "$BNP_CONF" 2>/dev/null || true)"
  BNP_USER_HOME="$({ getent passwd "$BNP_USER" || true; } | cut -d: -f6)"
  [[ -n $BNP_USER_HOME ]] && BNP_HOME="$BNP_USER_HOME/BirdNET-Pi"
  if is_enhanced "$BNP_HOME"; then OLD="BirdNET-Pi Enhanced"; fi
  LAT="$(conf_value LATITUDE)"
  LON="$(conf_value LONGITUDE)"
  # (0, 0 is what it writes when it couldn't find out where it is: Wrennie then asks.)
  if [[ $LAT =~ ^[-+]?0*[.]?0*$ && $LON =~ ^[-+]?0*[.]?0*$ ]]; then LAT="" LON=""; fi
  # Where its recordings are (the folder holding By_Date): as its settings say, when they say it plainly.
  BNP_EXTRACTED="$(conf_value EXTRACTED)"
  plain_path "$BNP_EXTRACTED" || BNP_EXTRACTED="${BNP_USER_HOME:+$BNP_USER_HOME/BirdSongs/Extracted}"
  BNP_RECS="$BNP_EXTRACTED"
  if [[ $IMPORT == 0 || ! -d $BNP_RECS/By_Date ]] || ! plain_path "$BNP_RECS"; then
    BNP_RECS=""
  elif [[ -z "$(find -H "$BNP_RECS" -maxdepth 0 -perm -001 2>/dev/null)" ||
          -z "$(find -H "$BNP_RECS/By_Date" -maxdepth 0 -perm -005 2>/dev/null)" ]]; then
    BNP_RECS=""; RECS_CLOSED=1  # closed to other users: Wrennie won't be made a member of anyone's group
  fi
  if ! plays http://127.0.0.1:8000/stream; then
    UNHEARD=silent
  elif [[ "$(conf_value ACTIVATE_FREQSHIFT_IN_LIVESTREAM)" == true ]]; then
    UNHEARD=lowered  # lowered in pitch for people's ears: BirdNET would hear other birds in it
  else
    STREAM=http://127.0.0.1:8000/stream
  fi
  # Its cameras: it listens to each, but its live stream carries only one of them.
  read -r -a CAMS <<< "$(conf_value RTSP_STREAM | tr ',' ' ')"
  CAMERAS=${#CAMS[@]}
  CAMERA="$(conf_value RTSP_STREAM_TO_LIVESTREAM)"
  [[ $CAMERA =~ ^(0|[1-9][0-9]*)$ ]] && (( CAMERA < CAMERAS )) || CAMERA=0
  # How full its disk may get, and what it does then: deletes its oldest recordings (as it is
  # installed), or, set to "keep", stops recording.
  PURGE="$(conf_value PURGE_THRESHOLD)"
  [[ $PURGE =~ ^([1-9][0-9]?|100)$ ]] || PURGE=95  # (its own default)
  if [[ "$(conf_value FULL_DISK)" == keep ]]; then FULL=keep; fi
  note "BirdNET-Pi found (user $BNP_USER)${STREAM:+, with its live stream}"
fi
TZ_NAME="$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || echo UTC)"
HOST="$(hostname)"

# The port: free, or this computer's own Wrennie already on it (installed before, and restarted).
taken() {  # taken PORT -> 0 when something already serves on it
  python3 - "$1" <<'PY'
import socket
import sys

port = int(sys.argv[1])
try:
    socket.create_connection(("127.0.0.1", port), timeout=2).close()
    sys.exit(0)  # something answers on it
except OSError:
    pass
probe = socket.socket()
probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    probe.bind(("0.0.0.0", port))  # as Wrennie will
except OSError:
    sys.exit(0)  # something holds it on one of the computer's addresses
sys.exit(1)
PY
}
ours() { systemctl is-active --quiet wrennie.service 2>/dev/null && grep -Eq -- "--port $1( |\$)" /etc/systemd/system/wrennie.service; }
if [[ $SYSTEMD == 1 ]]; then
  case "$PORT" in  # BirdNET-Pi's own, even while what serves on them is stopped
    8000) THEIRS="its live stream" ;;
    8080) THEIRS="its log viewer" ;;
    8501) THEIRS="its statistics page" ;;
    8888) THEIRS="its web terminal" ;;
    *) THEIRS="" ;;
  esac
  REASON=port
  [[ -z $BNP_HOME || -z $THEIRS ]] || fail "port $PORT is BirdNET-Pi's ($THEIRS): choose another with --port, like 8390"
  if ! taken "$PORT"; then
    note "Port $PORT: free"
  elif ours "$PORT"; then
    note "Port $PORT: this computer's Wrennie already serves on it"
  else
    fail "port $PORT is already in use by another program on this computer: choose another with --port"
  fi
  REASON=""
fi

# Where Wrennie goes: two folders of its own, by names a systemd unit can hold as they are. The data
# folder becomes its user's with all that is in it, and the remover takes either away whole: so never
# one that holds anything else (a USB disk itself, say, instead of a folder on it).
for folder in "$ROOT" "$DATA"; do
  plain_path "$folder" || fail "--root and --data take a folder's whole path, with no spaces in it, like /mnt/disk/wrennie (not \"$folder\"). Nothing was changed."
done
holds_others() {  # holds_others FOLDER NAME... -> 0 when there are things in it, and none is a NAME of Wrennie's
  local at=$1 name
  shift
  [[ -n "$(ls -A -I lost+found "$at" 2>/dev/null || true)" ]] || return 1
  for name in "$@"; do if [[ -e $at/$name || -L $at/$name ]]; then return 1; fi; done
}
if holds_others "$ROOT" releases current; then
  fail "there are other things in $ROOT, and Wrennie needs a folder of its own for its programs: give it one with --root, like $ROOT/wrennie. Nothing was changed."
fi
# (One an install that was cut short made is its user's already.)
if holds_others "$DATA" wrennie.json wrennie.db && [[ "$(stat -L -c %U "$DATA" 2>/dev/null || true)" != "$USER_NAME" ]]; then
  fail "there are other things in $DATA, and Wrennie needs a folder of its own for the station's data: give it one with --data, like $DATA/wrennie. Nothing was changed."
fi

# Room on the disk. A folder's disk, as "device total used free" (MB), from the nearest folder there is.
disk() {
  local at="$1"
  while [[ ! -e $at ]]; do at="$(dirname "$at")"; done
  printf '%s ' "$(stat -c %d "$at")"
  # (Only these: a disk on the network can have spaces in its name, which would be taken for numbers.)
  df -B1M --output=size,used,avail "$at" | tail -n 1
}
size() {  # size FOLDER -> what it takes of the disk, in MB (0 when that can't be told)
  local mb
  mb="$(du -sm "$1" 2>/dev/null | cut -f1 || true)"
  echo "${mb:-0}"
}
read -r ROOT_DISK _ _ ROOT_FREE <<< "$(disk "$ROOT")"
read -r DATA_DISK _ _ DATA_FREE <<< "$(disk "$DATA")"
# On BirdNET-Pi's disk, what it needs free to stay below PURGE% full (as df counts it, rounding up)
# is BirdNET-Pi's, not Wrennie's. A BirdNET-Pi that has run for a while has filled its disk to just
# under that, and holds it there: it looks every five minutes, and once the disk is PURGE% full it
# deletes its oldest recordings (or, set to "keep", stops recording). So whatever is put on such a
# disk, BirdNET-Pi deletes about as much of its oldest recordings again.
THEIRS_DISK="" THEIRS_MB=0 THEIRS_FREE=0
if [[ -n $BNP_EXTRACTED ]]; then
  read -r THEIRS_DISK _ THEIRS_USED THEIRS_FREE <<< "$(disk "$BNP_EXTRACTED")"
  THEIRS_MB=$(( ((THEIRS_USED + THEIRS_FREE) * (101 - PURGE) + 99) / 100 ))
fi
room() { if [[ $1 == "$THEIRS_DISK" ]]; then echo $(( $2 - THEIRS_MB )); else echo "$2"; fi; }  # room DISK FREE
short() {  # short NEED FREE: says the disk is too full for Wrennie, whoever keeps what on it, and stops
  REASON=disk
  fail "there isn't room on the disk: Wrennie needs about $1 MB, and $2 MB are free. Make room (delete things you no longer need), then $AGAIN."
}
# Installed again over itself (an update by hand), part of what Wrennie needs is on the disk
# already, and isn't counted a second time. The new release goes in beside the one that runs, and
# the one before that makes way for it: with two there, a third takes no more room. BirdNET's files
# are there. And where Wrennie runs the station already, BirdNET-Pi's history came with the move:
# it isn't brought in again.
SOFTWARE_NEW=$SOFTWARE_MB MODEL_NEW_MB=$MODEL_MB
RELEASES_HERE="$(find "$ROOT/releases" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | wc -l || true)"
if (( RELEASES_HERE >= 2 )); then SOFTWARE_NEW=0; fi
# (Whether BirdNET's files are all here is the installed Wrennie's to say.)
if [[ -x $ROOT/current/venv/bin/wrennie ]] \
  && as_station "$ROOT/current/venv/bin/wrennie" models check --data "$DATA" >/dev/null 2>&1; then
  MODEL_NEW_MB=0
fi
TAKEN=0
# (Whether Wrennie runs the station is in root's own note of the switch (wrennie/switch.py). Read
# from there, it is known even when an install that was cut short left no Wrennie that works.)
if [[ -n $BNP_HOME && $SYSTEMD == 1 ]] && python3 - /var/lib/wrennie-switch/state.json 2>/dev/null <<'PY'
import json
import sys

sys.exit(0 if json.load(open(sys.argv[1], encoding="utf-8")).get("switched") is True else 1)
PY
then
  TAKEN=1
fi
NEED_ROOT=$SOFTWARE_NEW
NEED_DATA=$((MODEL_NEW_MB + SPARE_MB))
if [[ $ROOT_DISK == "$DATA_DISK" ]]; then
  NEED_DATA=$((NEED_DATA + NEED_ROOT)); NEED_ROOT=0
fi
(( NEED_ROOT <= ROOT_FREE )) || short "$NEED_ROOT" "$ROOT_FREE"
(( NEED_DATA <= DATA_FREE )) || short "$NEED_DATA" "$DATA_FREE"
ROOT_ROOM="$(room "$ROOT_DISK" "$ROOT_FREE")"
DATA_ROOM="$(room "$DATA_DISK" "$DATA_FREE")"
# What Wrennie needs on BirdNET-Pi's disk, what of that it takes now (the rest is left free), and
# what is free there beyond what BirdNET-Pi keeps.
THEIRS_NEED=0 TAKES_MB=0 THEIRS_ROOM=$((THEIRS_FREE - THEIRS_MB))
if [[ $ROOT_DISK == "$THEIRS_DISK" ]]; then
  THEIRS_NEED=$((THEIRS_NEED + NEED_ROOT)); TAKES_MB=$((TAKES_MB + SOFTWARE_NEW))
fi
if [[ $DATA_DISK == "$THEIRS_DISK" ]]; then
  THEIRS_NEED=$((THEIRS_NEED + NEED_DATA)); TAKES_MB=$((TAKES_MB + MODEL_NEW_MB))
fi
# SHARE: Wrennie fits on the disk, but only in room BirdNET-Pi keeps free. (Installed again with all
# of it there already, it takes no room of anyone's: BirdNET-Pi deletes nothing for it.)
SHARE=0
(( NEED_ROOT <= ROOT_ROOM && NEED_DATA <= DATA_ROOM )) || SHARE=1
NOTHING_NEW=0
if [[ -n $THEIRS_DISK && $SOFTWARE_NEW == 0 && $TAKES_MB == 0 ]]; then NOTHING_NEW=1 SHARE=0; fi
if [[ $SHARE == 1 && $FULL == keep ]]; then
  # (Never pushed that far, whatever is said: it would stop BirdNET-Pi listening.)
  REASON=disk
  fail "there isn't room on the disk beside BirdNET-Pi. It is set to stop recording once its disk is $PURGE% full (Disk Management: Keep, in its Advanced Settings), and Wrennie would fill the disk that far: Wrennie needs about $THEIRS_NEED MB, and $(( THEIRS_ROOM > 0 ? THEIRS_ROOM : 0 )) MB are free below that. Make room (delete things you no longer need), then $AGAIN."
fi
# Bringing its history in reads a copy of its database while filling Wrennie's: twice its size at
# most. That comes out of the same room: what is free beyond what BirdNET-Pi keeps, or, when the
# disk is shared with it, what is really free.
HISTORY_MB=0 HISTORY_ROOM=1 HISTORY_SHARED=0 HISTORY_SHORT=0 HISTORY_HINT=0
if [[ $IMPORT == 1 && $TAKEN == 0 && -n $BNP_HOME && -f $BNP_HOME/scripts/birds.db ]]; then
  HISTORY_MB=$(( ($(stat -c %s "$BNP_HOME/scripts/birds.db") / 1048576 + 1) * 2 ))
  if (( NEED_DATA + HISTORY_MB <= DATA_ROOM )); then
    :
  elif [[ $DATA_DISK != "$THEIRS_DISK" || $FULL == keep ]]; then
    HISTORY_ROOM=0 HISTORY_SHORT=$((NEED_DATA + HISTORY_MB - DATA_ROOM))
  elif (( NEED_DATA + HISTORY_MB > DATA_FREE )); then
    HISTORY_ROOM=0 HISTORY_SHORT=$((NEED_DATA + HISTORY_MB - DATA_FREE))
  elif [[ $SHARE == 1 || $SHARE_OK == 1 ]]; then
    HISTORY_SHARED=1
  else
    HISTORY_ROOM=0 HISTORY_SHORT=$((NEED_DATA + HISTORY_MB - DATA_ROOM)) HISTORY_HINT=1
  fi
fi
# USES: installing Wrennie, or bringing the history in, takes room BirdNET-Pi keeps free. What that
# costs, in the words the plan says it with; and how much room would have to be made to spare it.
USES=0 COSTS="" MORE=0 DELETES_MB=0
if [[ $SHARE == 1 && $HISTORY_SHARED == 1 ]]; then
  USES=1 COSTS="Installing Wrennie (up to about $TAKES_MB MB now, plus up to about $HISTORY_MB MB for bringing its history in)"
elif [[ $SHARE == 1 ]]; then
  USES=1 COSTS="Installing Wrennie (up to about $TAKES_MB MB)"
elif [[ $HISTORY_SHARED == 1 ]]; then
  USES=1 COSTS="Wrennie itself fits, but bringing BirdNET-Pi's history in (up to about $HISTORY_MB MB)"
fi
if [[ $USES == 1 ]]; then
  MORE=$(( THEIRS_NEED + (HISTORY_SHARED == 1 ? HISTORY_MB : 0) - THEIRS_ROOM ))
  # What that costs BirdNET-Pi in recordings, as one figure: what Wrennie takes, less what is free
  # beyond what BirdNET-Pi keeps. (Never said to be next to nothing: Wrennie fills the room it leaves.)
  DELETES_MB=$(( TAKES_MB + (HISTORY_SHARED == 1 ? HISTORY_MB : 0) - (THEIRS_ROOM > 0 ? THEIRS_ROOM : 0) ))
  (( DELETES_MB >= 100 )) || DELETES_MB=100
  note "Room on the disk: about $((NEED_DATA + NEED_ROOT)) MB needed, $THEIRS_FREE MB free, but that is room BirdNET-Pi keeps free (more below)"
elif [[ $NOTHING_NEW == 1 && $HISTORY_MB == 0 ]]; then  # (nor is a history about to be brought in)
  note "Room on the disk: BirdNET's files are on it already, and the Wrennie before the one that runs makes"
  note "  way for the new one, so installing again takes no more: good"
else
  note "Room on the disk: about $((NEED_DATA + NEED_ROOT)) MB needed, $DATA_ROOM MB free${THEIRS_DISK:+ beyond what BirdNET-Pi keeps}: good"
fi
# On BirdNET-Pi's disk, Wrennie stops keeping new recordings before the disk gets as full as that.
KEEP_GB=""
if [[ $DATA_DISK == "$THEIRS_DISK" ]]; then
  KEEP_TENTHS=$(( ((THEIRS_MB + SPARE_MB) * 10 + 1023) / 1024 ))
  KEEP_GB="$((KEEP_TENTHS / 10)).$((KEEP_TENTHS % 10))"
fi

# How many microphones and streams the station has (one installed before keeps them; a new one none).
sources() {
  python3 -c 'import json, sys; print(len(json.load(open(sys.argv[1])).get("sources") or []))' \
    "$DATA/wrennie.json" 2>/dev/null || echo 0
}
SOURCES="$(sources)"
# Those of them that are the station's own and turned on: not BirdNET-Pi's live stream.
own_sources() {
  python3 - "$DATA/wrennie.json" 2>/dev/null <<'PY' || echo 0
import json
import sys
from urllib.parse import urlsplit


def theirs(source):
    if source.get("kind") != "stream":
        return False
    url = urlsplit(source.get("url") or "")
    return url.scheme in ("http", "https") and url.hostname in ("127.0.0.1", "localhost", "::1") and url.port == 8000


sources = json.load(open(sys.argv[1])).get("sources") or []
print(sum(1 for s in sources if s.get("enabled", True) and not theirs(s)))
PY
}
# Whether the station moves to Wrennie here and now (BirdNET-Pi stopped, Wrennie on the microphone
# and on port 80: wrennie/switch.py does it, once Wrennie is installed), or Wrennie is put beside a
# BirdNET-Pi that carries on: because that was asked (--beside), or because Wrennie would have
# nothing to listen to by itself. What it listens to is chosen as it takes over: what the station
# has of its own, else the microphone BirdNET-Pi recorded from.
ALREADY=0 MOVE=0 STAYS=""
if [[ -n $BNP_HOME && $SYSTEMD == 1 ]]; then
  OWN="$(own_sources)"
  if [[ $TAKEN == 1 ]]; then
    ALREADY=1  # (installed again over itself: it runs the station already)
  elif [[ $BESIDE_ONLY == 1 ]]; then
    STAYS=asked
  elif [[ $OWN == 0 ]] && (( CAMERAS > 0 )); then
    STAYS=cameras
  elif [[ $OWN == 0 ]] && command -v arecord >/dev/null && ! arecord -l 2>/dev/null | grep -q '^card '; then
    STAYS=microphone
  elif [[ $MODEL == 0 && $MODEL_NEW_MB != 0 ]]; then
    STAYS=model  # (--no-model: with nothing to name a bird by, Wrennie doesn't take a station over)
  else
    MOVE=1
  fi
fi
PLANNED=1

# -- the plan --------------------------------------------------------------------------------------

say "Here's what will happen"
[[ ${#NEED_APT[@]} -gt 0 ]] && note "Install from Debian's own packages: ${NEED_APT[*]}"
note "Create a user \"$USER_NAME\" for Wrennie (in the audio group, no login)"
if [[ -n $BUNDLE ]]; then
  note "Install the release $(basename "$BUNDLE") into $ROOT/releases/, with its Python packages"
  note "  (downloaded from PyPI, each checked against the release's own list of hashes)"
else
  note "Install Wrennie from $SOURCE into $ROOT/releases/ (Python packages from PyPI)"
fi
note "Keep the station's data in $DATA"
if [[ $MOVE == 1 ]]; then
  note "Move this station from BirdNET-Pi to Wrennie, once Wrennie is installed: BirdNET-Pi is stopped"
  note "  (never removed: its files, its recordings and its settings all stay where they are), and"
  note "  Wrennie takes the microphone and the address BirdNET-Pi's pages are at (http://$HOST.local/)"
  note "  The microphone is tried first: if it gives Wrennie no sound, BirdNET-Pi is started again as it"
  note "  was, and Wrennie stays beside it. For a few minutes meanwhile the station doesn't listen"
  note "  Going back to BirdNET-Pi is in Wrennie's Settings → Advanced, whenever you like"
  note "  (To try Wrennie beside a BirdNET-Pi that carries on instead: answer no, and add --beside)"
elif [[ $ALREADY == 1 ]]; then
  note "Wrennie already runs this station, with BirdNET-Pi stopped: that stays as it is"
elif [[ $STAYS == cameras ]]; then
  note "Leave BirdNET-Pi running for now, with Wrennie beside it: BirdNET-Pi listens to camera streams"
  note "  ($CAMERAS), and Wrennie can't take those over by itself (their addresses come over without their"
  note "  passwords). Add them in Wrennie (Settings → Listening), then switch over there: Settings → Advanced"
elif [[ $STAYS == microphone ]]; then
  note "Leave BirdNET-Pi running for now, with Wrennie beside it: no microphone was found on this computer"
  note "  for Wrennie to take over. With one plugged in, switch over in Wrennie: Settings → Advanced"
elif [[ $STAYS == model ]]; then
  note "Leave BirdNET-Pi running for now, with Wrennie beside it: without BirdNET (--no-model) Wrennie"
  note "  can't name a bird. Download it in Wrennie, then switch over there: Settings → Advanced"
elif [[ $STAYS == asked ]]; then
  note "Leave BirdNET-Pi running, with Wrennie beside it to try (--beside). Switching over to Wrennie is"
  note "  then in its Settings → Advanced"
fi
if [[ -n $BNP_HOME ]]; then
  if [[ $MOVE == 1 || $ALREADY == 1 ]]; then
    :  # (what it listens to is said above, or stays as it is)
  elif [[ $SOURCES != 0 ]]; then
    note "Keep listening to the microphones and streams the station already has"
  elif [[ -n $STREAM ]]; then
    note "Listen to BirdNET-Pi's live stream ($STREAM), so the microphone isn't shared"
  elif [[ $UNHEARD == lowered ]]; then
    note "Hold off listening for now: BirdNET-Pi's live stream is lowered in pitch (\"Freq shift\" is on,"
    note "  on its Spectrogram page), so BirdNET would hear the wrong birds in it. Turn Freq shift off"
    note "  there, then add the stream in Wrennie: Settings → Listening, http://127.0.0.1:8000/stream"
  else
    note "Hold off listening for now: BirdNET-Pi's live stream isn't playing (http://127.0.0.1:8000/stream),"
    note "  and Wrennie never takes the microphone from BirdNET-Pi. Once the stream plays (BirdNET-Pi's"
    note "  Live Audio Stream service), add it in Wrennie: Settings → Listening"
  fi
  if [[ $IMPORT == 1 && -f $BNP_HOME/scripts/birds.db && $HISTORY_ROOM == 1 && $MOVE == 1 ]]; then
    note "Bring in BirdNET-Pi's history (read from a copy): every bird it heard, with its date and time"
    note "  (the longest part: minutes, for a station that has listened for years. How far along it is, is said)"
  elif [[ $ALREADY == 1 ]]; then
    :  # (its history came with the move, and BirdNET-Pi has heard nothing since)
  elif [[ $IMPORT == 1 && -f $BNP_HOME/scripts/birds.db && $HISTORY_ROOM == 1 ]]; then
    note "Offer to bring in BirdNET-Pi's history (read from a copy)"
  elif [[ $IMPORT == 1 && -f $BNP_HOME/scripts/birds.db ]]; then
    note "Leave BirdNET-Pi's history for later: bringing it in needs about $HISTORY_SHORT MB"
    note "  more room on the disk. Once there is room, it can be brought in from the app (Settings → Advanced)"
    if [[ $HISTORY_HINT == 1 ]]; then
      note "  (Or run this again with --share-disk: BirdNET-Pi then makes that room, by deleting about as"
      note "  much of its oldest recordings. Only the sound goes: its detections and their data stay.)"
    fi
  fi
  if [[ $IMPORT == 1 && $SYSTEMD == 1 && -d $BNP_HOME ]] && plain_path "$BNP_HOME"; then
    note "Let Wrennie read (never change) $BNP_HOME${BNP_RECS:+ and the recordings in $BNP_RECS}:"
    note "  its settings can be looked through in the app${BNP_RECS:+, and its recordings play there}"
  fi
  [[ $RECS_CLOSED == 1 ]] && note "BirdNET-Pi's recordings are closed to other users, so they can't play in Wrennie from where they are"
  if [[ $USES == 1 ]]; then
    note "Share a disk BirdNET-Pi keeps nearly full: to make the room, BirdNET-Pi deletes some of its"
    note "  oldest recordings. Only the sound goes, never its detections or their data (how much, and"
    note "  what that means, is below)"
  elif [[ -n $KEEP_GB && $FULL == keep && $MOVE == 0 && $ALREADY == 0 ]]; then
    note "Keep at least $KEEP_GB GB of the disk free (new recordings aren't kept below that), so it never"
    note "  fills to the $PURGE% at which BirdNET-Pi stops recording"
  elif [[ -n $KEEP_GB && $MOVE == 0 && $ALREADY == 0 ]]; then
    note "Keep at least $KEEP_GB GB of the disk free (new recordings aren't kept below that), so it never"
    note "  fills to the $PURGE% at which BirdNET-Pi starts deleting its oldest recordings"
  fi
  if [[ $MOVE == 1 && -n $KEEP_GB && $FULL == keep ]]; then
    note "Delete no recordings: BirdNET-Pi is set never to (Disk Management: Keep, in its Advanced Settings),"
    note "  and Wrennie deletes none either. Once the disk is nearly full, Wrennie stops keeping new"
    note "  recordings and says so (it counts every bird it hears all the same)"
  elif [[ $MOVE == 1 && -n $KEEP_GB ]]; then
    note "Leave one thing of BirdNET-Pi's running: the tidying that keeps its disk from filling. As"
    note "  Wrennie's new recordings fill the disk, BirdNET-Pi's oldest ones are deleted to make room (once"
    note "  the disk is $PURGE% full), as they always were for BirdNET-Pi's own. Only the sound goes: every"
    note "  detection and its data stay, and the recordings BirdNET-Pi protects are never deleted"
  fi
  if (( MEMORY_MB > 0 && MEMORY_MB < 3072 )) && [[ $MOVE == 0 && $ALREADY == 0 ]]; then
    note "Mind the memory: with $MEMORY_MB MB, BirdNET-Pi and Wrennie side by side use most of it. If the"
    note "  computer gets slow, see Memory in Wrennie's check-up: Wrennie on its own frees BirdNET-Pi's share"
  fi
  if [[ $MOVE == 0 && $ALREADY == 0 ]]; then
    note "BirdNET-Pi keeps running untouched: its files, Caddy, port 80, services and cron are left alone"
  fi
fi
[[ $SYSTEMD == 1 ]] && note "Start Wrennie now and at every boot (wrennie.service, at a lower priority than BirdNET-Pi)"
if [[ $MOVE == 1 ]]; then
  note "Serve the app at http://$HOST.local/, where BirdNET-Pi's pages are now (and at http://$HOST.local:$PORT)"
else
  note "Serve the app at http://$HOST.local:$PORT"
fi
if [[ $MODEL == 1 ]]; then
  note "Download BirdNET+ V3.0, the model that names the birds (about $MODEL_FETCH_MB MB, once, from its makers' own"
  note "  release; each file is checked), unless it is here already: Wrennie is then ready to listen"
else
  note "Leave room for BirdNET+ V3.0, the model that names the birds (about $MODEL_FETCH_MB MB): Wrennie offers to"
  note "  download it when you first open it (until then it can't name any birds)"
fi
if [[ $MOVE == 1 ]]; then
  note "  (Your birds are still named by BirdNET: V3.0 is the newer version of the model BirdNET-Pi uses."
  note "  BirdNET-Pi keeps its own, older one, for going back.)"
elif [[ -n $BNP_HOME ]]; then
  note "  (Your birds are still named by BirdNET: V3.0 is the newer version of the model BirdNET-Pi uses."
  note "  BirdNET-Pi keeps its own, older one, and goes on using it.)"
fi

if [[ $USES == 1 ]]; then
  # What it protects from that: what its owner locked, and (BirdNET-Pi Enhanced) pinned ones and
  # each bird's best.
  PROTECTS="the ones you locked on its Recordings page"
  [[ -f $BNP_HOME/scripts/update_purge_protection.php ]] && PROTECTS="locked or pinned ones, and each bird's best"
  say "BirdNET-Pi keeps this disk nearly full"
  note "BirdNET-Pi keeps its disk under $PURGE% full by deleting its oldest recordings, and the disk is about"
  note "that full now: $THEIRS_FREE MB are free, and it starts deleting once fewer than $THEIRS_MB MB are."
  note "$COSTS"
  note "means BirdNET-Pi will delete up to about $DELETES_MB MB of its oldest recordings, to get back under $PURGE%."
  note "The recordings it protects ($PROTECTS) it never deletes."
  note "Only the sound goes: each recording it deletes, and that recording's spectrogram picture. Every"
  note "detection stays in BirdNET-Pi's history, with its counts and its charts: one whose recording"
  note "was deleted is still listed there, and just can't be played any more. All of that history can"
  note "still be brought into Wrennie."
  note "The recordings it does delete are gone for good: removing Wrennie later frees the room again,"
  note "but doesn't bring those recordings back."
  if [[ $MOVE == 1 ]]; then
    note "After that, BirdNET-Pi's tidying carries on as it always has (it is the one thing of BirdNET-Pi's"
    note "left running): Wrennie's new recordings take the place of BirdNET-Pi's oldest ones."
  elif [[ -n $KEEP_GB ]]; then
    PLAYS=""
    if [[ -n $BNP_RECS ]]; then PLAYS=", and BirdNET-Pi's recordings play in it"; fi
    note "After that Wrennie leaves BirdNET-Pi's room alone: it keeps recordings of its own only while more"
    note "than $KEEP_GB GB are free, which on a disk this full is seldom or never. It counts every bird it"
    note "hears all the same$PLAYS."
    note "(To have Wrennie keep its own, lower \"Always keep free\" in its Settings → Recordings & photos:"
    note "each recording it keeps then makes BirdNET-Pi delete as much of its oldest.)"
  fi
fi
if [[ $CHECK == 1 ]]; then
  # Only looking: this is where the question would be asked. Nothing was changed.
  checked true ""
  exit 0
fi
if [[ $USES == 1 && $SHARE_OK == 0 ]]; then
  # (--yes says yes to the plan. That BirdNET-Pi may delete recordings takes --share-disk, or a yes
  # here. Stopping for want of it has its own exit status, 3, for whatever runs this unattended.)
  SPARE_IT="To leave BirdNET-Pi's recordings as they are, make about $MORE MB of room yourself first (delete things you no longer need), then run this again before BirdNET-Pi's new recordings fill it."
  if [[ $YES == 1 ]]; then
    progress failed "" "Nothing was changed: the disk is nearly full, and making room for Wrennie means BirdNET-Pi deletes some of its oldest recordings. That has to be allowed first."
    printf '\n\033[31mStopped:\033[0m %s\n' "$(called "nothing was changed. Saying yes to the rest (--yes) doesn't say BirdNET-Pi may delete recordings: to go ahead, run this again with --share-disk. $SPARE_IT")" >&2
    exit 3
  fi
  ask "Go ahead, and let BirdNET-Pi delete that much of its oldest recordings (the sound only: its detections stay)?" || fail "nothing was changed. $SPARE_IT"
elif [[ $MOVE == 1 ]]; then
  ask "Go ahead, and move this station to Wrennie?" || fail "nothing was changed"
else
  ask "Go ahead?" || fail "nothing was changed"
fi

# -- doing it ----------------------------------------------------------------------------------------

progress running install
# What Wrennie holds of BirdNET-Pi's disk before this run (nothing, the first time): what is said at
# the end about room made for it is about what this run added.
HELD_MB=0
if [[ -n $THEIRS_DISK && $ROOT_DISK == "$THEIRS_DISK" ]]; then HELD_MB=$((HELD_MB + $(size "$ROOT"))); fi
if [[ -n $THEIRS_DISK && $DATA_DISK == "$THEIRS_DISK" ]]; then HELD_MB=$((HELD_MB + $(size "$DATA"))); fi
if [[ ${#NEED_APT[@]} -gt 0 ]]; then
  say "Installing ${NEED_APT[*]}"
  note "This can take a few minutes."
  # A download that stalls is tried again, and a computer busy with updates of its own is waited for.
  APT=(-qq -o Acquire::Retries=3 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 -o DPkg::Lock::Timeout=300)
  # (A list that can't be fetched, of a source someone added once, say, needn't be in the way of these.)
  apt-get "${APT[@]}" update || note "(The lists of packages couldn't all be fetched: trying with what is there.)"
  DEBIAN_FRONTEND=noninteractive apt-get "${APT[@]}" install -y "${NEED_APT[@]}" \
    || fail "${NEED_APT[*]} couldn't be installed (why is said above), and Wrennie needs it. Check that this computer is online, then $AGAIN."
fi

if ! id "$USER_NAME" >/dev/null 2>&1; then
  useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin --groups audio "$USER_NAME"
fi
install -d -m 0755 "$ROOT" "$ROOT/releases"
install -d -m 0750 -o "$USER_NAME" -g "$USER_NAME" "$DATA"
# (Everything in it is its user's. An installer of before, stopped partway, could leave files of
# root's there, which Wrennie then couldn't write.)
chown -hR "$USER_NAME:$USER_NAME" "$DATA"
# The setup code its owner will be asked for, when whoever runs this holds one for them already. The
# newest one counts for as long as nobody has set the station up, so a first try that stopped partway
# doesn't leave an older code in force. (A station with accounts asks for no code.)
if [[ ${WRENNIE_SETUP_CODE:-} =~ ^[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}$ ]] && ! claimed; then
  as_station python3 -c 'import os, sys
new = sys.argv[1] + ".new"
with open(new, "w", encoding="ascii") as f:
    f.write(sys.stdin.read())
os.replace(new, sys.argv[1])' "$DATA/setup-code" <<< "$WRENNIE_SETUP_CODE"
fi
# (What was installed from Debian is noted for the remover, which leaves it in place and says so.)
if [[ ${#NEED_APT[@]} -gt 0 ]]; then printf '%s\n' "${NEED_APT[@]}" >> "$ROOT/apt-installed"; fi

WORK="$(mktemp -d)"
# (Stopped by something nobody foresaw, it still says so to whatever is showing how it goes. And a
# Wrennie it had stopped for a while listens again, however it ends.)
PAUSED=0 TARGET=""
ended() {
  local status=$?
  rm -rf "$WORK"
  # (Half a release takes hundreds of MB, on a disk that may be full because of it.)
  if [[ $status != 0 && -n $TARGET && "$(readlink -f "$ROOT/current" 2>/dev/null || true)" != "$TARGET" ]]; then
    rm -rf "${TARGET:?}"
  fi
  if [[ $status != 0 && $PAUSED == 1 ]]; then systemctl start wrennie.service || true; fi
  if [[ $status != 0 && $status != 4 && $SAID_WHY == 0 ]]; then
    progress failed "" "The installer stopped before it was done. What it said last is in its log."
  fi
}
trap ended EXIT
# Where a release goes: a folder named by its version, and never the one that is in use (that version
# installed again goes beside it, "~2"). What runs is only left once what takes its place is whole:
# it used to be removed first, and with the internet gone for a moment then, nothing listened.
place() {  # place VERSION -> the folder
  local to="$ROOT/releases/$1"
  if [[ "$(readlink -f "$ROOT/current" 2>/dev/null || true)" == "$to" ]]; then to="$to~2"; fi
  echo "$to"
}
make_way() {  # the releases that aren't in use go before another comes, so there are never three
  local at old
  at="$(readlink -f "$ROOT/current" 2>/dev/null || true)"
  for old in "${ROOT:?}/releases"/*; do
    if [[ -d $old && $old != "$at" ]]; then rm -rf "$old"; fi
  done
}
# Whether Wrennie is here already, whole and set up: then the new release comes as an update does.
# (Whole: it still runs. One that doesn't, its files lost in a power cut or its Python gone with a
# newer system, can't make the backup an update begins with, and is put right by installing afresh.)
UPDATES=0
if [[ $SYSTEMD == 1 && -n $BUNDLE && -x $ROOT/current/venv/bin/wrennie && -f $DATA/wrennie.db ]] \
  && [[ -f /etc/systemd/system/wrennie.service ]] \
  && as_station "$ROOT/current/venv/bin/wrennie" --version >/dev/null 2>&1; then
  UPDATES=1
fi

if [[ -n $BUNDLE ]]; then
  say "Installing the release"
  SIG="${SIGNATURE:-$BUNDLE.sig}" UNSIGNED=()
  if [[ -f $ROOT/allowed_signers || -f $HERE/allowed_signers ]]; then
    SIGNERS="$ROOT/allowed_signers"; [[ -f $SIGNERS ]] || SIGNERS="$HERE/allowed_signers"
    [[ -f $SIG ]] || fail "the release has no signature ($SIG)"
    ssh-keygen -Y verify -f "$SIGNERS" -I wrennie-release -n wrennie-release -s "$SIG" < "$BUNDLE" >/dev/null \
      || fail "the release's signature doesn't check out"
    note "signature: good"
    install -m 0644 "$SIGNERS" "$ROOT/allowed_signers" 2>/dev/null || true
  else
    note "no signing key to check against: install only a release you built or trust"
    ask "Install it unsigned?" || fail "nothing was installed"
    UNSIGNED=(--unsigned)
  fi
  tar -xzf "$BUNDLE" -C "$WORK"
  VERSION="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$WORK/manifest.json")"
  python3 - "$WORK" <<'PY' || fail "the release is damaged"
import hashlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
for name, digest in json.loads((root / "manifest.json").read_text())["files"].items():
    if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
        sys.exit(f"{name} doesn't match")
PY
  if [[ $UPDATES == 1 ]]; then
    # By the updater the new release brings (wrennie/update.py): it is made ready beside the one that
    # runs, which listens on meanwhile; then a backup, the switch, and back to the one before, with
    # its database, if the new one doesn't start well.
    note "Wrennie runs here already, and goes on listening while the new version is made ready beside it"
    note "  (a few minutes, with nothing said meanwhile). Then it is backed up and changes over, and goes"
    note "  back to the version before if the new one doesn't start well."
    mkdir "$WORK/engine"
    BUNDLE="$(readlink -f "$BUNDLE")" SIG="$(readlink -f "$SIG" || true)"
    python3 -m zipfile -e "$(ls "$WORK"/wrennie_engine-*.whl)" "$WORK/engine"
    # (Where it lies is told to it alone: in PYTHONPATH, pip would see it too, take this version for
    # installed already, and leave it out of the release.)
    if SAID="$(cd / && python3 -c 'import sys; sys.path.insert(0, sys.argv.pop(1))
from wrennie.update import main
sys.exit(main(sys.argv[1:]))' "$WORK/engine" --bundle "$BUNDLE" --signature "$SIG" \
      --root "$ROOT" --data "$DATA" --again "${UNSIGNED[@]}" 2>&1)"; then
      note "${SAID##*$'\n'}"
    else
      fail "${SAID##*$'\n'}"
    fi
    TARGET="$(readlink -f "$ROOT/current")"
  else
    make_way
    TARGET="$(place "$VERSION")"
    rm -rf "${TARGET:?}"; install -d "$TARGET"
    python3 -m venv "$TARGET/venv"
    note "fetching its Python packages: a few minutes, with nothing said meanwhile"
    # (pip keeps no copies of what it fetched: they would stay in root's home when Wrennie is removed.)
    "$TARGET/venv/bin/pip" install -q --no-cache-dir --no-deps --require-hashes -r "$WORK/requirements.txt" \
      || fail "Wrennie's Python packages couldn't be installed (why is said above). Check that this computer is online and has room on its disk, then $AGAIN."
    "$TARGET/venv/bin/pip" install -q --no-cache-dir --no-deps "$WORK"/wrennie_engine-*.whl
    cp -r "$WORK/web" "$TARGET/web"
    cp "$WORK/manifest.json" "$TARGET/manifest.json"
  fi
  REMOVER="$WORK/uninstall.sh"
else
  say "Installing from $SOURCE"
  [[ -f $SOURCE/web/build/index.html ]] || fail "build the web app first (cd web && npm ci && npm run build)"
  VERSION="$(sed -nE 's/^version = "(.*)"/\1/p' "$SOURCE/engine/pyproject.toml" | head -n1)"
  make_way
  TARGET="$(place "$VERSION")"
  rm -rf "${TARGET:?}"; install -d "$TARGET"
  python3 -m venv "$TARGET/venv"
  "$TARGET/venv/bin/pip" install -q --no-cache-dir "$SOURCE/engine[tflite,notify,mqtt,push]"  # the extras a release has
  cp -r "$SOURCE/web/build" "$TARGET/web"
  REMOVER="$SOURCE/deploy/uninstall.sh"
fi
sync  # (its files are on the card before anything points at them: the power may go)
ln -sfn "$TARGET" "$ROOT/current.new" && mv -T "$ROOT/current.new" "$ROOT/current"
# The remover comes with the release, and is kept beside the releases, where an update leaves it.
[[ -f $REMOVER ]] || REMOVER="$HERE/uninstall.sh"
[[ -f $REMOVER ]] && install -m 0755 "$REMOVER" "$ROOT/uninstall.sh"
WRENNIE="$ROOT/current/venv/bin/wrennie"
# A short name for the station's own commands, for the person at its keyboard: "sudo wrennie user
# passwd NAME" sets a forgotten password (the sign-in page says so). Whoever types it, it runs as
# the station's own user on the station's own data, so nothing it writes there is root's.
COMMAND=/usr/local/bin/wrennie
install -d /usr/local/bin
cat > "$COMMAND.new" <<SHORT
#!/bin/sh
exec sudo -u "$USER_NAME" env WRENNIE_DATA="$DATA" "$WRENNIE" "\$@"
SHORT
chmod 0755 "$COMMAND.new" && mv -f "$COMMAND.new" "$COMMAND"
note "Wrennie $VERSION installed"

say "Setting up the station"
progress running setup
INIT=(--data "$DATA" --tz "$TZ_NAME" --model-size "$MODEL_SIZE")  # (the size: for a new station only)
# (The time zone and the place are what was found here. Run again, the installer leaves the ones
# the station's owner has set in the app since.)
INIT+=(--found)
[[ -n $LAT && -n $LON ]] && INIT+=(--lat "$LAT" --lon "$LON")
[[ -n $STREAM ]] && INIT+=(--stream "$STREAM" --stream-name BirdNET-Pi)
[[ -n $KEEP_GB && $ALREADY == 0 ]] && INIT+=(--keep-free-gb "$KEEP_GB")  # (taken over, it keeps what it keeps)
# Where the old app's pages are. The app offers the link only while the old app runs beside it:
# with the station moved, that address is Wrennie's own (the link opened Wrennie again), and the
# link is back by itself if the station ever goes back.
[[ -n $BNP_HOME ]] && INIT+=(--classic-url "http://$HOST.local/")
as_station "$WRENNIE" init "${INIT[@]}" >/dev/null
# Its history is read as Wrennie's own user too, allowed to read what is closed to others. (Where
# that right can't be handed on, in some containers, root reads it, and what it wrote is handed over.)
READER=(as_reader)
if [[ -n $BNP_HOME && -f $BNP_HOME/scripts/birds.db ]] \
  && ! as_reader head -c 1 "$BNP_HOME/scripts/birds.db" >/dev/null 2>&1; then
  READER=(env)
fi
HISTORY_CAME=0
if [[ $IMPORT == 1 && $HISTORY_ROOM == 1 && $ALREADY == 0 && -n $BNP_HOME && -f $BNP_HOME/scripts/birds.db ]]; then
  # (Moving the station, it comes with the rest: the plan said so, and was agreed to.)
  if [[ $MOVE == 1 ]] || ask "Bring in BirdNET-Pi's history now? (it reads a copy; BirdNET-Pi carries on)"; then
    # (A Wrennie that runs here already stops meanwhile, so the two don't wait on each other to write
    # the station's database. It is started again below.)
    if [[ $SYSTEMD == 1 ]] && systemctl is-active --quiet wrennie.service 2>/dev/null; then
      PAUSED=1
      systemctl stop wrennie.service
    fi
    progress running history
    # (Its recordings are linked where they are, to be played from there; nothing of them is copied or
    # moved. Its settings say which model it ran and how its recordings were cut; its times are this
    # computer's.)
    "${READER[@]}" "$WRENNIE" import-birdnetpi --db "$BNP_HOME/scripts/birds.db" --computer-zone --tz "$TZ_NAME" \
      --data "$DATA" --conf "$BNP_CONF" ${BNP_RECS:+--clips "$BNP_RECS"} \
      || fail "BirdNET-Pi's history couldn't be brought in (why is said above), and nothing more was done. BirdNET-Pi goes on as it did. Run this again to try once more, or with --no-import to leave its history, settings and recordings out."
    HISTORY_CAME=1
  fi
fi
# BirdNET itself: downloaded now, so the station can name birds as soon as it is opened. (Its files
# are here already when Wrennie was on this computer before.) A download that doesn't work stops
# nothing: the app offers it again.
MODEL_HERE=0 MODEL_NEW=0
as_station "$WRENNIE" models check --data "$DATA" >/dev/null 2>&1 && MODEL_HERE=1
if [[ $MODEL_HERE == 0 && $MODEL == 1 ]]; then
  say "Downloading BirdNET+ V3.0 (about $MODEL_FETCH_MB MB)"
  progress running model
  if as_station "$WRENNIE" models install --data "$DATA"; then
    MODEL_HERE=1 MODEL_NEW=1
  else
    note "BirdNET couldn't be downloaded just now (why is said above). Wrennie offers to download it when"
    note "  you open it."
  fi
fi
if [[ ${READER[0]} == env ]]; then chown -hR "$USER_NAME:$USER_NAME" "$DATA"; fi
SOURCES="$(sources)"

if [[ $SYSTEMD == 1 ]]; then
  say "Starting Wrennie"
  progress running start
  # The units come with the release (wrennie/units), so an update can bring their changes along.
  # Beside a BirdNET-Pi, the service is told so (Wrennie then never takes its microphone), and is let
  # read its folders unless --no-import said not to.
  BESIDE=(--birdnet-pi "" --birdnet-pi-recordings "" --no-birdnet-pi-unread)
  if [[ -n $BNP_HOME ]] && plain_path "$BNP_HOME"; then
    if [[ $IMPORT == 1 && -d $BNP_HOME ]]; then
      BESIDE=(--birdnet-pi "$BNP_HOME" --birdnet-pi-recordings "$BNP_RECS" --no-birdnet-pi-unread)
    else
      BESIDE=(--birdnet-pi "$BNP_HOME" --birdnet-pi-recordings "" --birdnet-pi-unread)
    fi
  fi
  "$ROOT/current/venv/bin/python" -m wrennie.units install \
    --root "$ROOT" --data "$DATA" --port "$PORT" --user "$USER_NAME" "${BESIDE[@]}" >/dev/null \
    || fail "the services couldn't be set up"
  systemctl enable --quiet wrennie.service >/dev/null  # (--quiet: the link it makes isn't for the reader)
  # (Started, or started again if it was running: either way it runs this release, with these units.)
  systemctl restart wrennie.service
  PAUSED=0
  for _ in $(seq 60); do
    curl -fs -m 2 "http://127.0.0.1:$PORT/api/v2/health" >/dev/null && break
    sleep 1
  done
  curl -fs -m 2 "http://127.0.0.1:$PORT/api/v2/health" >/dev/null || fail "Wrennie didn't answer; see: journalctl -u wrennie"
fi

# Moving the station: Wrennie takes over from BirdNET-Pi, as its Settings → Advanced would
# (wrennie/switch.py: what it does, and how each step is undone, is written there). When it can't,
# BirdNET-Pi is put back as it was before this returns, and Wrennie stays beside it.
TOOK_OVER=0
BACK="sudo $ROOT/current/venv/bin/python -m wrennie.switch back --data $DATA"
answers() {  # answers PORT -> 0 once Wrennie answers there (it stops and starts as it takes over)
  for _ in $(seq 60); do
    curl -fs -m 2 "http://127.0.0.1:$1/api/v2/health" >/dev/null 2>&1 && return 0
    sleep 1
  done
  return 1
}
# (A move that was cut short, by the power going say, left BirdNET-Pi partly stopped and kept from
# starting, and only the next one put it back. Where there is none now, it is put back here.)
if [[ $SYSTEMD == 1 && -n $BNP_HOME && $TAKEN == 0 && -f /var/lib/wrennie-switch/state.json ]]; then
  say "Putting BirdNET-Pi back as it was"
  note "A move to Wrennie was cut short on this computer before."
  "$ROOT/current/venv/bin/python" -m wrennie.switch back --data "$DATA" --user "$USER_NAME" >/dev/null 2>&1 \
    || note "BirdNET-Pi couldn't be put back as it was. To try again: $BACK"
fi
if [[ $MOVE == 1 && $MODEL_HERE == 0 ]]; then
  # A station that can't name a bird is no station: BirdNET-Pi goes on until Wrennie can.
  SAID="BirdNET couldn't be downloaded, and without it Wrennie can't name a bird: BirdNET-Pi goes on running the station. Download it in Wrennie (Settings → Advanced), then switch over there."
  say "Not moving the station yet"
  note "BirdNET couldn't be downloaded, and without it Wrennie can't name a bird: BirdNET-Pi goes on"
  note "  running the station. Run this again, or download it in Wrennie and switch over there."
elif [[ $MOVE == 1 ]]; then
  say "Moving the station to Wrennie"
  progress running takeover
  note "BirdNET-Pi finishes analyzing what it had recorded, and stops; then Wrennie takes over. This takes"
  note "  a few minutes at most."
  if SAID="$("$ROOT/current/venv/bin/python" -m wrennie.switch over --pick --data "$DATA" --user "$USER_NAME" 2>&1)"; then
    TOOK_OVER=1
  fi
  while IFS= read -r line; do
    if [[ -n $line ]]; then note "$line"; fi
  done <<< "$SAID"
  if [[ $TOOK_OVER == 1 ]]; then
    if ! answers "$PORT"; then
      # A station nobody can open is worse than one that hasn't moved: BirdNET-Pi runs it again.
      if "$ROOT/current/venv/bin/python" -m wrennie.switch back --data "$DATA" >/dev/null 2>&1; then
        fail "Wrennie didn't answer after taking over, so BirdNET-Pi was started again as it was, and runs the station. Wrennie stays installed beside it; why it didn't answer: journalctl -u wrennie"
      fi
      fail "Wrennie didn't answer after taking over; see: journalctl -u wrennie. To put BirdNET-Pi back as it was: $BACK"
    fi
    if [[ $HISTORY_CAME == 1 ]]; then
      # BirdNET-Pi went on listening after its history was read, while BirdNET was downloaded and
      # Wrennie started: what it heard until it stopped comes over as well. (The station has moved
      # by now, and stays so whatever becomes of this.)
      note "Bringing over what BirdNET-Pi heard in the meantime (usually a minute or two)."
      "${READER[@]}" "$WRENNIE" import-birdnetpi --since-last --db "$BNP_HOME/scripts/birds.db" --computer-zone \
        --tz "$TZ_NAME" --data "$DATA" --conf "$BNP_CONF" ${BNP_RECS:+--clips "$BNP_RECS"} \
        || note "What BirdNET-Pi heard in the last minutes of the move couldn't be brought in. Bringing its history in once more (Settings → Advanced) adds it."
      if [[ ${READER[0]} == env ]]; then chown -hR "$USER_NAME:$USER_NAME" "$DATA"; fi
    fi
  else
    answers "$PORT" || note "Wrennie isn't answering just now; see: journalctl -u wrennie"
  fi
fi
ON_80=0
if [[ $TOOK_OVER == 1 || $ALREADY == 1 ]] && curl -fs -m 2 "http://127.0.0.1:80/api/v2/health" >/dev/null 2>&1; then ON_80=1; fi

# The setup code it expects (none, once someone has set it up), for the page that sent its owner here.
EXPECTS=""
if ! claimed; then EXPECTS="$(as_station cat "$DATA/setup-code" 2>/dev/null || true)"; fi

say "Wrennie is ready"
AT="http://$HOST.local:$PORT"
WHERE="$AT"
if [[ $ON_80 == 1 ]]; then
  AT="http://$HOST.local"
  WHERE="$AT/, where BirdNET-Pi's pages were (Wrennie answers at http://$HOST.local:$PORT too)"
fi
# (The code goes along in the link, after a #, which a browser keeps to itself: nobody has to copy it.
# Every line that has it says "setup code": BirdNET-Pi Enhanced's page keeps what is said here in a log
# that people share, and leaves those lines out.)
if [[ -n $EXPECTS ]]; then
  note "Open $AT/setup#code=$EXPECTS to make your account. Your setup code is in the link."
  note "After that, Wrennie is at $WHERE"
  note "(Typing the address yourself? The setup code is $EXPECTS.)"
else
  note "Open $WHERE"
fi
if [[ $MODEL_HERE == 0 ]]; then
  note "BirdNET+ V3.0, the model that names the birds, hasn't been downloaded yet: Wrennie offers to download it"
  note "  (about $MODEL_FETCH_MB MB) when you open it, and starts listening once it has it."
elif [[ $MODEL_NEW == 1 ]]; then
  note "BirdNET+ V3.0, the model that names the birds, is downloaded and checked: Wrennie can name birds"
  note "  as soon as it hears them."
fi
if [[ $TOOK_OVER == 1 ]]; then
  note "Wrennie runs this station now. BirdNET-Pi is stopped, not removed: its files, its recordings and its"
  note "  settings are all where they were. To go back to it: Settings → Advanced in Wrennie, or"
  note "  $BACK"
elif [[ $ALREADY == 1 ]]; then
  note "Wrennie runs this station, as it did before; BirdNET-Pi is stopped, not removed."
elif [[ -n $BNP_HOME ]]; then
  if [[ $MOVE == 1 ]]; then
    note "Wrennie is installed, but it hasn't taken over from BirdNET-Pi (why is said above). BirdNET-Pi runs"
    note "  as it did, at http://$HOST.local/, with Wrennie beside it. Once that is seen to, finish the move in"
    note "  Wrennie: Settings → Advanced → Coming from BirdNET-Pi."
  elif [[ $STAYS == cameras ]]; then
    note "BirdNET-Pi is still at http://$HOST.local/, and runs as it did. To finish the move: add its camera"
    note "  streams in Wrennie (Settings → Listening), then switch over there (Settings → Advanced)."
  elif [[ $STAYS == microphone ]]; then
    note "BirdNET-Pi is still at http://$HOST.local/, and runs as it did. To finish the move: plug in a"
    note "  microphone, then switch over in Wrennie (Settings → Advanced)."
  elif [[ $STAYS == model ]]; then
    note "BirdNET-Pi is still at http://$HOST.local/, and runs as it did. To finish the move: download"
    note "  BirdNET in Wrennie, then switch over there (Settings → Advanced)."
  else
    note "BirdNET-Pi is still at http://$HOST.local/ (Wrennie links to it from its Station page)."
  fi
  if [[ $SOURCES == 0 ]]; then
    note "Wrennie isn't listening yet: it never takes the microphone from BirdNET-Pi. Once BirdNET-Pi's live"
    note "  stream plays as it should, add it in Settings → Listening (http://127.0.0.1:8000/stream)."
  fi
  if [[ -n $STREAM ]] && (( CAMERAS > 1 )); then
    note "BirdNET-Pi listens to $CAMERAS camera streams, but its live stream carries only one of them (number"
    note "  $((CAMERA + 1)) in its list), so Wrennie hears only that one. Add the others in Settings → Listening."
  fi
fi
if [[ -n $THEIRS_DISK && ( $ROOT_DISK == "$THEIRS_DISK" || $DATA_DISK == "$THEIRS_DISK" ) ]]; then
  # How BirdNET-Pi's disk stands now that Wrennie is on it (how full, as df counts it, rounding up).
  read -r _ _ NOW_USED NOW_FREE <<< "$(disk "$BNP_EXTRACTED")"
  NOW_FULL=$(( (NOW_USED * 100 + NOW_USED + NOW_FREE - 1) / (NOW_USED + NOW_FREE) ))
  if [[ $USES == 1 ]] || (( NOW_FULL >= PURGE )); then
    TOOK=0
    if [[ $ROOT_DISK == "$THEIRS_DISK" ]]; then TOOK=$((TOOK + $(size "$ROOT"))); fi
    if [[ $DATA_DISK == "$THEIRS_DISK" ]]; then TOOK=$((TOOK + $(size "$DATA"))); fi
    # What BirdNET-Pi has deleted for it already (it tidies every few minutes, and bringing a long
    # history in takes longer than that): what Wrennie took in this run, less what the free room went
    # down by. It can be more than Wrennie takes: the copy its history was read from needed room for
    # a while. (Installed again over itself, what it held before isn't counted as taken now.)
    ADDED=$(( TOOK - HELD_MB ))
    MOVED=0  # (the station is Wrennie's: moved in this run, or before it)
    if [[ $TOOK_OVER == 1 || $ALREADY == 1 ]]; then MOVED=1; fi
    GONE=$(( ADDED - (THEIRS_FREE - NOW_FREE) ))
    # (Only of a run that put something on the disk: BirdNET-Pi's tidying deleting meanwhile, as it
    # does every day, made no room for a Wrennie that took none.)
    if (( GONE >= 100 && ADDED >= 100 )) && [[ $FULL != keep ]]; then
      note "To make room, BirdNET-Pi has deleted about $GONE MB of its oldest recordings so far (only the sound:"
      note "  every detection stays)."
    fi
    if [[ $ALREADY == 1 && $FULL != keep ]] && (( ADDED < 100 && NOW_FULL >= PURGE )); then
      note "Wrennie takes $TOOK MB of the disk, as it did before this: installing it again took no more room,"
      note "  so nothing more was deleted for it. The disk is $NOW_FULL% full, where BirdNET-Pi's tidying (the one"
      note "  thing of it left running) holds it: Wrennie's new recordings go on taking the place of"
      note "  BirdNET-Pi's oldest ones, as before. (Only the sound goes: its detections and their data stay.)"
    elif (( NOW_FULL < PURGE )) && [[ $MOVED == 1 ]]; then
      note "Wrennie takes $TOOK MB of the disk, which is $NOW_FULL% full now: still under BirdNET-Pi's $PURGE%. Once"
      note "  Wrennie's new recordings have filled the rest, BirdNET-Pi's tidying (the one thing of it left"
      note "  running) deletes its oldest ones, as it always has. (Only the sound goes: its detections stay.)"
    elif (( NOW_FULL < PURGE )); then
      note "Wrennie takes $TOOK MB of the disk, which is $NOW_FULL% full now: still under BirdNET-Pi's $PURGE%. Once its"
      note "  own new recordings have filled the rest, it deletes its oldest ones, as it always has."
    elif [[ $FULL == keep && $MOVED == 1 ]]; then
      note "Wrennie takes $TOOK MB of the disk, which is $NOW_FULL% full now. Nothing deletes recordings on this"
      note "  station (BirdNET-Pi is set never to, and Wrennie doesn't unless told to): make room on the disk"
      note "  (delete things you no longer need), or Wrennie stops keeping new recordings when it is nearly full."
    elif [[ $FULL == keep ]]; then
      note "Wrennie takes $TOOK MB of the disk, which is $NOW_FULL% full now: BirdNET-Pi is set to stop recording"
      note "  at $PURGE%. Make room on the disk (delete things you no longer need)."
    elif [[ $MOVED == 1 ]]; then
      note "Wrennie takes $TOOK MB of the disk, which is $NOW_FULL% full now: within five minutes BirdNET-Pi's"
      note "  tidying (the one thing of it left running) starts deleting its oldest recordings, until the disk"
      note "  is under $PURGE% full again. (Only the sound goes: its detections and their data stay.)"
    else
      note "Wrennie takes $TOOK MB of the disk, which is $NOW_FULL% full now: within five minutes BirdNET-Pi starts"
      note "  deleting its oldest recordings, until the disk is under $PURGE% full again. (Only the sound goes:"
      note "  its detections and their data stay.)"
    fi
  fi
  if [[ -n $KEEP_GB && $TOOK_OVER == 0 && $ALREADY == 0 ]] && (( NOW_FREE < THEIRS_MB + SPARE_MB )); then
    note "Wrennie isn't keeping recordings of its own for now: it leaves BirdNET-Pi's room alone, and keeps"
    note "  them only while more than $KEEP_GB GB are free (\"Always keep free\", in Settings → Recordings & photos)."
  fi
fi
if [[ -f $ROOT/uninstall.sh ]]; then
  note "To remove Wrennie: sudo bash $ROOT/uninstall.sh (it asks first, and keeps the station's data unless told to delete it)."
fi
# How it ended, for whatever is showing how it goes.
if [[ $TOOK_OVER == 1 || $ALREADY == 1 || -z $BNP_HOME ]]; then
  progress "done" ready
elif [[ $MOVE == 1 ]]; then
  progress beside ready "${SAID:-}"
elif [[ $STAYS == cameras ]]; then
  progress beside ready "BirdNET-Pi listens to camera streams, and Wrennie can't take those over by itself (their addresses come over without their passwords). Add them in Wrennie (Settings → Listening), then switch over there (Settings → Advanced)."
elif [[ $STAYS == microphone ]]; then
  progress beside ready "No microphone was found on this computer for Wrennie to take over. Plug one in, then switch over in Wrennie (Settings → Advanced)."
elif [[ $STAYS == model ]]; then
  progress beside ready "Wrennie was installed without BirdNET, so it can't name a bird yet. Download it in Wrennie, then switch over there (Settings → Advanced)."
else
  progress beside ready
fi
# (Installed, but the station didn't move as planned: said above, and told to whatever runs this.)
if [[ $MOVE == 1 && $TOOK_OVER == 0 ]]; then exit 4; fi
exit 0
