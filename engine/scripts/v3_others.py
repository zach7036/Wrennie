"""List BirdNET+ V3.0's classes that are not birds, for ``wrennie/models/birdnet3_others.txt``.

The app tells a bird from a frog, a dog or a chainsaw by this list, on a station that has not
fetched the model yet as well as on one that has. Run it again when the model's labels change:

    python scripts/v3_others.py <folder holding BirdNET+_V3.0_Global_12K_Labels.csv>
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

HEAD = (
    "# The classes of BirdNET+ V3.0 (Global 12K) that are not birds: insects, frogs, mammals, fish,\n"
    "# reptiles and sounds that are not animals. One per line, as the model names them. From the\n"
    "# labels published with the model (Apache 2.0; see NOTICE). Made by engine/scripts/v3_others.py.\n"
)


def main(folder: str) -> int:
    with open(Path(folder) / "BirdNET+_V3.0_Global_12K_Labels.csv", encoding="utf-8-sig", newline="") as fh:
        others = sorted(row["scientific_name"] for row in csv.DictReader(fh) if row["taxon_group"] != "Aves")
    out = Path(__file__).resolve().parents[1] / "src" / "wrennie" / "models" / "birdnet3_others.txt"
    out.write_text(HEAD + "\n".join(others) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(others)} classes that are not birds, in {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
