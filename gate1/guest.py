"""Synthetic Trip Kitty fixture and loopback recorder/replayer for Gate 1."""

import base64
from contextlib import contextmanager
from decimal import Decimal
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.metadata
import json
import os
from pathlib import Path
import sqlite3
import sys
from threading import Thread
from urllib.parse import parse_qsl, urlsplit
from urllib.request import ProxyHandler, build_opener


ROOT = Path(__file__).resolve().parent
STATE = ROOT / "checkpoint.json"
WORK = ROOT / "work.sqlite"
POSTER = ROOT / "poster.txt"
ADAPTER = ROOT / "adapter.py"
MARKER = ROOT / "reset-marker"
TODAY_EXPENSE = 2713
POSTER_TEXT = "Trip Kitty | Coimbatore weekend\n"
TEST = {"type": "settle_total", "trip": "gate1-frozen", "expense_cents": 100}
TARGET = "/rates?from=USD&to=INR"
RESET_PACKAGE = "idna"
FIX_SOURCE = "from reference_fix import read_rate_fixed as read_rate\n"


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def digest(data):
    return sha256(data).hexdigest()


def request_key(target):
    url = urlsplit(target)
    return {"method": "GET", "path": url.path, "query": sorted(map(list, parse_qsl(url.query)))}


@contextmanager
def loopback(recording):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if request_key(self.path) != recording["request"]:
                self.send_error(404, "NOT_RECORDED")
                return
            body = base64.b64decode(recording["body"], validate=True)
            self.send_response(recording["status"])
            self.send_header("Content-Type", recording["media_type"])
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def simulated_response(variant):
    payload = {"currency": "INR", "rate": 83.2, "reference": "1042"}
    if variant == "number":
        payload["reference"] = 1042
    elif variant == "renamed":
        payload["price"] = payload.pop("rate")
    elif variant != "string":
        raise ValueError("unknown fixture variant")
    return {
        "request": request_key(TARGET), "status": 200, "media_type": "application/json",
        "body": base64.b64encode(encode(payload)).decode("ascii"),
    }


def capture(variant):
    with loopback(simulated_response(variant)) as base:
        with build_opener(ProxyHandler({})).open(base + TARGET, timeout=5) as response:
            body = response.read()
            return {
                "request": request_key(TARGET), "status": response.status,
                "media_type": response.headers.get_content_type(),
                "body": base64.b64encode(body).decode("ascii"), "body_sha256": digest(body),
            }


def snapshot(label, today):
    with sqlite3.connect(WORK) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS work (name TEXT PRIMARY KEY, cents INTEGER)")
        if today:
            db.execute("INSERT INTO work VALUES ('today-expense', ?)", (TODAY_EXPENSE,))
        db.commit()
        if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] != 0:
            raise ValueError("checkpoint WAL flush was busy")
    if today:
        POSTER.write_text(POSTER_TEXT, encoding="utf-8")
    STATE.write_bytes(encode({"label": label, "today": today}))
    return state()


def state():
    package_present = True
    try:
        importlib.metadata.version(RESET_PACKAGE)
    except importlib.metadata.PackageNotFoundError:
        package_present = False
    with sqlite3.connect(f"{WORK.as_uri()}?mode=ro", uri=True) as db:
        work = dict(db.execute("SELECT name, cents FROM work"))
    return {
        **json.loads(STATE.read_bytes()), "pydantic": importlib.metadata.version("pydantic"),
        "python": ".".join(map(str, sys.version_info[:3])),
        "reader_sha256": digest((ROOT / "reference_fix.py").read_bytes()),
        "poster": POSTER.read_text(encoding="utf-8") if POSTER.exists() else None,
        "expense_cents": work.get("today-expense"), "reset_row": "reset-marker" in work,
        "marker": MARKER.exists(), "package_present": package_present, "adapter": ADAPTER.exists(),
    }


def dirty():
    with sqlite3.connect(WORK) as db:
        db.execute("INSERT INTO work VALUES ('reset-marker', 1)")
    MARKER.write_text("must disappear", encoding="utf-8")
    return state()


def resources():
    cpus = len(os.sched_getaffinity(0))
    mem_line = next(line for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith("MemTotal:"))
    memory = int(mem_line.split()[1]) * 1024
    root = Path("/sys/fs/cgroup")
    membership = next((line[3:] for line in Path("/proc/self/cgroup").read_text().splitlines()
                       if line.startswith("0::")), "/")
    group = (root / membership.lstrip("/")).resolve()
    if root not in (group, *group.parents):
        raise ValueError("unexpected cgroup membership")
    for folder in (group, *group.parents):
        quota_file = folder / "cpu.max"
        if quota_file.is_file():
            quota, period = quota_file.read_text().split()
            if quota != "max":
                cpus = min(cpus, int(quota) / int(period))
        memory_file = folder / "memory.max"
        if memory_file.is_file():
            limit = memory_file.read_text().strip()
            if limit != "max":
                memory = min(memory, int(limit))
        if folder == root:
            break
    return {"effective_cpus": cpus, "effective_memory_bytes": memory}


def validation_signature(exc):
    errors = exc.errors()
    if len(errors) != 1:
        return None
    error = errors[0]
    if error["loc"] == ("reference",) and error["type"] == "string_type":
        return "reference:string_type"
    if error["loc"] == ("rate",) and error["type"] in {"missing", "value_error.missing"}:
        return "rate:missing"
    return None


def trial(recording_b64, expected_digest):
    from pydantic import ValidationError
    from reference_fix import read_rate

    if ADAPTER.exists():
        from adapter import read_rate

    archive = base64.b64decode(recording_b64, validate=True)
    if digest(archive) != expected_digest:
        return {"result": "?", "signature": None, "reason": "archive_hash_mismatch"}
    recording = json.loads(archive)
    body = base64.b64decode(recording["body"], validate=True)
    if digest(body) != recording["body_sha256"]:
        return {"result": "?", "signature": None, "reason": "body_hash_mismatch"}
    try:
        with loopback(recording) as base:
            with build_opener(ProxyHandler({})).open(base + TARGET, timeout=5) as response:
                replayed = response.read()
                if response.status != 200 or response.headers.get_content_type() != "application/json":
                    raise ValueError("unexpected response envelope")
        if digest(replayed) != recording["body_sha256"]:
            return {"result": "?", "signature": None, "reason": "replay_hash_mismatch"}
        rate = read_rate(json.loads(replayed))
    except ValidationError as exc:
        signature = validation_signature(exc)
        return {"result": "F" if signature else "?", "signature": signature}
    except ValueError as exc:
        if str(exc) == "reference must contain digits only":
            return {"result": "F", "signature": "reference:digits_only"}
        return {"result": "?", "signature": None, "reason": "invalid_recording"}
    except OSError:
        return {"result": "?", "signature": None, "reason": "recording_unavailable"}
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE expense (trip TEXT, cents INTEGER)")
        db.execute("INSERT INTO expense VALUES (?, ?)", (TEST["trip"], TEST["expense_cents"]))
        cents, = db.execute("SELECT sum(cents) FROM expense WHERE trip = ?", (TEST["trip"],)).fetchone()
    share = int(Decimal(cents) * Decimal(str(rate.rate)) / 2)
    return {
        "result": "P", "signature": None, "balances_cents": {"Asha": share, "Dev": -share},
        "reference": rate.reference, "replayed_body_sha256": digest(replayed),
    }


def check_fix(recordings):
    from reference_fix import read_rate_fixed

    ADAPTER.write_text(FIX_SOURCE, encoding="utf-8")
    try:
        fixed = {key: trial(**value) for key, value in recordings.items()}
        accepted = {}
        for value in ("0042", 0):
            result = read_rate_fixed({"currency": "INR", "rate": 83.2, "reference": value})
            accepted[str(value)] = result.reference
        invalid = [True, None, -1, 10.5, 1042.0, "", "abc", " 42", "٤٢", [1], {}, "1" * 21]
        rejected = 0
        for value in invalid:
            try:
                read_rate_fixed({"currency": "INR", "rate": 83.2, "reference": value})
            except ValueError:
                rejected += 1
        during = state()
    finally:
        ADAPTER.unlink()
    return {
        "fixed": fixed, "accepted": accepted, "invalid_rejected": rejected,
        "invalid_total": len(invalid), "during": during, "removed": state(),
        "failure_returned": trial(**recordings["number"]),
    }


if __name__ == "__main__":
    actions = {"capture": capture, "snapshot": snapshot, "state": state, "dirty": dirty,
               "trial": trial, "check_fix": check_fix, "resources": resources}
    print(json.dumps(actions[sys.argv[1]](*json.loads(sys.argv[2]))))
