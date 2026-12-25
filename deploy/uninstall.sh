#!/usr/bin/env bash
# Remove Wrennie from this computer.
#
# It shows what it will do and asks before doing it. It stops Wrennie, takes its services out of
# systemd and removes its programs (/opt/wrennie). The station's data (/var/lib/wrennie: its history,
# recordings, settings and accounts) is kept, with the "wrennie" user that owns it, unless you say
# to delete it too.
#
# A BirdNET-Pi beside it is left exactly as it is: nothing of BirdNET-Pi's is changed or removed.
# If Wrennie has taken over from BirdNET-Pi, it goes back to BirdNET-Pi first (its services and
# scheduled jobs run again as they did), and removes nothing if that doesn't work.
#
#   sudo bash /opt/wrennie/uninstall.sh                        # asks, and asks again about the data
#   sudo bash /opt/wrennie/uninstall.sh --yes                  # doesn't ask; the station's data is kept
#   sudo bash /opt/wrennie/uninstall.sh --yes --delete-data    # everything: the data and the user too
#
# Options: --yes (don't ask), --delete-data (delete the station's data and its user too), --root DIR
#          and --data DIR (where Wrennie is; unless given, where its service says, or else
#          /opt/wrennie and /var/lib/wrennie)
set -euo pipefail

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
say() { printf '\n\033[1m%s\033[0m\n' "$(called "$*")"; }
note() { printf '  %s\n' "$(called "$*")"; }
fail() { printf '\n\033[31mStopped:\033[0m %s\n' "$(called "$*")" >&2; exit 1; }
ask() {  # ask "question" -> 0 for yes
  [[ $YES == 1 ]] && return 0
  local answer
  read -r -p "$(called "$1") [y/N] " answer </dev/tty || return 1
  [[ $answer =~ ^[Yy]$ ]]
}
size() {  # size FOLDER -> what it takes of the disk, in MB (0 when that can't be told)
  local mb
  mb="$(du -sm "$1/" 2>/dev/null | cut -f1 || true)"  # (the folder itself, where it is a link to one)
  echo "${mb:-0}"
}
plain_path() { [[ $1 =~ ^/[A-Za-z0-9._+@/-]+$ && $1 != *..* ]]; }

# All of it is one function, called on the last line: the whole script is read before any of it
# runs, so it carries on after deleting the folder it was started from.
main() {
  YES=0
  ROOT="" DATA="" DELETE_DATA=0
  UNITS=/etc/systemd/system
  SWITCH=/var/lib/wrennie-switch  # root's own note of having taken over from BirdNET-Pi (wrennie/switch.py)
  CRONTAB=/etc/crontab           # where the jobs of BirdNET-Pi's that Wrennie paused are marked
  BNP_CONF=/etc/birdnet/birdnet.conf

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --yes) YES=1; shift ;;
      --delete-data) DELETE_DATA=1; shift ;;
      --root)
        [[ $# -ge 2 ]] || fail "--root takes a folder, like --root /opt/wrennie"
        ROOT="$2"; shift 2 ;;
      --data)
        [[ $# -ge 2 ]] || fail "--data takes a folder, like --data /var/lib/wrennie"
        DATA="$2"; shift 2 ;;
      -h|--help) sed -n '2,19p' "$0"; exit 0 ;;
      *) fail "unknown option $1 (see --help)" ;;
    esac
  done
  [[ $EUID -eq 0 ]] || fail "run it with sudo: it removes services, folders and a user"
  cd /

  # -- what's here -----------------------------------------------------------------------------------

  # Where Wrennie is: as its service says (what wrennie.units' installed() reads from it), or else
  # where the installer puts it.
  says() { sed -nE "/$1/{s//\\1/p;q;}" "$UNITS/wrennie.service" 2>/dev/null || true; }
  [[ -n $ROOT ]] || ROOT="$(says '^Environment=WRENNIE_INSTALL_ROOT=([^ ]+).*')"
  [[ -n $DATA ]] || DATA="$(says '^ExecStart=.* --data ([^ ]+).*')"
  PORT="$(says '^ExecStart=.* --port ([0-9]+).*')"
  USER_NAME="$(says '^User=([^ ]+).*')"
  ROOT="${ROOT:-/opt/wrennie}" DATA="${DATA:-/var/lib/wrennie}" PORT="${PORT:-8390}" USER_NAME="${USER_NAME:-wrennie}"
  ROOT="${ROOT%/}" DATA="${DATA%/}"
  plain_path "$ROOT" || fail "--root takes a folder's whole path, like /opt/wrennie"
  plain_path "$DATA" || fail "--data takes a folder's whole path, like /var/lib/wrennie"

  # Only what is plainly Wrennie's is ever removed. Its programs' folder has its releases in it; a
  # station's folder has its settings or its database (or nothing yet); its user is the account
  # the installer made for it (a system account whose home is the station's folder), never a
  # person's, and never another program's that its service was set to run as.
  PROGRAMS=0 STATION=0 ACCOUNT=0 RUNNING=0
  if [[ -d $ROOT/releases || -L $ROOT/current ]]; then PROGRAMS=1; fi
  if [[ -f $DATA/wrennie.json || -f $DATA/wrennie.db ]]; then
    STATION=1
  elif [[ -d $DATA && -z "$(ls -A "$DATA" 2>/dev/null || true)" ]]; then
    STATION=1
  fi
  if id "$USER_NAME" >/dev/null 2>&1; then
    USER_ID="$(id -u "$USER_NAME")"
    USER_HOME="$(getent passwd "$USER_NAME" 2>/dev/null | cut -d: -f6 || true)"
    if (( USER_ID > 0 && USER_ID < 1000 )) && [[ ${USER_HOME%/} == "$DATA" ]]; then ACCOUNT=1; fi
  fi
  if [[ $ACCOUNT == 1 ]] && pgrep -u "$USER_NAME" >/dev/null 2>&1; then RUNNING=1; fi

  # Its services (or what is left of one: only the link that started it at boot): what waits for
  # the app to ask comes first, so that nothing starts while the rest is stopped. One a newer
  # Wrennie brought says whose it is.
  FOUND=()
  for name in wrennie-update.path wrennie-power.path wrennie-switch.path wrennie.service \
              wrennie-update.service wrennie-power.service wrennie-switch.service; do
    if [[ -e $UNITS/$name || -L $UNITS/$name ]] || compgen -G "$UNITS/*.wants/$name" >/dev/null; then
      FOUND+=("$name")
    fi
  done
  for path in "$UNITS"/wrennie-*.path "$UNITS"/wrennie-*.timer "$UNITS"/wrennie-*.service; do
    [[ -f $path ]] || continue
    name="$(basename "$path")"
    [[ " ${FOUND[*]-} " == *" $name "* ]] && continue
    if grep -q '^Description=Wrennie: ' "$path"; then FOUND+=("$name"); fi
  done
  DROPINS=()  # what was added to its services (answering on port 80 too, having taken over)
  for name in wrennie.service "${FOUND[@]}"; do
    if [[ -d $UNITS/$name.d && " ${DROPINS[*]-} " != *" $UNITS/$name.d "* ]]; then DROPINS+=("$UNITS/$name.d"); fi
  done

  # Whether Wrennie has taken over from BirdNET-Pi ("over"), or began to and didn't finish ("part"):
  # BirdNET-Pi's services are then stopped and kept from starting, and its scheduled jobs paused.
  TAKEN=""
  if [[ -f $SWITCH/state.json ]]; then
    TAKEN=part
    if grep -Eq '"switched": *true' "$SWITCH/state.json"; then TAKEN=over; fi
  elif grep -q '^#wrennie-paused ' "$CRONTAB" 2>/dev/null; then
    TAKEN=part
  fi

  # WORK: there is something to do besides deciding about the station's data.
  WORK=0
  if [[ -n $TAKEN || ${#FOUND[@]} -gt 0 || ${#DROPINS[@]} -gt 0 || $PROGRAMS == 1 || $RUNNING == 1 || -e $SWITCH ]]; then
    WORK=1
  fi
  if [[ $ACCOUNT == 1 && ! -e $DATA ]]; then WORK=1; fi  # (its user, with nothing left to own)
  if [[ $WORK == 0 && $STATION == 0 ]]; then
    say "Wrennie isn't on this computer"
    note "There is nothing to remove."
    if [[ -e $ROOT ]]; then note "($ROOT is there, but has no releases of Wrennie in it: it was left alone.)"; fi
    if [[ -e $DATA ]]; then note "($DATA is there, but isn't a station's data: it was left alone.)"; fi
    exit 0
  fi

  # -- the plan --------------------------------------------------------------------------------------

  HOLDS="its history, recordings, settings and accounts"
  LATER="sudo rm -r $DATA"
  if [[ $ACCOUNT == 1 ]]; then LATER="$LATER && sudo userdel $USER_NAME"; fi
  OWNER=""
  if [[ $ACCOUNT == 1 ]]; then OWNER=" and the \"$USER_NAME\" user that owns it"; fi
  ROOT_MB=0 DATA_MB=0
  if [[ $PROGRAMS == 1 ]]; then ROOT_MB="$(size "$ROOT")"; fi
  if [[ $STATION == 1 ]]; then DATA_MB="$(size "$DATA")"; fi

  say "Here's what will happen"
  if [[ $TAKEN == over ]]; then
    note "Go back to BirdNET-Pi first: Wrennie has taken over from it, so BirdNET-Pi's services are stopped"
    note "  and its scheduled jobs paused. They are set going again as they were. If that doesn't work,"
    note "  nothing of Wrennie is removed"
  elif [[ $TAKEN == part ]]; then
    note "Go back to BirdNET-Pi first: Wrennie began taking over from it and didn't finish, so some of"
    note "  BirdNET-Pi's services may be stopped and its scheduled jobs paused. They are set going again as"
    note "  they were. If that doesn't work, nothing of Wrennie is removed"
  fi
  if [[ ${#FOUND[@]} -gt 0 ]]; then
    note "Stop Wrennie (port $PORT), and take its services out of systemd: ${FOUND[*]}"
  elif [[ $RUNNING == 1 ]]; then
    note "Stop Wrennie (it runs as the \"$USER_NAME\" user, though not as a service)"
  fi
  if [[ $PROGRAMS == 1 ]]; then
    note "Remove its programs ($ROOT, $ROOT_MB MB)"
  elif [[ -e $ROOT ]]; then
    note "Leave $ROOT alone: there are no releases of Wrennie in it"
  elif [[ $WORK == 0 ]]; then
    note "Wrennie's services and programs are already gone from this computer"
  fi
  if [[ -z $TAKEN && -e $SWITCH ]]; then
    note "Remove root's note of when Wrennie stood in for BirdNET-Pi ($SWITCH): BirdNET-Pi is back since"
  fi
  if [[ $STATION == 1 && $DELETE_DATA == 1 ]]; then
    note "Delete the station's data ($DATA, $DATA_MB MB: $HOLDS)$OWNER."
    note "  This can't be undone"
  elif [[ $STATION == 1 && $YES == 1 ]]; then
    note "Keep the station's data ($DATA, $DATA_MB MB: $HOLDS)$OWNER"
  elif [[ $STATION == 1 ]]; then
    note "Keep the station's data ($DATA, $DATA_MB MB: $HOLDS)$OWNER,"
    note "  unless you say to delete it (asked next)"
  elif [[ -e $DATA ]]; then
    note "Leave $DATA alone: it isn't a station's data (there are no settings or database in it)"
  elif [[ $ACCOUNT == 1 ]]; then
    note "Remove the \"$USER_NAME\" user (nothing is left for it to own)"
  fi
  if [[ -n $TAKEN ]]; then
    note "Apart from going back to it, nothing of BirdNET-Pi's is touched"
  elif [[ -e $BNP_CONF ]]; then
    note "Leave BirdNET-Pi exactly as it is: nothing of its files, services or scheduled jobs is touched"
  fi
  if [[ $WORK == 1 || $DELETE_DATA == 1 ]]; then
    ask "Go ahead?" || fail "nothing was changed"
  fi
  if [[ $STATION == 1 && $DELETE_DATA == 0 && $YES == 0 ]]; then
    ALSO="Also delete"
    if [[ $WORK == 0 ]]; then ALSO="Delete"; fi
    if ask "$ALSO the station's data in $DATA ($HOLDS)? It can't be undone."; then DELETE_DATA=1; fi
  fi
  if [[ $DELETE_DATA == 0 && $PROGRAMS == 1 && -e $DATA && ( $DATA == "$ROOT" || $DATA == "$ROOT"/* ) ]]; then
    fail "nothing was changed: the station's data ($DATA) is inside the programs' folder ($ROOT), which is removed whole. Move it out first, or delete it too (--delete-data)."
  fi
  if [[ $WORK == 0 && $DELETE_DATA == 0 ]]; then
    say "Nothing was changed"
    note "The station's data is still in $DATA. To delete it: $LATER"
    exit 0
  fi

  # -- doing it ----------------------------------------------------------------------------------------

  if [[ -n $TAKEN ]]; then
    say "Going back to BirdNET-Pi"
    PYTHON="$ROOT/current/venv/bin/python"
    "$PYTHON" -c 'import wrennie.switch' >/dev/null 2>&1 \
      || fail "nothing was removed: Wrennie's programs aren't all there to go back to BirdNET-Pi with ($PYTHON is missing, or doesn't run). Install Wrennie again, then run this again."
    "$PYTHON" -m wrennie.switch back --data "$DATA" --user "$USER_NAME" 2>&1 | sed 's/^/  /' \
      || fail "nothing was removed: going back to BirdNET-Pi didn't work. Try it by itself: sudo $PYTHON -m wrennie.switch back"
    if [[ -e $SWITCH/state.json ]] || grep -q '^#wrennie-paused ' "$CRONTAB" 2>/dev/null; then
      fail "nothing was removed: going back to BirdNET-Pi didn't finish. Try it by itself: sudo $PYTHON -m wrennie.switch back"
    fi
  fi

  REMOVED=() KEPT=() STUCK=()
  SYSTEMD=0
  if command -v systemctl >/dev/null 2>&1 && [[ -d /run/systemd/system ]]; then SYSTEMD=1; fi
  if [[ ${#FOUND[@]} -gt 0 || ${#DROPINS[@]} -gt 0 || $RUNNING == 1 ]]; then
    say "Stopping Wrennie"
    for name in "${FOUND[@]}"; do
      if [[ $SYSTEMD == 1 ]]; then
        systemctl stop "$name" >/dev/null 2>&1 || true
        systemctl disable "$name" >/dev/null 2>&1 || true
      fi
      rm -f -- "$UNITS/$name" "$UNITS"/*.wants/"$name" || true  # (and what "enable" linked to it)
      if [[ -e $UNITS/$name ]]; then STUCK+=("$UNITS/$name"); fi
    done
    for path in "${DROPINS[@]}"; do
      rm -rf -- "$path" || true
      if [[ -e $path ]]; then STUCK+=("$path"); fi
    done
    if [[ $SYSTEMD == 1 ]]; then
      systemctl daemon-reload >/dev/null 2>&1 || true
      if [[ ${#FOUND[@]} -gt 0 ]]; then systemctl reset-failed "${FOUND[@]}" >/dev/null 2>&1 || true; fi
    fi
    if [[ ${#FOUND[@]} -gt 0 ]]; then REMOVED+=("its services (${FOUND[*]})"); fi
  fi
  # Anything of it still running (a Wrennie started by hand, as its own user): asked to stop, then stopped.
  if [[ $ACCOUNT == 1 ]] && pgrep -u "$USER_NAME" >/dev/null 2>&1; then
    pkill -TERM -u "$USER_NAME" >/dev/null 2>&1 || true
    for _ in $(seq 20); do
      pgrep -u "$USER_NAME" >/dev/null 2>&1 || break
      sleep 0.5
    done
    if pgrep -u "$USER_NAME" >/dev/null 2>&1; then pkill -KILL -u "$USER_NAME" >/dev/null 2>&1 || true; fi
  fi

  # What the installer added from Debian's packages stays (other programs may use it), and is said.
  PACKAGES=""
  if [[ $PROGRAMS == 1 && -f $ROOT/apt-installed ]]; then
    PACKAGES="$(sort -u "$ROOT/apt-installed" 2>/dev/null | tr '\n' ' ' || true)"
    PACKAGES="${PACKAGES% }"
  fi
  if [[ $PROGRAMS == 1 ]]; then
    say "Removing Wrennie"
    rm -rf -- "$ROOT" || true
    if [[ -e $ROOT ]]; then STUCK+=("$ROOT"); else REMOVED+=("its programs ($ROOT, $ROOT_MB MB)"); fi
    # (The short name the installer gave its commands goes with them, if it is still this one's.)
    if grep -qs -- "$ROOT/current/venv/bin/wrennie" /usr/local/bin/wrennie; then
      rm -f -- /usr/local/bin/wrennie || true
    fi
  fi
  if [[ $STATION == 1 && $DELETE_DATA == 1 && -L $DATA ]]; then
    # (Moved to another disk, with a link left in its place. What else is kept there isn't known here.)
    REALLY="$(readlink -f "$DATA")"
    STUCK+=("the station's data: $DATA is only a link to $REALLY, where it really is. To delete it: ${LATER/"$DATA"/"$DATA $REALLY"}")
  elif [[ $STATION == 1 && $DELETE_DATA == 1 ]]; then
    rm -rf -- "$DATA" || true
    if [[ -e $DATA ]]; then STUCK+=("$DATA"); else REMOVED+=("the station's data ($DATA, $DATA_MB MB)"); fi
  elif [[ $STATION == 1 ]]; then
    KEPT+=("the station's data in $DATA ($DATA_MB MB)$OWNER. To delete it later: $LATER")
  elif [[ -e $DATA ]]; then
    KEPT+=("$DATA, which isn't a station's data")
  fi
  # Its user goes with the data it owned (or when there is none left to own).
  if [[ $ACCOUNT == 1 && ! -e $DATA ]]; then
    userdel "$USER_NAME" >/dev/null 2>&1 || true
    if getent group "$USER_NAME" >/dev/null 2>&1; then groupdel "$USER_NAME" >/dev/null 2>&1 || true; fi
    if id "$USER_NAME" >/dev/null 2>&1; then STUCK+=("the \"$USER_NAME\" user"); else REMOVED+=("the \"$USER_NAME\" user"); fi
  fi
  # Root's note of having taken over: gone only now that BirdNET-Pi is back (or was never left).
  if [[ -e $SWITCH ]]; then
    rm -rf -- "$SWITCH" || true
    if [[ -e $SWITCH ]]; then STUCK+=("$SWITCH"); fi
  fi

  # -- what was done -----------------------------------------------------------------------------------

  if [[ ${#STUCK[@]} -gt 0 ]]; then
    say "Wrennie is only partly removed"
  elif [[ $STATION == 1 && $DELETE_DATA == 0 ]]; then
    say "Wrennie is removed, and the station's data kept"
  else
    say "Wrennie is removed"
  fi
  for what in "${REMOVED[@]}"; do note "Removed: $what"; done
  for what in "${KEPT[@]}"; do note "Kept: $what"; done
  for what in "${STUCK[@]}"; do note "Couldn't be removed: $what"; done
  if [[ -n $PACKAGES ]]; then
    note "Left in place: what the installer added from Debian's packages ($PACKAGES), which other"
    note "  programs may use."
  fi
  if [[ -n $TAKEN ]]; then
    note "BirdNET-Pi runs again as it did before Wrennie took over. Nothing else of it was touched."
  elif [[ -e $BNP_CONF ]]; then
    note "BirdNET-Pi was left exactly as it was."
  fi
  if [[ ${#STUCK[@]} -gt 0 ]]; then exit 1; fi
  exit 0
}

main "$@"; exit
