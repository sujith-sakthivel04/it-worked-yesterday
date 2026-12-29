"""Sprites-only service and detached worker entry points."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import time

import uvicorn

from gate1.sprites import Sprites
from gate2.case import Store
from gate2.controller import WorkerBusy, atomic_json, keep_awake, single_worker, token_at
from gate2.fixtures import encode, reply
from gate2.lab import Lab, Probe, ROOT, TOKEN_PATH
from gate2.services import Box, Groq
from gate3.queue import CASE_SECONDS, Queue
from gate3.recorded import chunk, encoded_record
from gate3.runtime import Runtime, Supervisor, load_recorded
from gate3.scenario import DAYS, record, retrieve
from gate3.web import ID, create_app

HOME = Path(ROOT)


class TrialProbe(Probe):
    module = "gate3.trial"


class DayLab(Lab):
    def __init__(self, token, root, owner, case_id, day, deadline):
        api = Sprites(token)
        api.deadline = deadline + 25
        super().__init__(api, Store(root / "probes.sqlite"), case_id, owner, deadline)
        self.checkpoints = DAYS[day]

    @contextmanager
    def open(self, position):
        with super().open(self.checkpoints[position - 1]) as probe:
            yield TrialProbe(self, probe.name)


def open_runtime(root):
    config = json.loads((root / "gate3-day.json").read_bytes())
    path = root / ".private" / Path(TOKEN_PATH).name
    token = token_at(path)
    queue = Queue(root / "gate3.sqlite", budget=config["case_budget"])
    model = Groq()

    def lab(case_id, day, deadline):
        return DayLab(token, root, config["owner"], case_id, day, deadline)

    def ready():
        return path.is_file() and not (root / "gate3-close-work").exists() and time() + CASE_SECONDS < config["token_expires"]

    runtime = Runtime(queue, lambda: Box(config["folder"]), model, lab, config["baseline"],
                      (root / "patient/trip_kitty/reader.py").read_text(encoding="utf-8"), hold=keep_awake, secret=token)
    return runtime, ready


def launch(queue, root, *, claim=single_worker, spawn=subprocess.Popen):
    if queue.pending():
        try:
            with claim(root) as fd:
                spawn([sys.executable, "-B", "-m", "gate3.live", "worker", str(fd)], cwd=root,
                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                      start_new_session=True, pass_fds=(fd,))
        except WorkerBusy:
            pass


def application(root):
    runtime, ready = open_runtime(root)
    return create_app(runtime.queue, runtime.model, Supervisor(lambda: launch(runtime.queue, root)), ready=ready,
                      secret=runtime.secret, recorded=lambda: load_recorded(root / "gate3-recorded.json"))


def export(root, case_id, offset):
    queue = Queue(root / "gate3.sqlite")
    if not ID.fullmatch(case_id):
        raise ValueError("Invalid case identifier.")
    snapshot = root / f"gate3-export-{case_id}.json"
    if offset == 0:
        result = queue.public(case_id, 0, proof=True)
        if result["state"] not in ("CLOSED", "NOT_SURE", "CANNOT_REPRODUCE") or "verdict" not in result["proof"]:
            raise ValueError("A finished live investigation is required.")
        result = {"source": "Gate 3 live", **result}
        atomic_json(snapshot, json.loads(encoded_record(result)))
    return chunk(snapshot.read_bytes(), offset)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("serve", "worker", "baseline", "export"))
    parser.add_argument("args", nargs="*")
    opts = parser.parse_args()
    try:
        if opts.action == "serve":
            uvicorn.run(application(HOME), host="0.0.0.0", port=8080, access_log=False)
        elif opts.action == "worker":
            fd, = opts.args
            with os.fdopen(int(fd), "a"):
                runtime, _ = open_runtime(HOME)
                runtime.work()
        elif opts.action == "baseline":
            folder, namespace = opts.args
            if not re.fullmatch(r"[a-f0-9]{12}", namespace):
                raise ValueError
            box = Box(folder)
            entry = record(box, f"iwy-gate3-{namespace}-history.json", reply("string"))
            if retrieve(box, entry).payload != reply("string"):
                raise ValueError
            print(encode(entry).decode())
        else:
            case_id, offset = opts.args
            print(encode(export(HOME, case_id, int(offset))).decode())
    except Exception:
        print('{"error":"The controller could not complete the operation."}', flush=True)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
