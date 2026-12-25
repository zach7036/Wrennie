"""deploy/install.sh on a disk BirdNET-Pi keeps nearly full, as far as it can be checked without
such a disk: that letting BirdNET-Pi delete recordings takes its own yes, asked before anything on
the computer is changed, and that the room BirdNET-Pi keeps is worked out as BirdNET-Pi itself
counts it. And that a station with BirdNET-Pi is moved to Wrennie in the one go, said before it is
asked. (CI installs for real on such a disk, and moves a station: .github/scripts/beside-birdnet-pi.sh.)"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
INSTALLER = (DEPLOY / "install.sh").read_text(encoding="utf-8")
DOING = INSTALLER.index("# -- doing it")


def test_the_stations_commands_have_a_short_name():
    # Someone who forgot their password is told, on the sign-in page, to type "sudo wrennie user
    # passwd NAME" on the station. The installer makes that name, after the question, and it runs
    # as the station's user on the station's data (as root, what it wrote would be root's, and the
    # station couldn't open it). The remover takes it away with the programs.
    made = INSTALLER.index("COMMAND=/usr/local/bin/wrennie")
    assert made > DOING
    assert 'exec sudo -u "$USER_NAME" env WRENNIE_DATA="$DATA" "$WRENNIE" "\\$@"' in INSTALLER[made:]
    remover = (DEPLOY / "uninstall.sh").read_text(encoding="utf-8")
    assert "rm -f -- /usr/local/bin/wrennie" in remover
    page = DEPLOY.parent / "web" / "src" / "routes" / "login" / "forgot" / "+page.svelte"
    assert "sudo wrennie user passwd YOUR-NAME" in page.read_text(encoding="utf-8")


def test_sharing_a_disk_takes_its_own_yes():
    assert "--share-disk) SHARE_OK=1; shift ;;" in INSTALLER
    asked = INSTALLER.index("if [[ $USES == 1 && $SHARE_OK == 0 ]]; then")
    assert asked < DOING
    question = INSTALLER[asked:DOING]
    # A yes to the rest (--yes) isn't a yes to this: it stops, with a status of its own, and says how
    # to go ahead. A person is asked this very question.
    stops = question.index("if [[ $YES == 1 ]]; then")
    assert stops < question.index("exit 3") < question.index('ask "Go ahead, and let BirdNET-Pi delete')
    assert "run this again with --share-disk" in question
    # However it is declined; and the plain questions (moving the station, or not).
    assert question.count("nothing was changed") == 4
    # Set to stop recording when its disk is full, BirdNET-Pi is never pushed there, whatever is said.
    refused = INSTALLER.index("if [[ $SHARE == 1 && $FULL == keep ]]; then")
    assert refused < asked and "SHARE_OK" not in INSTALLER[refused : INSTALLER.index("fi\n", refused)]


def test_recordings_are_told_from_what_was_heard():
    """Wherever the installer speaks of BirdNET-Pi deleting recordings to make room, it says that
    only the sound goes: what BirdNET-Pi heard (its detections, their counts and charts) stays."""
    plan = INSTALLER[INSTALLER.index("# -- the plan") : DOING]
    # In the plan, where it says how much, in the question itself, and in the hint to run it again;
    # and where a station that moves is told BirdNET-Pi's tidying carries on.
    assert plan.count("Only the sound goes") == 4
    tidying = plan[plan.index("Leave one thing of BirdNET-Pi's running: the tidying") :]
    tidying = tidying[: tidying.index("\n  fi\n")]
    assert "Only the sound goes: every" in tidying
    assert "the recordings BirdNET-Pi protects are never deleted" in tidying
    assert "detection stays in BirdNET-Pi's history, with its counts and its charts" in plan
    assert (
        "(the sound only: its detections stay)?"
        in plan[plan.index('ask "Go ahead, and let BirdNET-Pi delete') :]
    )
    # And once it is done, where it says BirdNET-Pi is about to start deleting.
    assert "Only the sound goes" in INSTALLER[DOING:]
    # Someone coming from BirdNET-Pi is told the model is BirdNET still, in a newer version.
    assert (
        "Your birds are still named by BirdNET: V3.0 is the newer version of the model BirdNET-Pi uses."
        in plan
    )


def test_birdnet_is_downloaded_while_installing():
    """Someone who opens Wrennie for the first time finds BirdNET there: the installer says it will
    download it, does so once the station exists, and carries on if that doesn't work (the app
    offers it again). ``--no-model`` leaves it to the app."""
    assert "--no-model) MODEL=0; shift ;;" in INSTALLER
    plan = INSTALLER[INSTALLER.index("# -- the plan") : DOING]
    said = plan.index('note "Download BirdNET+ V3.0, the model that names the birds')
    assert plan.rindex("if [[ $MODEL == 1 ]]; then", 0, said) > plan.rindex("\nfi\n", 0, said)
    assert "Wrennie offers to" in plan[said:]  # (what --no-model says instead)
    # Beside a BirdNET-Pi: the model is BirdNET still, and BirdNET-Pi's own is left to it.
    assert "BirdNET-Pi keeps its own, older one, and goes on using it.)" in plan
    doing = INSTALLER[DOING:]
    checked = doing.index('"$WRENNIE" models check --data "$DATA" >/dev/null 2>&1 && MODEL_HERE=1')
    fetched = doing.index('if as_station "$WRENNIE" models install --data "$DATA"; then')
    # After the station is set up, only when it isn't here already, and as the station's own user (the
    # files are its own).
    assert doing.index('as_station "$WRENNIE" init') < checked < fetched
    assert "if [[ $MODEL_HERE == 0 && $MODEL == 1 ]]; then" in doing[checked:fetched]
    # A download that fails is said, and stops nothing.
    failed = doing[fetched : doing.index("\nfi\n", fetched)]
    assert "MODEL_HERE=1 MODEL_NEW=1" in failed and "BirdNET couldn't be downloaded just now" in failed
    assert "exit" not in failed and "fail " not in failed


def test_a_station_with_birdnet_pi_is_moved_in_the_one_go():
    """Installing Wrennie on a computer with BirdNET-Pi moves the station: nobody has to open
    Settings afterwards to switch over. It is said in the plan, before the question, with what
    happens if the microphone gives no sound, that going back stays possible, and how to keep
    BirdNET-Pi running instead (``--beside``). Wrennie takes over once it is installed, has
    BirdNET-Pi's history and answers; when it can't, that is said, with a status of its own."""
    assert "--beside) BESIDE_ONLY=1; shift ;;" in INSTALLER
    planning = INSTALLER.index("# -- the plan")
    decided = INSTALLER[INSTALLER.index('ALREADY=0 MOVE=0 STAYS=""') : planning]
    # A station that has moved already stays so; --beside is kept to; one that would have nothing to
    # listen to (cameras, whose passwords aren't brought over, or no microphone) is left beside.
    order = ["ALREADY=1", "STAYS=asked", "STAYS=cameras", "STAYS=microphone", "MOVE=1"]
    assert [decided.index(word) for word in order] == sorted(decided.index(word) for word in order)
    plan = INSTALLER[planning:DOING]
    said = plan[plan.index('note "Move this station from BirdNET-Pi to Wrennie') :]
    said = said[: said.index("elif [[ $ALREADY == 1 ]]; then")]
    for words in (
        "never removed",
        "The microphone is tried first",
        "BirdNET-Pi is started again as it",
        "Going back to BirdNET-Pi is in Wrennie's Settings",
        "--beside",
    ):
        assert words in said, words
    assert "can't take those over by itself" in plan and "no microphone was found" in plan
    assert 'ask "Go ahead, and move this station to Wrennie?" || fail "nothing was changed"' in plan
    # Its history comes with the move (no second question), with a running Wrennie stopped meanwhile.
    doing = INSTALLER[DOING:]
    history = doing.index("if [[ $MOVE == 1 ]] || ask \"Bring in BirdNET-Pi's history now?")
    took = doing.index('-m wrennie.switch over --pick --data "$DATA" --user "$USER_NAME"')
    assert (
        history
        < doing.index("systemctl stop wrennie.service", history)
        < doing.index('"${READER[@]}" "$WRENNIE" import-birdnetpi')
        < doing.index("systemctl restart wrennie.service")
        < took
    )
    # Taken over: the address is the one BirdNET-Pi's pages were at, and how to go back is said.
    after = doing[took:]
    # What BirdNET-Pi heard between its history being read and its last recording comes too, once
    # Wrennie answers; that it couldn't is said, and stops nothing (the station has moved by then).
    rest = after.index('"${READER[@]}" "$WRENNIE" import-birdnetpi --since-last')
    assert after.index('if ! answers "$PORT"; then') < rest < after.index('say "Wrennie is ready"')
    assert "if [[ $HISTORY_CAME == 1 ]]; then" in after[:rest] and "|| note " in after[rest : rest + 400]
    assert doing.index("HISTORY_CAME=0") < history < doing.index("HISTORY_CAME=1") < took
    assert "WHERE=\"$AT/, where BirdNET-Pi's pages were" in after
    assert "BirdNET-Pi is stopped, not removed" in after and 'note "  $BACK"' in after
    assert 'BACK="sudo $ROOT/current/venv/bin/python -m wrennie.switch back --data $DATA"' in doing
    # Not taken over: said, and the installer ends with a status of its own.
    assert "it hasn't taken over from BirdNET-Pi (why is said above)" in after
    assert doing.rstrip().endswith("if [[ $MOVE == 1 && $TOOK_OVER == 0 ]]; then exit 4; fi\nexit 0")
    # A station that has moved keeps as much of the disk free as it does, when installed again, and
    # its history isn't brought in a second time.
    assert '[[ -n $KEEP_GB && $ALREADY == 0 ]] && INIT+=(--keep-free-gb "$KEEP_GB")' in doing
    assert "$HISTORY_ROOM == 1 && $ALREADY == 0 &&" in doing[:history]


def test_what_runs_is_left_alone_until_what_takes_its_place_is_whole():
    """Installed again (every trial used to be called the same version), the running release's files
    were removed before the new ones were fetched: with the internet gone for a moment then,
    nothing listened. A station that is set up is updated by the updater the new release brings; and
    where there is none yet, a release still never goes into the folder that is in use."""
    doing = INSTALLER[DOING:]
    assert "over_itself" not in INSTALLER
    updates = doing.index("  if [[ $UPDATES == 1 ]]; then")
    by_updater = doing[updates : doing.index("\n  else\n    make_way", updates)]
    for part in (
        "from wrennie.update import main",
        '--bundle "$BUNDLE"',
        "--again",
        "UNSIGNED",
    ):
        assert part in by_updater, part
    assert "PYTHONPATH=" not in by_updater  # (pip would find this version there, and not install it)
    assert "systemctl" not in by_updater and "rm " not in by_updater
    # It is that only for a station that is set up (its database and its service are there).
    when = doing[doing.index("UPDATES=0") : doing.index("  UPDATES=1")]
    assert "$DATA/wrennie.db" in when and "/etc/systemd/system/wrennie.service" in when
    # Everywhere else, the folder is chosen before it is emptied, and never is the one in use.
    assert doing.count("make_way\n") == 2
    assert len(re.findall(r'TARGET="\$\(place "\$VERSION"\)"\n +rm -rf "\$\{TARGET:\?\}"', doing)) == 2


def test_the_folder_in_use_is_never_chosen_nor_cleared(tmp_path):
    """``place`` and ``make_way``, run by the shell itself."""
    if not (bash := shutil.which("bash")):
        pytest.skip("no bash here")
    functions = INSTALLER[
        INSTALLER.index("place() {") : INSTALLER.index("# Whether Wrennie is here already, whole")
    ]
    script = f"""
set -euo pipefail
ROOT="$PWD/opt"; mkdir -p "$ROOT/releases/0.1.0" "$ROOT/releases/0.0.9" "$ROOT/releases/0.0.8"
readlink() {{ if [[ -f $ROOT/current ]]; then cat "$ROOT/current"; else return 1; fi; }}
{functions}
echo "none:$(basename "$(place 0.1.0)")"
echo "$ROOT/releases/0.1.0" > "$ROOT/current"
echo "running:$(basename "$(place 0.1.0)")"; echo "other:$(basename "$(place 0.2.0)")"
make_way; echo "left:$(ls "$ROOT/releases" | tr '\\n' ' ')"
"""
    done = subprocess.run([bash, "-c", script], cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split("\n")[:4] == ["none:0.1.0", "running:0.1.0~2", "other:0.2.0", "left:0.1.0 "]


def test_without_birdnet_the_station_doesnt_move():
    doing = INSTALLER[DOING:]
    stays = doing.index("if [[ $MOVE == 1 && $MODEL_HERE == 0 ]]; then")
    assert doing.index('"$WRENNIE" models install') < stays < doing.index("wrennie.switch over")
    said = doing[stays : doing.index("elif [[ $MOVE == 1 ]]; then", stays)]
    assert "goes on" in said and "switch over there" in said and "systemctl" not in said
    # Asked for without it (--no-model), it says so before anyone agrees to a move.
    plan = INSTALLER[:DOING]
    assert "elif [[ $MODEL == 0 && $MODEL_NEW_MB != 0 ]]; then\n    STAYS=model" in plan
    assert "elif [[ $STAYS == model ]]; then" in plan and doing.count("$STAYS == model") == 2


def test_help_shows_all_of_the_notes():
    lines = INSTALLER.splitlines()
    last = int(re.search(r"sed -n '2,(\d+)p' \"\$0\"; exit 0", INSTALLER).group(1))
    assert lines[last - 1].startswith("# To remove Wrennie again") and lines[last] == "set -euo pipefail"
    assert "--beside (leave BirdNET-Pi running" in "\n".join(lines[1:last])


def test_nothing_is_changed_before_the_question():
    before = INSTALLER[:DOING]
    for changes in ("useradd", "apt-get", "install -[dm]", "mktemp", "rm -", "systemctl (enable|restart)"):
        assert not re.search(rf"(?<![\w-]){changes}", before), changes
    # (Nor is a file written: nothing is sent anywhere but to the screen, or nowhere.)
    assert set(re.findall(r"(?<![<=-])>+\s*[\"$/~][^\s;)]*", before)) == {">/dev/null"}


def test_the_room_birdnet_pi_keeps_is_counted_as_it_counts():
    """BirdNET-Pi deletes once ``df`` shows the disk PURGE% full, and df rounds up: so it starts
    with less than (101 - PURGE)% of the disk free. The installer's sums, in whole megabytes."""
    assert "THEIRS_MB=$(( ((THEIRS_USED + THEIRS_FREE) * (101 - PURGE) + 99) / 100 ))" in INSTALLER
    assert "NOW_FULL=$(( (NOW_USED * 100 + NOW_USED + NOW_FREE - 1) / (NOW_USED + NOW_FREE) ))" in INSTALLER

    def keeps(total: int, purge: int) -> int:  # THEIRS_MB
        return (total * (101 - purge) + 99) // 100

    def shown(used: int, free: int) -> int:  # NOW_FULL: how full, as df says it
        return (used * 100 + used + free - 1) // (used + free)

    for total in (29_000, 58_500, 112_400, 235_000):
        for purge in (80, 90, 95, 99):
            theirs = keeps(total, purge)
            # With that much free, BirdNET-Pi deletes nothing; with a megabyte less, it does.
            assert shown(total - theirs, theirs) < purge
            assert shown(total - theirs + 1, theirs - 1) >= purge


def test_a_computer_too_small_is_told_before_anything_is_changed():
    """BirdNET+ V3.0 holds about 1 GB of memory (its light build under half that): boards sold as
    1 GB and smaller are refused, boards sold as 2 GB get the light build, and so do the slower
    kinds of ARM processor. All of it before the plan is shown, and so before anything is changed."""
    refused = INSTALLER.index("if (( MEMORY_MB > 0 && MEMORY_MB < 1536 )); then")
    light = INSTALLER.index("elif (( MEMORY_MB > 0 && MEMORY_MB < 3072 )); then")
    slow = INSTALLER.index("elif [[ $SLOW == 1 ]]; then")
    plan = INSTALLER.index("# -- the plan")
    assert refused < light < slow < plan < DOING
    assert "Wrennie can't run on this computer" in INSTALLER[refused:light]
    assert "Nothing was changed." in INSTALLER[refused:light]
    assert INSTALLER[light:plan].count("MODEL_SIZE=light MODEL_FETCH_MB=99") == 2
    # Cortex-A35, A53 and A55 (a Raspberry Pi 3 or Zero 2, and boards like them), as /proc/cpuinfo names them.
    assert "0x(d03|d04|d05)" in INSTALLER
    # A new station is told the size; the app is told nothing it didn't find.
    assert 'INIT=(--data "$DATA" --tz "$TZ_NAME" --model-size "$MODEL_SIZE")' in INSTALLER
    # The weather record is on in Wrennie whatever BirdNET-Pi's was set to: the installer doesn't ask.
    assert "WEATHER" not in INSTALLER and "--weather" not in INSTALLER
    # Run again, it leaves the place and the time zone the station's owner has set in the app since.
    assert "INIT+=(--found)" in INSTALLER


def _naming(script: str) -> str:
    """The part of a script that tells what the app already here is called, and says things by it."""
    return script[script.index("# -- the app already here, by its name") : script.index("# -- saying things")]


def test_whatever_is_said_goes_out_under_the_apps_own_name():
    """Someone coming from BirdNET-Pi Enhanced reads "BirdNET-Pi Enhanced" in what the installer and
    the uninstaller say, never a bare "BirdNET-Pi" (too easily taken for BirdNET, the model). Their
    words are written once, with "BirdNET-Pi", and every way of saying them goes through `called`."""
    uninstaller = (DEPLOY / "uninstall.sh").read_text(encoding="utf-8")
    assert _naming(INSTALLER) == _naming(uninstaller)  # one rule, the same in both
    for script in (INSTALLER, uninstaller):
        said = script[script.index("# -- saying things") :]
        said = said[: said.index("[[ $answer =~")]
        assert said.count('"$(called "$*")"') == 3 and 'read -r -p "$(called "$1") [y/N] "' in said
        # Nothing is printed to a person past them (a line of its own is put through `called` too).
        for line in script.splitlines():
            if "BirdNET-Pi" in line and re.match(r"\s*(printf|echo) ", line):
                assert "$(called " in line, line
    # The name is told before the first thing that can be said of it (a computer too small), and
    # again from the folder the rest of the installer reads.
    assert INSTALLER.index('OLD="BirdNET-Pi Enhanced"') < INSTALLER.index("STAYS=")
    assert 'if is_enhanced "$BNP_HOME"; then OLD="BirdNET-Pi Enhanced"; fi' in INSTALLER


@pytest.mark.skipif(sys.platform == "win32" or shutil.which("bash") is None, reason="needs bash")
def test_the_name_is_told_from_its_folder_and_set_in_a_sentence(tmp_path):
    for name, files in (
        ("plain", {"scripts/birds.db": ""}),
        ("page", {"scripts/release_updates.php": "<?php"}),
        ("fetched", {".git/config": "url = https://github.com/zach7036/BirdNET-Pi-Enhanced-Version.git"}),
        ("upstream", {".git/config": "url = https://github.com/Nachtzuster/BirdNET-Pi.git"}),
    ):
        for path, text in files.items():
            (tmp_path / name / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name / path).write_text(text)
    script = (
        "set -euo pipefail\n"
        + _naming(INSTALLER).replace("/etc/birdnet/birdnet.conf", str(tmp_path / "none" / "birdnet.conf"))
        + """
for folder in plain page fetched upstream missing; do
  if is_enhanced "$1/$folder"; then echo "$folder: enhanced"; else echo "$folder: plain"; fi
done
if is_enhanced ""; then echo "nowhere: enhanced"; else echo "nowhere: plain"; fi
called "$OLD: BirdNET-Pi's recordings in /home/pi/BirdNET-Pi/scripts"; echo
OLD="BirdNET-Pi Enhanced"
called "BirdNET-Pi's recordings in /home/pi/BirdNET-Pi/scripts, from Nachtzuster/BirdNET-Pi or BirdNET-Pi-Enhanced-Version."; echo
called "Let BirdNET-Pi delete them? BirdNET-Pi Enhanced (BirdNET-Pi) is still BirdNET-Pi."; echo
"""
    )
    done = subprocess.run(["bash", "-c", script, "bash", str(tmp_path)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "plain: plain",
        "page: enhanced",
        "fetched: enhanced",
        "upstream: plain",
        "missing: plain",
        "nowhere: plain",
        "BirdNET-Pi: BirdNET-Pi's recordings in /home/pi/BirdNET-Pi/scripts",
        "BirdNET-Pi Enhanced's recordings in /home/pi/BirdNET-Pi/scripts, from Nachtzuster/BirdNET-Pi or BirdNET-Pi-Enhanced-Version.",
        "Let BirdNET-Pi Enhanced delete them? BirdNET-Pi Enhanced (BirdNET-Pi Enhanced) is still BirdNET-Pi Enhanced.",
    ]


def test_what_sharing_the_disk_costs_is_one_figure():
    """What BirdNET-Pi will delete is what Wrennie takes (with its history, read from a copy), less
    the room that is free beyond what BirdNET-Pi keeps: said as one figure in the plan, and given
    as that figure to a page that only asks (BirdNET-Pi Enhanced's says it in gigabytes). Once it
    is done, how much BirdNET-Pi has deleted already is said too. (The first station it was
    installed on had to add 700 and 914 and take 173 away to know: 1441.)"""
    assert (
        "DELETES_MB=$(( TAKES_MB + (HISTORY_SHARED == 1 ? HISTORY_MB : 0) - (THEIRS_ROOM > 0 ? THEIRS_ROOM : 0) ))"
        in INSTALLER
    )
    assert "(( DELETES_MB >= 100 )) || DELETES_MB=100" in INSTALLER  # (never said to be next to nothing)
    plan = INSTALLER[INSTALLER.index("# -- the plan") : DOING]
    assert (
        'note "means BirdNET-Pi will delete up to about $DELETES_MB MB of its oldest recordings, to get back '
        'under $PURGE%."' in plan
    )
    assert "about that much of its oldest" not in INSTALLER
    assert '"share_mb": number("C_DELETES") if uses else 0' in INSTALLER
    done = INSTALLER[DOING:]
    assert "ADDED=$(( TOOK - HELD_MB ))\n" in done and "GONE=$(( ADDED - (THEIRS_FREE - NOW_FREE) ))" in done
    said = done.index(
        'note "To make room, BirdNET-Pi has deleted about $GONE MB of its oldest recordings so far'
    )
    assert (
        "(only the sound:" in done[said : said + 200] and "every detection stays" in done[said : said + 200]
    )
    # (Never where nothing deletes recordings: a BirdNET-Pi set to stop when its disk is full.)
    assert "if (( GONE >= 100 && ADDED >= 100 )) && [[ $FULL != keep ]]; then" in done


def test_installed_again_over_itself_only_what_is_new_is_counted():
    """Run again over a station it has moved already (an update by hand), on a disk BirdNET-Pi keeps
    nearly full: the release that is there is replaced, BirdNET's files are there, and the history
    isn't brought in again. So nothing more is taken from the disk, nobody is asked whether
    BirdNET-Pi may delete recordings, a station set never to delete isn't refused, and what is said
    at the end counts what this run added, not all Wrennie holds. (The first station it ran on was
    told BirdNET-Pi would delete 1.4 GB again, and afterwards that it had.)"""
    sums = INSTALLER[
        INSTALLER.index("SOFTWARE_NEW=$SOFTWARE_MB") : INSTALLER.index("# USES: installing Wrennie")
    ]
    # The new release goes in beside the one that runs, and the one before that goes: with two on the
    # disk already, a third takes no more.
    assert "if (( RELEASES_HERE >= 2 )); then SOFTWARE_NEW=0; fi" in sums
    assert (
        '&& as_station "$ROOT/current/venv/bin/wrennie" models check --data "$DATA" >/dev/null 2>&1; then\n'
        "  MODEL_NEW_MB=0" in sums
    )
    assert "NEED_ROOT=$SOFTWARE_NEW\nNEED_DATA=$((MODEL_NEW_MB + SPARE_MB))" in sums
    assert "TAKES_MB=$((TAKES_MB + SOFTWARE_NEW))" in sums and "TAKES_MB=$((TAKES_MB + MODEL_NEW_MB))" in sums
    # With nothing new to put on it, the disk isn't shared: decided before a "keep" disk is refused.
    nothing = sums.index(
        "if [[ -n $THEIRS_DISK && $SOFTWARE_NEW == 0 && $TAKES_MB == 0 ]]; then NOTHING_NEW=1 SHARE=0; fi"
    )
    assert nothing < sums.index("if [[ $SHARE == 1 && $FULL == keep ]]; then")
    # Whether Wrennie runs the station is found before the sums (nothing is changed by asking).
    # From root's own note of the switch: that needs no working copy of Wrennie, which an install that
    # was cut short may have left the station without.
    from wrennie.switch import Host

    note = Host.__dataclass_fields__["state"].default.as_posix()
    taken = sums.index(f"python3 - {note} 2>/dev/null")
    assert "current/venv" not in sums[taken : sums.index("NEED_ROOT=$SOFTWARE_NEW")]
    assert taken < sums.index("if [[ $IMPORT == 1 && $TAKEN == 0 && -n $BNP_HOME")
    assert (
        "wrennie.switch status" not in INSTALLER and "if [[ $TAKEN == 1 ]]; then\n    ALREADY=1" in INSTALLER
    )
    assert (
        'takes no more: good"'
        in INSTALLER[INSTALLER.index("# USES: installing Wrennie") : INSTALLER.index("# -- the plan")]
    )
    # What Wrennie held before is measured once it is allowed to go ahead, before anything goes in.
    done = INSTALLER[DOING:]
    assert (
        done.index("HELD_MB=0")
        < done.index('apt-get "${APT[@]}" update')
        < done.index("ADDED=$(( TOOK - HELD_MB ))")
    )
    again = done.index(
        "if [[ $ALREADY == 1 && $FULL != keep ]] && (( ADDED < 100 && NOW_FULL >= PURGE )); then"
    )
    said = done[again : done.index("elif (( NOW_FULL < PURGE )) && [[ $MOVED == 1 ]]; then")]
    assert "installing it again took no more room" in said and "nothing more was deleted for it" in said
    assert "Only the sound goes" in said


def test_the_quiet_minutes_are_said_before_they_begin():
    """Fetching its packages takes minutes and says nothing; bringing a long history in is the
    longest part of all. Each is said beforehand, and systemd's own word about a link it made isn't
    shown at all."""
    plan = INSTALLER[INSTALLER.index("# -- the plan") : DOING]
    history = plan.index("note \"Bring in BirdNET-Pi's history (read from a copy)")
    assert (
        "the longest part: minutes, for a station that has listened for years"
        in plan[history : history + 300]
    )
    done = INSTALLER[DOING:]
    fetching = done.index('note "fetching its Python packages: a few minutes, with nothing said meanwhile"')
    assert done.index('note "signature: good"') < fetching < done.index('"$TARGET/venv/bin/pip" install -q')
    assert "systemctl enable --quiet wrennie.service" in done


def test_only_looking_changes_nothing():
    """Asked only to look (--check, for a page that offers the move), the installer answers before
    the first thing that changes the computer; and what stops it is an answer too, not a failure."""
    looked = INSTALLER.index("if [[ $CHECK == 1 ]]; then\n  # Only looking")
    assert looked < INSTALLER.index("if [[ $USES == 1 && $SHARE_OK == 0 ]]; then") < DOING
    for changes in (
        "useradd",
        "apt-get",
        "systemctl enable",
        "systemctl restart",
        "systemctl stop",
        "pip install",
    ):
        assert changes not in INSTALLER[:looked], changes
    saying = INSTALLER[INSTALLER.index("# -- saying things") : INSTALLER.index("while [[ $# -gt 0 ]]")]
    assert 'if [[ $CHECK == 1 ]]; then checked false "$why"; exit 0; fi' in saying
    # It needs no release to look at a computer, and nothing of root's.
    assert (
        "[[ -n $BUNDLE || -n $SOURCE || $CHECK == 1 ]]" in INSTALLER
        and "[[ $EUID -eq 0 || $CHECK == 1 ]]" in INSTALLER
    )
    # What it can't do is said in a word as well, for a page to tell "never" from "not yet".
    assert {"system", "memory", "port", "disk"} <= set(re.findall(r"REASON=(\w+)", INSTALLER))


def test_what_is_written_in_the_stations_folder_is_written_as_its_user():
    """The folder is Wrennie's own user's. Root writing there could be led, by a link that user had
    put in it, to write over a file of the system's: so what the installer does there it does as
    that user, and only what lies in BirdNET-Pi's (closed) home is read with more than that."""
    doing = INSTALLER[DOING:]
    for line in doing.splitlines():
        if '"$WRENNIE" ' in line and "exec sudo -u" not in line:
            assert re.search(r'(as_station|"\$\{READER\[@\]\}") "\$WRENNIE" ', line), line
        assert not re.search(r'>>? *"?\$DATA', line), line
        assert not re.search(r'(?<!as_station )\bcat "\$DATA', line), line
    before = INSTALLER[:DOING]
    assert 'as_station() { ( umask 077; cd / && runuser -u "$USER_NAME" -- "$@" ); }' in before
    reads = before[before.index("as_reader() {") : before.index("claimed() {")]
    assert '--reuid "$USER_NAME" --regid "$USER_NAME"' in reads and "dac_override" not in reads
    # What an installer of before left there as root's is its user's before anything is done.
    owned = doing.index('chown -hR "$USER_NAME:$USER_NAME" "$DATA"')
    assert owned < doing.index("as_station")


def _claimed(tmp_path, *, users: int | None) -> int:
    """``claimed``, run by the shell itself on a station with so many accounts (None: no database)."""

    if not (bash := shutil.which("bash")):
        pytest.skip("no bash here")
    if users is not None:
        con = sqlite3.connect(tmp_path / "wrennie.db")
        con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        con.executemany("INSERT INTO users VALUES (?)", [(i + 1,) for i in range(users)])
        con.commit()
        con.close()
    function = INSTALLER[
        INSTALLER.index("claimed() {") : INSTALLER.index("# -- the app already here, by its")
    ]
    python = Path(sys.executable).as_posix()
    script = f'as_station() {{ "$@"; }}\npython3() {{ "{python}" "$@"; }}\nDATA=.\n{function}\nclaimed'
    return subprocess.run([bash, "-c", script], cwd=tmp_path, capture_output=True).returncode


def test_whether_anyone_has_set_the_station_up(tmp_path):
    for users, claimed in ((None, False), (0, False), (2, True)):
        folder = tmp_path / str(users)
        folder.mkdir()
        assert (_claimed(folder, users=users) == 0) is claimed, users


def test_no_place_is_not_a_place_in_the_ocean(tmp_path):
    if not (bash := shutil.which("bash")):
        pytest.skip("no bash here")
    line = next(x for x in INSTALLER.splitlines() if 'LAT="" LON=""; fi' in x)
    for lat, lon, kept in (
        ("0", "0", False),
        ("0.0000", "0.000", False),
        ("-0.0", "0.", False),
        ("", "", False),
        ("0.0000", "9.4500", True),  # (in Gabon, on the equator)
        ("51.4779", "0.0000", True),  # (Greenwich)
        ("10.0", "-20.0", True),
    ):
        script = f'LAT={lat}; LON={lon}\n{line}\necho "$LAT|$LON"'
        said = subprocess.run([bash, "-c", script], capture_output=True, text=True).stdout.strip()
        assert said == (f"{lat}|{lon}" if kept else "|"), (lat, lon)


def test_a_setup_code_is_taken_only_for_a_station_new_here():
    from wrennie.auth.setup import _ALPHABET

    took = INSTALLER.index("${WRENNIE_SETUP_CODE:-} =~")
    assert took > DOING
    taken = INSTALLER[took : INSTALLER.index("fi\n", took)]
    # The newest code counts until someone has set the station up: one that a first try stopped partway
    # had handed over used to stay in force, and the page was refused with the code it had just given.
    assert "! claimed" in taken and "as_station" in taken and "$DATA/setup-code" in taken
    # The page that sent its owner here is told the code Wrennie really expects.
    assert INSTALLER.index('EXPECTS="$(as_station cat') < INSTALLER.index('say "Wrennie is ready"')
    assert 'now["code"] = e["P_CODE"]' in INSTALLER
    # Only a code as Wrennie makes them (none of the letters and digits that are misread).
    letters = re.search(r"=~ \^(\[[^\]]+\])\{4\}-(\[[^\]]+\])\{4\}\$", taken)
    assert letters and letters.group(1) == letters.group(2)
    assert all(re.fullmatch(letters.group(1), c) for c in _ALPHABET)
    assert not any(re.fullmatch(letters.group(1), c) for c in "01ILOilo-")


def _last_words(*, host: str, code: str, on_80: bool, enhanced: bool = False) -> list[str]:
    """What the installer says when it is done about where Wrennie is, said by the shell itself."""
    if not (bash := shutil.which("bash")):
        pytest.skip("no bash here")
    said = INSTALLER[INSTALLER.index('say "Wrennie is ready"\n') :]
    said = said[: said.index("if [[ $MODEL_HERE == 0 ]]; then")]
    called = INSTALLER[INSTALLER.index("called() {") :]
    called = called[: called.index("\n}\n") + 3]
    script = (
        f"set -euo pipefail\nOLD='BirdNET-Pi{' Enhanced' if enhanced else ''}'\nHOST='{host}'\nPORT=8390\n"
        f"ON_80={int(on_80)}\nEXPECTS='{code}'\n{called}"
        """say() { printf '%s\\n' "$(called "$*")"; }\nnote() { say "$@"; }\n"""
        f"{said}"
    )
    done = subprocess.run([bash, "-c", script], capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[0] == "Wrennie is ready"
    return done.stdout.splitlines()[1:]


def test_a_new_station_is_opened_with_a_link_that_has_its_setup_code():
    page = (DEPLOY.parent / "web/src/routes/setup/+page.svelte").read_text(encoding="utf-8")
    taken = re.search(r"/(\^#code=.+\$)/\.exec\(location\.hash\)", page)
    assert taken  # the page that reads it, and how
    for host, on_80, address in (
        ("wrennie", False, "http://wrennie.local:8390"),
        ("birdnetpi", True, "http://birdnetpi.local"),
        ("BirdNET-Pi", True, "http://BirdNET-Pi.local"),  # (a computer called as the old app is)
    ):
        said = _last_words(host=host, code="ABCD-2345", on_80=on_80, enhanced=on_80)
        link = said[0].split()[1]
        assert link == f"{address}/setup#code=ABCD-2345"
        assert re.fullmatch(taken.group(1), link[link.index("#") :])
        assert f" is at {address}" in said[1] and "#code" not in said[1]
        # BirdNET-Pi Enhanced's page keeps these words in a log, without the lines that say "setup code".
        assert not any("ABCD-2345" in line for line in said if "setup code" not in line)
    # Someone set it up already: where it is, and nothing of a code.
    assert _last_words(host="wrennie", code="", on_80=False) == ["Open http://wrennie.local:8390"]
    assert _last_words(host="birdnetpi", code="", on_80=True, enhanced=True) == [
        "Open http://birdnetpi.local/, where BirdNET-Pi Enhanced's pages were "
        "(Wrennie answers at http://birdnetpi.local:8390 too)"
    ]


def test_how_far_it_has_got_is_kept_at_each_step_and_however_it_ends():
    doing = INSTALLER[DOING:]
    assert re.findall(r"progress running (\w+)", doing) == [
        "install",
        "setup",
        "history",
        "model",
        "start",
        "takeover",
    ]
    assert doing.count('progress "done" ready') == 1 and doing.count("progress beside ready") == 5
    saying = INSTALLER[INSTALLER.index("# -- saying things") : INSTALLER.index("while [[ $# -gt 0 ]]")]
    assert 'progress failed "" "$*"' in saying  # stopped with a reason: the reason is kept
    assert "trap ended EXIT" in doing and "$SAID_WHY == 0" in doing  # stopped without one: that is kept too
    # The file's own keeper decides who reads it, and what else is in it stays.
    keeps = saying[saying.index("progress() {") : saying.index("checked() {")]
    assert "os.chown(" in keeps and "os.chmod(" in keeps and "now.update(" in keeps and "setup" not in keeps


def test_a_wrennie_that_does_not_answer_gives_the_station_back():
    """Taken over, but not answering: nobody could open the station, so BirdNET-Pi runs it again
    before the installer ends, and it says so."""
    at = INSTALLER.index('if ! answers "$PORT"; then')
    gives_back = INSTALLER[at : INSTALLER.index("  else\n", at)]
    assert gives_back.index("wrennie.switch back") < gives_back.index("was started again as it was")
    assert gives_back.count("fail ") == 2  # (and if even that didn't work, how to do it by hand)


def _packages(*, lists: bool, there: bool) -> subprocess.CompletedProcess:
    """What the installer does about packages it needs, run by the shell itself with a stand-in for apt."""
    if not (bash := shutil.which("bash")):
        pytest.skip("no bash here")
    step = INSTALLER[INSTALLER.index('if [[ ${#NEED_APT[@]} -gt 0 ]]; then\n  say "Installing') :]
    step = step[: step.index("\nfi\n") + 4]
    script = (
        "set -euo pipefail\nAGAIN='run this again'\nNEED_APT=(ffmpeg alsa-utils)\n"
        'say() { echo "$*"; }\nnote() { echo "$*"; }\nfail() { echo "Stopped: $*"; exit 1; }\n'
        f'apt-get() {{ if [[ " $* " == *" update "* ]]; then return {0 if lists else 100}; fi; '
        f'echo "asked for ${{*: -2}}"; return {0 if there else 100}; }}\n{step}echo "went on"\n'
    )
    return subprocess.run([bash, "-c", script], capture_output=True, text=True)


def test_it_never_goes_on_without_the_packages_it_needs():
    """With the lists of packages not all to be had (no network for a minute, or one old source that is
    gone), the packages were never asked for, and it went on without a word: a station with no
    ffmpeg, or no arecord to find its microphone with."""
    assert _packages(lists=True, there=True).stdout.endswith("asked for ffmpeg alsa-utils\nwent on\n")
    tried = _packages(lists=False, there=True)
    assert tried.returncode == 0 and "asked for ffmpeg alsa-utils\nwent on" in tried.stdout
    without = _packages(lists=False, there=False)
    assert without.returncode == 1 and "went on" not in without.stdout
    assert "Stopped: ffmpeg alsa-utils couldn't be installed" in without.stdout


def test_a_wrennie_that_no_longer_runs_is_installed_afresh(tmp_path):
    """An update begins with a backup, made by the Wrennie that is there. One that doesn't run (files lost
    in a power cut, or its Python gone with a newer system) can't make one, so installing again was
    refused, the remover couldn't go back to BirdNET-Pi either, and there was no way out."""
    if not (bash := shutil.which("bash")):
        pytest.skip("no bash here")
    told = INSTALLER[
        INSTALLER.index("UPDATES=0\n") : INSTALLER.index('if [[ -n $BUNDLE ]]; then\n  say "Inst')
    ]
    told = told.replace("/etc/systemd/system/wrennie.service", "wrennie.service")
    wrennie = tmp_path / "opt" / "current" / "venv" / "bin" / "wrennie"
    wrennie.parent.mkdir(parents=True)
    for name in ("wrennie.db", "wrennie.service"):
        (tmp_path / name).touch()
    script = (
        "set -euo pipefail\nSYSTEMD=1 BUNDLE=wrennie-1.0.0.tar.gz ROOT=$PWD/opt DATA=$PWD\n"
        f'as_station() {{ "$@"; }}\n{told}echo "$UPDATES"\n'
    )
    for runs, updates in ((True, "1"), (False, "0")):
        wrennie.write_text(f"#!/bin/sh\n{'exit 0' if runs else 'nothing-of-the-kind'}\n")
        wrennie.chmod(0o755)
        done = subprocess.run([bash, "-c", script], cwd=tmp_path, capture_output=True, text=True)
        assert (done.returncode, done.stdout.strip()) == (0, updates), done.stderr


def test_wrennie_goes_only_into_folders_of_its_own(tmp_path):
    """Everything in the data folder is made its user's, and the remover deletes both folders whole: with
    ``--data /mnt/usb``, all else on that disk. And a path with a space in it can't be put in a unit:
    it was found out at the very end, by a Wrennie that didn't answer."""
    if not (bash := shutil.which("bash")):
        pytest.skip("no bash here")
    path = next(line for line in INSTALLER.splitlines() if line.startswith("plain_path() {"))
    step = INSTALLER[
        INSTALLER.index("# Where Wrennie goes: two folders") : INSTALLER.index("# Room on the disk. A")
    ]
    assert INSTALLER.index(path) < INSTALLER.index(step) < DOING

    def goes(root: Path | str, data: Path | str) -> str:
        script = (
            "set -euo pipefail\nUSER_NAME=wrennie ROOT=$1 DATA=$2\n"
            f'fail() {{ echo "$*"; exit 1; }}\n{path}\n{step}echo fine\n'
        )
        done = subprocess.run(
            [bash, "-c", script, "bash", str(root), str(data)], capture_output=True, text=True
        )
        assert (done.returncode == 0) is (done.stdout == "fine\n"), done.stderr
        return done.stdout

    new, empty, usb, disk, station, programs = (
        tmp_path / n for n in ["new", "empty", "usb", "disk", "station", "programs"]
    )
    for folder in (empty, usb / "photos", disk / "lost+found", station, programs / "releases"):
        folder.mkdir(parents=True)
    (station / "wrennie.json").touch()
    for root, data in ((new, new), (programs, station), (empty, empty), (new, disk)):
        assert goes(root, data) == "fine\n", (root, data)
    assert f"--data, like {usb}/wrennie" in goes(new, usb)
    assert f"--root, like {usb}/wrennie" in goes(usb, new)
    for odd in ("/media/pi/My Passport/wrennie", "wrennie", "/", "/srv/../etc"):
        assert "a folder's whole path, with no spaces in it" in goes(new, odd), odd
        assert "a folder's whole path, with no spaces in it" in goes(odd, new), odd


def test_a_history_that_cannot_be_read_leaves_wrennie_running(tmp_path):
    """The Wrennie that runs beside a BirdNET-Pi stops while its history is brought in. When that failed
    (a damaged birds.db, a full disk), the installer ended there, with no word of what to do, and
    Wrennie stayed stopped."""
    if not (bash := shutil.which("bash")):
        pytest.skip("no bash here")
    ended = INSTALLER[INSTALLER.index("PAUSED=0 ") :]
    ended = ended[: ended.index("trap ended EXIT\n") + len("trap ended EXIT\n")]
    history = INSTALLER[
        INSTALLER.index("HISTORY_CAME=0\n") : INSTALLER.index("# BirdNET itself: downloaded now")
    ]
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "birds.db").touch()
    script = f"""set -euo pipefail
IMPORT=1 HISTORY_ROOM=1 ALREADY=0 MOVE=1 SYSTEMD=1 SAID_WHY=0 BNP_HOME=$PWD BNP_CONF=conf BNP_RECS= DATA=data TZ_NAME=UTC
READER=(env) WRENNIE=$1 WORK=$PWD/work
ask() {{ return 0; }}; progress() {{ :; }}; fail() {{ SAID_WHY=1; echo "Stopped: $*"; exit 1; }}
systemctl() {{ echo "systemctl $*"; }}
{ended}{history}echo "went on"
"""
    failed = subprocess.run(
        [bash, "-c", script, "bash", "false"], cwd=tmp_path, capture_output=True, text=True
    )
    lines = failed.stdout.splitlines()
    assert failed.returncode == 1 and "went on" not in lines, failed.stderr
    assert lines.index("systemctl stop wrennie.service") < lines.index("systemctl start wrennie.service")
    assert any("Stopped: " in line and "--no-import" in line for line in lines)
    fine = subprocess.run([bash, "-c", script, "bash", "true"], cwd=tmp_path, capture_output=True, text=True)
    assert fine.returncode == 0 and fine.stdout.splitlines()[-1] == "went on"


def test_a_strict_umask_doesnt_keep_wrennie_from_its_own_programs(tmp_path):
    """Run by someone whose umask is 077 (a hardened computer; sudo keeps it), the programs were made for
    root alone, and Wrennie's user couldn't start them."""
    if not (bash := shutil.which("bash")) or sys.platform == "win32":
        pytest.skip("needs a shell with permissions")
    head = INSTALLER[INSTALLER.index("set -euo pipefail\n") : INSTALLER.index("ROOT=/opt/wrennie\n")]
    subprocess.run([bash, "-c", f"umask 077\n{head}mkdir venv\n"], cwd=tmp_path, check=True)
    assert (tmp_path / "venv").stat().st_mode & 0o777 == 0o755
    # (What is made in the station's own folder is still for its user alone.)
    assert "as_station() { ( umask 077;" in INSTALLER and "( umask 077; cd / && setpriv" in INSTALLER


def test_a_move_cut_short_before_is_undone_also_when_the_station_stays(tmp_path):
    """The power went part of the way through the move, and the installer is run again with ``--beside``
    (or no microphone is found now): BirdNET-Pi, stopped and masked by the first, stayed so, and the
    installer said that it ran as it did."""
    if not (bash := shutil.which("bash")):
        pytest.skip("no bash here")
    step = INSTALLER[INSTALLER.index("BACK=") : INSTALLER.index("# A station that can't name a bird")]
    step = step[: step.rindex("if [[ $MOVE == 1")]
    step = step.replace("/var/lib/wrennie-switch/state.json", "state.json")
    python = tmp_path / "current" / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text('#!/bin/sh\necho "$*" >> ran\n')
    python.chmod(0o755)

    def ran(taken: int) -> str:
        (tmp_path / "ran").write_text("")
        script = (
            f"set -euo pipefail\nSYSTEMD=1 MOVE=0 TAKEN={taken} BNP_HOME=/home/pi/BirdNET-Pi ROOT=$PWD DATA=data\n"
            f"USER_NAME=wrennie\nsay() {{ :; }}; note() {{ :; }}\n{step}"
        )
        subprocess.run([bash, "-c", script], cwd=tmp_path, check=True)
        return (tmp_path / "ran").read_text()

    assert ran(0) == ""  # (nothing was begun here)
    (tmp_path / "state.json").write_text('{"switched": false}')
    assert ran(0) == "-m wrennie.switch back --data data --user wrennie\n"
    assert ran(1) == ""  # (Wrennie runs the station: that stays as it is)
    # Before anything is said of BirdNET-Pi running, and before a new move begins.
    assert INSTALLER.index("Putting BirdNET-Pi back as it was") < INSTALLER.index(
        "wrennie.switch over --pick"
    )


@pytest.mark.skipif(sys.platform != "linux" or shutil.which("bash") is None, reason="needs Linux's df")
def test_a_disk_on_the_network_may_have_spaces_in_its_name(tmp_path):
    """BirdNET-Pi's recordings on a shared folder called "My Bird Share": its name was read as the size of
    the disk, and the installer ended at its first look, with "Share: unbound variable"."""
    function = INSTALLER[INSTALLER.index("disk() {\n") :]
    function = function[: function.index("\n}\n") + 3]
    script = f"""set -euo pipefail
df() {{ command df "$@" | sed "s#^[^ ]*[^ 0-9][^ ]* *\\([0-9]\\)#//nas/My Bird Share \\1#"; }}
{function}read -r _ TOTAL USED FREE <<< "$(disk "$PWD/not/there/yet")"
echo "$TOTAL $USED $FREE"
"""
    done = subprocess.run(["bash", "-c", script], cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    total, used, free = map(int, done.stdout.split())
    here = shutil.disk_usage(tmp_path)
    assert abs(total - here.total / 1024**2) <= 1 and used <= total and free <= total


def test_packages_that_cannot_be_fetched_are_said_and_leave_nothing_behind(tmp_path):
    """With the internet gone for a minute, or the disk full, it ended with pip's own words and nothing of
    what to do, and left the half of a release it had put on the disk (on a full disk, still full)."""
    if not (bash := shutil.which("bash")) or sys.platform == "win32":
        pytest.skip("needs a Linux shell")
    ended = INSTALLER[
        INSTALLER.index("PAUSED=0 ") : INSTALLER.index("# Where a release goes: a folder named")
    ]
    places = INSTALLER[
        INSTALLER.index("place() {") : INSTALLER.index("# Whether Wrennie is here already, whole")
    ]
    fresh = INSTALLER[INSTALLER.index('    make_way\n    TARGET="$(place') :]
    fresh = fresh[: fresh.index("  fi\n  REMOVER=")]
    script = f"""set -euo pipefail
ROOT=$PWD/opt WORK=$PWD/work VERSION=1.0.0 SAID_WHY=0 AGAIN="run this again"; export TARGET=$PWD/elsewhere
mkdir -p "$ROOT/releases/0.9.0" "$WORK" "$TARGET"; ln -s "$ROOT/releases/0.9.0" "$ROOT/current"
note() {{ :; }}; progress() {{ :; }}; fail() {{ SAID_WHY=1; echo "Stopped: $*"; exit 1; }}
python3() {{ mkdir -p "$3/bin"; printf '#!/bin/sh\\nexit 1\\n' > "$3/bin/pip"; chmod 755 "$3/bin/pip"; }}
{ended}{places}[[ -z ${{1:-}} ]] || exit 1
{fresh}"""
    done = subprocess.run([bash, "-c", script], cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 1 and "Stopped: Wrennie's Python packages couldn't be installed" in done.stdout
    assert "then run this again." in done.stdout
    left = tmp_path / "opt" / "releases"
    assert [p.name for p in left.iterdir()] == ["0.9.0"]  # what runs is untouched, and nothing else is there
    # Stopped before it had chosen a folder, it removes none (whatever TARGET means to whoever runs it).
    shutil.rmtree(tmp_path / "opt")
    subprocess.run([bash, "-c", script, "bash", "early"], cwd=tmp_path, capture_output=True)
    assert (tmp_path / "elsewhere").is_dir() and (left / "0.9.0").is_dir()


def test_how_far_it_has_got_is_never_written_through_a_link(tmp_path):
    """The file a page has it kept in lies in that page's own folder, not root's. A link put there under
    the name it writes first was followed: root wrote over what it pointed at, and gave it away."""
    if not (bash := shutil.which("bash")) or sys.platform == "win32":
        pytest.skip("needs a Linux shell")
    function = INSTALLER[INSTALLER.index("progress() {") : INSTALLER.index("checked() {")]
    kept, system = tmp_path / "progress.json", tmp_path / "shadow"
    system.write_text("root's own")
    system.chmod(0o600)
    kept.write_text('{"code": "", "from": "the page"}')
    kept.chmod(0o640)
    (tmp_path / "progress.json.new").symlink_to(system)
    script = f"""set -euo pipefail
PROGRESS=$1 PORT=8390
called() {{ printf %s "$1"; }}
{function}progress running install; progress running setup
"""
    done = subprocess.run([bash, "-c", script, "bash", str(kept)], capture_output=True, text=True)
    assert done.returncode == 0 and done.stderr == ""
    assert system.read_text() == "root's own" and system.stat().st_mode & 0o777 == 0o600
    now = json.loads(kept.read_text())
    assert (now["state"], now["step"], now["from"]) == ("running", "setup", "the page")
    assert kept.stat().st_mode & 0o777 == 0o640 and not kept.is_symlink()


def test_installed_again_it_stays_where_it_is(tmp_path):
    """A station installed with ``--data /mnt/disk/station``, and later the plain one line, as for any
    update: a new, empty station was begun in the usual place and the service pointed at it, and its
    history seemed gone."""
    if not (bash := shutil.which("bash")):
        pytest.skip("no bash here")
    from wrennie import units

    usual = INSTALLER[INSTALLER.index("ROOT=/opt/wrennie\n") : INSTALLER.index('BUNDLE=""')]
    reads = INSTALLER[INSTALLER.index("says() {") : INSTALLER.index("while [[ $# -gt 0 ]]; do\n  case")]
    script = f"""set -euo pipefail
{usual}{reads.replace("/etc/systemd/system/", "")}echo "$ROOT $DATA $PORT"
"""

    def goes() -> str:
        done = subprocess.run([bash, "-c", script], cwd=tmp_path, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    assert goes() == "/opt/wrennie /var/lib/wrennie 8390"
    where = {"root": "/srv/wrennie", "data": "/mnt/disk/station", "port": 8402, "user": "wrennie"}
    units.install(tmp_path, run=None, **where)
    assert goes() == "/srv/wrennie /mnt/disk/station 8402"
    # (What is said now still counts for more: the options are read after this.)
    assert INSTALLER.index(reads) < INSTALLER.index('--data) DATA="$2"; shift 2 ;;')
