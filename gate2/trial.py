"""The disposable probe worker. Each observation starts a fresh Python process."""

import base64
from contextlib import closing
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from core_logic import combine
from gate2.adapter import accepted
from gate2.fixtures import CHECKPOINTS, EXPENSE, POSTER, RUNS_REQUIRED, SIGNATURE, TEST, digest, encode, replay

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "patient" / "trip_kitty"
DB = APP / "trip.sqlite"
ADAPTER = APP / "adapter.py"
REPLAY_MARKER = ROOT / ".probe-used"


def fingerprint():
    fingerprint_hash = sha256()
    packages = Path(sys.prefix) / ("Lib/site-packages" if os.name == "nt" else "lib/python3.12/site-packages")
    for folder in (APP, packages):
        for path in sorted(folder.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                fingerprint_hash.update(encode([str(path.relative_to(folder)), digest(path.read_bytes())]))
    return fingerprint_hash.hexdigest()


def one(trip, payload, *, extra_signatures=(), expected=TEST["balances_cents"], reference=None):
    from fastapi.testclient import TestClient
    from patient.trip_kitty.app import create_app

    with TemporaryDirectory() as directory:
        database = Path(directory) / DB.name
        shutil.copyfile(DB, database)
        with replay(payload) as url, TestClient(create_app(database, url), raise_server_exceptions=False) as client:
            response = client.get("/settle", params={"trip": trip}, headers={"accept": "application/json"})
            if response.status_code == 200 and response.json() == {
                    "balances_cents": expected, "reference": reference or str(payload.get("reference"))}:
                return ["P", None]
            if response.status_code == 422:
                reason = response.json().get("detail")
                if reason in (SIGNATURE, "reference:digits_only", "rate:invalid", *extra_signatures):
                    return ["F", reason]
            return ["?", None]


def runs(payload, *, module="gate2.trial"):
    results = []
    for _ in range(RUNS_REQUIRED):
        started = monotonic()
        try:
            result = subprocess.run([sys.executable, "-B", "-m", module, "one", encode(payload).decode()],
                                    cwd=ROOT, capture_output=True, timeout=15, check=True)
            status, reason = json.loads(result.stdout)
        except (ValueError, OSError, subprocess.SubprocessError):
            status, reason = "?", None
        results.append({"result": status, "signature": reason, "seconds": round(monotonic() - started, 3)})
    return results


def verdict(results):
    return combine([(item["result"], item["signature"]) for item in results])


def use_probe():
    with REPLAY_MARKER.open("x", encoding="utf-8") as handle:
        handle.write("A cold boot removes this marker.\n")


def batch(payload):
    use_probe()
    before = fingerprint()
    results = runs(payload)
    after = fingerprint()
    return {"before": before, "after": after, "runs": results}


def check_preservation(invalid, payload):
    from fastapi.testclient import TestClient
    from patient.trip_kitty.app import create_app

    with TemporaryDirectory() as directory:
        database = Path(directory) / DB.name
        shutil.copyfile(DB, database)
        with replay(payload) as url, TestClient(create_app(database, url), raise_server_exceptions=False) as client:
            poster = client.get("/poster")
            expenses = client.get("/api/expenses")
            poster_ok = poster.status_code == 200 and poster.text == POSTER
            expense_ok = expenses.status_code == 200 and EXPENSE in expenses.json()
        rejected = 0
        for candidate in invalid:
            with replay(candidate) as url, TestClient(create_app(database, url), raise_server_exceptions=False) as client:
                response = client.get("/settle", params={"trip": TEST["trip"]}, headers={"accept": "application/json"})
                if response.status_code == 422 and response.json().get("detail") in {
                    SIGNATURE, "rate:invalid", "reference:digits_only"
                }:
                    rejected += 1
    return {"poster": poster_ok, "new_expense": expense_ok, "reject_invalid": rejected == len(invalid),
            "upgraded_library": version("pydantic") == "2.14.4"}


def invalid_references(payload):
    return [{**payload, "reference": value} for value in (True, False, None, "", "x", 1.2, -1, " 42 ", [], {}, "١", "1" * 21)]


def prove(code, old, new):
    use_probe()
    if not accepted(code) or ADAPTER.exists():
        return {"checks": {}}
    baseline = fingerprint()
    with ADAPTER.open("x", encoding="utf-8") as handle:
        handle.write(code)
    try:
        patched = fingerprint()
        fresh, historical = runs(new), runs(old)
        checks = check_preservation(invalid_references(new), new)
        unchanged = fingerprint() == patched
    finally:
        ADAPTER.unlink()
    removed = runs(new)
    unchanged = unchanged and fingerprint() == baseline
    checks.update(new_reply=verdict(fresh) == "P", old_reply=verdict(historical) == "P",
                  failure_returns=verdict(removed) == "F" and all(row["signature"] == SIGNATURE for row in removed))
    return {"checks": checks, "fingerprint_unchanged": unchanged,
            "runs": {"new_reply": fresh, "old_reply": historical, "failure_returns": removed}}


def checkpoint(index):
    from fastapi.testclient import TestClient
    from patient.trip_kitty.app import create_app, initialize

    initialize(DB)
    settings_path = APP / "settings.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    settings["notice"] = ("Coimbatore weekend", "Weekend notes", "Weekend notes", "Packing list", "Meeting spot", "Meeting spot")[index]
    settings_path.write_bytes(encode(settings))
    if index == len(CHECKPOINTS) - 1:
        (APP / "poster.html").write_bytes(POSTER.encode("utf-8"))
        with TestClient(create_app(DB)) as client:
            response = client.post("/api/expenses", json=EXPENSE)
            if response.status_code != 201:
                raise RuntimeError("could not initialize today's expense")
    with closing(sqlite3.connect(DB)) as db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return {"checkpoint": CHECKPOINTS[index], "pydantic": version("pydantic"), "fingerprint": fingerprint()}


if __name__ == "__main__":
    verb, argument = sys.argv[1:3]
    data = json.loads(base64.b64decode(argument) if verb in {"batch", "prove"} else argument)
    if verb == "one":
        result = one(TEST["trip"], data)
    elif verb == "batch":
        result = batch(data)
    elif verb == "prove":
        result = prove(**data)
    else:
        result = checkpoint(data)
    print(encode(result).decode())
