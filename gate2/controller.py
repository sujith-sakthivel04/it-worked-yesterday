"""Only this entry point runs an investigation on the controller Sprite."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import re
import signal
import stat
from time import monotonic, time

from gate1.sprites import GateError, Sprites
from gate2.case import Case, Store, qualified
from gate2.fixtures import CHECKPOINTS, REPLY_NAMES, capture_reply, digest, encode
from gate2.lab import Lab, ROOT, TOKEN_PATH
from gate2.services import Box, Groq

HOME = Path(ROOT)


@contextmanager
def single_worker(root):
    import fcntl

    with (root / "worker.lock").open("a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise GateError("a case worker is already running") from None
        yield


def token_at(path):
    if not path.is_file() or stat.S_IMODE(path.stat().st_mode) != 0o600:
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
            "seconds": record.get("seconds"), "metrics": record.get("closed_metrics", {}),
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare-recordings", "case", "progress"))
    parser.add_argument("values", nargs="*")
    args = parser.parse_args()
    try:
        if args.action == "prepare-recordings":
            folder, namespace = args.values
            if not re.fullmatch(r"[a-f0-9]{12}", namespace):
                raise GateError("invalid preparation ID")
            result = recordings(folder, namespace)
        elif args.action == "progress":
            case_id, = args.values
            if not (HOME / "case.sqlite").exists():
                result = {"state": "PENDING", "events": []}
            else:
                try:
                    state, data = Store(HOME / "case.sqlite").load(case_id)
                    result = {"state": state, "events": data["events"]}
                except GateError:
                    result = {"state": "PENDING", "events": []}
        else:
            case_id, expires, confirmed, complaint = args.values
            if not re.fullmatch(r"[a-f0-9]{12}", case_id) or len(complaint) > 500:
                raise GateError("invalid case ID or complaint length")
            with single_worker(HOME):
                config = json.loads((HOME / "day.json").read_bytes())
                result = run_case(config, complaint, confirmed, case_id, float(expires))
        print(encode(result).decode(), flush=True)
    except Exception as exc:
        print(encode({"error": type(exc).__name__}).decode(), flush=True)
        return 2
    return 0


def interrupted(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    raise SystemExit(main())
