#!/usr/bin/env bash
# Run on a machine with systemd (the upgrade workflow's runner): lay out a made-up BirdNET-Pi,
# install Wrennie beside it the way a station owner would, and check what moving over promises.
# Its history is here, its recordings play from where they are (mp3s named with an apostrophe left
# out and with accents among them, and after BirdNET-Pi puts a restored By_Date in their place), its
# settings can be looked through, copies of the recordings can be kept; and through all of it
# nothing of BirdNET-Pi's is changed, and nothing else of anyone's home folder is in the service's
# view. Its live stream is a stand-in (stand-in-icecast.py): Wrennie listens to it only while it
# plays as it should, and never takes BirdNET-Pi's microphone, with no stream or after it stops.
# On a disk BirdNET-Pi keeps nearly full, the installer stops unless it is told BirdNET-Pi may
# delete recordings to make the room (and never fills a disk BirdNET-Pi would stop recording on).
# (This BirdNET-Pi listens to cameras, whose passwords aren't brought over: so the installer leaves
# it running with Wrennie beside it, and says why. One that listens to a microphone is moved to
# Wrennie by the installer itself, which a machine with no sound card can't rehearse.)
# Then Wrennie takes BirdNET-Pi's place and gives it back (wrennie/switch.py, asked through the app
# as its owner would): BirdNET-Pi's services, laid out as on a Raspberry Pi, are stopped and kept
# from starting, its scheduled jobs paused (all but its tidying, which keeps the disk from
# filling), and Wrennie answers on port 80 too; going back leaves every service, link and job as it
# was, and so does a switch-over that can't be done. Installed again once the station has a stream
# of its own to listen to, the installer moves the station itself, in one go; and installed once
# more over a station that has moved, it leaves it so.
# And Wrennie comes off again (deploy/uninstall.sh): with the station's data kept, then all of it
# (the last time while it stands in for BirdNET-Pi, which it gives back first), leaving nothing of
# its own behind and BirdNET-Pi exactly as it was.
# Everything in the made-up BirdNET-Pi (four detections, two one-second tones and two short mp3s,
# a few settings with some an older BirdNET-Pi doesn't have left out) is this script's own.
set -euo pipefail
bundle="$(realpath "$1")"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
THEIRS=/home/birds
API=http://127.0.0.1:8390/api/v2
wrong() { echo "::error::$*"; exit 1; }

# BirdNET-Pi's live stream (Icecast on port 8000): it plays while /tmp/stream-mode says "live".
echo none > /tmp/stream-mode
python3 "$repo/.github/scripts/stand-in-icecast.py" --mode /tmp/stream-mode &
ICECAST=$!
stop_icecast() { kill "$ICECAST" 2>/dev/null || true; }
trap stop_icecast EXIT
for _ in $(seq 40); do curl -s -o /dev/null http://127.0.0.1:8000/ && break; sleep 0.25; done

sudo useradd --create-home --home-dir "$THEIRS" birds
sudo chmod 750 "$THEIRS"  # as BirdNET-Pi leaves its user's home: closed to everyone else
sudo -u birds mkdir -p "$THEIRS/BirdNET-Pi/scripts" "$THEIRS/BirdSongs/StreamData" \
  "$THEIRS/BirdSongs/Extracted/By_Date" "$THEIRS/BirdSongs/Extracted/Charts"
sudo -u birds python3 - <<'PY'
import math
import os
import sqlite3
import struct
import wave

home = "/home/birds"
heard = [
    ("2026-09-27", "06:30:03", "Cardinalis cardinalis", "Northern Cardinal", 0.93, "wav"),
    ("2026-09-27", "07:10:00", "Cyanocitta cristata", "Blue Jay", 0.90, "wav"),
    # Names as BirdNET-Pi writes them: an apostrophe left out, accents (a French list of names) kept.
    ("2026-09-27", "08:00:00", "Accipiter cooperii", "Cooper's Hawk", 0.88, "mp3"),
    ("2026-09-27", "08:30:00", "Parus major", "Mésange charbonnière", 0.91, "mp3"),
]
con = sqlite3.connect(f"{home}/BirdNET-Pi/scripts/birds.db")
con.execute(
    "CREATE TABLE detections (Date DATE, Time TIME, Sci_Name VARCHAR(100) NOT NULL, Com_Name VARCHAR(100) NOT NULL, "
    "Confidence FLOAT, Lat FLOAT, Lon FLOAT, Cutoff FLOAT, Week INT, Sens FLOAT, Overlap FLOAT, "
    "File_Name VARCHAR(100) NOT NULL)"
)
for n, (date, time, sci, com, conf, kind) in enumerate(heard):
    folder = com.replace("'", "").replace(" ", "_")
    name = f"{folder}-{round(conf * 100)}-{date}-birdnet-{time}.{kind}"  # the time of day, colons and all
    con.execute(
        "INSERT INTO detections (Date, Time, Sci_Name, Com_Name, Confidence, File_Name) VALUES (?, ?, ?, ?, ?, ?)",
        (date, time, sci, com, conf, name),
    )
    path = f"{home}/BirdSongs/Extracted/By_Date/{date}/{folder}/{name}"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if kind == "mp3":  # a second of MP3 frames of silence
        with open(path, "wb") as out:
            out.write((bytes.fromhex("fffb9064") + bytes(413)) * 38)
        continue
    with wave.open(path, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(48000)
        tone = 2000 + 500 * n
        out.writeframes(
            b"".join(struct.pack("<h", round(8000 * math.sin(2 * math.pi * tone * t / 48000))) for t in range(48000))
        )
con.commit()
con.close()
PY
# Its settings, as an older birdnet.conf may have them: no EXTRACTED (its recordings are found from
# its user's home) and none of the newer keys. It listens to two cameras.
conf() {
  printf '%s\n' 'BIRDNET_USER=birds' 'SITE_NAME="Oak Hill"' 'LATITUDE=38.6271' 'LONGITUDE=-90.1994' \
    'CONFIDENCE=0.7' 'SENSITIVITY=1.25' 'RTSP_STREAM=rtsp://192.168.1.20/cam,rtsp://192.168.1.21/cam' \
    'RTSP_STREAM_TO_LIVESTREAM=1' "$@" | sudo -u birds tee "$THEIRS/BirdNET-Pi/birdnet.conf" >/dev/null
}
conf
printf '##start\n##end\n' | sudo -u birds tee "$THEIRS/BirdNET-Pi/scripts/disk_check_exclude.txt" >/dev/null
printf 'not a chart\n' | sudo -u birds tee "$THEIRS/BirdSongs/Extracted/Charts/Combo-2026-09-27.png" >/dev/null
sudo mkdir -p /etc/birdnet
sudo ln -s "$THEIRS/BirdNET-Pi/birdnet.conf" /etc/birdnet/birdnet.conf
# BirdNET's own files aren't here: the station listens with the stand-in model, which needs none.
stand_in_model() {
  sudo install -d -m 0750 /var/lib/wrennie
  echo '{"detection": {"model": "fake"}}' | sudo tee /var/lib/wrennie/wrennie.json >/dev/null
}
stand_in_model

# What the installer finds and plans, up to where it asks to go ahead (no terminal here to answer).
plan() { timeout 300 sudo setsid -w bash "$repo/deploy/install.sh" --bundle "$bundle" "$@" > /tmp/plan.txt 2>&1 || true; }
planned() { grep -q -- "$1" /tmp/plan.txt || { cat /tmp/plan.txt; wrong "$2"; }; }
# Its live stream lowered in pitch for people's ears: not listened to (BirdNET would hear other birds).
echo live > /tmp/stream-mode
conf 'ACTIVATE_FREQSHIFT_IN_LIVESTREAM="true"'
plan
planned "lowered in pitch" "a stream lowered in pitch was going to be listened to"
conf
# Its stream not playing (Icecast with nothing sent to it answers 404): not listened to either, and
# no microphone in its place. A birdnet.conf without EXTRACTED doesn't stop the installer.
echo none > /tmp/stream-mode
plan
planned "BirdNET-Pi found (user birds)" "a birdnet.conf without some keys stopped the installer"
planned "live stream isn't playing" "a stream that sends nothing was going to be listened to"
planned "Room on the disk: about" "the installer didn't look at the room on the disk"
planned "nothing was changed" "the installer didn't stop to ask"
# It listens to cameras: Wrennie can't take those over by itself, so BirdNET-Pi is left running, and why is said.
planned "can't take those over by itself" "the installer didn't say why a BirdNET-Pi that listens to cameras is left running"
planned "BirdNET-Pi keeps running untouched" "the installer didn't say that BirdNET-Pi is left alone"
if grep -q "Move this station" /tmp/plan.txt; then wrong "the installer was going to move a station whose cameras Wrennie can't hear"; fi
plan --beside
planned "with Wrennie beside it to try (--beside)" "asked to leave BirdNET-Pi running (--beside), the installer didn't say it would"
# BirdNET-Pi's own ports are refused, and so is one something else already serves on.
plan --port 8000
planned "port 8000 is BirdNET-Pi's" "BirdNET-Pi's port 8000 was let through"
python3 "$repo/.github/scripts/stand-in-icecast.py" --mode /tmp/stream-mode --port 8391 &
OTHER=$!
for _ in $(seq 40); do curl -s -o /dev/null http://127.0.0.1:8391/ && break; sleep 0.25; done
plan --port 8391
planned "port 8391 is already in use" "a port another program serves on was let through"
kill "$OTHER"

# Every file of BirdNET-Pi's with what it holds, and everything there with who may do what to it.
as_it_is() {
  sudo find "$THEIRS" -type f -exec sha256sum {} + | sort -k2
  sudo find "$THEIRS" -printf '%p %m %u\n' | sort
}
as_it_is > /tmp/theirs-before.txt
# Wrennie taken off the computer: none of its services left for systemd to start, none running, its
# programs gone, and nothing answering where it served. (Whether the station's data and its user
# were to stay is looked at where it is removed.)
removed() {
  local left
  left="$(systemctl list-unit-files 'wrennie*' --no-legend 2>/dev/null || true)"
  [ -z "$left" ] || wrong "systemd still has services of Wrennie's: $left"
  left="$(find /etc/systemd/system -name 'wrennie*' 2>/dev/null || true)"
  [ -z "$left" ] || wrong "files of Wrennie's services were left behind: $left"
  if systemctl is-active --quiet wrennie.service; then wrong "Wrennie is still running"; fi
  [ ! -e /opt/wrennie ] || wrong "Wrennie's programs are still in /opt/wrennie"
  if curl -s -o /dev/null -m 2 http://127.0.0.1:8390/; then wrong "something still answers on Wrennie's port"; fi
}

# A disk BirdNET-Pi keeps nearly full, as on any station that has run a while: it is set to delete
# its oldest recordings once the disk is as full as it is right now. Wrennie fits, but only in room
# BirdNET-Pi keeps free, so installing it has BirdNET-Pi delete recordings. A yes to the rest
# (--yes) isn't a yes to that: the installer says what it would cost and stops, changing nothing.
FILLED="$(df -P "$THEIRS/BirdSongs/Extracted" | awk 'NR == 2 {print $5 + 0}')"
conf 'FULL_DISK=purge' "PURGE_THRESHOLD=$FILLED"
STOPPED=0
timeout 300 sudo setsid -w bash "$repo/deploy/install.sh" --bundle "$bundle" --yes > /tmp/plan.txt 2>&1 || STOPPED=$?
planned "BirdNET-Pi keeps this disk nearly full" "the installer didn't say BirdNET-Pi keeps its disk nearly full"
planned "MB of its oldest recordings, to get back under" "the installer didn't say what sharing the disk costs BirdNET-Pi"
planned "detection stays in BirdNET-Pi's history" "the installer didn't say that only recordings are deleted, never what BirdNET-Pi heard"
planned "Your birds are still identified by BirdNET" "the installer didn't say that the model is BirdNET still"
planned "run this again with --share-disk" "the installer didn't say how to go ahead on a disk it would share"
[ "$STOPPED" = 3 ] || { cat /tmp/plan.txt; wrong "the installer didn't stop for leave to share BirdNET-Pi's disk (it ended with $STOPPED)"; }
[ ! -e /opt/wrennie ] || wrong "Wrennie was installed without leave to share BirdNET-Pi's disk"
# Asked only to look (--check, as BirdNET-Pi Enhanced's "Move to Wrennie" page asks before it offers
# its button), the installer answers in one line of JSON and changes nothing: Wrennie can
# run here, beside a BirdNET-Pi whose disk it would share.
look() { sudo bash "$repo/deploy/install.sh" --check "$@"; }  # (its answer is kept by whoever runs this)
looked() {  # looked CHECK (Python, given what was found as `found`) WRONG
  python3 -c "import json, sys
found = json.load(open('/tmp/check.json'))
assert found['check'] == 1, found
$1" \
    || { cat /tmp/check.json; wrong "$2"; }
}
look > /tmp/check.json || wrong "the installer couldn't only look (--check)"
[ "$(wc -l < /tmp/check.json)" = 1 ] || { cat /tmp/check.json; wrong "looking (--check) said more than its one line"; }
looked "assert found['can'] is True and found['asked'] is True and found['beside'] is True, found
assert found['share'] is True and found['share_mb'] > 0 and found['full'] == 'purge', found
assert found['installed'] is False and found['already'] is False and found['model'] in ('full', 'light'), found" \
  "what the installer found by looking isn't what is here"
[ ! -e /opt/wrennie ] || wrong "looking (--check) installed Wrennie"
# Set to stop recording once its disk is that full, BirdNET-Pi is never pushed there, whatever is said.
conf 'FULL_DISK=keep' "PURGE_THRESHOLD=$FILLED"
plan --yes --share-disk
planned "set to stop recording" "a disk BirdNET-Pi stops recording on was going to be filled"
[ ! -e /opt/wrennie ] || wrong "Wrennie was installed on a disk BirdNET-Pi would stop recording on"
look > /tmp/check.json || wrong "the installer couldn't only look at a disk it can't share"
looked "assert found['can'] is False and found['code'] == 'disk' and 'come back to this page' in found['why'], found" \
  "looking at a disk BirdNET-Pi stops recording on, the installer didn't say Wrennie can't go there"
# With leave (--share-disk) it goes ahead, and says how full the disk is now. Wrennie is set to keep
# recordings of its own only with more room free than BirdNET-Pi keeps, which there isn't.
conf 'FULL_DISK=purge' "PURGE_THRESHOLD=$FILLED"
# Run for someone at a web page, it is handed the setup code that page holds for them, and keeps word
# of how far it has got in a file for the page to show.
sudo WRENNIE_SETUP_CODE=WREN-2345 bash "$repo/deploy/install.sh" --bundle "$bundle" --yes --share-disk \
  --progress /tmp/progress.json | tee /tmp/install-shared.txt
[ "$(sudo cat /var/lib/wrennie/setup-code)" = WREN-2345 ] || wrong "the setup code handed to the installer isn't the station's"
if grep -q "WREN-2345" /tmp/progress.json; then wrong "the installer wrote the setup code into its progress file"; fi
grep -q "/setup#code=WREN-2345 to make your account" /tmp/install-shared.txt \
  || wrong "the installer didn't give the link that has the station's setup code in it"
# (The page keeps what the installer says in a log people share, less the lines that say "setup code".)
if grep -v "setup code" /tmp/install-shared.txt | grep "WREN-2345"; then wrong "a line with the setup code doesn't say so"; fi
python3 -c "import json
said = json.load(open('/tmp/progress.json'))
assert said['state'] in ('done', 'beside') and said['step'] == 'ready' and said['port'] == 8390, said" \
  || { cat /tmp/progress.json; wrong "the installer's word of how far it got doesn't say it finished"; }
grep -q "% full now" /tmp/install-shared.txt || wrong "the installer didn't say how full BirdNET-Pi's disk is now"
grep -q "isn't keeping recordings of its own" /tmp/install-shared.txt \
  || wrong "the installer didn't say Wrennie holds its own recordings back on a shared disk"
grep -q "sudo bash /opt/wrennie/uninstall.sh" /tmp/install-shared.txt || wrong "the installer didn't say how to remove Wrennie"
sudo python3 -c '
import json
import shutil

floor = json.load(open("/var/lib/wrennie/wrennie.json")).get("storage", {}).get("min_free_gb", 2.0)
free = shutil.disk_usage("/var/lib/wrennie").free / 1024**3
assert free < floor or floor == 500, (free, floor)  # (500 GB is the most the setting takes)'
conf

# Removing it again: Wrennie's services and programs go, while the station's data and the user that
# owns it stay until they are asked for too. Nothing of BirdNET-Pi's was changed by any of it.
sudo bash /opt/wrennie/uninstall.sh --yes | tee /tmp/removed.txt
grep -q "the station's data kept" /tmp/removed.txt || wrong "the remover didn't say the station's data was kept"
grep -q "BirdNET-Pi was left exactly as it was" /tmp/removed.txt || wrong "the remover didn't say BirdNET-Pi was left alone"
removed
sudo test -f /var/lib/wrennie/wrennie.db || wrong "the station's data wasn't kept"
id wrennie >/dev/null 2>&1 || wrong "the user that owns the station's data wasn't kept"
sudo bash "$repo/deploy/uninstall.sh" --yes --delete-data | tee /tmp/removed.txt
[ ! -e /var/lib/wrennie ] || wrong "the station's data wasn't deleted when that was asked"
if id wrennie >/dev/null 2>&1; then wrong "Wrennie's user wasn't removed with the station's data"; fi
as_it_is > /tmp/theirs-after.txt
diff /tmp/theirs-before.txt /tmp/theirs-after.txt \
  || wrong "sharing the disk, or removing Wrennie, changed something of BirdNET-Pi's"
stand_in_model

echo live > /tmp/stream-mode
sudo bash "$repo/deploy/install.sh" --bundle "$bundle" --yes | tee /tmp/install.txt
cd /
# It listens to BirdNET-Pi's live stream, said outright, and says it carries one camera of the two.
sudo python3 -c '
import json

sources = json.load(open("/var/lib/wrennie/wrennie.json"))["sources"]
assert [(s["name"], s["url"]) for s in sources] == [("BirdNET-Pi", "http://127.0.0.1:8000/stream")], sources'
grep -q "listens to 2 camera streams" /tmp/install.txt || wrong "the summary doesn't say the stream carries one camera"

# What the service is shown, and what it isn't.
systemctl show wrennie -p BindReadOnlyPaths --value | grep -q "$THEIRS/BirdNET-Pi" \
  || wrong "the service isn't shown BirdNET-Pi's folder"
systemctl show wrennie -p Environment --value | grep -q "WRENNIE_BIRDNET_PI=$THEIRS/BirdNET-Pi" \
  || wrong "the service isn't told it is beside a BirdNET-Pi"
[ "$(systemctl show wrennie -p ProtectHome --value)" = tmpfs ] \
  || wrong "the home folders aren't hidden from the service as they should be"
PID="$(systemctl show wrennie -p MainPID --value)"
as_wrennie() { sudo nsenter -t "$PID" -m -S "$(id -u wrennie)" -G "$(id -g wrennie)" "$@"; }
JAY="$THEIRS/BirdSongs/Extracted/By_Date/2026-09-27/Blue_Jay/Blue_Jay-90-2026-09-27-birdnet-07:10:00.wav"
as_wrennie test -r "$THEIRS/BirdNET-Pi/birdnet.conf" || wrong "Wrennie can't read BirdNET-Pi's settings"
as_wrennie test -r "$JAY" || wrong "Wrennie can't read BirdNET-Pi's recordings"
for folder in "$THEIRS/BirdNET-Pi" "$THEIRS/BirdSongs/Extracted" "$THEIRS/BirdSongs/Extracted/By_Date"; do
  if sudo nsenter -t "$PID" -m touch "$folder/written-from-wrennie" 2>/dev/null; then
    wrong "$folder could be written to from the service's view"
  fi
done
if sudo nsenter -t "$PID" -m test -e /home/runner; then wrong "another home folder is in the service's view"; fi
if sudo nsenter -t "$PID" -m test -e "$THEIRS/BirdSongs/StreamData"; then
  wrong "more of BirdNET-Pi's home is in view than its own folder and its recordings"
fi

# Sign in as the station's owner: an account made for this run, with a password made here.
PASSWORD="$(openssl rand -hex 16)"
printf '%s' "$PASSWORD" | sudo -u wrennie /opt/wrennie/current/venv/bin/wrennie user add ci-owner \
  --password-stdin --data /var/lib/wrennie >/dev/null
CSRF="$(curl -fs -c /tmp/jar -H 'Content-Type: application/json' \
  -d "{\"name\": \"ci-owner\", \"password\": \"$PASSWORD\"}" "$API/auth/login" \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["csrf"])')"
ask() { curl -fs -b /tmp/jar "$@"; }
tell() { curl -fs -b /tmp/jar -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' -X POST "$@"; }
# Until a check (Python, given what the station answered at the address) passes: a minute at most.
until_said() {
  local address="$1" check="$2"
  for _ in $(seq 60); do
    ask "$address" > /tmp/said.json 2>/dev/null && python3 -c "$check" < /tmp/said.json && return 0
    sleep 1
  done
  cat /tmp/said.json || true
  return 1
}

# It listens to that stream (with the stand-in model: BirdNET's own files aren't here).
until_said "$API/health" '
import json, sys
sources = (json.load(sys.stdin).get("engine") or {}).get("sources") or []
sys.exit(not any(s["name"] == "BirdNET-Pi" and s["state"] == "running" for s in sources))' \
  || wrong "Wrennie isn't listening to BirdNET-Pi's live stream"

# The installer brought its history in, and linked its recordings where they lie.
ask "$API/import/birdnetpi/beside" | python3 -c '
import json, sys

there = json.load(sys.stdin)
assert there["found"] and there["history"] and there["recordings"], there
assert there["settings"] == ["birdnet.conf", "disk_check_exclude.txt"], there
assert there["linked"]["count"] == 4, there'

# Its settings are read where they are, and looked through before anything is taken.
tell -d '{"beside": true}' "$API/import/birdnetpi/settings" | python3 -c '
import json, sys

review = json.load(sys.stdin)
assert "birdnet.conf" in review["read"], review
kinds = {p["key"]: p["kind"] for p in review["proposals"]}
assert kinds.get("station_name") == "change", kinds
# (The score a bird counted from there is said, and left: the newer model here scores the same call
# higher, so the old number is not offered to a station running it.)
assert kinds.get("min_conf") == "left", kinds'

# A recording plays, byte for byte, from BirdNET-Pi's own folder; so do its mp3s with an apostrophe
# left out of their name and with accents in it.
read -r ID FILE < <(sudo python3 -c '
import sqlite3

con = sqlite3.connect("file:/var/lib/wrennie/wrennie.db?mode=ro", uri=True)
print(*con.execute("SELECT event_id, path FROM clips WHERE external = 1 ORDER BY id LIMIT 1").fetchone())')
case "$FILE" in
  "$THEIRS"/BirdSongs/Extracted/By_Date/*) ;;
  *) wrong "a recording isn't linked where it lies: $FILE" ;;
esac
ask "$API/clips/$ID" -o /tmp/played.wav
sudo cmp /tmp/played.wav "$FILE"
for bird in Coopers_Hawk Mésange_charbonnière; do
  read -r EVENT MP3 < <(sudo python3 -c '
import sqlite3, sys

con = sqlite3.connect("file:/var/lib/wrennie/wrennie.db?mode=ro", uri=True)
print(*con.execute("SELECT event_id, path FROM clips WHERE path LIKE ?", (f"%/{sys.argv[1]}/%",)).fetchone())' "$bird")
  [ "$(ask "$API/clips/$EVENT" -o /tmp/played.mp3 -w '%{content_type}')" = audio/mpeg ] \
    || wrong "$bird's recording isn't played as the mp3 it is"
  sudo cmp /tmp/played.mp3 "$MP3"
done

# BirdNET-Pi restores a backup: a new By_Date, with the same recordings, in place of the old one.
# They play from the new one (seen at once, or once Wrennie has started again to see it). First
# Wrennie has looked at BirdNET-Pi's folders, as it does every minute.
for _ in $(seq 60); do
  sudo python3 -c '
import sqlite3, sys

con = sqlite3.connect("file:/var/lib/wrennie/wrennie.db?mode=ro", uri=True)
row = con.execute("SELECT last_run_utc_ms FROM job_state WHERE name = ?", ("birdnet_pi",)).fetchone()
sys.exit(not (row and row[0]))' && break
  sleep 2
done
sudo -u birds bash -c 'cd /home/birds/BirdSongs/Extracted && cp -a By_Date By_Date.restored && rm -rf By_Date && mv By_Date.restored By_Date'
for _ in $(seq 120); do
  if ask "$API/clips/$ID" -o /tmp/played-again.wav 2>/dev/null && sudo cmp -s /tmp/played-again.wav "$FILE"; then
    break
  fi
  sleep 2
done
sudo cmp /tmp/played-again.wav "$FILE" || wrong "a recording doesn't play from BirdNET-Pi's restored By_Date"

# Copies are kept, for when BirdNET-Pi is gone: the same sound, now among the station's own files.
tell "$API/import/birdnetpi/keep" >/dev/null
for _ in $(seq 60); do
  ask "$API/import/birdnetpi" > /tmp/job.json
  python3 -c 'import json, sys; sys.exit(json.load(open("/tmp/job.json"))["running"])' && break
  sleep 1
done
python3 -c '
import json

job = json.load(open("/tmp/job.json"))
assert job["phase"] == "done" and job["report"]["kept"] == 4 and job["report"]["missing"] == 0, job'
KEPT="$(sudo python3 -c '
import sqlite3
import sys

con = sqlite3.connect("file:/var/lib/wrennie/wrennie.db?mode=ro", uri=True)
print(con.execute("SELECT path FROM clips WHERE event_id = ? AND external = 0", (sys.argv[1],)).fetchone()[0])' "$ID")"
sudo cmp "/var/lib/wrennie/clips/$KEPT" "$FILE"
ask "$API/clips/$ID" -o /tmp/played-again.wav
cmp /tmp/played.wav /tmp/played-again.wav

# BirdNET-Pi's stream stops (it was removed, say): the check-up says so, and offers the microphone.
echo none > /tmp/stream-mode
until_said "$API/checkup" '
import json, sys
items = {i["key"]: i for i in json.load(sys.stdin)["items"]}
stream = items.get("source:BirdNET-Pi") or {}
sys.exit(not (stream.get("state") == "problem" and (stream.get("fix") or {}).get("name") == "use-microphone"))' \
  || wrong "the check-up doesn't say BirdNET-Pi's stream has stopped"
# With no stream or microphone at all, nothing is listened to, and its microphone isn't taken.
ask "$API/settings" | python3 -c '
import json, sys

body = json.load(sys.stdin)
body["sources"] = []
print(json.dumps({"settings": body, "revision": body["revision"]}))' > /tmp/settings.json
curl -fs -b /tmp/jar -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' -X PUT \
  -d @/tmp/settings.json "$API/settings" >/dev/null
until_said "$API/health" '
import json, sys
health = json.load(sys.stdin)
engine = health.get("engine") or {}
sys.exit(not (health["pause"] == {"by": "none", "until_utc_ms": None} and engine.get("sources") == []))' \
  || wrong "with nothing set up beside a BirdNET-Pi, Wrennie didn't stop listening"
if pgrep -u wrennie -x arecord >/dev/null; then wrong "Wrennie opened the microphone"; fi

# And BirdNET-Pi is exactly as it was: nothing changed, moved, added or opened up.
as_it_is > /tmp/theirs-after.txt
diff /tmp/theirs-before.txt /tmp/theirs-after.txt || wrong "something of BirdNET-Pi's was changed"

# -- Wrennie takes BirdNET-Pi's place, and gives it back --------------------------------------------
# BirdNET-Pi's services, laid out as its own installer leaves them on a Raspberry Pi: each a file in
# its folder, linked into /usr/lib/systemd/system and enabled from there, so that systemd keeps a
# link to it in /etc/systemd/system as well (where a plain "mask" finds it in the way). Caddy (its
# pages, on port 80) and PHP come from packages: plain files. Each only waits, and changes nothing.
SERVICES=(birdnet_recording birdnet_analysis livestream spectrogram_viewer chart_viewer birdnet_stats
  birdnet_log web_terminal custom_recording)
stand_in_unit() { # <what it stands in for> <what it runs> <who runs it>
  printf '[Unit]\nDescription=A stand-in for %s\n\n[Service]\nUser=%s\nExecStart=%s\n\n[Install]\nWantedBy=multi-user.target\n' \
    "$1" "$3" "$2"
}
sudo -u birds mkdir -p "$THEIRS/BirdNET-Pi/templates"
for name in "${SERVICES[@]}"; do
  stand_in_unit "BirdNET-Pi's $name" "/usr/bin/sleep infinity" birds \
    | sudo -u birds tee "$THEIRS/BirdNET-Pi/templates/$name.service" >/dev/null
  sudo ln -sf "$THEIRS/BirdNET-Pi/templates/$name.service" /usr/lib/systemd/system/
done
sudo mkdir -p /srv/their-pages
echo "BirdNET-Pi's pages" | sudo tee /srv/their-pages/index.html >/dev/null
stand_in_unit "Caddy, with BirdNET-Pi's pages" "/usr/bin/python3 -m http.server 80 --directory /srv/their-pages" root \
  | sudo tee /usr/lib/systemd/system/caddy.service >/dev/null
stand_in_unit "PHP, for BirdNET-Pi's pages" "/usr/bin/sleep infinity" root \
  | sudo tee /usr/lib/systemd/system/php9.9-fpm.service >/dev/null
sudo systemctl daemon-reload
for name in "${SERVICES[@]}"; do
  if [ "$name" = custom_recording ]; then continue; fi # (there, and never turned on: as on most stations)
  sudo systemctl enable --now "$name.service"
  # (Whatever this systemd makes of a service linked from outside its own folders, it is as on the Pi.)
  [ -L "/etc/systemd/system/$name.service" ] \
    || sudo ln -s "$THEIRS/BirdNET-Pi/templates/$name.service" "/etc/systemd/system/$name.service"
done
sudo systemctl daemon-reload
sudo systemctl enable --now caddy.service php9.9-fpm.service
# BirdNET-Pi's pages, on the usual address. (Fetched whole, then read: a page piped straight into
# `grep -q` fails at random under pipefail, when grep leaves at the first match and curl is told
# its reader has gone.)
their_pages() {
  curl -fs -m 5 http://127.0.0.1:80/ > /tmp/their-page.html 2>/dev/null \
    && grep -q "BirdNET-Pi's pages" /tmp/their-page.html
}
for _ in $(seq 40); do their_pages && break; sleep 0.25; done
# Its scheduled jobs, marked as BirdNET-Pi marks them (one mark written twice, as on a real station).
# (The second is its tidying, which keeps the disk from filling: disk_check.sh, on a real station.)
sudo tee -a /etc/crontab >/dev/null <<'CRON'
#birdnet
*/5 * * * * birds /bin/true
#birdnet
*/5 * * * * birds /bin/true disk_check.sh
#birdnet
@reboot birds /bin/true
#birdnet weather sync
#birdnet weather sync
0 * * * * birds /bin/true
CRON
as_it_is > /tmp/theirs-before.txt # (with the stand-ins for its services, which are its files too)

# How BirdNET-Pi stands: for each service whether it starts with the computer, whether it runs, and
# what systemd keeps of it in /etc/systemd/system; and its scheduled jobs, letter for letter.
mapfile -t PHP < <(systemctl list-unit-files --type=service --no-legend --plain 'php*-fpm.service' | awk '{print $1}')
UNITS=("${SERVICES[@]/%/.service}" caddy.service "${PHP[@]}")
standing() {
  local unit
  for unit in "${UNITS[@]}"; do
    printf '%s %s %s %s %s\n' "$unit" \
      "$(systemctl is-enabled "$unit" 2>/dev/null || true)" "$(systemctl is-active "$unit" 2>/dev/null || true)" \
      "$(readlink "/etc/systemd/system/$unit" 2>/dev/null || echo -)" \
      "$(readlink "/etc/systemd/system/multi-user.target.wants/$unit" 2>/dev/null || echo -)"
  done
  sha256sum /etc/crontab
}
standing > /tmp/standing-before.txt
grep -Eq "^birdnet_analysis.service [a-z-]+ active $THEIRS/BirdNET-Pi/templates/birdnet_analysis.service " /tmp/standing-before.txt \
  || { cat /tmp/standing-before.txt; wrong "the stand-in for BirdNET-Pi's services isn't running, linked as on a Raspberry Pi"; }
# Until the station says of the switch-over what a check (Python) looks for: three minutes at most
# (Wrennie itself stops and starts while it is done, and answers nothing meanwhile).
switch_said() {
  for _ in $(seq 180); do
    ask "$API/switch" > /tmp/said.json 2>/dev/null && python3 -c "$1" < /tmp/said.json && return 0
    sleep 1
  done
  cat /tmp/said.json || true
  return 1
}
as_it_stood() { # <what was just done, for saying what went wrong>
  standing > /tmp/standing-after.txt
  diff /tmp/standing-before.txt /tmp/standing-after.txt || wrong "$1 didn't leave BirdNET-Pi's services and jobs as they were"
  for _ in $(seq 40); do their_pages && break; sleep 0.25; done
  their_pages || wrong "after $1, BirdNET-Pi's pages aren't on port 80"
  [ ! -e /etc/systemd/system/wrennie.service.d ] || wrong "after $1, Wrennie is still set to answer on port 80"
}

# The station can be asked (it was set up by the installer, and its helper waits to be).
ask "$API/switch" | python3 -c '
import json, sys

said = json.load(sys.stdin)
assert said["beside"] and said["available"] and not said["switched"] and not said["under_way"], said
assert said["port"] == 8390 and said["port_80"] is False, said'

# A microphone that isn't there: BirdNET-Pi is stopped, the microphone is tried, and everything is
# put back as it was. Wrennie goes on as it did.
tell -d '{"action": "over", "microphone": "plughw:CARD=Nothing,DEV=0"}' "$API/switch" >/dev/null
switch_said '
import json, sys
said = json.load(sys.stdin)
last = said.get("last") or {}
sys.exit(not (not said["under_way"] and last.get("action") == "over" and last.get("ok") is False))' \
  || wrong "the station never said how switching over to a microphone that isn't there went"
grep -q "put back as it was" /tmp/said.json || { cat /tmp/said.json; wrong "a switch-over that couldn't be done didn't say BirdNET-Pi was put back"; }
if grep -Eq '"switched": ?true' /tmp/said.json; then wrong "Wrennie took over without a microphone that works"; fi
as_it_stood "a switch-over that couldn't be done"

# With something of its own to listen to (a camera's stream, say), Wrennie takes over: BirdNET-Pi's
# services are stopped and can't be started, its jobs are paused, and Wrennie answers on port 80 too.
echo live > /tmp/stream-mode
python3 "$repo/.github/scripts/stand-in-icecast.py" --mode /tmp/stream-mode --port 8391 &
CAMERA=$!
stop_streams() { stop_icecast; kill "$CAMERA" 2>/dev/null || true; }
trap stop_streams EXIT
for _ in $(seq 40); do curl -s -o /dev/null -m 2 http://127.0.0.1:8391/ && break; sleep 0.25; done
ask "$API/settings" | python3 -c '
import json, sys

body = json.load(sys.stdin)
body["sources"] = [
    {"name": "BirdNET-Pi", "kind": "stream", "url": "http://127.0.0.1:8000/stream"},
    {"name": "Camera", "kind": "stream", "url": "http://127.0.0.1:8391/stream"},
]
print(json.dumps({"settings": body, "revision": body["revision"]}))' > /tmp/settings.json
curl -fs -b /tmp/jar -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' -X PUT \
  -d @/tmp/settings.json "$API/settings" >/dev/null
TAKEN_OVER='
import json, sys
said = json.load(sys.stdin)
last = said.get("last") or {}
sys.exit(not (said["switched"] and not said["under_way"] and last.get("action") == "over" and last.get("ok")))'
taken_over() {
  local unit
  switch_said "$TAKEN_OVER" || wrong "Wrennie didn't take over from BirdNET-Pi"
  for unit in "${UNITS[@]}"; do
    [ "$(systemctl is-enabled "$unit" 2>/dev/null || true)" = masked ] \
      || wrong "$unit could still be started after Wrennie took over"
    if systemctl is-active --quiet "$unit"; then wrong "$unit still runs after Wrennie took over"; fi
  done
  [ "$(grep -c '^#wrennie-paused ' /etc/crontab)" = 3 ] || wrong "BirdNET-Pi's three other scheduled jobs weren't paused"
  grep -qxF '*/5 * * * * birds /bin/true disk_check.sh' /etc/crontab \
    || wrong "BirdNET-Pi's tidying, which keeps the disk from filling, was paused with its other jobs"
  curl -fs -m 5 http://127.0.0.1:80/api/v2/health >/dev/null \
    || wrong "Wrennie doesn't answer on port 80, where BirdNET-Pi's pages were"
  curl -fs -m 5 http://127.0.0.1:8390/api/v2/health >/dev/null || wrong "Wrennie no longer answers on its own port"
  grep -Eq '"port_80": ?true' /tmp/said.json || wrong "Wrennie doesn't say it answers on port 80"
}
tell -d '{"action": "over"}' "$API/switch" >/dev/null
taken_over
until_said "$API/health" '
import json, sys
sources = {s["name"]: s["state"] for s in (json.load(sys.stdin).get("engine") or {}).get("sources") or []}
sys.exit(not (sources.get("Camera") == "running" and sources.get("BirdNET-Pi") != "running"))' \
  || wrong "having taken over, Wrennie doesn't listen to its own stream alone"

# Going back: every service as it stood and linked where it was, every job as it was written,
# BirdNET-Pi's pages on port 80 again, and Wrennie beside it on its live stream.
tell -d '{"action": "back"}' "$API/switch" >/dev/null
switch_said '
import json, sys
said = json.load(sys.stdin)
last = said.get("last") or {}
sys.exit(not (not said["switched"] and not said["under_way"] and last.get("action") == "back" and last.get("ok")))' \
  || wrong "Wrennie didn't go back to BirdNET-Pi"
as_it_stood "going back"
until_said "$API/health" '
import json, sys
sources = {s["name"]: s["state"] for s in (json.load(sys.stdin).get("engine") or {}).get("sources") or []}
sys.exit(not (sources.get("BirdNET-Pi") == "running"))' \
  || wrong "back beside BirdNET-Pi, Wrennie doesn't listen to its live stream"

# Installed again, the way a station's owner would (no --beside), now that the station has a stream
# of its own to listen to: the installer moves the station itself, in the one go. It says so before
# it asks, Wrennie takes over as it did above, and the address given is the one BirdNET-Pi's pages
# were at. Wrennie keeps no more of the disk free than lets its recordings fill it as BirdNET-Pi's did.
kept_free() {
  sudo python3 -c '
import json

print(json.load(open("/var/lib/wrennie/wrennie.json")).get("storage", {}).get("min_free_gb", 2.0))'
}
BESIDE_KEPT="$(kept_free)"
look > /tmp/check.json || wrong "the installer couldn't only look at a station ready to move"
looked "assert found['can'] is True and found['move'] is True and found['installed'] is True and found['already'] is False, found" \
  "looking at a station ready to move, the installer didn't say it would move it"
sudo bash "$repo/deploy/install.sh" --bundle "$bundle" --yes --progress /tmp/progress-moved.json | tee /tmp/install-moved.txt
python3 -c "import json
said = json.load(open('/tmp/progress-moved.json'))
assert said['state'] == 'done' and said['step'] == 'ready', said" \
  || { cat /tmp/progress-moved.json; wrong "having moved the station, the installer's word of how far it got doesn't say so"; }
grep -q "Move this station from BirdNET-Pi to Wrennie" /tmp/install-moved.txt \
  || wrong "the installer didn't say it would move the station to Wrennie"
grep -q "Wrennie runs this station now" /tmp/install-moved.txt || wrong "the installer didn't say Wrennie had taken over"
grep -q "http://$(hostname).local/, where BirdNET-Pi's pages were" /tmp/install-moved.txt \
  || wrong "the installer didn't give the address BirdNET-Pi's pages were at"
grep -q "wrennie.switch back" /tmp/install-moved.txt || wrong "the installer didn't say how to go back to BirdNET-Pi"
taken_over
python3 -c 'import sys; sys.exit(not float(sys.argv[1]) <= 2.0)' "$(kept_free)" \
  || wrong "having taken over, Wrennie still keeps BirdNET-Pi's room free ($(kept_free) GB), so nothing would fill the disk"
until_said "$API/health" '
import json, sys
sources = {s["name"]: s["state"] for s in (json.load(sys.stdin).get("engine") or {}).get("sources") or []}
sys.exit(not (sources.get("Camera") == "running" and sources.get("BirdNET-Pi") != "running"))' \
  || wrong "moved by the installer, Wrennie doesn't listen to its own stream alone"

# Installed once more over itself (an update by hand): it runs the station already, and stays so.
# By now the disk is one BirdNET-Pi keeps nearly full, as a station's is. The release and BirdNET's
# files are on it already and the history isn't brought in again, so installing again takes nothing
# more from it: a yes to the rest is enough (nobody is asked whether BirdNET-Pi may delete
# recordings), and nothing is said to be deleted, or to have been, for it.
MOVED_KEPT="$(kept_free)"
# (A point under how full it is: over its mark, as just before BirdNET-Pi tidies.)
FILLED="$(df -P "$THEIRS/BirdSongs/Extracted" | awk 'NR == 2 {print $5 - 1}')"
conf 'FULL_DISK=purge' "PURGE_THRESHOLD=$FILLED"
look > /tmp/check.json || wrong "the installer couldn't only look at a station that has moved"
looked "assert found['can'] is True and found['already'] is True and found['move'] is False, found" \
  "looking at a station that has moved, the installer didn't say Wrennie runs it already"
sudo bash "$repo/deploy/install.sh" --bundle "$bundle" --yes | tee /tmp/install-again.txt
grep -q "Wrennie already runs this station" /tmp/install-again.txt \
  || wrong "installed again over a station that has moved, the installer didn't say it stays so"
if grep -q "Moving the station to Wrennie" /tmp/install-again.txt; then wrong "a station that had moved was moved again"; fi
grep -q "so installing again takes no more: good" /tmp/install-again.txt \
  || wrong "installed again over itself on a nearly full disk, the installer didn't say that takes no more room"
if grep -Eq "BirdNET-Pi keeps this disk nearly full|will delete up to about|has deleted about" /tmp/install-again.txt; then
  wrong "installed again over itself, the installer spoke of BirdNET-Pi deleting recordings to make room for it"
fi
grep -q "installing it again took no more room" /tmp/install-again.txt \
  || wrong "installed again over itself, the installer didn't say at the end that it took no more room"
taken_over
[ "$(kept_free)" = "$MOVED_KEPT" ] || wrong "installing again changed how much of the disk a moved station keeps free"
# Nor is that refused where BirdNET-Pi is set never to delete (it would be, were the room counted again).
conf 'FULL_DISK=keep' "PURGE_THRESHOLD=$FILLED"
look --bundle "$bundle" > /tmp/check.json \
  || wrong "the installer couldn't only look at a moved station whose disk BirdNET-Pi never deletes from"
looked "assert found['can'] is True and found['already'] is True and found['share'] is False, found" \
  "installing again over itself was refused, or said to cost recordings, on a disk BirdNET-Pi never deletes from"
conf

# Going back gives BirdNET-Pi its room on the disk again, and taking over once more is as before.
# Wrennie is then removed while it stands in for BirdNET-Pi: removing it goes back first (below).
tell -d '{"action": "back"}' "$API/switch" >/dev/null
switch_said '
import json, sys
said = json.load(sys.stdin)
last = said.get("last") or {}
sys.exit(not (not said["switched"] and not said["under_way"] and last.get("action") == "back" and last.get("ok")))' \
  || wrong "Wrennie didn't go back to BirdNET-Pi after the installer had moved the station"
as_it_stood "going back after the installer moved the station"
[ "$(kept_free)" = "$BESIDE_KEPT" ] || wrong "back beside BirdNET-Pi, Wrennie doesn't keep its room on the disk free again"
tell -d '{"action": "over"}' "$API/switch" >/dev/null
taken_over

# Wrennie removed for good, the station's data and its user with it: nothing of it is left on the
# computer, and BirdNET-Pi is still exactly as it was.
sudo bash /opt/wrennie/uninstall.sh --yes --delete-data | tee /tmp/removed.txt
grep -q "Going back to BirdNET-Pi" /tmp/removed.txt || wrong "removing Wrennie didn't say it went back to BirdNET-Pi first"
removed
as_it_stood "removing Wrennie while it stood in for BirdNET-Pi"
[ ! -e /var/lib/wrennie-switch ] || wrong "root's note of Wrennie having taken over was left behind"
[ ! -e /var/lib/wrennie ] || wrong "the station's data wasn't deleted when that was asked"
if id wrennie >/dev/null 2>&1; then wrong "Wrennie's user wasn't removed with the station's data"; fi
as_it_is > /tmp/theirs-after.txt
diff /tmp/theirs-before.txt /tmp/theirs-after.txt || wrong "removing Wrennie changed something of BirdNET-Pi's"
echo "Beside a BirdNET-Pi: its history, settings and recordings came over, Wrennie took its place and gave it back, the installer moved the station in one go, and Wrennie came off again with BirdNET-Pi as it was"
