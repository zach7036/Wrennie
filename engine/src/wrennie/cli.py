"""The ``wrennie`` command."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import re
import signal
import socket
import sys
import textwrap
import threading
from pathlib import Path

from . import PRODUCT, __version__
from .runtime import Listener, build_engine, detector_config, open_store
from .settings import DataDir, Location, Source, default_data_dir

log = logging.getLogger("wrennie")


def _data(args: argparse.Namespace) -> DataDir:
    return DataDir(Path(args.data) if args.data else default_data_dir())


def _keep_logs(data: DataDir, args: argparse.Namespace) -> None:
    """A station that runs keeps its logs in its own folder too, and writes more of them when
    asked to (Settings → Advanced → Detailed logs, or ``-v``)."""
    from . import logs

    logs.keep_in(data.logs)
    try:
        detailed = data.load().detailed_logs
    except Exception:  # settings that can't be read are said elsewhere
        detailed = False
    logs.set_detailed(bool(args.verbose) or detailed)


def _web_dir(args: argparse.Namespace) -> Path | None:
    from .api.app import default_web_dir

    if args.no_web:
        return None
    chosen = args.web or os.environ.get("WRENNIE_WEB_DIR")
    return Path(chosen) if chosen else default_web_dir()


def also_listening(host: str, port: int, also: str | None) -> socket.socket | None:
    """A second port for the app to answer on, when the service is told one (``WRENNIE_ALSO_PORT``:
    port 80 once Wrennie has taken over from a BirdNET-Pi, so the address people know still works).
    None when there is none, or it can't be had: the app is served on its own port all the same."""
    if not also or not also.isdigit() or not 0 < int(also) < 65536 or int(also) == port:
        return None
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        if os.name != "nt":  # (on Windows this would let two programs share the port)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, int(also)))
    except OSError as exc:
        sock.close()
        log.warning("Wrennie can't answer on port %s as well (%s): it is on port %d only", also, exc, port)
        return None
    sock.set_inheritable(True)
    return sock


def _serve(data: DataDir, args: argparse.Namespace, live=None, bus=None) -> None:
    import uvicorn

    from .api import create_app

    web = _web_dir(args)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        log.warning(
            "serving on %s without HTTPS: passwords and pages cross the network unencrypted, so keep "
            "this to a network you trust",
            args.host,
        )
    shown = "localhost" if args.host in ("127.0.0.1", "::1") else args.host
    if web is None:
        log.info("API only (the web app is not built): http://%s:%d/api/docs", shown, args.port)
    else:
        log.info("Wrennie is running at http://%s:%d", shown, args.port)
    app = create_app(data, web_dir=web, live=live, bus=bus)  # the app also runs the background jobs
    if code := app.state.wrennie.setup_code:
        log.info(
            "Wrennie needs its first account: open http://%s:%d/setup and enter the code %s (it's also in %s)",
            shown,
            args.port,
            code,
            data.root / "setup-code",
        )
    if data.load().demo:
        log.info("This is the Maple Lane demo: sign in as demo, password maple-lane")
    # (No logging set-up of the server's own: what it has to say goes where everything else does.)
    config = uvicorn.Config(app, host=args.host, port=args.port, log_level="warning", log_config=None)
    server = uvicorn.Server(config)
    also = also_listening(args.host, args.port, os.environ.get("WRENNIE_ALSO_PORT"))
    # Where it answers, for the app to say (its own port first): see the /switch route.
    os.environ["WRENNIE_PORTS"] = ",".join(
        str(p) for p in (args.port, *([also.getsockname()[1]] if also else []))
    )
    try:
        if also is None:
            server.run()
        else:
            log.info("Wrennie answers on port %d too", also.getsockname()[1])
            server.run(sockets=[config.bind_socket(), also])
    except KeyboardInterrupt:  # (Ctrl+C in a terminal: the server has shut down by now)
        pass
    if not server.started:
        sys.exit(3)  # (as the server's own start does when the app couldn't come up)


_BIRDNETPI_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})-birdnet-(?:RTSP_\d+-)?(\d{2}:\d{2}:\d{2})")


def _start_time(path: Path, text: str | None, timezone: str) -> int:
    from .timeutil import local_to_utc_ms, to_utc_ms, zone

    tz = zone(timezone)
    if text:
        moment = dt.datetime.fromisoformat(text)
        return to_utc_ms(moment if moment.tzinfo else moment.replace(tzinfo=tz))
    if match := _BIRDNETPI_NAME.search(path.name):
        return local_to_utc_ms(match.group(1), match.group(2), tz)
    return round(path.stat().st_mtime * 1000)


# -- commands --------------------------------------------------------------------------


def cmd_init(args: argparse.Namespace) -> int:
    data = _data(args)
    new = not data.settings_path.exists()
    settings = data.load()
    changes = {}
    if args.name:
        changes["station_name"] = args.name
    # What an installer found (the computer's time zone, the place an older app had) is for a new
    # station. Run again, it leaves what the station's owner has since set in the app; a station
    # that still has no place takes the one found.
    kept = args.found and not new
    placed = settings.location.is_set
    location = settings.location.model_dump()
    if args.lat is not None and not (kept and placed):
        location["latitude"] = args.lat
    if args.lon is not None and not (kept and placed):
        location["longitude"] = args.lon
    if args.tz and not kept:
        location["timezone"] = args.tz
    settings = settings.model_copy(update={**changes, "location": Location(**location)})
    if args.model:
        settings.detection.model = args.model
    if args.model_size and new:
        # (What the installer found the computer can carry. A station that has its settings keeps
        # the size its owner chose.)
        settings.detection.model_size = args.model_size
    if args.mic and not settings.sources:
        settings.sources = [Source(name="Microphone", kind="alsa", device=args.mic)]
    if args.stream and not settings.sources:
        settings.sources = [Source(name=args.stream_name, kind="stream", url=args.stream)]
    if args.keep_free_gb is not None and args.keep_free_gb > settings.storage.min_free_gb:
        # Only ever raised: beside a BirdNET-Pi, Wrennie stops keeping new recordings before the disk
        # is as full as BirdNET-Pi lets it get (it deletes its oldest recordings then).
        settings.storage.min_free_gb = min(500.0, round(args.keep_free_gb, 1))
    if args.classic_url is not None:
        settings.classic_url = args.classic_url or None
    data.save(settings)
    con, _ = open_store(data)
    con.close()
    print(f"Station ready in {data.root}")
    print(json.dumps(settings.model_dump(mode="json"), indent=2))
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    from .audio.sources import FileSource
    from .timeutil import from_utc_ms, zone

    data = _data(args)
    settings = data.load()
    if args.model:
        settings.detection.model = args.model
    config = detector_config(settings, hop_seconds=args.hop, min_conf=args.min_conf)
    con, repo = open_store(data)
    engine = build_engine(settings, data, repo, config=config, clips=not args.no_clips)
    path = Path(args.file)
    start = _start_time(path, args.start, settings.location.timezone)
    source = FileSource(path.name, path, engine.classifier.info.sample_rate)
    report = engine.analyze(source, start, origin="file")
    tz = zone(settings.location.timezone)
    rows = con.execute(
        "SELECT e.*, s.sci_name, s.common_name, (SELECT count(*) FROM clips c WHERE c.event_id = e.id) AS clips "
        f"FROM events e JOIN species s ON s.id = e.species_id WHERE e.id IN ({','.join('?' * len(report.event_ids)) or 'NULL'}) "
        "ORDER BY e.start_utc_ms",
        report.event_ids,
    ).fetchall()
    if args.json:
        print(
            json.dumps({"report": report.__dict__, "events": [dict(r) for r in rows]}, indent=2, default=str)
        )
        return 0
    print(
        f"{path.name}: {report.audio_seconds:.1f} s of audio, {report.windows} windows, "
        f"{report.elapsed_seconds:.1f} s to analyze"
    )
    if report.speech_windows:
        print(
            f"  privacy: {report.speech_windows} window(s) with speech; {report.suppressed_hits} hit(s) dropped"
        )
    if not rows:
        print("  no birds detected")
    for r in rows:
        when = from_utc_ms(r["start_utc_ms"], tz).strftime("%H:%M:%S")
        flags = f"  [{r['flags']}]" if r["flags"] else ""
        print(
            f"  {when}  {r['common_name']:<28} {r['max_conf']:.3f}  {r['hits']:>2} hit(s)  {r['status']:<11}"
            f"{'  clip' if r['clips'] else ''}{flags}"
        )
    return 0


def _stop_on_signals() -> threading.Event:
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, lambda *_: stop.set())
        except (ValueError, OSError):
            pass
    return stop


def cmd_run(args: argparse.Namespace) -> int:
    data = _data(args)
    _keep_logs(data, args)
    con, repo = open_store(data, starting=True)
    Listener(data, repo).run(_stop_on_signals())
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    data = _data(args)
    _keep_logs(data, args)
    con, _ = open_store(data, starting=True)
    con.close()
    _serve(data, args)
    return 0


def cmd_up(args: argparse.Namespace) -> int:
    data = _data(args)
    _keep_logs(data, args)
    con, repo = open_store(data, starting=True)
    listener = Listener(data, repo)  # listens once BirdNET can run; the app is served meanwhile
    stop = threading.Event()
    worker = threading.Thread(target=listener.run, args=(stop,), name="engine", daemon=True)
    worker.start()
    try:
        _serve(data, args, live=listener.live_sources, bus=listener.bus)
    finally:
        stop.set()
        worker.join(timeout=10)
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    from .importers.birdnetpi import (
        CopyFailed,
        EvidenceRule,
        catch_up,
        caught_up_in_words,
        copy_live,
        import_birdnetpi,
        in_words,
    )
    from .importers.settings import MAX_FILE, read_conf
    from .models.labels import load_common_names
    from .oldapp import name_of, named
    from .timeutil import computer_zone

    data = _data(args)
    settings = data.load()
    timezone, zone_from = args.tz or settings.location.timezone, ""
    # Said to a person (the installer shows these lines), the app the history comes from goes by
    # the name its owner knows: told from its folder, when its own birds.db is what is read. As
    # lines for the app (--json) it is named where the app answers.
    old = name_of(Path(args.db).parent.parent)
    if args.computer_zone:
        # A BirdNET-Pi on this computer kept its times by this computer's clock.
        if own := computer_zone():
            timezone, zone_from = own, "this computer’s own time zone, which BirdNET-Pi kept them in"
        else:
            zone_from = "this computer’s own time zone couldn’t be told, so the station’s was used"
    if timezone == "UTC" and not args.tz and not zone_from:
        print(
            "Tip: pass --tz (for example America/Chicago) so BirdNET-Pi's local times convert correctly.",
            file=sys.stderr,
        )
    language = settings.detection.language
    names = load_common_names(Path(args.names), language) if args.names else {}
    conf = None
    if args.conf:
        with open(args.conf, encoding="utf-8", errors="replace") as fh:
            conf = read_conf(fh.read(MAX_FILE))

    def emit(line: dict) -> None:
        print(json.dumps(line), flush=True)

    db_path = Path(args.db)
    snapshot = None
    if not args.no_snapshot:
        # A BirdNET-Pi that's still running writes to birds.db: read a consistent copy (kept with the
        # station's own files while it is read), made without ever holding BirdNET-Pi up, and leave
        # the original alone.
        if args.json:
            emit({"message": "Copying BirdNET-Pi's database"})
        elif not args.since_last:
            print(named("  Copying BirdNET-Pi's database", old))
        snapshot = data.root / "imports" / f"birdnetpi-copy-{os.getpid()}.db"
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        try:
            copy_live(db_path, snapshot)
        except CopyFailed as exc:
            raise SystemExit(str(exc)) from exc
        db_path = snapshot
    if not names and settings.detection.model != "fake":
        from .models.labels import common_names

        try:
            names = common_names(settings.detection.model, data.model_dir(settings), language)
        except (OSError, ValueError):  # BirdNET's files aren't here yet: BirdNET-Pi's own names do
            names = {}

    try:
        con, repo = open_store(data)
        rule = EvidenceRule(
            min_conf=settings.detection.min_conf,
            min_hits=settings.detection.min_hits,
            single_hit_conf=settings.detection.single_hit_conf,
            slope=settings.detection.slope,
        )
        if args.since_last:
            report = catch_up(
                db_path,
                repo,
                timezone,
                clips_root=Path(args.clips) if args.clips else None,
                names=names,
                rule=rule,
                conf=conf,
                work=data.root / "imports",
                lines=settings.detection.lines,
            )
            print(f"  {named(caught_up_in_words(report), old)}")
            return 0
        report = import_birdnetpi(
            db_path,
            repo,
            timezone,
            clips_root=Path(args.clips) if args.clips else None,
            adopt=data.clips if args.adopt and args.clips else None,
            names=names,
            rule=rule,
            progress=(lambda msg: emit({"message": msg}))
            if args.json
            else (lambda msg: print(f"  {named(msg, old)}")),
            tick=(lambda phase, done, total: emit({"phase": phase, "done": done, "total": total}))
            if args.json
            else None,
            conf=conf,
            other_sounds=settings.detection.other_sounds,
            zone_from=zone_from,
            work=data.root / "imports",
            rejudge=args.rejudge,
            lines=settings.detection.lines,
        )
    finally:
        if snapshot is not None:
            snapshot.unlink(missing_ok=True)
    if args.json:
        emit({"report": report.__dict__})
    else:
        # Said in words, a sentence or two to a line, folded as the installer folds its own (the
        # numbers behind them are what --json gives).
        for line in in_words(report):
            print(textwrap.fill(named(line, old), 100, initial_indent="  ", subsequent_indent="    "))
    return 0


def cmd_keep_recordings(args: argparse.Namespace) -> int:
    from .importers.birdnetpi import keep_linked

    data = _data(args)
    con, _repo = open_store(data)

    def emit(line: dict) -> None:
        print(json.dumps(line), flush=True)

    kept = keep_linked(
        con,
        data.clips,
        tick=(lambda phase, done, total: emit({"phase": phase, "done": done, "total": total}))
        if args.json
        else None,
    )
    if args.json:
        emit({"report": kept})
    else:
        print(json.dumps(kept, indent=2))
    return 0


def cmd_sound_check(args: argparse.Namespace) -> int:
    from . import soundcheck

    return soundcheck.main(_data(args), as_json=args.json)


def cmd_demo(args: argparse.Namespace) -> int:
    from .demo import seed_demo

    data = _data(args)
    if not (args.live and data.db_path.exists()):
        made = seed_demo(data, days=args.days, with_clips=not args.no_clips, photos=not args.no_photos)
        print(
            f"Demo station 'Maple Lane' ready in {data.root}: {made['events']:,} events, {made['clips']} clips."
        )
    if not args.live:
        print(f'Open it with:  wrennie serve --data "{data.root}"   (or wrennie demo --live to hear it sing)')
        return 0
    return _demo_live(data, args)


def _demo_live(data: DataDir, args: argparse.Namespace) -> int:
    """Run the demo station live: a simulated microphone through the real engine, plus the app."""
    from .clips import ClipStore
    from .demo_live import NAMES, SynthMicrophone, demo_classifier
    from .engine import Engine

    settings = data.load()
    con, repo = open_store(data, starting=True)
    engine = Engine(
        repo,
        demo_classifier(),
        detector_config(settings),
        timezone=settings.location.timezone,
        clips=ClipStore(data.clips, settings.storage.clip_codec),
        names=NAMES,
        location=settings.location,
    )
    stop = threading.Event()
    mic = SynthMicrophone(timezone=settings.location.timezone)
    worker = threading.Thread(target=engine.run_live, args=([mic], stop), name="engine", daemon=True)
    worker.start()
    log.info("the simulated microphone is singing: new birds arrive every few seconds")
    try:
        _serve(data, args, live=engine.live_sources, bus=engine.bus)
    finally:
        stop.set()
        worker.join(timeout=10)
        con.close()
    return 0


def _password(args: argparse.Namespace, prompt: str = "Password: ") -> str:
    import getpass

    if args.password_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass(prompt)
    if getpass.getpass("Again: ") != first:
        raise SystemExit("The passwords didn't match.")
    return first


def model_speed(classifier, hop_seconds: float, sources: int = 1, seconds: float = 10.0) -> dict:
    """Time the model on this computer: how long one window takes (the middle one of as many as
    fit in ``seconds``), and what share that is of the time the station has for each."""
    import time

    import numpy as np

    window = 0.05 * np.random.default_rng(0).standard_normal(classifier.info.window_samples)
    window = window.astype(np.float32)[None, :]
    classifier.scores(window)  # (the first run sets the model up, and isn't like the rest)
    took: list[float] = []
    until = time.perf_counter() + seconds
    while len(took) < 5 or time.perf_counter() < until:
        began = time.perf_counter()
        classifier.scores(window)
        took.append(time.perf_counter() - began)
    middle = sorted(took)[len(took) // 2]
    return {"window_seconds": middle, "windows": len(took), "share": middle * max(1, sources) / hop_seconds}


def cmd_models(args: argparse.Namespace) -> int:
    """BirdNET's files: what's here (``status``), check the ones here (``check``), fetch the rest
    (``install``, from a pinned copy, each checked before use), or time the model on this computer
    (``speed``)."""
    from .models import install

    data = _data(args)
    settings = data.load()
    if settings.detection.model == "fake" and args.action != "speed":
        # (Tests, rehearsals and the demo: it listens for tones, and has nothing to download.)
        print("This station listens with the stand-in model (test tones), which needs no BirdNET.")
        return 0
    model_dir = data.model_dir(settings)
    files = install.wanted(settings)
    if args.action == "speed":
        from .runtime import load_detection

        try:
            classifier, _names, _where = load_detection(settings, data)
        except Exception as exc:  # the files or the runtime aren't here yet
            raise SystemExit(f"The model couldn't be started: {exc}") from exc
        det = settings.detection
        sources = sum(1 for s in settings.sources if s.enabled) or 1
        if args.json:
            print(json.dumps(model_speed(classifier, det.hop_seconds, sources, args.seconds)))
            return 0
        print(f"Timing {classifier.info.name} {classifier.info.version} for a few seconds…", flush=True)
        speed = model_speed(classifier, det.hop_seconds, sources, args.seconds)
        each, share = speed["window_seconds"], speed["share"]
        print(f"One three-second window takes {each * 1000:.0f} ms on this computer.")
        print(
            f"The station takes a fresh look every {det.hop_seconds:g} s"
            + (f" on each of {sources} microphones" if sources > 1 else "")
            + f", so listening uses about {share:.0%} of the time there is."
        )
        if share <= 0.6:
            print("It keeps up comfortably.")
        elif share <= 0.9:
            print(
                "It keeps up, without much to spare: other work on this computer may make it skip a little."
            )
        else:
            longest = next((h for h in (2.0, 3.0) if each * sources / h <= 0.6), None)
            print(
                "It can't keep up as it is set: the station would skip some of what it hears. "
                + (
                    f"A fresh look every {longest:g} s (Settings → Advanced) would do"
                    if longest
                    else "Even a look every 3 s is too often"
                )
                + (
                    "; so would the light model."
                    if det.model == "birdnet-3.0" and det.model_size == "full"
                    else "."
                )
            )
        return 0
    if args.action == "check":
        bad = install.verify(model_dir, files)
        for f in bad:
            print(f"  {install.file_state(model_dir, f):<9} {f.path}")
        print(
            "All of BirdNET's files are here and checked." if not bad else f"{len(bad)} file(s) to download."
        )
        return 0 if not bad else 1
    if args.action == "adopt":
        if not args.source:
            raise SystemExit("Where from? wrennie models adopt --from ~/BirdNET-Pi/model")
        result = install.adopt(model_dir, files, Path(args.source).expanduser())
        for path, what in result.items():
            print(f"  {what:<8} {path}")
        missing = [p for p, w in result.items() if w in ("missing", "wrong")]
        print(
            "All of BirdNET's files are here and checked."
            if not missing
            else f"{len(missing)} file(s) still to download."
        )
        return 0 if not missing else 1
    if args.action == "install":
        total = sum(f.size for f in files)
        about = install.ABOUT
        print(f"BirdNET, made by {about['makers']}.")
        print(f"Its files come from {about['origin']}, licensed {about['license']}.")
        done = [0]
        shown = [-1]

        def progress(n: int) -> None:
            done[0] += n
            pct = int(100 * done[0] / total) if total else 100
            if pct // 10 != shown[0]:
                shown[0] = pct // 10
                print(f"  {pct:3d}%  {done[0] / 1e6:.1f} of {total / 1e6:.1f} MB", flush=True)

        try:
            result = install.install(model_dir, files, progress=progress)
        except install.InstallError as exc:
            raise SystemExit(str(exc)) from exc
        fetched = sum(1 for v in result.values() if v == "fetched")
        print(f"Done: {fetched} downloaded, {len(result) - fetched} already here. They're in {model_dir}.")
        return 0
    status = install.status(model_dir, files)
    for f in status["files"]:
        print(f"  {f['state']:<9} {f['size'] / 1e6:6.1f} MB  {f['path']}")
    print(f"Model folder: {model_dir}")
    if not status["runtime"]:
        print("The software that runs BirdNET isn't installed (install Wrennie with its 'tflite' extra).")
    print(
        "Ready."
        if status["ready"]
        else f"To download: {status['download_bytes'] / 1e6:.1f} MB (wrennie models install)."
    )
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    """Back the station up now (``wrennie backup``), list its backups, or restore one."""
    from . import backup

    data = _data(args)
    if args.action == "list":
        for item in backup.listing(data):
            when = dt.datetime.fromtimestamp(item["created_utc_ms"] / 1000).strftime("%Y-%m-%d %H:%M")
            has = "  (contains passwords)" if backup.has_passwords(data.backups / item["name"]) else ""
            print(f"  {when}  {item['reason']:<9} {item['bytes'] / 1e6:8.1f} MB  {item['name']}{has}")
        return 0
    if args.action == "restore":
        if not args.file:
            raise SystemExit("Which backup? wrennie backup restore <file>")
        if backup.running(data):
            raise SystemExit("Wrennie is running on this station: stop it first, then restore.")
        path = Path(args.file)
        if not path.exists():
            path = data.backups / args.file
        if path.is_file():
            with open(path, "rb") as start:
                gzipped = start.read(2) == b"\x1f\x8b"
            if not gzipped:  # a full backup, with recordings
                return _restore_everything(data, path, args.yes)
        try:
            manifest = backup.check(path, data)
            if not args.yes:
                print(f"This puts back {manifest.get('station')!r} as it was at {manifest['created']} (UTC).")
                if (
                    input("Replace the station's database and settings with it? [y/N] ").strip().lower()
                    != "y"
                ):
                    return 1
            before = backup.restore(data, path)
        except backup.BackupError as exc:
            raise SystemExit(str(exc)) from exc
        print(
            f"Restored. What it replaced is kept in {before.name if before else 'nothing (the station was empty)'}."
        )
        return 0
    try:
        path = backup.make(data, args.reason, secrets=args.secrets)
    except backup.BackupError as exc:
        raise SystemExit(str(exc)) from exc
    print(f"Backed up to {path} ({path.stat().st_size / 1e6:,.1f} MB).")
    return 0


def _restore_everything(data: DataDir, path: Path, yes: bool) -> int:
    """Put a full backup (the .tar with recordings) in the station's place, from the command line."""
    from . import backup, fullbackup

    try:
        with open(path, "rb") as source:
            held = fullbackup.read_all(data, source)
        if not yes:
            print(
                f"This puts back {held.get('station')!r} as it was at {held.get('created')} (UTC), "
                f"with its {held.get('recordings', 0):,} recordings."
            )
            for line in fullbackup.shortfall(held):
                print(line)
            if (
                input("Replace the station's database, settings and recordings with it? [y/N] ")
                .strip()
                .lower()
                != "y"
            ):
                fullbackup.discard(data)
                return 1
        before = fullbackup.apply(data)
    except backup.BackupError as exc:
        raise SystemExit(str(exc)) from exc
    print(
        "Restored, recordings and all. The database and settings it replaced are kept in "
        f"{before.name if before else 'nothing (the station was empty)'}."
    )
    return 0


def cmd_user(args: argparse.Namespace) -> int:
    from .auth import AuthStore, PasswordRejected, clear_code
    from .timeutil import now_utc_ms

    data = _data(args)
    con, _ = open_store(data)
    store = AuthStore(con)
    try:
        if args.action == "list":
            for u in store.users():
                off = "  (turned off)" if u["disabled"] else ""
                print(f"{u['name']:<24} {u['role']:<8} {u['display_name']}{off}")
            return 0
        if not args.name:
            raise SystemExit(f"Say whose account: wrennie user {args.action} NAME")
        found = next((u for u in store.users() if u["name"].lower() == args.name.lower()), None)
        now = now_utc_ms()
        if args.action == "add":
            store.add_user(
                args.name, _password(args), role=args.role, display_name=args.display_name, now_ms=now
            )
            store.audit("person_added", now_ms=now, name=args.name, role=args.role, via="command line")
            if len(store.users()) == 1:
                clear_code(data.root)  # the station has its first account: no setup code needed now
            print(f"{args.name} can sign in now, as {args.role}.")
        elif found is None:
            raise SystemExit(f"No one signs in as {args.name}.")
        elif args.action == "passwd":
            store.set_password(found["id"], _password(args, "New password: "), now_ms=now)
            store.end_sessions(found["id"])
            store.audit("password_changed", now_ms=now, user_id=found["id"], via="command line")
            print(f"{args.name}'s password is changed, and they're signed out everywhere.")
        elif args.action == "remove":
            store.remove_user(found["id"])
            store.audit(
                "person_removed",
                now_ms=now,
                person=found["id"],
                name=found.get("display_name") or args.name,
                via="command line",
            )
            print(f"{args.name} can no longer sign in.")
    except (ValueError, PasswordRejected) as exc:
        raise SystemExit(str(exc)) from exc
    finally:
        con.close()
    return 0


def cmd_snapshot(args: argparse.Namespace) -> int:
    from .insights import snapshots

    data = _data(args)
    con, _ = open_store(data)
    con.close()
    done = snapshots.run(data)
    if args.json:
        print(json.dumps(done))
    else:
        print(
            f"Insights worked out in {done['seconds']} s and stored in {done['store_ms']} ms (generation {done['generation']})."
        )
    return 0


def cmd_db(args: argparse.Namespace) -> int:
    from .store import connect, migrate, schema_version

    data = _data(args)
    con = connect(data.db_path)
    if args.action == "migrate":
        before, after = migrate(con, backup_dir=data.backups)
        print(f"schema {before} -> {after}")
    else:
        counts = {
            t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in ("species", "events", "clips", "reviews", "daily_species")
            if con.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (t,)).fetchone()
        }
        print(
            json.dumps({"path": str(data.db_path), "schema_version": schema_version(con), **counts}, indent=2)
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wrennie", description=f"{PRODUCT}: a 24/7 bird-sound station.")
    parser.add_argument("--version", action="version", version=f"wrennie {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug logging")
    sub = parser.add_subparsers(dest="command", required=True)

    def with_data(p: argparse.ArgumentParser) -> argparse.ArgumentParser:
        p.add_argument("--data", help="station data folder (default: $WRENNIE_DATA or your user data folder)")
        return p

    p = with_data(sub.add_parser("init", help="create or update a station"))
    p.add_argument("--name")
    p.add_argument("--lat", type=float)
    p.add_argument("--lon", type=float)
    p.add_argument("--tz", help="IANA time zone, for example America/Chicago")
    p.add_argument(
        "--found",
        action="store_true",
        help="the place and time zone given are what an installer found on the computer: for a new "
        "station, never over what its owner has set in the app since",
    )
    p.add_argument("--model", choices=["birdnet-3.0", "fake"])
    p.add_argument(
        "--model-size",
        choices=["full", "light"],
        help="which build of BirdNET+ V3.0 a new station listens with (light: for a small computer)",
    )
    p.add_argument("--mic", help="ALSA device for the first microphone, for example plughw:CARD=Device")
    p.add_argument(
        "--stream", help="listen to a stream instead, for example BirdNET-Pi's http://127.0.0.1:8000/stream"
    )
    p.add_argument("--stream-name", default="BirdNET-Pi", help="the stream's name (default: BirdNET-Pi)")
    p.add_argument(
        "--keep-free-gb",
        type=float,
        help="keep at least this much of the disk free, in GB: new recordings aren't kept below it "
        "(it is only ever raised)",
    )
    p.add_argument("--classic-url", help="where the old BirdNET-Pi app is, for a link back to it")
    p.set_defaults(func=cmd_init)

    p = with_data(sub.add_parser("analyze", help="detect birds in a recording"))
    p.add_argument("file")
    p.add_argument(
        "--start", help="when the recording began, local ISO time (default: from the file name or date)"
    )
    p.add_argument("--model", choices=["birdnet-3.0", "fake"])
    p.add_argument("--hop", type=float, help="seconds between analysis windows (default from settings: 1.5)")
    p.add_argument("--min-conf", type=float)
    p.add_argument("--no-clips", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_analyze)

    p = with_data(sub.add_parser("run", help="listen live and record detections"))
    p.set_defaults(func=cmd_run)

    for name, func, help_text in (
        ("serve", cmd_serve, "serve the app and its API"),
        ("up", cmd_up, "listen live and serve the app in one process"),
    ):
        p = with_data(sub.add_parser(name, help=help_text))
        p.add_argument("--host", default="127.0.0.1")
        p.add_argument("--port", type=int, default=8390)
        p.add_argument("--web", help="built web app folder (default: $WRENNIE_WEB_DIR or web/build)")
        p.add_argument("--no-web", action="store_true", help="serve only the API")
        p.set_defaults(func=func)

    p = with_data(
        sub.add_parser("import-birdnetpi", help="import a BirdNET-Pi or Enhanced station's history")
    )
    p.add_argument("--db", required=True, help="path to a copy of birds.db")
    p.add_argument("--clips", help="BirdNET-Pi's Extracted folder, to link existing clips (optional)")
    p.add_argument(
        "--adopt",
        action="store_true",
        help="move the recordings under --clips into the station's own folder instead of linking them "
        "where they lie (for a copy of that folder: the files leave it)",
    )
    p.add_argument("--tz", help="the old station's time zone, for example America/Chicago")
    p.add_argument(
        "--computer-zone",
        action="store_true",
        help="read its times in this computer's own time zone (a BirdNET-Pi on this computer kept them so); "
        "--tz or the station's zone when that can't be told",
    )
    p.add_argument(
        "--conf", help="its birdnet.conf, to know the model it ran and how its recordings were cut"
    )
    p.add_argument(
        "--names", help="a BirdNET model folder with l18n/labels_<language>.json, for current common names"
    )
    p.add_argument("--json", action="store_true", help="report progress as JSON lines (for the app)")
    p.add_argument(
        "--since-last",
        action="store_true",
        help="only what it heard since its history was brought in (the installer's, once the station has "
        "moved): works beside a station that runs",
    )
    p.add_argument(
        "--snapshot",
        action="store_true",
        help="read a consistent copy of a birds.db that's still in use (always done now, unless --no-snapshot)",
    )
    p.add_argument(
        "--no-snapshot",
        action="store_true",
        help="read the file where it is: a copy nothing else writes to (an uploaded one)",
    )
    p.add_argument(
        "--rejudge",
        action="store_true",
        help="judge the history by this station's own rule instead of counting what BirdNET-Pi counted: "
        "what was heard faintly or only once waits for a yes",
    )
    p.set_defaults(func=cmd_import)

    p = with_data(
        sub.add_parser(
            "keep-recordings",
            help="keep copies of the recordings that play from a BirdNET-Pi's folder, so they stay when it is gone",
        )
    )
    p.add_argument("--json", action="store_true", help="report progress as JSON lines (for the app)")
    p.set_defaults(func=cmd_keep_recordings)

    p = with_data(
        sub.add_parser(
            "sound-check",
            help="listen again to the recordings that haven't been checked, for sounds that aren't birds",
        )
    )
    p.add_argument("--json", action="store_true", help="say what was done as JSON (for the station)")
    p.set_defaults(func=cmd_sound_check)

    p = with_data(sub.add_parser("demo", help="create the Maple Lane demo station"))
    p.add_argument("--days", type=int, default=400, help="days of history (default: a year and a month)")
    p.add_argument("--no-clips", action="store_true")
    p.add_argument(
        "--no-photos",
        action="store_true",
        help="don't fetch the birds' photos (for tests, or with no internet)",
    )
    p.add_argument(
        "--live", action="store_true", help="run it live with a simulated microphone and open the app"
    )
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8390)
    p.add_argument("--web", help="built web app folder (default: $WRENNIE_WEB_DIR or web/build)")
    p.add_argument("--no-web", action="store_true", help="serve only the API")
    p.set_defaults(func=cmd_demo)

    p = with_data(sub.add_parser("backup", help="back the station up now, list its backups, or restore one"))
    p.add_argument("action", choices=["now", "list", "restore"], nargs="?", default="now")
    p.add_argument("file", nargs="?", help="the backup to restore (a file, or a name in the backups folder)")
    p.add_argument("--reason", choices=["manual", "update", "migration"], default="manual")
    p.add_argument("--secrets", action="store_true", help="include secrets.json (stream passwords, tokens)")
    p.add_argument("--yes", action="store_true", help="restore without asking")
    p.set_defaults(func=cmd_backup)

    p = with_data(
        sub.add_parser(
            "models",
            help="BirdNET's files: status, check the ones here, install the rest, or time the model here (speed)",
        )
    )
    p.add_argument(
        "action", choices=["status", "check", "install", "adopt", "speed"], nargs="?", default="status"
    )
    p.add_argument("--json", action="store_true", help="speed: the numbers alone")
    p.add_argument("--seconds", type=float, default=10.0, help="speed: how long to time it for (default 10)")
    p.add_argument(
        "--from", dest="source", help="adopt: a folder holding BirdNET's files (a BirdNET-Pi's model folder)"
    )
    p.set_defaults(func=cmd_models)

    p = with_data(sub.add_parser("user", help="the people who can sign in: add, passwd, remove, list"))
    p.add_argument("action", choices=["add", "passwd", "remove", "list"])
    p.add_argument("name", nargs="?")
    p.add_argument("--role", choices=["admin", "member", "viewer"], default="admin")
    p.add_argument("--display-name")
    p.add_argument("--password-stdin", action="store_true", help="read the password from standard input")
    p.set_defaults(func=cmd_user)

    p = with_data(
        sub.add_parser(
            "snapshot", help="work out the Insights pages now (the app does this every 15 minutes)"
        )
    )
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_snapshot)

    p = with_data(sub.add_parser("db", help="database information and maintenance"))
    p.add_argument("action", choices=["info", "migrate"], nargs="?", default="info")
    p.set_defaults(func=cmd_db)
    return parser


def main(argv: list[str] | None = None) -> int:
    from . import logs

    args = build_parser().parse_args(argv)
    logs.setup(verbose=args.verbose)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
