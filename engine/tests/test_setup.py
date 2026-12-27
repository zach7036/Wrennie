"""Getting a station ready: BirdNET's files fetched and checked, a station that waits for them
while serving the app, a BirdNET-Pi history brought in from the app, and the end of setup."""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import threading
import urllib.error

import pytest

from tests.conftest import signed_in
from tests.test_importer import DETECTIONS, make_birdnetpi
from wrennie.api import create_app
from wrennie.models import install
from wrennie.models.install import Installer, InstallError, ModelFile
from wrennie.runtime import Listener, model_problem
from wrennie.settings import DataDir, Location, Settings
from wrennie.store import Repository, connect, migrate
from wrennie.timeutil import to_utc_ms, zone

NOW = to_utc_ms(dt.datetime(2026, 9, 28, 8, 41, tzinfo=zone("America/Chicago")))


def file(path: str, content: bytes) -> ModelFile:
    return ModelFile(path, len(content), hashlib.sha256(content).hexdigest(), f"https://birdnet.test/{path}")


class Answer(io.BytesIO):
    """What a server sends back: the bytes, and the status and headers a part of a file comes with."""

    def __init__(self, content: bytes, status: int = 200, headers: dict | None = None) -> None:
        super().__init__(content)
        self.status = status
        self.headers = headers or {}


class Server:
    """Stands in for the internet: serves ``files`` by address (a part of one when a part is asked
    for, unless ``parts`` is off) and counts the requests and the bytes sent."""

    def __init__(self, files: dict[str, bytes], fail_first: int = 0, parts: bool = True) -> None:
        self.files = files
        self.requests: list[str] = []
        self.agents: list[str | None] = []
        self.sent = 0
        self.fail_first = fail_first
        self.parts = parts

    def __call__(self, asked, timeout: float = 30):
        url = getattr(asked, "full_url", asked)  # an address, or a request for one
        header = asked.get_header if hasattr(asked, "get_header") else lambda _name: None
        self.requests.append(url)
        self.agents.append(header("User-agent"))
        if self.fail_first:
            self.fail_first -= 1
            raise urllib.error.URLError("temporary failure in name resolution")
        for name, content in self.files.items():
            if url.split("?")[0].endswith(name):
                span = header("Range")
                if span and self.parts:
                    first, last = (int(n) for n in span.removeprefix("bytes=").split("-"))
                    part = content[first : last + 1]
                    self.sent += len(part)
                    said = f"bytes {first}-{first + len(part) - 1}/{len(content)}"
                    return Answer(part, 206, {"Content-Range": said})
                self.sent += len(content)
                return Answer(content)
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)


MODEL = b"model bytes " * 1000
LABELS = b"Cardinalis cardinalis_Northern Cardinal\n" * 10
FILES = [
    file("model.tflite", MODEL),
    file("l18n/labels.txt", LABELS),
]


def test_files_are_fetched_checked_and_recorded(tmp_path):
    server = Server({"model.tflite": MODEL, "labels.txt": LABELS})
    seen = []
    done = install.install(tmp_path, FILES, opener=server, progress=seen.append)
    assert done == {"model.tflite": "fetched", "l18n/labels.txt": "fetched"}
    assert (tmp_path / "model.tflite").read_bytes() == MODEL and sum(seen) == len(MODEL) + len(LABELS)
    assert install.ready(tmp_path, FILES) and install.status(tmp_path, FILES)["download_bytes"] == 0
    assert not list(tmp_path.rglob("*.partial"))
    # a second time, nothing is fetched
    assert install.install(tmp_path, FILES, opener=server) == {
        "model.tflite": "kept",
        "l18n/labels.txt": "kept",
    }
    assert len(server.requests) == 2


def test_a_file_that_doesnt_match_is_never_used(tmp_path):
    server = Server({"model.tflite": MODEL[:-1] + b"X", "labels.txt": LABELS})
    with pytest.raises(InstallError, match="didn't match"):
        install.install(tmp_path, FILES, opener=server)
    assert not (tmp_path / "model.tflite").exists() and not list(tmp_path.rglob("*.partial"))
    assert install.status(tmp_path, FILES)["files"][0]["state"] == "missing"


def test_a_download_that_is_cut_short_is_tried_again(tmp_path, monkeypatch):
    """A connection that is cut ends like a file does, only sooner. It used to count as the wrong
    file, which no other try was spent on: one dropped connection, and a station had no BirdNET."""
    monkeypatch.setattr(install.threading.Event, "wait", lambda self, _s=None: self.is_set())
    server = Server({"model.tflite": MODEL, "labels.txt": LABELS})
    cut = []

    def opener(asked, timeout: float = 30):
        answer = server(asked, timeout)
        if len(cut) < 2 and len(answer.getvalue()) == len(MODEL):
            cut.append(1)
            return Answer(answer.getvalue()[: len(MODEL) // 2])
        return answer

    seen = []
    assert install.install(tmp_path, FILES, opener=opener, progress=seen.append)["model.tflite"] == "fetched"
    assert len(cut) == 2 and (tmp_path / "model.tflite").read_bytes() == MODEL
    assert sum(seen) == len(MODEL) + len(LABELS)  # (what was fetched for nothing isn't counted as progress)
    # Cut short every time, it says so, and leaves nothing behind.
    half = Server({"model.tflite": MODEL[: len(MODEL) // 2], "labels.txt": LABELS})
    with pytest.raises(InstallError, match="stopped after"):
        install.install(tmp_path / "other", FILES, opener=half, attempts=2)
    assert len(half.requests) == 2 and not list((tmp_path / "other").rglob("*.partial"))


def test_files_already_here_are_checked_not_fetched(tmp_path):
    (tmp_path / "l18n").mkdir()
    (tmp_path / "model.tflite").write_bytes(MODEL)  # copied from a BirdNET-Pi, say
    (tmp_path / "l18n" / "labels.txt").write_bytes(LABELS[:-1] + b"?")  # the right size, wrong bytes
    assert [f["state"] for f in install.status(tmp_path, FILES)["files"]] == ["unchecked", "unchecked"]
    assert install.verify(tmp_path, FILES) == [FILES[1]]  # the model checks out; the labels don't
    seen = []
    server = Server({"labels.txt": LABELS})
    assert install.install(tmp_path, FILES, opener=server, progress=seen.append) == {
        "model.tflite": "kept",
        "l18n/labels.txt": "fetched",
    }
    assert sum(seen) == len(MODEL) + len(LABELS)  # the failed check isn't counted twice
    assert server.requests == [FILES[1].address]


def test_a_dropped_connection_is_tried_again_and_explained(tmp_path):
    server = Server({"model.tflite": MODEL, "labels.txt": LABELS}, fail_first=1)
    install.install(tmp_path, FILES, opener=server, attempts=2)
    assert install.ready(tmp_path, FILES)
    offline = Server({}, fail_first=99)
    with pytest.raises(InstallError, match="couldn't reach the internet"):
        install.install(tmp_path / "other", FILES, opener=offline, attempts=2)


def test_the_installer_works_in_the_background(tmp_path):
    gate = threading.Event()

    def slow(url, timeout=30):
        gate.wait(5)
        return Server({"model.tflite": MODEL, "labels.txt": LABELS})(url)

    installer = Installer(opener=slow)
    assert installer.start(tmp_path, FILES)
    assert not installer.start(tmp_path, FILES)  # one at a time
    assert installer.state()["running"]
    gate.set()
    installer.wait(10)
    state = installer.state()
    assert not state["running"] and state["error"] is None and state["done_bytes"] == state["total_bytes"]


def test_the_manifest_matches_the_model_code():
    from wrennie.models import birdnet3

    settings = Settings()
    assert settings.detection.model == "birdnet-3.0" and settings.detection.model_size == "full"
    assert {size: f.path for size, f in install.V3_AUDIO.items()} == birdnet3.MODEL_FILES
    assert [f.path for f in install.wanted(settings)] == [
        birdnet3.MODEL_FILES["full"],
        birdnet3.LABELS_FILE,
        birdnet3.GEO_FILE,
        birdnet3.GEO_LABELS_FILE,
        "MODEL_LICENSE.txt",
        "ACCEPTABLE_USE.txt",
    ]
    assert [f.path for f in install.core(settings)] == [birdnet3.MODEL_FILES["full"], birdnet3.LABELS_FILE]
    assert sum(f.size for f in install.wanted(settings)) == 200_091_689  # about 200 MB, as the app says
    settings.detection.model_size = "light"
    assert install.wanted(settings)[0].path == birdnet3.MODEL_FILES["light"]
    assert sum(f.size for f in install.wanted(settings)) == 98_645_909
    # every one is checked by its own hash; the classifier comes from its release, the location
    # model (Geomodel V4.1, the same for both classifiers) from its own
    assert all(f.sha256 for f in install.wanted(settings))
    assert all(f.address.startswith(install.GEO_SOURCE) for f in install.GEO)
    assert all(
        f.address.startswith(install.V3_SOURCE) for f in install.wanted(settings) if f not in install.GEO
    )
    assert "cy" in birdnet3.LANGUAGES and install.ABOUT["license"] == "Apache 2.0"


def test_v3_files_are_asked_for_by_name_from_the_release(tmp_path):
    model = b"the model " * 500
    f = ModelFile(
        "BirdNET+_V3.0.tflite",
        len(model),
        sha256=hashlib.sha256(model).hexdigest(),
        address=install._v3("BirdNET+_V3.0.tflite"),
    )
    assert f.address == "https://zenodo.org/records/24362980/files/BirdNET%2B_V3.0.tflite?download=1"
    server = Server({"BirdNET%2B_V3.0.tflite": model})
    assert install.install(tmp_path, [f], opener=server) == {"BirdNET+_V3.0.tflite": "fetched"}
    assert (tmp_path / "BirdNET+_V3.0.tflite").read_bytes() == model
    # checked once, its hash is known without reading it through again; changed, it is not
    assert install.recorded_sha256(tmp_path, f) == f.sha256
    (tmp_path / "BirdNET+_V3.0.tflite").write_bytes(model + b"?")
    assert install.recorded_sha256(tmp_path, f) is None


# -- a station waits for BirdNET, serving the app meanwhile -------------------------------------


@pytest.fixture
def fresh(tmp_path, monkeypatch) -> DataDir:
    monkeypatch.delenv("WRENNIE_MODEL_DIR", raising=False)  # a new station's own (empty) models folder
    data = DataDir(tmp_path / "fresh")
    data.save(Settings(station_name="Oak Hill"))
    con = connect(data.db_path)
    migrate(con)
    con.close()
    return data


def test_a_station_without_birdnet_waits_and_says_why(fresh, monkeypatch):
    monkeypatch.setattr(install, "runtime_available", lambda: True)
    assert model_problem(fresh.load(), fresh)[0] == "model"
    con = connect(fresh.db_path)
    listener = Listener(fresh, Repository(con))
    stop = threading.Event()
    worker = threading.Thread(target=listener.run, args=(stop,))
    worker.start()
    watching = connect(
        fresh.db_path
    )  # (a connection of the test's own: the listener's is in use on its thread)
    try:
        for _ in range(100):
            status = watching.execute("SELECT value FROM meta WHERE key = 'engine.status'").fetchone()
            if status:
                break
            stop.wait(0.05)
    finally:
        stop.set()
        worker.join(10)
        watching.close()
    body = json.loads(status[0])
    assert (
        body["waiting"] == "model"
        and "hasn't been downloaded yet, so birds can't be identified" in body["message"]
    )
    assert listener.engine is None and listener.live_sources() == []
    con.close()

    admin = signed_in(create_app(fresh), fresh)
    assert admin.get("/api/v2/health").json()["status"] == "waiting"


def test_no_runtime_is_explained():
    settings = Settings()
    problem = (
        model_problem(settings, DataDir("unused")) if not install.runtime_available() else ("runtime", "")
    )
    assert problem[0] == "runtime"


# -- the setup routes --------------------------------------------------------------------------


def test_model_files_from_the_app(fresh, monkeypatch):
    app = create_app(fresh, clock=lambda: NOW)
    admin, viewer = signed_in(app, fresh), signed_in(app, fresh, "viewer")
    assert viewer.get("/api/v2/models").status_code == 403
    body = admin.get("/api/v2/models").json()
    assert not body["ready"] and body["download_bytes"] == 200_091_689 and body["license"] == "Apache 2.0"
    assert body["model"] == "birdnet-3.0" and "zenodo" in body["origin"]
    # Which build of it, for the app to say (nobody should take the light one for the full one),
    # and whether a BirdNET-Pi is on the computer (its owner is told this is BirdNET still).
    assert body["size"] == "full" and body["beside"] is False
    # Nothing leaves this test for the internet: the station's installer gets a stand-in that serves
    # the wrong bytes, and the files are refused.
    app.state.wrennie.models = Installer(
        opener=Server({".tflite": b"nope", ".csv": b"nope", ".txt": b"nope"})
    )
    assert admin.post("/api/v2/models/install").status_code == 202
    app.state.wrennie.models.wait(10)
    state = admin.get("/api/v2/models").json()["install"]
    assert (
        not state["running"] and "larger than it should be" not in (state["error"] or "") and state["error"]
    )
    assert not list(fresh.models.rglob("*.tflite"))


def test_bringing_in_a_birdnetpi_station(fresh, tmp_path):
    settings = fresh.load()
    settings.location = Location(latitude=38.63, longitude=-90.2, timezone="America/Chicago")
    fresh.save(settings)
    old = tmp_path / "birds.db"
    make_birdnetpi(old)
    app = create_app(fresh, clock=lambda: NOW)
    admin = signed_in(app, fresh)

    wrong = admin.post("/api/v2/import/birdnetpi", content=b"hello, not a database" * 10)
    assert wrong.status_code == 422 and "birds.db" in wrong.json()["detail"]
    started = admin.post("/api/v2/import/birdnetpi", content=old.read_bytes())
    assert (
        started.status_code == 202
        and started.json()["running"]
        and started.json()["total"] == len(DETECTIONS)
    )
    app.state.wrennie.importer.wait(120)
    state = admin.get("/api/v2/import/birdnetpi").json()
    assert state["phase"] == "done" and state["error"] is None, state
    assert state["report"]["detections"] == len(DETECTIONS) and state["report"]["events"] >= 3
    assert not list(
        (fresh.root / "imports").iterdir()
    )  # the uploaded copy is gone; the original is untouched
    assert old.exists()
    con = connect(fresh.db_path)
    assert con.execute("SELECT count(*) FROM events").fetchone()[0] == state["report"]["events"]
    assert con.execute(
        "SELECT 1 FROM meta WHERE key = 'jobs.poke.snapshot'"
    ).fetchone()  # Insights redone soon
    con.close()


def test_history_needs_the_station_placed_first(fresh, tmp_path):
    admin = signed_in(create_app(fresh, clock=lambda: NOW), fresh)
    old = tmp_path / "birds.db"
    make_birdnetpi(old)
    refused = admin.post("/api/v2/import/birdnetpi", content=old.read_bytes())
    assert refused.status_code == 422 and "time zone" in refused.json()["detail"]


def test_finishing_setup(fresh):
    app = create_app(fresh, clock=lambda: NOW)
    admin, member = signed_in(app, fresh), signed_in(app, fresh, "member")
    assert admin.get("/api/v2/auth/me").json()["setup_finished"] is False
    assert "setup_finished" not in member.get("/api/v2/auth/me").json()
    assert member.post("/api/v2/setup/finish").status_code == 403
    assert admin.post("/api/v2/setup/finish").status_code == 200
    assert admin.get("/api/v2/auth/me").json()["setup_finished"] is True


def test_a_station_set_up_beside_a_birdnetpi(tmp_path, capsys):
    """What the installer asks of ``wrennie init`` beside a BirdNET-Pi: its live stream, said outright,
    and room left on the disk so BirdNET-Pi never fills it to where it deletes its oldest recordings."""
    from wrennie.cli import main

    station = DataDir(tmp_path / "wrennie")
    told = ["init", "--data", str(station.root), "--tz", "America/Chicago"]
    stream = ["--stream", "http://127.0.0.1:8000/stream", "--stream-name", "BirdNET-Pi"]
    assert main([*told, *stream, "--keep-free-gb", "4.03"]) == 0
    settings = station.load()
    assert [(s.name, s.kind, s.url) for s in settings.sources] == [
        ("BirdNET-Pi", "stream", "http://127.0.0.1:8000/stream")
    ]
    assert settings.storage.min_free_gb == 4.0
    # Run again: what the station has is kept, and the room kept is only ever raised.
    yard = settings.sources[0].model_copy(update={"name": "Yard", "kind": "alsa", "url": ""})
    station.save(settings.model_copy(update={"sources": [yard]}))
    assert main([*told, *stream, "--keep-free-gb", "1.5"]) == 0
    again = station.load()
    assert [s.name for s in again.sources] == ["Yard"] and again.storage.min_free_gb == 4.0
    assert main([*told, "--keep-free-gb", "6.2"]) == 0 and station.load().storage.min_free_gb == 6.2
    capsys.readouterr()


def test_run_again_the_installer_leaves_the_place_its_owner_set(tmp_path, capsys):
    """The installer tells a station the computer's time zone and the place an older app had. That is
    for a new station: run again, it must not put them back over what the owner set in the app."""
    from wrennie.cli import main

    def place(data):
        where = data.load().location
        return where.latitude, where.longitude, where.timezone

    def moved(data, **to):
        settings = data.load()
        data.save(settings.model_copy(update={"location": settings.location.model_copy(update=to)}))

    station = DataDir(tmp_path / "wrennie")
    found = ["init", "--data", str(station.root), "--found", "--tz", "America/Chicago"]
    there = ["--lat", "38.6", "--lon", "-90.2"]
    assert main([*found, *there]) == 0
    assert place(station) == (38.6, -90.2, "America/Chicago")
    # Its owner moves it in the app; the installer, run again, finds what it found before.
    moved(station, latitude=44.9, longitude=-93.2, timezone="America/Denver")
    assert main([*found, *there]) == 0
    assert place(station) == (44.9, -93.2, "America/Denver")
    # A station that still has no place takes the one found; its time zone stays its owner's.
    moved(station, latitude=None, longitude=None)
    assert main([*found, *there]) == 0
    assert place(station) == (38.6, -90.2, "America/Denver")
    # Told by hand, a station is changed as asked.
    assert main(["init", "--data", str(station.root), "--lat", "40.0", "--lon", "-80.0", "--tz", "UTC"]) == 0
    assert place(station) == (40.0, -80.0, "UTC")
    capsys.readouterr()


def test_a_small_computer_starts_with_the_light_model(tmp_path, capsys):
    """The installer says which build of BirdNET+ V3.0 the computer can carry. That is for a new
    station: one that has its settings keeps the size its owner chose."""
    from wrennie.cli import main

    small = DataDir(tmp_path / "small")
    assert main(["init", "--data", str(small.root), "--model-size", "light"]) == 0
    assert small.load().detection.model_size == "light"
    assert install.wanted(small.load())[0] == install.V3_AUDIO["light"]  # the file it will fetch
    # Run again on a bigger computer (or after its owner chose): left as it is.
    assert main(["init", "--data", str(small.root), "--model-size", "full"]) == 0
    assert small.load().detection.model_size == "light"
    roomy = DataDir(tmp_path / "roomy")
    assert main(["init", "--data", str(roomy.root), "--model-size", "full"]) == 0
    assert roomy.load().detection.model_size == "full"
    assert roomy.load().weather is True  # (the weather record: on as a station comes)
    capsys.readouterr()


def test_the_command_line_checks_and_downloads_only_what_a_station_needs(fresh, capsys, monkeypatch):
    """What the installer runs: ``models check`` says whether BirdNET is to download, and ``models
    install`` downloads it. A station on the stand-in model (a rehearsal, the demo) needs none, so
    nothing is asked of the internet for it."""
    from wrennie.cli import main

    asked = []
    monkeypatch.setattr(install, "install", lambda *a, **k: asked.append(a) or {})
    where = ["--data", str(fresh.root)]
    assert main(["models", "check", *where]) == 1  # (a new station: nothing is here yet)
    assert "to download" in capsys.readouterr().out
    assert main(["models", "install", *where]) == 0 and len(asked) == 1
    assert "downloaded" in capsys.readouterr().out
    settings = fresh.load()
    settings.detection.model = "fake"
    fresh.save(settings)
    assert main(["models", "check", *where]) == 0
    assert main(["models", "install", *where]) == 0 and len(asked) == 1  # (nothing more was asked)
    assert "needs no BirdNET" in capsys.readouterr().out


def test_a_second_port_is_answered_on_when_the_service_is_told_one():
    """Once Wrennie has taken over from a BirdNET-Pi it answers on port 80 too
    (``WRENNIE_ALSO_PORT``). A port that can't be had never stops the app coming up on its own."""
    import socket

    from wrennie.cli import also_listening

    assert also_listening("127.0.0.1", 8390, None) is None
    assert also_listening("127.0.0.1", 8390, "") is None
    assert also_listening("127.0.0.1", 8390, "eighty") is None
    assert also_listening("127.0.0.1", 8390, "70000") is None
    assert also_listening("127.0.0.1", 8390, "8390") is None  # its own port: nothing to add
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen(1)
    port = taken.getsockname()[1]
    try:
        assert also_listening("127.0.0.1", 8390, str(port)) is None  # something else has it
    finally:
        taken.close()
    free = also_listening("127.0.0.1", 8390, str(port))
    try:
        assert free is not None and free.getsockname()[1] == port
    finally:
        if free is not None:
            free.close()


def test_birdnet_files_can_come_from_a_birdnetpi(tmp_path):
    birdnetpi = tmp_path / "BirdNET-Pi" / "model"
    (birdnetpi / "l18n").mkdir(parents=True)
    (birdnetpi / "model.tflite").write_bytes(MODEL)  # the same file BirdNET-Pi already has
    (birdnetpi / "l18n" / "labels.txt").write_bytes(b"not the labels")
    station = tmp_path / "station" / "models"
    result = install.adopt(station, FILES, birdnetpi)
    assert result == {"model.tflite": "copied", "l18n/labels.txt": "wrong"}
    assert install.file_state(station, FILES[0]) == "ready"  # checked on the way in
    assert (birdnetpi / "model.tflite").exists()  # BirdNET-Pi's own copy is left where it was
    assert install.adopt(station, FILES, birdnetpi)["model.tflite"] == "kept"


def test_importing_from_a_birdnetpi_that_is_still_running(tmp_path):
    import json
    import sqlite3
    import subprocess
    import sys

    old = tmp_path / "birds.db"
    make_birdnetpi(old)
    holder = sqlite3.connect(old)  # BirdNET-Pi has it open
    holder.execute("BEGIN IMMEDIATE")  # ...and is writing
    data = DataDir(tmp_path / "wrennie")
    data.save(Settings(location=Location(latitude=38.6, longitude=-90.2, timezone="America/Chicago")))
    try:
        done = subprocess.run(
            [sys.executable, "-m", "wrennie", "import-birdnetpi", "--db", str(old), "--snapshot", "--json",
             "--data", str(data.root)],
            capture_output=True, text=True, timeout=120,
        )  # fmt: skip
    finally:
        holder.rollback()
        holder.close()
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout.strip().splitlines()[-1])["report"]
    assert report["detections"] == len(DETECTIONS)
