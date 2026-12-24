#!/usr/bin/env bash
# What the golden test needs: BirdNET+ V3.0 as a station has it (both builds, its labels and the
# location model, from its makers' own releases, each checked by its hash as models/install.py lists
# them), and BirdNET-Pi's reference recording at a fixed commit. For testing only: none of it is
# ever committed to this repository. Run in engine/, with `uv` there. usage: fetch_test_assets.sh [folder]
set -euo pipefail

DEST="${1:-.assets}"
WAV="Pica pica_30s.wav"
PIN=3786dfd4c4d799b5cfb16429b31caea13380afaa

mkdir -p "${DEST}/model"
uv run python - "${DEST}/model" <<'PY'
import sys
from pathlib import Path

from wrennie.models import install

files = [*install.V3_AUDIO.values(), install.V3_LABELS, *install.GEO, *install.V3_TERMS]
for path, how in install.install(Path(sys.argv[1]), files).items():
    print(f"{how}: {path}")
PY

if [[ ! -s "${DEST}/${WAV}" ]]; then
  curl -fsSL --retry 3 --retry-delay 2 -o "${DEST}/${WAV}" \
    "https://raw.githubusercontent.com/Nachtzuster/BirdNET-Pi/${PIN}/tests/testdata/Pica%20pica_30s.wav"
fi
cd "${DEST}"
sha256sum -c - <<SUMS
16fe884024306f3032dbcb61680814f804bfd718d427df20534ec2ba9a710098  ${WAV}
SUMS
