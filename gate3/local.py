"""Start the Gate 3 browser server with real local Trip Kitty snapshots."""

import base64
from contextlib import contextmanager
from functools import partial
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic

import uvicorn

from gate2.case import qualified
from gate2.fixtures import digest, encode, reply
from gate2.run import EVIDENCE as GATE2_EVIDENCE, PATIENT_FILES, REPO
from gate3.console import answered, asked, opened, silent
from gate3.queue import Queue
from gate3.recorded import RECORDINGS, from_gate2
from gate3.rename import moves, written
from gate3.runtime import Runtime, Supervisor, load_recorded
from gate3.scenario import DAYS, PINS, record
from gate3.web import create_app

PROBE_FILES = (*PATIENT_FILES, "gate3/__init__.py", "gate3/rename.py", "gate3/trial.py")
ADAPTER = '''from .reader import read_rate as original_read_rate
def read_rate(payload):
    copy = dict(payload)
    ref = copy.get("reference")
    if type(ref) is int:
        copy["reference"] = str(ref)
    return original_read_rate(copy)
'''


def interpreters():
    suffix = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    return {pin: Path(os.environ.get(variable, REPO / f"{env}/{suffix}")).resolve() for pin, variable, env in (
        ("1.10.27", "IWY_GATE3_PYTHON_V1", ".venv-gate2-v1"),
        ("2.14.4", "IWY_GATE3_PYTHON_V2", ".venv-gate2"))}


def invoke(python, root, verb, value, timeout=100):
    argument = encode(value)
    if verb in {"batch", "prove", "settings_proof", "show", "undone", "apply", "again"}:
        argument = base64.b64encode(argument)
    result = subprocess.run([str(python), "-B", "-m", "gate3.trial", verb, argument.decode()],
                            cwd=root, capture_output=True, timeout=timeout, check=True)
    return json.loads(result.stdout)


def prepare(root, python):
    snapshots = {}
    for day in ("tuesday", "monday"):
        currencies = ("INR",) * 6 if day == "monday" else ("INR",) * 2 + ("inr",) * 4
        snapshots.update(prepare_history(root, python, day, DAYS[day], PINS[day], currencies))
    return snapshots


def prepare_history(root, python, day, checkpoints, pins, currencies):
    snapshots = {}
    work = root / "preparing"
    work.mkdir()
    try:
        for name in PROBE_FILES:
            dest = work / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / name, dest)
        if invoke(python[pins[0]], work, "initial_clean", None) is not True:
            raise RuntimeError("The original patient files were not restored cleanly.")
        for index, (checkpoint, pin, currency) in enumerate(zip(checkpoints, pins, currencies, strict=True)):
            result = invoke(python[pin], work, "checkpoint", {"index": index, "currency": currency})
            if result["library"] != pin or result["settings"]["currency"] != currency:
                raise RuntimeError("A local checkpoint did not match its prepared configuration.")
            saved = root / checkpoint
            shutil.copytree(work, saved)
            snapshots[day, index + 1] = (saved, python[pin])
    finally:
        shutil.rmtree(work)
    return snapshots


class LocalBox:
    def __init__(self, directory):
        self.directory = directory
        directory.mkdir(exist_ok=True)
        self.names = {}

    def upload(self, name, blob):
        identifier = digest(blob)
        if self.names.setdefault(name, identifier) != identifier:
            raise ValueError("Box contains a different file at the case path")
        (self.directory / identifier).write_bytes(blob)
        return identifier

    def find(self, name):
        return self.names.get(name)

    def download(self, identifier):
        return (self.directory / identifier).read_bytes()


class LocalModel:
    def choose(self, _complaint):
        return {"type": "settle_total"}

    def look_ahead(self, _original, _reply, _options):
        return ["empty", "extra"]

    def propose(self, _original, old, new, *_evidence, **_options):
        return written(moves(old, new))


class LocalLab:
    report = staticmethod(silent)

    def __init__(self, root, snapshots, case_id, day, _deadline):
        self.path, self.snapshots, self.day = root / case_id, snapshots, day
        self.forks = 0

    def cleanup(self):
        if self.path.exists():
            shutil.rmtree(self.path)

    @contextmanager
    def open(self, position):
        self.forks += 1
        snapshot, python = self.snapshots[self.day, position]
        try:
            name = f"local-probe-{self.forks}"
            self.report(computer=name, command=opened("local-patient", position, name), lines=["The local copy is ready."], seconds=0)
            yield LocalProbe(self.path, snapshot, python, name, self.report)
        finally:
            self.cleanup()


class LocalProbe:
    def __init__(self, path, snapshot, python, label, report=silent):
        self.path, self.snapshot, self.python, self.label, self.report = path, snapshot, python, label, report

    def run(self, verb, payload, *, fresh=True):
        if fresh:
            if self.path.exists():
                shutil.rmtree(self.path)
            shutil.copytree(self.snapshot, self.path)
        started = monotonic()
        result = invoke(self.python, self.path, verb, payload)
        self.report(computer=self.label, command=asked(verb, payload), lines=answered(verb, result),
                    seconds=round(monotonic() - started, 2))
        return {**result, "probe": self.label}


def local_app(root, snapshots):
    box = LocalBox(root / "local-box")
    baseline = record(box, "history", reply("string"))
    queue, model = Queue(root / "queue.sqlite", daily=100, budget=20_000_000), LocalModel()
    runtime = Runtime(queue, lambda: box, model, partial(LocalLab, root, snapshots), baseline,
                      (REPO / "patient/trip_kitty/reader.py").read_text(encoding="utf-8"), hold=lambda *_: None)
    return create_app(queue, model, Supervisor(runtime.work), local=True, recorded=local_recording)


def local_recording(evidence=REPO / ".gate3-evidence"):
    # The same recordings, in the same order, as setup puts on the live page.
    cases = [case for case in map(load_recorded, (evidence / name for name in RECORDINGS)) if case]
    if cases:
        return {"cases": cases}
    saved = load_recorded(evidence / "recorded.json")
    if saved:
        return saved
    for path in sorted(GATE2_EVIDENCE.glob("case-*.json")):
        case = load_recorded(path)
        if case and qualified(case):
            return from_gate2(case)
    return None


def main():
    python = interpreters()
    for pin, executable in python.items():
        result = subprocess.run([str(executable), "-c", "import pydantic; print(pydantic.__version__)"],
                                capture_output=True, check=True)
        if result.stdout.strip().decode() != pin:
            raise SystemExit(f"The local environment for Pydantic {pin} has the wrong version.")
    print("LOCAL TEST · Preparing the two real Trip Kitty days.", flush=True)
    with TemporaryDirectory(prefix="iwy-gate3-local-") as directory:
        root = Path(directory)
        uvicorn.run(local_app(root, prepare(root, python)), host="127.0.0.1", port=8080, access_log=False)


if __name__ == "__main__":
    main()
