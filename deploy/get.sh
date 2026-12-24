#!/usr/bin/env bash
# Install Wrennie on a Raspberry Pi (or any 64-bit Debian-based computer), with one line:
#
#   curl -fsSL https://zach7036.github.io/wrennie/get.sh | sudo bash
#
# It downloads Wrennie's newest release and its installer from GitHub, checks that both carry
# Wrennie's signature, and runs the installer, which shows what it will do and asks before doing it.
# Until then nothing on the computer is changed (but openssh-client, which checks the signature, is
# installed if it isn't there). On a computer with BirdNET-Pi, the installer moves the station over.
#
# What the installer takes can follow (see deploy/README.md), like:
#
#   curl -fsSL https://zach7036.github.io/wrennie/get.sh | sudo bash -s -- --beside
set -euo pipefail

# (Everything is in here, and the last line runs it: a download cut short does nothing.)
main() {
  local releases="https://api.github.com/repos/zach7036/Wrennie/releases?per_page=100"
  local found version base name need=() apt=()

  stop() { printf '\n\033[31mStopped:\033[0m %s\n' "$*" >&2; exit 1; }
  # https only, wherever GitHub sends it on to.
  fetch() {
    curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --max-redirs 5 \
      --retry 3 --connect-timeout 15 --max-time "$1" --user-agent "Wrennie installer" --output "$3" "$2"
  }

  [[ $EUID -eq 0 ]] || stop "run it with sudo: the installer creates a user, folders and a service. The line ends in: | sudo bash"
  case "$(uname -m)" in
    aarch64|arm64|x86_64) ;;
    *) stop "Wrennie needs a 64-bit system (on a Raspberry Pi: Raspberry Pi OS 64-bit). This is $(uname -m). Nothing was changed." ;;
  esac
  command -v python3 >/dev/null || stop "Python 3 isn't installed (Wrennie needs 3.11 or newer). Nothing was changed."
  command -v curl >/dev/null || need+=(curl)
  command -v ssh-keygen >/dev/null || need+=(openssh-client)
  if (( ${#need[@]} )); then
    apt=(-qq -o Acquire::Retries=3 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 -o DPkg::Lock::Timeout=300)
    { apt-get "${apt[@]}" update && DEBIAN_FRONTEND=noninteractive apt-get "${apt[@]}" install -y "${need[@]}"; } </dev/null >/dev/null \
      || stop "${need[*]} couldn't be installed. Try: sudo apt install ${need[*]}"
  fi

  WORK="$(mktemp -d)"  # (root's alone)
  trap 'rm -rf -- "$WORK"' EXIT

  printf '\n\033[1mLooking for the newest Wrennie\033[0m\n'
  fetch 60 "$releases" "$WORK/releases.json" \
    || stop "GitHub, where Wrennie is downloaded from, couldn't be reached. Check that this computer is online, then try again. Nothing was changed."
  # Wrennie's own newest release, out for everyone: not a draft or a trial, tagged with a version
  # number, and carrying that version's bundle.
  found="$(python3 - "$WORK/releases.json" <<'PY'
import json
import re
import sys

try:
    releases = json.load(open(sys.argv[1], encoding="utf-8"))
except (OSError, ValueError):
    releases = []
best = None
for release in releases if isinstance(releases, list) else []:
    try:
        if release["draft"] is not False or release["prerelease"] is not False:
            continue
        tag = re.fullmatch(r"v([0-9]{1,5})[.]([0-9]{1,5})[.]([0-9]{1,5})", release["tag_name"])
        assets = {a["name"]: a["browser_download_url"] for a in release["assets"]}
    except (KeyError, TypeError):
        continue
    version = tag and tag[0][1:]
    if not version or f"wrennie-{version}.tar.gz" not in assets:
        continue
    number = tuple(int(n) for n in tag.groups())
    if best is None or number > best[0]:
        best = (number, version, assets[f"wrennie-{version}.tar.gz"].rpartition("/")[0])
if best:
    print(best[1], best[2])
PY
)"
  [[ -n $found ]] || stop "No release of Wrennie was found on GitHub just now. Nothing was changed."
  read -r version base <<<"$found"

  printf '  Wrennie %s: downloading it, and checking its signature\n' "$version"
  # The key Wrennie's releases are signed with (the public half: deploy/allowed_signers).
  cat > "$WORK/allowed_signers" <<'KEY'
wrennie-release namespaces="wrennie-release" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIL3PjQNvCCTCeWNMqgAGf/JYtQ4ZtwMMhK5p6ftwosE5
KEY
  for name in install.sh "wrennie-$version.tar.gz"; do
    fetch 900 "$base/$name" "$WORK/$name" && fetch 60 "$base/$name.sig" "$WORK/$name.sig" \
      || stop "Wrennie $version couldn't be downloaded just now. Try again in a few minutes. Nothing was changed."
    ssh-keygen -Y verify -f "$WORK/allowed_signers" -I wrennie-release -n wrennie-release -s "$WORK/$name.sig" \
      < "$WORK/$name" >/dev/null 2>&1 \
      || stop "what was downloaded doesn't carry Wrennie's signature, so nothing of it was run. Try again; if it says so again, please report it."
  done

  # (Its questions are asked at the terminal; what is left of this script on the pipe isn't an answer.)
  bash "$WORK/install.sh" --bundle "$WORK/wrennie-$version.tar.gz" "$@" </dev/null
}

main "$@"
