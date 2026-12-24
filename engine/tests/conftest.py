from __future__ import annotations

import numpy as np
import pytest

from wrennie.models.fake import noise, tone
from wrennie.settings import DataDir
from wrennie.store import Repository, connect, migrate

RATE = 48000


def with_labels(model_dir, names: dict[str, str], groups: dict[str, str] | None = None, **languages) -> None:
    """BirdNET+ V3.0's labels file, as fetching the model leaves it on a station: these classes in
    this order, named in English, and in other languages where ``languages`` gives names (say
    ``de={"Turdus merula": "Amsel"}``). Every class is a bird unless ``groups`` says otherwise."""
    import csv

    from wrennie.models.birdnet3 import LABELS_FILE

    model_dir.mkdir(parents=True, exist_ok=True)
    head = ["ix", "birdnet_id", "scientific_name", "common_name", "taxon_group", "inat_id", "ebird_code"]
    with open(model_dir / LABELS_FILE, "w", encoding="utf-8", newline="") as fh:
        out = csv.writer(fh)
        out.writerow([*head, "common_name_en", *(f"common_name_{code}" for code in languages)])
        for i, (sci, english) in enumerate(names.items()):
            group = (groups or {}).get(sci, "Aves")
            own = [languages[code].get(sci, "") for code in languages]
            out.writerow([i, f"BN{i + 1:05d}", sci, english, group, "", "", english, *own])


@pytest.fixture
def data(tmp_path) -> DataDir:
    return DataDir(tmp_path / "station")


@pytest.fixture
def repo(data):
    con = connect(data.db_path)
    migrate(con)
    yield Repository(con)
    con.close()


def scene(seconds: float, segments: list[tuple[float, float, float, float]], seed: int = 0) -> np.ndarray:
    """Background noise with tones: each segment is (start s, end s, frequency Hz, amplitude)."""
    audio = noise(seconds, RATE, seed=seed)
    for start, end, freq, amp in segments:
        a, b = round(start * RATE), round(end * RATE)
        audio[a:b] += tone(freq, (b - a) / RATE, RATE, amp)[: b - a]
    return audio


def likely_here(repo: Repository, birds: dict, *, known=(), near=()) -> None:
    """Give a test station the numbers BirdNET's location model would: how likely each bird,
    (scientific, common), is at its place, all year or in each week of it ({week: chance}); the
    scientific names of birds the model knows and gives nothing there (``known``); and which of
    those it expects somewhere within reach of the station (``near``)."""
    rows = []
    for (sci, common), chance in birds.items():
        weeks = chance if isinstance(chance, dict) else dict.fromkeys(range(1, 49), chance)
        rows += [(week, sci, common, c) for week, c in weeks.items() if c >= 0.01]
    repo.replace_expected(rows, known=[*(sci for sci, _ in birds), *known])
    repo.replace_near(near)
    repo.set_meta("expected.key", "test")


TEST_PASSWORD = "test-password-123"


def signed_in(app, data: DataDir, role: str = "admin"):
    """A test client for ``app``, signed in the way a browser is (session cookie and CSRF token), as
    an account with ``role`` (made the first time it's asked for)."""
    from fastapi.testclient import TestClient

    from wrennie.auth import AuthStore

    con = connect(data.db_path)
    store = AuthStore(con)
    name = f"test-{role}"
    if not any(u["name"] == name for u in store.users()):
        store.add_user(name, TEST_PASSWORD, role=role, display_name=f"Test {role}", now_ms=0)
    con.close()
    client = TestClient(app)
    me = client.post("/api/v2/auth/login", json={"name": name, "password": TEST_PASSWORD}).json()
    client.headers["X-CSRF-Token"] = me["csrf"]
    return client


def api_routes(app) -> list[tuple[str, str]]:
    """Every (method, path) the API answers, read from its own description, so it holds however the
    framework keeps its routers."""
    methods = {"get", "post", "put", "patch", "delete"}
    found = [
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if method in methods and path.startswith("/api/")
    ]
    assert len(found) > 50, "the API's routes weren't found: has the framework changed how it lists them?"
    return sorted(found)
