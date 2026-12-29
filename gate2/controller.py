"""Only this entry point runs an investigation on the controller Sprite."""

import argparse
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
from time import monotonic, time

from gate1.sprites import GateError, Sprites
from gate2.case import Case, Store, qualified
from gate2.diagnostics import error_record
from gate2.fixtures import CHECKPOINTS, REPLY_NAMES, capture_reply, digest, encode
from gate2.lab import Lab, ROOT, TOKEN_PATH, entry
from gate2.services import Box, Groq

HOME = Path(ROOT)
EXPORT_BYTES = 12_000


class WorkerBusy(Exception):
    pass


@contextmanager
def single_worker(root):
    import fcntl

    with (root / "worker.lock").open("a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise WorkerBusy from None
        # A detached child inherits this open file description and keeps the lock.
        yield lock.fileno()


def token_at(path):
    if (not path.is_file() or stat.S_IMODE(path.stat().st_mode) != 0o600
            or (hasattr(os, "geteuid") and path.stat().st_uid != os.geteuid())):
        raise GateError("controller credential is missing or has the wrong mode")
    token = path.read_text(encoding="utf-8").strip()
    if not token:
        raise GateError("controller credential is empty")
    return token


def recordings(folder, namespace, *, box=None):
    box = box or Box(folder)
    entries = []
    for checkpoint, variant in zip(CHECKPOINTS, REPLY_NAMES, strict=True):
        archive = capture_reply(variant)
        file_id = box.upload(f"iwy-gate2-{namespace}-{checkpoint}.json", archive)
        if digest(box.download(file_id)) != digest(archive):
            raise GateError("Box did not return the captured recording")
        entries.append({"checkpoint": checkpoint, "box_id": file_id, "sha256": digest(archive)})
    return entries


def summarize(record):
    verdict = record.get("verdict", {})
    return {"case_id": record["case_id"], "state": record["state"], "verdict": verdict,
            "proofs": record.get("proofs", {}), "qualified": qualified(record), "box_case_id": record.get("box_case_id"),
            "seconds": record.get("seconds"), "metrics": record.get("closed_metrics", {}), "errors": record.get("errors", []),
            "attempts": [{"number": row["number"], "failed_check": row["failed_check"]} for row in record.get("attempts", [])]}


def run_case(config, complaint, confirmed, case_id, expires_at, *, root=HOME, token_path=Path(TOKEN_PATH),
             api_factory=Sprites, box_factory=Box, model_factory=Groq):
    token = token_at(token_path)
    if token in complaint or re.search(r"\b(?:FlyV1\s|sk-[A-Za-z0-9_-]{15,}|gsk_[A-Za-z0-9_-]{15,})", complaint):
        raise GateError("complaint appears to contain a credential")
    deadline = monotonic() + max(0, expires_at - time())
    api = api_factory(token)
    api.deadline = deadline
    case_store = Store(root / "case.sqlite")
    case_store.start(case_id, complaint, confirmed)
    lab = Lab(api, case_store, case_id, config["owner"], deadline)
    original = (root / "patient" / "trip_kitty" / "reader.py").read_text(encoding="utf-8")
    record = Case(case_id, case_store, lab, box_factory(config["folder"]), model_factory(),
                  config["recordings"], original, secret=token).run()
    return summarize(record)


def atomic_json(path, value):
    temporary = path.with_suffix(".tmp")
    with temporary.open("wb") as handle:
        handle.write(encode(value))
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def summary_path(root, case_id):
    return root / f"summary-{case_id}.json"


def start_worker(case_id, expires, confirmed, complaint, *, root=HOME, claim=single_worker, spawn=subprocess.Popen):
    if not summary_path(root, case_id).is_file():
        try:
            with claim(root) as lock_fd:
                if not summary_path(root, case_id).is_file():
                    if float(expires) <= time():
                        raise GateError("the case worker deadline elapsed")
                    spawn(entry("gate2.controller", "worker", case_id, expires, confirmed, complaint, str(lock_fd),
                                python=sys.executable), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, start_new_session=True, pass_fds=(lock_fd,), cwd=root)
        except WorkerBusy:
            pass
    return {"case_id": case_id, "accepted": True}


def keep_awake(*arguments):
    try:
        subprocess.run(["sprite-env", "keep-awake", *arguments], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=8)
    except (OSError, subprocess.SubprocessError):
        raise GateError("could not change the controller keep-awake hold") from None


def run_worker(case_id, expires, confirmed, complaint, *, root=HOME, hold=keep_awake, perform=run_case):
    token = ""
    step = "case.keep_awake"
    errors = []
    result = {"case_id": case_id, "state": "FAILED", "qualified": False}
    try:
        hold("--for", "10m")
        step = "case.load"
        token = token_at(root / ".private" / "case.secret")
        config = json.loads((root / "day.json").read_bytes())
        step = "case.run_or_publish"
        result = perform(config, complaint, confirmed, case_id, float(expires), root=root,
                         token_path=root / ".private" / "case.secret")
    except (Exception, KeyboardInterrupt) as exc:
        errors.append(error_record(step, exc, token))
        if isinstance(exc, KeyboardInterrupt):
            result["state"] = "CANCELLED"
    finally:
        try:
            hold("--release")
        except (Exception, KeyboardInterrupt) as exc:
            errors.append(error_record("case.release_hold", exc, token))
        if errors:
            result.update(qualified=False, errors=[*result.get("errors", []), *errors])
        atomic_json(summary_path(root, case_id), result)
    return result


def progress(root, case_id, since):
    state, data = "PENDING", {}
    if (root / "case.sqlite").exists():
        try:
            state, data = Store(root / "case.sqlite").load(case_id)
        except GateError:
            pass
    path = summary_path(root, case_id)
    return {"state": state, "events": data.get("events", [])[since:],
            "summary": json.loads(path.read_bytes()) if path.is_file() else None}


def export_chunk(root, case_id, offset):
    snapshot = root / f"export-{case_id}.json"
    if offset == 0:
        state, data = "PENDING", {}
        if (root / "case.sqlite").exists():
            try:
                state, data = Store(root / "case.sqlite").load(case_id)
            except GateError:
                pass
        summary = summary_path(root, case_id)
        atomic_json(snapshot, {"case_id": case_id, "state": state, "events": [], **data,
                               "summary": json.loads(summary.read_bytes()) if summary.is_file() else None})
    with snapshot.open("rb") as handle:
        handle.seek(offset)
        chunk = handle.read(EXPORT_BYTES)
    return {"offset": offset, "chunk": base64.b64encode(chunk).decode(), "done": len(chunk) < EXPORT_BYTES}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare-recordings", "start", "worker", "progress", "export"))
    parser.add_argument("values", nargs="*")
    args = parser.parse_args()
    try:
        if args.action == "prepare-recordings":
            folder, namespace = args.values
            if not re.fullmatch(r"[a-f0-9]{12}", namespace):
                raise GateError("invalid preparation ID")
            result = recordings(folder, namespace)
        else:
            case_id, *values = args.values
            if not re.fullmatch(r"[a-f0-9]{12}", case_id):
                raise GateError("invalid case ID")
            if args.action in {"progress", "export"}:
                cursor, = values
                if not cursor.isdecimal():
                    raise GateError("invalid evidence cursor")
                result = (progress if args.action == "progress" else export_chunk)(HOME, case_id, int(cursor))
            else:
                expires, confirmed, complaint, *worker_args = values
                if len(complaint) > 500 or confirmed != "settle_total":
                    raise GateError("invalid complaint length or test type")
                if args.action == "start":
                    result = start_worker(case_id, expires, confirmed, complaint)
                else:
                    lock_fd, = worker_args
                    with os.fdopen(int(lock_fd), "a"):
                        run_worker(case_id, expires, confirmed, complaint)
                    return 0
        print(encode(result).decode(), flush=True)
    except Exception as exc:
        print(encode({"error": error_record("controller." + args.action, exc)}).decode(), flush=True)
        return 0  # The caller reads the sanitized diagnostic without relying on stderr.
    return 0


def interrupted(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    raise SystemExit(main())
