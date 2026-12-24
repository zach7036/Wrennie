"""Write ``wrennie/models/birdnet3_names.json``: how the names BirdNET-Pi knew birds by line up with
BirdNET+ V3.0's, and the English names North Americans know them by.

BirdNET-Pi's models (the first global one and v2.4) name birds as the eBird/Clements checklist of
their day did. V3.0 follows a newer taxonomy: a few hundred birds have a new scientific name (the
Cooper's Hawk is Astur cooperii now, not Accipiter cooperii), a few are counted as one with another
(the Hoary Redpoll is a Redpoll), and its English names are the international ones ("Grey Catbird",
"Common Starling", "Sand Martin"). So that a station's history stays one history, this works out:

- ``renamed``: an old scientific name -> V3.0's, for every old name V3.0 doesn't use. By the
  aliases in BirdNET's own taxonomy where it lists the old name; otherwise by the same English
  name, where exactly one of V3.0's birds has it.
- ``gone``: the old names with no bird in V3.0 (they stay as they were recorded).
- ``english``: V3.0's scientific name -> the English name the taxonomy gives as the alternative,
  which is the one the eBird checklist (and BirdNET-Pi) uses, where it differs from V3.0's own.
- ``split``: a name v2.4 had for what V3.0 knows as several birds -> the others it became (``SPLIT``).

It is made from BirdNET+ Taxonomy v0.5-Nov2026 (https://birdnet.cornell.edu/taxonomy), which is
licensed CC BY-SA 4.0, and so the file it writes is under CC BY-SA 4.0 too (see NOTICE).

    python scripts/v3_names.py <folder with V3.0's labels and the taxonomy zip> <a BirdNET-Pi model folder>
"""

from __future__ import annotations

import csv
import io
import json
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

from v1_names import NOT_IN_V24, RENAMED  # (beside this script)

LABELS = "BirdNET+_V3.0_Global_12K_Labels.csv"
TAXONOMY = "BirdNET+_Taxonomy_v0.5-Nov2026"
OUT = Path(__file__).resolve().parents[1] / "src" / "wrennie" / "models" / "birdnet3_names.json"
# BirdNET 2.4's sounds that aren't birds, which V3.0 names otherwise.
SOUNDS = {
    "Dog": "Canis familiaris",
    "Power tools": "Power tool",
    "Human vocal": "Homo sapiens",
    "Human non-vocal": "Homo sapiens",
    "Human whistle": "Homo sapiens",
}


# Birds v2.4 knew as one that V3.0 knows as several: v2.4's name -> the others it became, beside the
# one V3.0 gives its name (or ``renamed``) to. The old name went to whichever was described first,
# so a North American "Yellow Warbler" (Setophaga petechia) would otherwise read as the Mangrove
# Yellow Warbler of the tropics. Which of them a station's bird is, is told by which lives there
# (``wrennie.likely``). Put together by hand from the two lists of classes.
SPLIT = {
    "Accipiter gentilis": ["Astur atricapillus"],
    "Anthus novaeseelandiae": ["Anthus australis"],
    "Anthus rubescens": ["Anthus japonicus"],
    "Ardea intermedia": ["Ardea plumifera"],
    "Atimastillas flavicollis": ["Atimastillas flavigula"],
    "Bubulcus ibis": ["Ardea coromanda"],
    "Cacomantis variolosus": [
        "Cacomantis addendus",
        "Cacomantis aeruginosus",
        "Cacomantis sepulcralis",
        "Cacomantis virescens",
    ],
    "Calonectris diomedea": ["Calonectris borealis"],
    "Caloramphus fuliginosus": ["Caloramphus hayii"],
    "Campylorhynchus rufinucha": ["Campylorhynchus capistratus", "Campylorhynchus humilis"],
    "Cecropis daurica": ["Cecropis melanocrissus", "Cecropis rufula"],
    "Charadrius mongolus": ["Anarhynchus atrifrons"],
    "Chlorophonia musica": ["Chlorophonia flavifrons"],
    "Chloropsis cochinchinensis": ["Chloropsis moluccensis"],
    "Cinnyris jugularis": [
        "Cinnyris clementiae",
        "Cinnyris frenatus",
        "Cinnyris infrenatus",
        "Cinnyris ornatus",
    ],
    "Contopus cinereus": ["Contopus bogotensis"],
    "Corvus palmarum": ["Corvus minutus"],
    "Cyphorhinus thoracicus": ["Cyphorhinus dichrous"],
    "Deconychura longicauda": ["Deconychura pallida", "Deconychura typica"],
    "Formicivora grisea": ["Formicivora intermedia"],
    "Guttera pucherani": ["Guttera edouardi", "Guttera verreauxi"],
    "Gygis alba": ["Gygis candida"],
    "Hirundo tahitica": ["Hirundo javanica"],
    "Larus argentatus": ["Larus mongolicus", "Larus smithsonianus", "Larus vegae"],
    "Lophoceros fasciatus": ["Lophoceros semifasciatus"],
    "Lophorina superba": ["Lophorina latipennis"],
    "Lycocorax pyrrhopterus": ["Lycocorax obiensis"],
    "Meiglyptes tristis": ["Meiglyptes grammithorax"],
    "Merops orientalis": ["Merops cyanophrys", "Merops viridissimus"],
    "Niltava vivida": ["Niltava oatesi"],
    "Numenius phaeopus": ["Numenius hudsonicus"],
    "Onychorhynchus coronatus": ["Onychorhynchus swainsoni"],
    "Oriolus cruentus": ["Oriolus consanguineus"],
    "Pachycephala vitiensis": ["Pachycephala graeffii"],
    "Pellorneum capistratum": ["Pellorneum capistratoides", "Pellorneum nigrocapitatum"],
    "Phylloscopus sarasinorum": ["Phylloscopus nesophilus"],
    "Piaya cayana": ["Piaya mexicana"],
    "Pitta sordida": ["Pitta abbotti", "Pitta novaeguineae", "Pitta rosenbergii"],
    "Platysmurus leucopterus": ["Platysmurus aterrimus"],
    "Pogoniulus pusillus": ["Pogoniulus uropygialis"],
    "Psilopogon duvaucelii": ["Psilopogon cyanotis"],
    "Ptyonoprogne fuligula": ["Ptyonoprogne obsoleta"],
    "Rhipidura rufifrons": [
        "Rhipidura phoenicura",
        "Rhipidura rufidorsa",
        "Rhipidura rufofronta",
        "Rhipidura versicolor",
    ],
    "Rhipidura verreauxi": ["Rhipidura layardi", "Rhipidura spilodera"],
    "Rhynchocyclus olivaceus": ["Rhynchocyclus aequinoctialis"],
    "Setophaga petechia": ["Setophaga aestiva"],
    "Stiphrornis erythrothorax": ["Stiphrornis mabirae"],
    "Sula leucogaster": ["Sula brewsteri"],
    "Tricholaema leucomelas": ["Tricholaema frontata"],
    "Troglodytes aedon": ["Troglodytes musculus"],
    "Trogon rufus": ["Trogon chrysochloros", "Trogon cupreicauda", "Trogon tenellus"],
    "Turdus plumbeus": ["Turdus ardosiaceus"],
    "Tyto alba": ["Tyto furcata", "Tyto javanica"],
    "Vireo gilvus": ["Vireo swainsoni"],
    "Xenops minutus": ["Xenops genibarbis", "Xenops mexicanus"],
}


def main(v3_dir: str, old_dir: str) -> int:
    v3, old = Path(v3_dir), Path(old_dir)
    with open(v3 / LABELS, encoding="utf-8-sig", newline="") as fh:
        classes = list(csv.DictReader(fh))
    by_name = {c["scientific_name"]: c for c in classes}
    by_id = {c["birdnet_id"]: c for c in classes}
    by_english: dict[str, list[dict]] = defaultdict(list)
    for c in classes:
        by_english[c["common_name"].casefold()].append(c)
    with zipfile.ZipFile(v3 / f"{TAXONOMY}.zip") as z, z.open(f"{TAXONOMY}.csv") as fh:
        taxonomy = list(csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8-sig", newline="")))
    alias: dict[str, set[str]] = defaultdict(set)
    english: dict[str, str] = {}
    for row in taxonomy:
        cls = by_id.get(row["birdnet_id"])
        if cls is None:
            continue
        for name in filter(None, (a.strip() for a in row["scientific_name_aliases"].split("|"))):
            alias[name].add(cls["scientific_name"])
        other = row["common_name_alt"].strip()
        if other and other != cls["common_name"] and cls["taxon_group"] == "Aves":
            english[cls["scientific_name"]] = other

    labels = (old / "BirdNET_GLOBAL_6K_V2.4_Model_FP16_Labels.txt").read_text(encoding="utf-8")
    v24 = [line.strip().split("_", 1)[0] for line in labels.splitlines() if line.strip()]
    old_english = json.loads((old / "l18n" / "labels_en.json").read_text(encoding="utf-8"))

    def now(name: str) -> str | None:
        """V3.0's name for a bird v2.4 knew as ``name``; None when it has none."""
        if name in by_name:
            return name
        if name in SOUNDS:
            return SOUNDS[name]
        if len(alias.get(name, ())) == 1:
            return next(iter(alias[name]))
        same = by_english.get(old_english.get(name, "").casefold(), [])
        return same[0]["scientific_name"] if len(same) == 1 else None

    renamed: dict[str, str] = {}
    gone: set[str] = set()
    for name in v24:
        new = now(name)
        if new is None:
            gone.add(name)
        elif new != name:
            renamed[name] = new
    # The first model's own names: by way of the 2.4 name BirdNET-Pi's birds were moved to, or by
    # the taxonomy's aliases.
    for name in [*RENAMED, *sorted(NOT_IN_V24)]:
        if name in renamed or name in by_name:
            continue
        new = now(RENAMED[name]) if name in RENAMED else None
        if new is None and len(alias.get(name, ())) == 1:
            new = next(iter(alias[name]))
        if new is None:
            gone.add(name)
        else:
            renamed[name] = new
            gone.discard(name)
    gone -= set(renamed)
    for old_name, others in SPLIT.items():
        if old_name not in v24 or not set(others) <= by_name.keys():
            raise SystemExit(f"{old_name}: not a bird of v2.4's, or not one of V3.0's among {others}")

    out = {
        "about": (
            "How the names BirdNET-Pi knew birds by line up with BirdNET+ V3.0's, and the English "
            "names the eBird checklist uses where V3.0's differ. Adapted from BirdNET+ Taxonomy "
            "v0.5-Nov2026, https://birdnet.cornell.edu/taxonomy, CC BY-SA 4.0; this file is "
            "licensed CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/). Made by "
            "engine/scripts/v3_names.py."
        ),
        "renamed": dict(sorted(renamed.items())),
        "gone": sorted(gone),
        "split": {old: sorted(others) for old, others in sorted(SPLIT.items())},
        "english": dict(sorted(english.items())),
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    lumped = len(renamed) - len(set(renamed.values()))
    print(
        f"{len(renamed)} old names renamed ({lumped} of them onto a bird another old name also "
        f"became), {len(gone)} with no bird in V3.0, {len(english)} English names; in {OUT}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
