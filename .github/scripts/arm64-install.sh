#!/usr/bin/env bash
# Run inside 64-bit Debian on ARM (the Raspberry Pi's architecture, emulated by the upgrade
# workflow; Bookworm, and Trixie with its Python 3.13): install a release the way a station owner
# would, check that BirdNET's runtime loads, and start Wrennie. The repository is mounted read-only
# at /src.
set -euo pipefail
bundle="$1"
echo "machine: $(uname -m), $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release)"

apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 >/dev/null  # Raspberry Pi OS has it
bash /src/deploy/install.sh --bundle "$bundle" --yes --no-systemd --no-import --no-model

/opt/wrennie/current/venv/bin/python - <<'PY'
import platform

import numpy  # noqa: F401
import soundfile  # noqa: F401
from ai_edge_litert.interpreter import Interpreter  # noqa: F401  (BirdNET's runtime)

print("BirdNET's runtime loads on", platform.machine())
PY

cd /
runuser -u wrennie -- /opt/wrennie/current/venv/bin/wrennie up --data /var/lib/wrennie \
  --web /opt/wrennie/current/web --port 8390 > /tmp/wrennie.log 2>&1 &
for _ in $(seq 300); do  # emulation is slow: allow ten minutes
  curl -fs -m 5 http://127.0.0.1:8390/api/v2/health > /tmp/health.json 2>/dev/null && break
  sleep 2
done
if ! python3 - <<'PY'
import json

health = json.load(open("/tmp/health.json"))
print(health)
assert health["setup_needed"] is True, health  # a new station waits to be claimed
assert health["status"] in ("waiting", "idle", "ok"), health  # up, even before BirdNET is here
PY
then
  cat /tmp/wrennie.log
  exit 1
fi
# (Fetched whole, then looked through: a search that stops at the first match would hang up on
# curl while it is still sending, and that would count as a failure.)
curl -fs -m 60 http://127.0.0.1:8390/ > /tmp/front.html
grep -q '<title>' /tmp/front.html
echo "Wrennie answers on 64-bit ARM"
