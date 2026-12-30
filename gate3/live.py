"""Sprites-only service and detached worker entry points."""

import argparse
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic, sleep, time

from gate1.connectors import ConnectorError
from gate1.sprites import ApiError, Sprites
from gate2.case import Store
from gate2.controller import WorkerBusy, atomic_json, keep_awake, single_worker, token_at
from gate2.diagnostics import error_record
from gate2.fixtures import encode, reply
from gate2.lab import Lab, PATIENT, PROBE_PREFIX, Probe, ROOT, TOKEN_PATH
from gate2.services import Box, Groq
from gate3.console import answered, asked, opened as opened_line, silent
from gate3.queue import CASE_SECONDS, DAILY_LIMIT, Queue
from gate3.recorded import chunk, encoded_record
from gate3.runtime import ComputerUnavailable, Runtime, Supervisor, load_recorded
from gate3.scenario import DAYS, record, retrieve
from gate3.web import ID, create_app

HOME = Path(ROOT)


class TrialProbe(Probe):
    module = "gate3.trial"

    def run(self, action, data, **how):
        started = monotonic()
        result = super().run(action, data, **how)
        self.lab.report(computer=self.name, command=asked(action, data), lines=answered(action, result),
                        seconds=round(monotonic() - started, 2))
        return result


class ProbeStore(Store):
    def prefix(self, case_id):
        with closing(self.connection()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS case_names (
                namespace INTEGER PRIMARY KEY, case_id TEXT UNIQUE NOT NULL)""")
            db.execute("INSERT OR IGNORE INTO case_names(case_id) VALUES (?)", (case_id,))
            namespace = db.execute("SELECT namespace FROM case_names WHERE case_id=?", (case_id,)).fetchone()[0]
        return f"{PROBE_PREFIX}{case_id[:12]}-{namespace:x}-"


class DayLab(Lab):
    report = staticmethod(silent)

    def __init__(self, token, root, owner, case_id, day, deadline):
        api = Sprites(token)
        api.deadline = deadline + 25
        store = ProbeStore(root / "probes.sqlite")
        super().__init__(api, store, case_id, owner, deadline)
        self.prefix = store.prefix(case_id)
        self.checkpoints = DAYS[day]

    @contextmanager
    def open(self, position):
        opened, started, name = False, monotonic(), None
        try:
            with super().open(self.checkpoints[position - 1]) as probe:
                opened, name = True, probe.name
                self.report(computer=name, command=opened_line(PATIENT, position, name),
                            lines=["The computer is awake. Its network is closed."], seconds=round(monotonic() - started, 2))
                yield TrialProbe(self, name)
                started = monotonic()
            self.report(computer=name, command=f"delete {name}", lines=["The computer is gone."],
                        seconds=round(monotonic() - started, 2))
        except ApiError as exc:
            resource_codes = {"insufficient_credit", "insufficient_credits", "spend_limit_reached",
                              "plan_limit", "sprite_limit_reached", "too_many_sprites", "quota_exceeded"}
            if not opened and (exc.status in (402, 429) or exc.code in resource_codes):
                raise ComputerUnavailable from None
            raise


def configured_queue(root, config):
    return Queue(root / "gate3.sqlite", budget=config["case_budget"], daily=config.get("cases_per_day", DAILY_LIMIT))


def open_runtime(root):
    config = json.loads((root / "gate3-day.json").read_bytes())
    path = root / ".private" / Path(TOKEN_PATH).name
    token = token_at(path)
    queue = configured_queue(root, config)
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
    origin = json.loads((root / "gate3-day.json").read_bytes())["public_origin"]
    return create_app(runtime.queue, runtime.model, Supervisor(lambda: launch(runtime.queue, root)), ready=ready,
                      public_origin=origin,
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


def baseline(folder, namespace):
    if not re.fullmatch(r"[a-f0-9]{12}", namespace):
        raise ValueError("Invalid setup identifier.")
    for last in (False, True):
        try:
            box = Box(folder)
            saved = record(box, f"iwy-gate3-{namespace}-history.json", reply("string"))
            break
        except ConnectorError:
            if last:
                raise
            sleep(2)
    if retrieve(box, saved).payload != reply("string"):
        raise ValueError("The historical recording did not match.")
    return saved


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("preflight", "seal", "usage", "worker", "baseline", "export"))
    parser.add_argument("args", nargs="*")
    opts = parser.parse_args()
    try:
        if opts.action == "preflight":
            application(HOME)
            print("true")
        elif opts.action in ("seal", "usage"):
            config = json.loads((HOME / "gate3-day.json").read_bytes())
            queue = configured_queue(HOME, config)
            print(encode(queue.seal_admissions() if opts.action == "seal" else queue.health()).decode())
        elif opts.action == "worker":
            fd, = opts.args
            with os.fdopen(int(fd), "a"):
                runtime, _ = open_runtime(HOME)
                runtime.work()
        elif opts.action == "baseline":
            print(encode(baseline(*opts.args)).decode())
        else:
            case_id, offset = opts.args
            print(encode(export(HOME, case_id, int(offset))).decode())
    except Exception as exc:
        print(encode({"error": error_record("controller." + opts.action, exc)}).decode(), flush=True)
        return 0 if opts.action != "worker" else 2  # The caller reads the safe error record.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
