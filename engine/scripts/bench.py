"""How fast the API answers, endpoint by endpoint.

    python scripts/bench.py                     # a one-year demo station (built once, kept in .bench/)
    python scripts/bench.py --years 5           # five years of demo history
    python scripts/bench.py --data ../.data/real --check

Each endpoint is called once to warm up, then ``--rounds`` times; the report gives p50 and p95 in
milliseconds against the budget for a Raspberry Pi 4 with five years of data. ``--check`` exits
non-zero when any p95 is over budget, or when a key query stops using its index (EXPLAIN QUERY PLAN).
A faster machine passes easily; the budgets catch the slowdowns that would hurt on a Pi.

It only reads, apart from a temporary account it signs in with (removed again at the end); no
endpoint called here writes. Its own demo station also gets stand-in recordings (rows without
files), so the Recordings library is measured at a real station's size.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import secrets
import statistics
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from wrennie import checkup
from wrennie.api import create_app
from wrennie.auth import AuthStore
from wrennie.demo import seed_demo
from wrennie.insights import snapshots
from wrennie.runtime import open_store
from wrennie.settings import DataDir
from wrennie.store import connect, library
from wrennie.store import queries as q
from wrennie.timeutil import from_utc_ms, now_utc_ms, zone

HERE = Path(__file__).resolve().parent

# Milliseconds at the 95th percentile on a Raspberry Pi 4 with five years of data.
BUDGETS = {
    "station": 150,
    "now": 150,
    "day": 150,
    "species": 300,
    "birds heard (a day)": 100,
    "birds heard (a year)": 150,
    "bird": 200,
    "bird insights": 300,
    "events": 50,
    "a visit's detections": 50,
    "review queue": 100,
    "review round": 150,
    "set aside": 200,
    "your answers": 150,
    "answers by bird": 200,
    "health": 100,
    "insights": 30,
    "insights/migration": 30,
    "insights/rhythm": 30,
    "insights/weather": 30,
    "insights/records": 30,
    "insights/trends": 30,
    "insights/station": 30,
    "movement": 30,
    "explore": 300,
    "recordings": 150,
    "a bird's clearest": 150,
    "recordings by bird": 300,
    "recordings by day": 200,
    "detection": 150,
    "check-up": 400,
    "report (week)": 200,
    "report (year)": 400,
    "year in birds": 500,
    "start over (asking)": 500,
}

SNAPSHOT_BUDGET_S = 60  # the snapshot job, in its own low-priority process

# Queries that must walk an index and stop at their limit: the plan must not scan the whole
# events table, start from another table, or sort what it found (see check_plans). The first three
# are the statements the app runs, word for word.
PLANS = {
    "events feed": (
        q._EVENT_SELECT + f" WHERE e.status IN {q.COUNTED} ORDER BY e.start_utc_ms DESC, e.id DESC LIMIT 41",
        (),
    ),
    "the latest": (
        q._EVENT_SELECT + f" WHERE e.status IN {q.COUNTED} ORDER BY e.start_utc_ms DESC LIMIT 1",
        (),
    ),
    "the library": (
        library._RECORDING_SELECT + " ORDER BY c.start_utc_ms DESC, c.id DESC LIMIT 41",
        (),
    ),
    "the last bird": (checkup.LAST_BIRD, ()),  # the check-up's
    "the last day's birds": (q.HEARD_LAST_DAY, (0,)),  # the Birds page's last 24 hours
    "a bird's events": (
        "SELECT e.id FROM events e WHERE e.species_id = ? ORDER BY e.start_utc_ms DESC LIMIT 50",
        (1,),
    ),
    "a day's events": ("SELECT e.id FROM events e WHERE e.local_date = ?", ("2026-09-28",)),
    "a bird's best": (
        "SELECT e.id FROM events e WHERE e.species_id = ? ORDER BY e.max_conf DESC LIMIT 3",
        (1,),
    ),
    "a bird's hours": (
        "SELECT local_hour, sum(events) FROM hourly_species WHERE species_id = ? AND local_date >= ? GROUP BY local_hour",
        (1, "2026-08-30"),
    ),
    # The Recordings library reads a page of recordings straight from an index, never the whole table.
    "recordings": ("SELECT c.id FROM clips c ORDER BY c.start_utc_ms DESC, c.id DESC LIMIT 40", ()),
    "a bird's clearest": (
        "SELECT c.id FROM clips c WHERE c.species_id = ? ORDER BY c.max_conf DESC, c.id DESC LIMIT 40",
        (1,),
    ),
    # Recordings linked from a BirdNET-Pi's folder are counted from their own small index.
    "linked recordings": (library.LINKED, ()),
}


def demo_station(years: int) -> DataDir:
    """A demo station with ``years`` of history, made once and reused."""
    data = DataDir(HERE.parent / ".bench" / f"demo-{years}y")
    if not data.db_path.exists():
        print(f"building a {years}-year demo station in {data.root} (once)...", flush=True)
        seed_demo(data, days=365 * years + 35, with_clips=False)
    return data


def stand_in_recordings(data: DataDir) -> None:
    """Give a demo station made without recordings a recording's row for every third detection (no
    files: nothing here plays one), so the Recordings library is measured at a real station's size."""
    con = connect(data.db_path)
    try:
        if con.execute("SELECT EXISTS (SELECT 1 FROM clips)").fetchone()[0]:
            return
        con.execute(
            "INSERT INTO clips (event_id, path, codec, sample_rate, duration_ms, bytes, created_utc_ms) "
            "SELECT id, 'bench/' || id || '.opus', 'opus', 48000, 6000, 45000, start_utc_ms FROM events WHERE id % 3 = 0"
        )
    finally:
        con.close()


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    k = min(len(ordered) - 1, max(0, round(p * (len(ordered) - 1))))
    return ordered[k]


def endpoints(client: TestClient, data: DataDir) -> dict[str, str]:
    con = connect(data.db_path, readonly=True)
    try:
        tz = zone(data.load().location.timezone)
        today = from_utc_ms(now_utc_ms(), tz).date()
        top = con.execute(
            "SELECT species_id FROM daily_species GROUP BY species_id ORDER BY count(*) DESC LIMIT 3"
        ).fetchall()
        busiest = con.execute(
            "SELECT local_date FROM daily_species GROUP BY local_date ORDER BY sum(events) DESC LIMIT 1"
        ).fetchone()
        recorded = con.execute("SELECT event_id FROM clips ORDER BY start_utc_ms DESC LIMIT 1").fetchone()
    finally:
        con.close()
    bird = top[0][0] if top else 1
    ids = ",".join(str(r[0]) for r in top)
    day = busiest[0] if busiest else (today - dt.timedelta(days=1)).isoformat()
    paths = {
        "station": "/api/v2/station",
        "now": "/api/v2/now",
        "day": f"/api/v2/days/{day}",
        "species": "/api/v2/species",
        "birds heard (a day)": "/api/v2/birds/heard?period=24h",
        "birds heard (a year)": "/api/v2/birds/heard?period=1y",
        "bird": f"/api/v2/species/{bird}",
        "bird insights": f"/api/v2/species/{bird}/insights",
        "events": "/api/v2/events?limit=40&feed=true",
        "a visit's detections": f"/api/v2/events?species_id={bird}&from_ms=0&to_ms={2**53}&counted=true&limit=200",
        "review queue": "/api/v2/review/queue?limit=1",
        "review round": "/api/v2/review/queue?limit=5",
        "set aside": "/api/v2/review/aside",
        "your answers": "/api/v2/reviews",
        "answers by bird": "/api/v2/review/answers",
        "health": "/api/v2/health",
        "insights": "/api/v2/insights",
        "movement": "/api/v2/movement",
        "explore": f"/api/v2/explore?species={ids}&measure=days&by=week",
    }
    for topic in ("migration", "rhythm", "weather", "records", "trends", "station"):
        paths[f"insights/{topic}"] = f"/api/v2/insights/{topic}"
    paths["recordings"] = "/api/v2/recordings?limit=40"
    paths["a bird's clearest"] = f"/api/v2/recordings?species_id={bird}&sort=clearest&limit=40"
    paths["recordings by bird"] = "/api/v2/recordings/birds"
    paths["recordings by day"] = "/api/v2/recordings/days"
    if recorded:
        paths["detection"] = f"/api/v2/detections/{recorded[0]}"
    paths["check-up"] = "/api/v2/checkup"
    paths["report (week)"] = "/api/v2/insights/reports?period=week"
    paths["report (year)"] = "/api/v2/insights/reports?period=year"
    paths["year in birds"] = "/api/v2/insights/year"
    paths["start over (asking)"] = "/api/v2/start-over"  # only what it would remove: nothing is
    return paths


def time_snapshot(data: DataDir) -> float:
    """Seconds to work out the Insights snapshot (computed only; nothing is stored)."""
    con = connect(data.db_path, readonly=True)
    try:
        started = time.perf_counter()
        snapshots.compute(con, data.load(), now_utc_ms())
        return time.perf_counter() - started
    finally:
        con.close()


def check_plans(data: DataDir) -> list[str]:
    con = connect(data.db_path, readonly=True)
    problems = []
    try:
        for name, (sql, args) in PLANS.items():
            # The statement's own steps (a subquery's are its own business), in order.
            steps = [r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql, args) if r[1] == 0]
            plan = " | ".join(steps)
            first = steps[0] if steps else ""
            wrong = (
                (first.startswith(("SCAN e", "SCAN c")) and "USING" not in first)  # every row read
                or not first.startswith(("SCAN e", "SCAN c", "SEARCH e", "SEARCH c", "SEARCH hourly_species"))
                or (" LIMIT " in sql and any("TEMP B-TREE FOR ORDER BY" in step for step in steps))
            )
            if wrong:
                problems.append(f"{name}: {plan}")
            print(f"  plan  {name:<16} {plan}")
    finally:
        con.close()
    return problems


def temporary_account(data: DataDir) -> dict:
    """An admin account to measure as, for the length of the run (every page needs signing in)."""
    con = connect(data.db_path)
    try:
        name = f"bench-{secrets.token_hex(4)}"
        password = secrets.token_urlsafe(16)
        AuthStore(con).add_user(name, password, role="admin", display_name="Speed check", now_ms=now_utc_ms())
    finally:
        con.close()
    return {"name": name, "password": password}


def remove_account(data: DataDir, name: str) -> None:
    con = connect(data.db_path)
    try:
        con.execute("DELETE FROM users WHERE name = ?", (name,))
    finally:
        con.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", help="a station folder to measure (default: a demo station)")
    ap.add_argument("--years", type=int, default=1, help="years of demo history (default 1)")
    ap.add_argument("--rounds", type=int, default=15)
    ap.add_argument("--check", action="store_true", help="fail when a p95 is over budget")
    ap.add_argument("--json", help="write the results to this file")
    args = ap.parse_args()

    data = DataDir(Path(args.data)) if args.data else demo_station(args.years)
    con, _ = open_store(data)  # brought up to the current schema first, as wrennie serve does
    con.close()
    if not args.data:
        stand_in_recordings(data)
    snapshot_s = time_snapshot(data)
    app = create_app(data, run_jobs=False)
    account = temporary_account(data)
    over, results = [], {}
    with TestClient(app) as client:
        client.post("/api/v2/auth/login", json=account)
        paths = endpoints(client, data)
        print(f"{data.root}  ({args.rounds} rounds after a warm-up call)")
        print(f"  {'endpoint':<20} {'first':>8} {'p50':>8} {'p95':>8} {'budget':>8}")
        for name, path in paths.items():
            t0 = time.perf_counter()
            response = client.get(path)
            first = (time.perf_counter() - t0) * 1000
            if response.status_code != 200:
                print(f"  {name:<20} HTTP {response.status_code}")
                over.append(f"{name}: HTTP {response.status_code}")
                continue
            times = []
            for _ in range(args.rounds):
                t0 = time.perf_counter()
                client.get(path)
                times.append((time.perf_counter() - t0) * 1000)
            p50, p95 = statistics.median(times), percentile(times, 0.95)
            budget = BUDGETS.get(name)
            flag = "  OVER" if budget is not None and p95 > budget else ""
            if flag:
                over.append(f"{name}: p95 {p95:.0f} ms > {budget} ms")
            results[name] = {
                "first_ms": round(first, 1),
                "p50_ms": round(p50, 1),
                "p95_ms": round(p95, 1),
                "budget_ms": budget,
            }
            print(f"  {name:<20} {first:8.1f} {p50:8.1f} {p95:8.1f} {budget or '':>8}{flag}")
    flag = "  OVER" if snapshot_s > SNAPSHOT_BUDGET_S else ""
    print(
        f"  {'snapshot job':<20} {snapshot_s * 1000:8.0f} ms to work out every Insights page (budget {SNAPSHOT_BUDGET_S} s){flag}"
    )
    if flag:
        over.append(f"snapshot: {snapshot_s:.1f} s > {SNAPSHOT_BUDGET_S} s")
    remove_account(data, account["name"])
    print("query plans:")
    bad_plans = check_plans(data)
    if args.json:
        Path(args.json).write_text(
            json.dumps(
                {"station": str(data.root), "snapshot_s": round(snapshot_s, 2), "results": results}, indent=2
            )
        )
    for line in over + bad_plans:
        print("  " + line)
    return 1 if args.check and (over or bad_plans) else 0


if __name__ == "__main__":
    sys.exit(main())
