"""What the app a station came from is called (wrennie/oldapp.py): told from its own folder, and
set in whatever Wrennie says of it. BirdNET is the model; "BirdNET-Pi Enhanced" is the app."""

from __future__ import annotations

from wrennie.oldapp import ENHANCED, PLAIN, name_of, named_all


def test_enhanced_is_known_by_its_folder(tmp_path):
    home = tmp_path / "BirdNET-Pi"
    assert name_of(None) == PLAIN and name_of(home) == PLAIN  # (nothing there says nothing)
    (home / "scripts").mkdir(parents=True)
    (home / "scripts" / "birds.db").write_bytes(b"")
    assert name_of(home) == PLAIN
    # The page only Enhanced has, for checking for a release.
    page = home / "scripts" / "release_updates.php"
    page.write_text("<?php\n")
    assert name_of(home) == ENHANCED
    page.unlink()
    # Or where it was fetched from, however the address is spelled.
    (home / ".git").mkdir()
    fetched = home / ".git" / "config"
    fetched.write_text('[remote "origin"]\n\turl = https://github.com/Nachtzuster/BirdNET-Pi.git\n')
    assert name_of(home) == PLAIN
    fetched.write_text('[remote "origin"]\n\turl = git@github.com:zach7036/birdnet-pi-enhanced-version\n')
    assert name_of(home) == ENHANCED
    # Only the start of a file is read, and a folder in a file's place says nothing.
    fetched.write_bytes(b"#" * (64 * 1024) + b"BirdNET-Pi-Enhanced-Version")
    assert name_of(home) == PLAIN
    fetched.unlink()
    fetched.mkdir()
    assert name_of(home) == PLAIN


def test_an_answer_says_the_name_all_through():
    answer = {
        "ok": True,
        "message": "Wrennie has taken over from BirdNET-Pi.",
        "steps": ["BirdNET-Pi stopped recording.", "Its folder is /home/pi/BirdNET-Pi/scripts."],
        "report": {"notes": ("Birds that BirdNET-Pi counted also count here: 12 birds",), "detections": 1200},
        "at_utc_ms": None,
    }
    assert named_all(answer, PLAIN) is answer
    assert named_all(answer, ENHANCED) == {
        "ok": True,
        "message": "Wrennie has taken over from BirdNET-Pi Enhanced.",
        "steps": ["BirdNET-Pi Enhanced stopped recording.", "Its folder is /home/pi/BirdNET-Pi/scripts."],
        "report": {
            "notes": ["Birds that BirdNET-Pi Enhanced counted also count here: 12 birds"],
            "detections": 1200,
        },
        "at_utc_ms": None,
    }
    # Said twice, it is still said once.
    assert named_all(named_all(answer, ENHANCED), ENHANCED) == named_all(answer, ENHANCED)
