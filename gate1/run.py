"""Run the feasibility experiments against one real Sprites 2 organization."""

import argparse
import base64
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from math import isfinite
import os
from pathlib import Path
import re
import signal
from time import monotonic, sleep
from uuid import uuid4

from core_logic import RUNS_REQUIRED, combine, investigate
from gate1 import budget
from gate1.connectors import MODEL_ID_PATTERN
from gate1.guest import POSTER_TEXT, TEST, TODAY_EXPENSE, digest, encode
from gate1.sprites import ApiError, DENY_NETWORK, GateError, MAX_CPUS, MAX_DISK_GB, MAX_RAM_GB, Sprites


REPO = Path(__file__).resolve().parents[1]
EVIDENCE = REPO / ".gate1-evidence"
PATIENT_PREFIX = "iwy-controller-"
PROBE_PREFIX = "iwy-g1-probe-"
GUEST_DIR = "/home/sprite/iwy-gate1"
GUEST_BOOTSTRAP = GUEST_DIR + "/python312"
GUEST_PYTHON = GUEST_DIR + "/env/bin/python"
VERSIONS = {1: "1.10.27", 2: "2.14.4"}
BALANCES = {"Asha": 4160, "Dev": -4160}
COMPLAINT = ("For our weekend trip, tapping the button that tells me who owes whom sends me "
             "to an error screen. Can you check how much each person owes?")
CONNECTORS_SECONDS = 10 * 60
CONNECTORS_CLEANUP_SECONDS = 60
LIVE_CLEANUP_SECONDS = 90
LIVE_SPEND_LIMIT_CENTS = 8
SPRITE_SIZE_CAPS = {"max_cpus": MAX_CPUS, "max_ram_gb": MAX_RAM_GB, "max_disk_gb": MAX_DISK_GB}
UPLOAD_CHUNK_CHARS = 2_000
WRITE_REFUSAL_STATUSES = {400, 401, 403, 404, 405, 409, 410, 413, 415, 422, 501}
READER_HASH = digest((REPO / "reference_fix.py").read_bytes())
TEST_HASH = digest(encode(TEST))
RUNNER_HASH = digest((REPO / "gate1" / "guest.py").read_bytes())

APPEND_UPLOAD_CHUNK = """import sys
with open(sys.argv[1], sys.argv[2]) as staging:
    staging.write(sys.argv[3].encode('ascii'))
"""

FINISH_UPLOAD = """import base64, pathlib, sys
staging, target = map(pathlib.Path, sys.argv[1:])
decoded = staging.with_suffix('.part')
try:
    decoded.write_bytes(base64.b64decode(staging.read_bytes(), validate=True))
    decoded.replace(target)
finally:
    decoded.unlink(missing_ok=True)
    staging.unlink(missing_ok=True)
"""

REMOTE_FILE_SHA256 = """import hashlib, pathlib, sys
print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())
"""

BOOTSTRAP = r'''set -eu
mkdir -p "$1"
if python3 -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'; then
    python3 -c 'import sys; print(sys.executable)' > "$1/python-path"
else
    if ! command -v uv >/dev/null; then
        python3 -m venv "$1/bootstrap"
        "$1/bootstrap/bin/python" -m pip install --disable-pip-version-check uv
        export PATH="$1/bootstrap/bin:$PATH"
    fi
    uv python install 3.12
    uv python find --managed-python 3.12 > "$1/python-path"
fi
ln -s "$(cat "$1/python-path")" "$1/python312"
"$1/python312" -m venv "$1/env"
"$1/env/bin/python" -m pip download --disable-pip-version-check --only-binary=:all: \
    --dest "$1/wheels" pydantic==1.10.27 idna==3.11
"$1/env/bin/python" -m pip download --disable-pip-version-check --only-binary=:all: \
    --dest "$1/wheels" pydantic==2.14.4
'''


@dataclass(frozen=True)
class Snapshot:
    id: str
    version: int
    variant: str
    result: str
    today: bool = False


SNAPSHOTS = (
    Snapshot("g1-base", 1, "string", "P"),
    Snapshot("g1-outage", 1, "renamed", "F"),
    Snapshot("g1-upgrade-first", 2, "string", "P"),
    Snapshot("g1-upgrade-first-today", 2, "number", "F", today=True),
    Snapshot("g1-service-first", 1, "number", "P"),
    Snapshot("g1-service-first-today", 2, "number", "F", today=True),
)
HISTORIES = {
    "upgrade_first": (SNAPSHOTS[:4], (2, 2), 0, 1, 2),
    "service_first": (SNAPSHOTS[:2] + SNAPSHOTS[4:], (3, 3), 2, 2, 0),
}
CASE_ROUNDS = {"upgrade_first": 3, "service_first": 1}
EXPECTED_CASES = sum(CASE_ROUNDS.values())


def require(condition, message):
    if not condition:
        raise GateError(message)


def config_reading(sprite):
    config = sprite.get("config")
    if not isinstance(config, dict):
        config = {}
    return {"backend": sprite.get("backend"), "ephemeral_disk": config.get("ephemeral_disk"),
            **{key: config.get(key) for key in SPRITE_SIZE_CAPS}}


def diagnostic_value(value):
    if type(value) is float and not isfinite(value):
        return str(value)
    if isinstance(value, str):
        return value[:128]
    if value is None or type(value) in {bool, int, float}:
        return value
    return f"<{type(value).__name__}>"


def checked_config(sprite, *, ephemeral):
    reading = config_reading(sprite)
    for key, expected in (("backend", "sprites_2"), ("ephemeral_disk", ephemeral)):
        value = reading[key]
        require(type(value) is type(expected) and value == expected,
                f"Sprite configuration {key}={diagnostic_value(value)!r} must be {expected!r}")
    for key, cap in SPRITE_SIZE_CAPS.items():
        value = reading[key]
        # The bounded comparison also excludes infinities and NaN.
        require(type(value) in {int, float} and 0 < value <= cap,
                f"Sprite configuration {key}={diagnostic_value(value)!r} must be a finite number above 0 and at most {cap}")
    return {key: reading[key] for key in SPRITE_SIZE_CAPS}


def check_guest_resources(resources, *, config_verified=False):
    cpus, memory = resources.get("effective_cpus"), resources.get("effective_memory_bytes")
    if (type(cpus) in {int, float} and 0 < cpus <= MAX_CPUS
            and type(memory) is int and 0 < memory <= MAX_RAM_GB * 1024 ** 3):
        return None
    message = "Guest reading exceeds 2 CPUs or 2 GiB or is missing resource evidence."
    if config_verified:
        return f"{message} Fly's configuration confirms the caps."
    raise GateError(message)


def delete_owned(api, evidence, name, owner, *, sprite_id=None, wait_for_create=False):
    deadline = monotonic() + min(80 if wait_for_create else 0, api.time_remaining())
    while True:
        try:
            sprite = api.get(name)
        except ApiError as exc:
            if exc.status != 404:
                raise
            if monotonic() >= deadline:
                break
            sleep(min(2, api.time_remaining()))
        else:
            require(sprite.get("name") == name and owner in sprite.get("labels", [])
                    and (sprite_id is None or sprite.get("id") == sprite_id),
                    f"cannot verify ownership of {name}; deletion skipped")
            amount = (sprite.get("spend_limit") or {}).get("month_spend_cents")
            if type(amount) is int and amount >= 0:
                evidence.record("fly_sprite_spend_estimate", sprite=name, estimated_cents=amount)
            evidence.timed("delete", lambda: api.delete(name), sprite=name)
            break
    evidence.record("sprite_absent", sprite=name)


class Evidence:
    def __init__(self, run_id, *, print_operations=False):
        self.run_id = run_id
        self.print_operations = print_operations
        self.progress_clock = None
        self.projected_finish = None
        EVIDENCE.mkdir(exist_ok=True)
        self.path = EVIDENCE / f"{run_id}.jsonl"

    def record(self, event, **data):
        row = {"time_utc": datetime.now(timezone.utc).isoformat(), "event": event, **data}
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, sort_keys=True) + "\n")
            if event in {"spend_reserved", "run_owner", "intend_create", "sprite_absent", "spend_estimated"}:
                stream.flush()
                os.fsync(stream.fileno())
        if event in {"blocked", "case", "reset_proof", "box_retrieval", "model", "gate", "cleanup",
                     "connectors_result", "spend_reserved", "spend_estimated", "run_projection",
                     "sprite_resources_warning", "progress"} or (
            event == "operation" and self.print_operations
        ):
            print(json.dumps(row, sort_keys=True), flush=True)

    def timed(self, operation, function, **context):
        start = monotonic()
        try:
            result = function()
        except GateError as exc:
            api_failure = {"status": exc.status, "code": exc.code} if isinstance(exc, ApiError) else {}
            self.record("operation", operation=operation, ok=False, error=str(exc),
                        seconds=round(monotonic() - start, 3), **api_failure, **context)
            self.progress(context.get("step", operation), ok=False)
            raise
        self.record("operation", operation=operation, ok=True, seconds=round(monotonic() - start, 3), **context)
        self.progress(context.get("step", operation), ok=True)
        return result

    def progress(self, step, *, ok):
        if self.progress_clock is None:
            return
        started, prior = self.progress_clock
        elapsed = monotonic() - started
        self.record("progress", step=step, ok=ok, elapsed_seconds=round(elapsed, 3),
                    projected_finish_utc=self.projected_finish,
                    cumulative_estimated_usd=budget.dollars(prior + budget.estimate(elapsed, 2)))


def guest_script(exec_command, name, script, action, *values, python=GUEST_PYTHON, timeout=30):
    argv = [python, f"{GUEST_DIR}/{script}.py", action, json.dumps(values)]
    output = exec_command(name, argv, step=action, timeout=timeout)
    try:
        record = json.loads(output)
    except ValueError:
        raise GateError(f"{action}: {script} returned invalid JSON") from None
    if not isinstance(record, dict):
        raise GateError(f"{action}: {script} did not return an object")
    if "connector_error" in record:
        code = record["connector_error"]
        if not isinstance(code, str) or not re.fullmatch(r"[a-z0-9_]{1,64}", code):
            code = "invalid_connector_response"
        raise GateError(f"{action}: {code}")
    return record


def state_matches(state, snapshot):
    return (
        state.get("label") == snapshot.id and state.get("today") is snapshot.today
        and state.get("pydantic") == VERSIONS[snapshot.version] and state.get("python", "").startswith("3.12.")
        and state.get("reader_sha256") == READER_HASH and state.get("poster") == (POSTER_TEXT if snapshot.today else None)
        and state.get("expense_cents") == (TODAY_EXPENSE if snapshot.today else None)
        and all(state.get(key) is False for key in ("marker", "reset_row", "package_present", "adapter"))
    )


def normalize(result, recording):
    if result.get("result") == "P" and result.get("signature") is None:
        if (result.get("balances_cents") == BALANCES
                and result.get("replayed_body_sha256") == recording["body_sha256"]
                and result.get("reference") == "1042"):
            return "P", None
    if result.get("result") == "F" and result.get("signature") in {"reference:string_type", "rate:missing"}:
        return "F", result["signature"]
    return "?", None


def archive_record(blob, checksum, source, file_id=None):
    require(digest(blob) == checksum, "recording archive hash mismatch")
    try:
        document = json.loads(blob)
        body = base64.b64decode(document["body"], validate=True)
        require(digest(body) == document["body_sha256"], "recording body hash mismatch")
    except (ValueError, KeyError, TypeError):
        raise GateError("recording archive is invalid") from None
    return {"replay": {"recording_b64": base64.b64encode(blob).decode("ascii"), "expected_digest": checksum},
            "archive_sha256": checksum, "body_sha256": document["body_sha256"], "source": source,
            "box_file_id": file_id}


def correct_case(result, expected):
    _, fragile, baseline, last_compatible, old_reply = expected
    return (result.get("verdict") == "both_together" and result.get("cells") == tuple("PPPF")
            and result.get("became_fragile") == fragile and result.get("failure_began") == (3, 3)
            and result.get("baseline") == baseline and result.get("last_compatible") == last_compatible
            and result.get("last_good") == 2 and result.get("old_reply") == old_reply)


def investigate_grouped(reply_ids, measure):
    """Collect each app's required replies together, then use the corrected decision logic."""
    today = len(reply_ids) - 1
    results = {}
    opened = set()
    accepted_reply = last_good = None

    def collect(app, reply):
        if (app, reply) not in results:
            results[app, reply] = measure(app, reply)
        return results[app, reply]

    def lookup(app, reply):
        nonlocal accepted_reply, last_good
        if app not in opened:
            opened.add(app)
            if app == today:
                if collect(today, today) == "F":
                    tried = {reply_ids[today]}
                    for index in range(today - 1, -1, -1):
                        if reply_ids[index] in tried:
                            continue
                        tried.add(reply_ids[index])
                        if collect(today, index) == "P":
                            accepted_reply = index
                            break
                    if accepted_reply is None:
                        # The core can fall back to any last-good reply source.
                        for index in range(today):
                            collect(today, index)
            else:
                own = collect(app, app)
                current = collect(app, today)
                if own == "P":
                    if last_good is None:
                        last_good = app
                    if app == last_good or current == "P":
                        collect(app, accepted_reply if accepted_reply is not None else last_good)
        require((app, reply) in results, "grouped trial schedule omitted an evidence pair")
        return results[app, reply]

    result = investigate(len(reply_ids), lookup, reply_ids)
    return result, {app: value for (app, reply), value in results.items() if app == reply}


class LiveRun:
    def __init__(self, api, evidence, args, *, started, deadline, prior_spend):
        self.api = api
        self.evidence = evidence
        self.args = args
        self.patient = PATIENT_PREFIX + evidence.run_id
        self.owner = "iwy-gate1-run-" + uuid4().hex
        self.probe = None
        self.probe_id = None
        self.probe_count = 0
        self.fork_attempts = []
        self.active_snapshot = None
        self.probe_fresh = False
        self.native_reset = True
        self.reset_proven = False
        self.started = started
        self.deadline = deadline
        self.prior_spend = prior_spend
        self.recordings = {}
        self.connector_queries = {"box"}
        self.probe_environment_verified = False

    def time_left(self):
        require(monotonic() < self.deadline, "Gate 1 live time budget elapsed")

    def exec(self, name, argv, *, step, timeout=30, allow_nonzero=False):
        options = {"timeout": timeout}
        if allow_nonzero:
            options["allow_nonzero"] = True
        try:
            return self.evidence.timed("exec", lambda: self.api.exec(name, argv, **options),
                                       sprite=name, step=step)
        except GateError as exc:
            raise GateError(f"{step}: {exc}") from None

    def call(self, name, action, *values, connector=False, timeout=30):
        script = "connectors" if connector else "guest"
        python = "python3" if connector or self.args.mode == "connectors" else GUEST_PYTHON
        return guest_script(self.exec, name, script, action, *values, python=python, timeout=timeout)

    def validate_state(self, name, snapshot):
        state = self.call(name, "state")
        require(state_matches(state, snapshot), f"unexpected filesystem or version at {snapshot.id}")
        return state

    def copy_fixture(self):
        self.exec(self.patient, ["mkdir", "-p", GUEST_DIR], step="mkdir")
        files = [REPO / "gate1" / "guest.py", REPO / "gate1" / "connectors.py"]
        if self.args.mode == "live":
            files.append(REPO / "reference_fix.py")
        for path in files:
            target = f"{GUEST_DIR}/{path.name}"
            data = path.read_bytes()
            step = f"upload_{path.stem}"
            method = "fs_write"
            try:
                self.evidence.timed("upload_fixture", lambda: self.api.write_file(self.patient, target, data),
                                    sprite=self.patient, step=step)
            except ApiError as exc:
                if exc.status not in WRITE_REFUSAL_STATUSES or exc.code == "sprite_spend_limit_reached":
                    raise GateError(f"{step}: {exc}") from None
                method = "exec_chunks"
                self.copy_fixture_chunks(target, data, step)
            expected = digest(data)
            actual = self.exec(self.patient, ["python3", "-c", REMOTE_FILE_SHA256, target],
                               step=f"verify_{path.stem}").strip()
            actual_sha256 = actual.decode("ascii") if re.fullmatch(rb"[0-9a-f]{64}", actual) else None
            matches = actual_sha256 == expected
            self.evidence.record("fixture_hash", sprite=self.patient, file=path.name, method=method,
                                 expected_sha256=expected, actual_sha256=actual_sha256, verified=matches)
            require(matches, f"verify_{path.stem}: SHA-256 mismatch for {path.name}")

    def copy_fixture_chunks(self, target, data, step):
        staging = f"{target}.{uuid4().hex}.b64"
        encoded = base64.b64encode(data).decode("ascii")
        for offset in range(0, max(len(encoded), 1), UPLOAD_CHUNK_CHARS):
            chunk = encoded[offset:offset + UPLOAD_CHUNK_CHARS]
            mode = "xb" if offset == 0 else "ab"
            self.exec(self.patient, ["python3", "-c", APPEND_UPLOAD_CHUNK, staging, mode, chunk],
                      step=f"{step}_chunk_{offset // UPLOAD_CHUNK_CHARS + 1}")
        self.exec(self.patient, ["python3", "-c", FINISH_UPLOAD, staging, target], step=f"{step}_finalize")

    def install(self, name, package):
        return self.exec(name, [GUEST_PYTHON, "-m", "pip", "install", "--disable-pip-version-check",
                                "--no-index", "--find-links", GUEST_DIR + "/wheels", package],
                         step="install_package", timeout=90)

    def model(self):
        self.time_left()
        provider, model = self.args.model
        try:
            result = self.evidence.timed("model_call", lambda: self.call(
                self.patient, "choose_test", provider, model, COMPLAINT, connector=True, timeout=110
            ), provider=provider)
            require(result.get("test") == {"type": "settle_total"}, "model chose the wrong test for the complaint")
            if provider == "groq":
                require(result.get("model_listed") is True and isinstance(result.get("connector_name"), str),
                        "Groq connector discovery or model listing was not verified")
                self.connector_queries.update((result["connector_name"], "api.groq.com"))
            else:
                self.connector_queries.add(provider)
        except GateError as exc:
            self.evidence.record("blocked", part="model", provider=provider, error=str(exc))
            raise
        self.evidence.record("model", complaint=COMPLAINT, **result)

    def recording(self, snapshot):
        self.time_left()
        filename = f"iwy-gate1-{self.evidence.run_id}-{snapshot.id}.json"
        try:
            upload = self.evidence.timed("box_upload", lambda: self.call(
                self.patient, "box_upload", snapshot.variant, filename, self.args.box_folder,
                connector=True, timeout=75), checkpoint_id=snapshot.id)
            file_id = upload["file_id"]
            self.evidence.record("box_upload", checkpoint_id=snapshot.id, box_file_id=file_id,
                                 local_file_cleared=upload["local_file_cleared"], filename=filename)
            require(upload["local_file_cleared"] is True, "Box upload copy was not cleared")
            download = self.evidence.timed("box_download", lambda: self.call(
                self.patient, "box_download", file_id, connector=True, timeout=75
            ), checkpoint_id=snapshot.id, box_file_id=file_id)
            try:
                blob = base64.b64decode(download["archive_b64"], validate=True)
            except (ValueError, KeyError, TypeError):
                raise GateError("Box download did not contain an archive") from None
            record = archive_record(blob, upload["archive_sha256"], "box", file_id)
            self.evidence.record("box_retrieval", checkpoint_id=snapshot.id, box_file_id=file_id,
                                 archive_sha256=record["archive_sha256"], bytes=len(blob), verified=True)
            return record
        except GateError as exc:
            self.evidence.record("blocked", part="box", checkpoint_id=snapshot.id, error=str(exc))
            raise

    def start_controller(self, slots):
        names, running_limit = self.api.list()
        require(len(names) + slots <= 3, "Gate 1 does not have enough slots within the three-Sprite limit")
        require(self.patient not in names
                and not any(name.startswith(PROBE_PREFIX + self.evidence.run_id + "-") for name in names),
                "this run ID already has Sprites in the organization")
        self.evidence.record("inventory", existing_count=len(names), platform_running_limit=running_limit)
        self.evidence.record("run_owner", label=self.owner)
        self.evidence.record("intend_create", sprite=self.patient)
        sprite = self.evidence.timed("create", lambda: self.api.create(self.patient, self.owner), sprite=self.patient)
        self.validate_sprite(self.patient, sprite, ephemeral=False, source="create")
        self.evidence.record("spend_limit", sprite=self.patient,
                             **self.api.set_limit(self.patient, self.args.spend_limit_cents))
        self.evidence.timed("start", lambda: self.api.start(self.patient), sprite=self.patient)
        self.copy_fixture()
        self.verify_resources(self.patient, config_verified=True, python="python3")

    def validate_sprite(self, name, sprite, *, ephemeral, source="get"):
        reading = config_reading(sprite)
        details = {key: diagnostic_value(value) for key, value in reading.items()}
        self.evidence.record("sprite_config_reading", sprite=name, source=source, **details)
        try:
            sprite_id = sprite.get("id")
            require(sprite.get("name") == name and self.owner in sprite.get("labels", [])
                    and isinstance(sprite_id, str) and bool(sprite_id), "created Sprite identity could not be verified")
            self.evidence.record("owned_sprite", sprite=name, sprite_id=sprite_id)
            if source == "create" and any(reading[key] is None for key in SPRITE_SIZE_CAPS):
                sprite = self.api.get(name)
                source = "get"
                details = {key: diagnostic_value(value) for key, value in config_reading(sprite).items()}
                self.evidence.record("sprite_config_reading", sprite=name, source=source, **details)
                require(sprite.get("name") == name and sprite.get("id") == sprite_id
                        and self.owner in sprite.get("labels", []), "GET did not return the created Sprite")
            sizing = checked_config(sprite, ephemeral=ephemeral)
        except GateError as exc:
            self.evidence.record("blocked", part="sprite_config", sprite=name, source=source, error=str(exc), **details)
            raise
        self.evidence.record("sprite_config", sprite=name, **sizing, ephemeral_disk=ephemeral)
        return sprite_id

    def verify_resources(self, name, *, config_verified, python=GUEST_PYTHON):
        resources = guest_script(self.exec, name, "guest", "resources", python=python)
        reading = {key: diagnostic_value(resources.get(key)) for key in ("effective_cpus", "effective_memory_bytes")}
        self.evidence.record("sprite_resources", sprite=name, **reading)
        warning = check_guest_resources(resources, config_verified=config_verified)
        if warning:
            self.evidence.record("sprite_resources_warning", sprite=name, warning=warning, **reading)

    def connectors(self):
        self.start_controller(slots=1)
        try:
            self.model()
            model_ok = True
        except GateError:
            model_ok = False
        try:
            self.recording(SNAPSHOTS[0])
            box_ok = True
        except GateError:
            box_ok = False
        return {"model_ok": model_ok, "box_hash_ok": box_ok}

    def save_snapshot(self, snapshot):
        state = self.call(self.patient, "snapshot", snapshot.id, snapshot.today)
        require(state_matches(state, snapshot), f"controller state did not match {snapshot.id}")
        recording = self.recordings[snapshot.id] = self.recording(snapshot)
        self.exec(self.patient, ["sync"], step="checkpoint_sync")
        self.evidence.timed("checkpoint", lambda: self.api.checkpoint(self.patient, snapshot.id),
                            checkpoint_id=snapshot.id)
        self.evidence.record("checkpoint", checkpoint_id=snapshot.id, pydantic=state["pydantic"],
                             python=state["python"], reply_source=recording["source"],
                             reply_sha256=recording["archive_sha256"])

    def prepare(self):
        self.model()
        self.exec(self.patient, ["sh", "-c", BOOTSTRAP, "iwy-bootstrap", GUEST_DIR], step="bootstrap", timeout=540)
        version = None
        for index, snapshot in enumerate(SNAPSHOTS):
            self.time_left()
            if index == 4:
                branch = SNAPSHOTS[1]
                self.restore_checkpoint(branch)
                version = branch.version
            if version != snapshot.version:
                self.install(self.patient, f"pydantic=={VERSIONS[snapshot.version]}")
                version = snapshot.version
            self.save_snapshot(snapshot)
            if index == 0:
                self.change_policy(locked=True)
                self.pilot(snapshot)
                self.change_policy(locked=False)
        self.change_policy(locked=True)
        if self.api.get(self.patient).get("status") == "running":
            self.evidence.timed("patient_stop", lambda: self.api.stop(self.patient))

    def change_policy(self, *, locked):
        def apply():
            self.api.request("POST" if locked else "DELETE", self.api.path(self.patient) + "/policy/network",
                             DENY_NETWORK if locked else None)
            self.api.wait_running(self.patient)
            if locked:
                self.verify_policy(self.patient)

        self.evidence.timed("policy_change", apply, sprite=self.patient, locked=locked)

    def restore_checkpoint(self, snapshot):
        before = self.api.checkpoint_ids(self.patient)
        self.evidence.timed("restore", lambda: self.api.restore(self.patient, snapshot.id), checkpoint_id=snapshot.id)
        restored = self.validate_state(self.patient, snapshot)
        after = self.api.checkpoint_ids(self.patient)
        require(before <= after, "restore changed earlier checkpoint availability")
        self.evidence.record("restore_preserved_history", checkpoint_id=snapshot.id, retained_ids=sorted(before))
        return restored

    def pilot(self, snapshot):
        probe_started = monotonic()
        self.open_probe(snapshot)
        opened = monotonic() - probe_started
        reset = self.verify_reset(snapshot)
        restore_started = monotonic()
        dirty = self.call(self.patient, "dirty")
        require(dirty.get("marker") is True and dirty.get("reset_row") is True,
                "pilot restore mutation could not be confirmed")
        restored = self.restore_checkpoint(snapshot)
        self.evidence.record("restore_proof", checkpoint_id=snapshot.id, before=dirty, after=restored)
        restore_seconds = monotonic() - restore_started
        test_started = monotonic()
        require(self.observation(snapshot, snapshot, "pilot") == ("P", None),
                "baseline Box replay did not pass on the pilot fork")
        test_seconds = monotonic() - test_started
        delete_started = monotonic()
        self.close_probe()
        deleted = monotonic() - delete_started
        operations = {row.get("step", row["operation"]): row["seconds"] for row in budget.journal(self.evidence.path)
                      if row["event"] == "operation" and row["ok"]}
        work = budget.live_work(CASE_ROUNDS, native_reset=self.native_reset)
        elapsed = monotonic() - self.started
        projected = budget.project_live_seconds(elapsed=elapsed, work=work, native_reset=self.native_reset, reset=reset,
                                                probe_open=opened, probe_delete=deleted, test=test_seconds,
                                                checkpoint=operations["checkpoint"] + operations["checkpoint_sync"]
                                                + operations["snapshot"],
                                                box=operations["box_upload"] + operations["box_download"],
                                                restore=restore_seconds, policy=operations["policy_change"],
                                                cleanup=LIVE_CLEANUP_SECONDS)
        projected_total = self.prior_spend + budget.estimate(projected, 2)
        available_seconds = self.deadline + LIVE_CLEANUP_SECONDS - self.started
        fits = projected <= available_seconds and projected_total <= budget.APPROVED_TOTAL
        self.evidence.projected_finish = (datetime.now(timezone.utc) + timedelta(seconds=projected - elapsed)).isoformat()
        self.evidence.record("run_projection", measured_reset_seconds=round(reset, 3),
                             projected_total_seconds=projected, time_limit_seconds=available_seconds,
                             projected_finish_utc=self.evidence.projected_finish, planned_work=work,
                             cumulative_estimated_usd=budget.dollars(projected_total), fits=fits)
        require(fits, "full live run projected to exceed the approved time or cumulative budget")

    def verify_policy(self, name):
        policy = self.api.request("GET", self.api.path(name) + "/policy/network")
        saved = policy.get("rules", [])
        require(len(saved) == 1 and saved[0].get("domain") == "*" and saved[0].get("action") == "deny",
                "deny-all egress policy was not confirmed")

    def close_probe(self):
        if self.probe is not None:
            delete_owned(self.api, self.evidence, self.probe, self.owner, sprite_id=self.probe_id)
            self.probe = None
            self.probe_id = None
            self.active_snapshot = None

    def open_probe(self, snapshot):
        self.time_left()
        self.close_probe()
        names, _ = self.api.list()
        require(len(names) < 3, "a probe would exceed the three-Sprite limit")
        # Rate limit creates and forks below the documented Free plan limit even on rapid retries.
        now = monotonic()
        self.fork_attempts = [stamp for stamp in self.fork_attempts if stamp > now - 60]
        if len(self.fork_attempts) >= 8:
            sleep(min(self.api.time_remaining(), max(0, self.fork_attempts[0] + 60 - now)))
            self.time_left()
        self.fork_attempts.append(monotonic())
        self.probe_count += 1
        name = f"{PROBE_PREFIX}{self.evidence.run_id}-{self.probe_count:03d}"
        self.evidence.record("intend_create", sprite=name)
        self.probe = name
        self.evidence.timed("fork", lambda: self.api.fork(self.patient, snapshot.id, name),
                            checkpoint_id=snapshot.id, sprite=name)
        sprite = self.api.get(name)
        self.probe_id = self.validate_sprite(name, sprite, ephemeral=True)
        self.evidence.record("spend_limit", sprite=name, **self.api.set_limit(name, self.args.spend_limit_cents))
        self.verify_policy(name)
        if self.api.get(name).get("status") == "running":
            self.evidence.timed("fork_stop", lambda: self.api.stop(name), sprite=name)
        self.evidence.timed("start", lambda: self.api.start(name), checkpoint_id=snapshot.id, sprite=name)
        if not self.probe_environment_verified:
            self.verify_resources(name, config_verified=True)
            self.verify_connector_isolation(name)
            self.probe_environment_verified = True
        self.validate_state(name, snapshot)
        self.active_snapshot = snapshot
        self.probe_fresh = True

    def verify_connector_isolation(self, name):
        for connector in sorted(self.connector_queries):
            output = self.exec(name, ["sprite-env", "connectors", "find", connector],
                               step="check_probe_connector_access", allow_nonzero=True)
            try:
                lookup = json.loads(output)
            except ValueError:
                raise GateError("probe connector discovery returned invalid JSON") from None
            require(isinstance(lookup, dict) and lookup.get("match") in {"restricted", "available", "none"},
                    "probe connector access is not isolated")

    def cold_reset(self, snapshot):
        name = self.probe
        start = monotonic()
        try:
            self.evidence.timed("reset_stop", lambda: self.api.stop(name), sprite=name)
            self.evidence.timed("reset_start", lambda: self.api.start(name), sprite=name)
            self.validate_state(name, snapshot)
        except GateError as exc:
            self.native_reset = False
            self.evidence.record("operation", operation="reset", ok=False, sprite=name,
                                 seconds=round(monotonic() - start, 3), error=str(exc))
            raise
        self.evidence.record("operation", operation="reset", ok=True, sprite=name,
                             checkpoint_id=snapshot.id, seconds=round(monotonic() - start, 3))

    def clean_probe(self, snapshot):
        self.time_left()
        if self.active_snapshot != snapshot:
            self.open_probe(snapshot)
        elif not self.probe_fresh:
            if self.native_reset:
                try:
                    self.cold_reset(snapshot)
                    self.probe_fresh = True
                    return
                except GateError as exc:
                    self.evidence.record("blocked", part="native_reset", error=str(exc), fallback="delete_and_fork")
            self.open_probe(snapshot)

    def verify_reset(self, snapshot):
        self.clean_probe(snapshot)
        self.install(self.probe, "idna==3.11")
        dirty = self.call(self.probe, "dirty")
        require(all(dirty.get(key) is True for key in ("marker", "reset_row", "package_present")),
                "reset mutation could not be confirmed")
        self.probe_fresh = False
        started = monotonic()
        self.clean_probe(snapshot)
        restored = self.validate_state(self.probe, snapshot)
        seconds = monotonic() - started
        self.reset_proven = True
        self.evidence.record("reset_proof", sprite=self.probe, before=dirty, after=restored,
                             seconds=round(seconds, 3),
                             method="cold_stop_start" if self.native_reset else "delete_and_fork")
        return seconds

    def observation(self, app, source, context):
        self.clean_probe(app)
        record = self.recordings[source.id]
        self.probe_fresh = False
        data = record["replay"]
        try:
            result = self.evidence.timed("test", lambda: self.call(
                self.probe, "trial", data["recording_b64"], data["expected_digest"]
            ), sprite=self.probe, checkpoint_id=app.id, response_checkpoint_id=source.id)
            observation = normalize(result, record)
        except GateError as exc:
            result = {"reason": str(exc)}
            observation = "?", None
        self.evidence.record("observation", checkpoint_id=app.id, response_checkpoint_id=source.id,
                             replay=(app != source), recording_source=record.get("source"),
                             recording_sha256=record.get("archive_sha256"), box_file_id=record.get("box_file_id"),
                             result=observation[0], signature=observation[1], sprite=self.probe,
                             test_sha256=TEST_HASH, runner_sha256=RUNNER_HASH, context=context,
                             balances_cents=result.get("balances_cents"), diagnostic=result.get("reason"))
        return observation

    def combined(self, app, source, context):
        return combine([self.observation(app, source, context) for _ in range(RUNS_REQUIRED)])

    def cases(self):
        correct = 0
        results = []
        own_results = {snapshot.id: [] for snapshot in SNAPSHOTS}
        for name, expected in HISTORIES.items():
            history = expected[0]
            for round_number in range(1, CASE_ROUNDS[name] + 1):
                self.close_probe()
                start = monotonic()
                context = f"{name}:{round_number}"
                ids = [self.recordings[item.id]["archive_sha256"] for item in history]
                result, own = investigate_grouped(ids, lambda app, reply: self.combined(history[app], history[reply], context))
                for index, value in own.items():
                    own_results[history[index].id].append(value)
                ok = correct_case(result, expected)
                correct += ok
                results.append(result["verdict"])
                self.evidence.record("case", order=name, round=round_number, correct=ok,
                                     history=[item.id for item in history], seconds=round(monotonic() - start, 3), **result)
        history_ok = all(own_results[item.id] and all(value == item.result for value in own_results[item.id])
                         for item in SNAPSHOTS)
        self.evidence.record("history", passed=history_ok, own_results=own_results)
        return correct, results, history_ok

    def repairs(self):
        checks = []
        for name, (history, _, _, _, old_reply) in HISTORIES.items():
            today = history[-1]
            base = self.recordings[history[old_reply].id]
            current = self.recordings[today.id]
            self.clean_probe(today)
            self.probe_fresh = False
            proof = self.evidence.timed("repair", lambda: self.call(self.probe, "check_fix", {
                "string": base["replay"], "number": current["replay"],
            }), sprite=self.probe, checkpoint_id=today.id)
            during = dict(proof["during"])
            adapter_present = during.pop("adapter") is True
            checks.append(adapter_present and state_matches({**during, "adapter": False}, today)
                          and state_matches(proof["removed"], today)
                          and normalize(proof["fixed"]["string"], base) == ("P", None)
                          and normalize(proof["fixed"]["number"], current) == ("P", None)
                          and proof["invalid_rejected"] == proof["invalid_total"] == 12
                          and proof["accepted"] == {"0042": "0042", "0": "0"}
                          and normalize(proof["failure_returned"], current) == ("F", "reference:string_type"))
            self.evidence.record("repair", order=name, checkpoint_id=today.id, passed=checks[-1], **proof)
        return all(checks)

    def run(self):
        self.start_controller(slots=2)
        self.prepare()
        correct, cases, history_ok = self.cases()
        repair_ok = self.repairs()
        box_ok = history_ok and all(record and record["source"] == "box" for record in self.recordings.values())
        completed = Counter(row["operation"] for row in budget.journal(self.evidence.path)
                            if row["event"] == "operation" and row["ok"])
        work = {"forks": completed["fork"], "resets": completed["reset"],
                "trials": completed["test"], "repairs": completed["repair"]}
        return {"history_ok": history_ok, "native_reset_ok": self.native_reset and self.reset_proven,
                "clean_reset_ok": self.reset_proven, "box_replay_ok": box_ok, "model_ok": True,
                "repair_ok": repair_ok, "correct_cases": correct, "cases": cases, "completed_work": work}


def cleanup(api, evidence, *, recovering=False):
    rows = budget.journal(evidence.path) if evidence.path.is_file() else []
    planned = {row["sprite"] for row in rows if row["event"] == "intend_create"}
    if not planned:
        evidence.record("cleanup", leftover_sprites=[], errors=[], recovered=recovering, verified=True)
        return True
    pattern = rf"(?:{PATIENT_PREFIX}{evidence.run_id}|{PROBE_PREFIX}{evidence.run_id}-\d{{3,}})"
    owners = [row["label"] for row in rows if row["event"] == "run_owner"]
    require(len(owners) == 1 and all(re.fullmatch(pattern, name) for name in planned),
            "cannot establish this run's Sprite ownership from the journal")
    owner = owners[0]
    names, _ = api.list()
    ids = {row["sprite"]: row["sprite_id"] for row in rows if row["event"] == "owned_sprite"}
    absent = {row["sprite"] for row in rows if row["event"] == "sprite_absent"}
    accepted = {row["sprite"] for row in rows if row["event"] == "operation" and row["ok"]
                and row["operation"] in {"create", "fork"}}
    rejected = {row["sprite"] for row in rows if row["event"] == "operation" and not row["ok"]
                and row["operation"] in {"create", "fork"}
                and row.get("status") in {400, 401, 403, 404, 409, 422, 429}}
    errors = []
    unresolved = planned - names - absent - accepted - rejected
    for name in sorted(planned, key=lambda name: (name in unresolved, name.startswith(PATIENT_PREFIX))):
        if name in absent and name not in names:
            continue
        try:
            delete_owned(api, evidence, name, owner, sprite_id=ids.get(name),
                         wait_for_create=name in unresolved)
        except GateError as exc:
            errors.append(str(exc))
    remaining, _ = api.list()
    leftovers = sorted(remaining & planned)
    evidence.record("cleanup", leftover_sprites=leftovers, errors=errors, recovered=recovering,
                    verified=not leftovers and not errors)
    return not leftovers and not errors


def run_lock(evidence, *, recovering=False):
    path = evidence.path.parent / "live.lock"
    try:
        with path.open("x", encoding="utf-8") as lock:
            lock.write(evidence.run_id)
    except FileExistsError:
        require(recovering and path.read_text(encoding="utf-8") == evidence.run_id,
                "another Gate 1 run owns the lock; inspect its run ID and evidence")
    return path


def parse_model(value):
    provider, _, model = value.partition(":")
    if provider != "groq" or not re.fullmatch(MODEL_ID_PATTERN, model):
        raise argparse.ArgumentTypeError("use groq:MODEL")
    return provider, model


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "connectors", "live", "cleanup"))
    parser.add_argument("--run-id")
    parser.add_argument("--spend-limit-cents", type=int)
    parser.add_argument("--box-folder", default="0", help="Folder ID in the separate Box demo account")
    parser.add_argument("--model", type=parse_model, help="One provider and model ID")
    parser.add_argument("--max-minutes", type=int, help="Wall-clock limit including cleanup. Live defaults to the budget limit.")
    args = parser.parse_args()
    if args.mode in {"live", "connectors"} and args.model is None:
        parser.error("live and connectors require --model")
    if args.mode == "live":
        if args.spend_limit_cents not in {None, LIVE_SPEND_LIMIT_CENTS}:
            parser.error("live uses an 8-cent per-Sprite spend limit")
        args.spend_limit_cents = LIVE_SPEND_LIMIT_CENTS
    if args.mode == "connectors" and args.spend_limit_cents is None:
        parser.error("connectors requires --spend-limit-cents")
    if args.mode == "connectors" and args.model[0] != "groq":
        parser.error("connectors mode requires the Groq connector")
    if args.spend_limit_cents is not None and not 1 <= args.spend_limit_cents <= 25:
        parser.error("--spend-limit-cents must be between 1 and 25 cents")
    if args.max_minutes is None and args.mode == "connectors":
        args.max_minutes = CONNECTORS_SECONDS // 60
    if not args.box_folder.isdecimal() or (args.max_minutes is not None and args.max_minutes < 2):
        parser.error("invalid Box folder ID or wall-clock limit")
    if args.mode == "connectors" and args.max_minutes * 60 > CONNECTORS_SECONDS:
        parser.error("connectors mode has a maximum of 10 minutes including cleanup")
    if args.run_id and not re.fullmatch(r"[0-9a-f]{12}", args.run_id):
        parser.error("--run-id must be 12 lowercase hex digits")
    if args.mode == "cleanup" and not args.run_id:
        parser.error("cleanup requires the interrupted --run-id")
    return args


def main():
    args = arguments()
    token = os.environ.get("SPRITES_TOKEN", "").strip()
    if not token:
        print("Gate 1 blocked: SPRITES_TOKEN is absent from this process.")
        return 2
    api = Sprites(token)
    evidence = Evidence(args.run_id or uuid4().hex[:12], print_operations=args.mode == "connectors")
    if args.mode == "preflight":
        names, running_limit = api.list()
        evidence.record("inventory", existing_count=len(names), platform_running_limit=running_limit)
        print(json.dumps({"sprites": len(names), "running_limit": running_limit,
                          "two_slots_available": len(names) <= 1}))
        return 0
    recovering = args.mode == "cleanup"
    if recovering:
        require(evidence.path.is_file(), "cleanup requires the interrupted run's evidence journal")
    else:
        require(not evidence.path.exists(), "choose an unused run ID")
    lock = run_lock(evidence, recovering=recovering)
    if recovering:
        clean = cleanup(api, evidence, recovering=True)
        if clean:
            budget.settle(evidence)
            lock.unlink(missing_ok=True)
        return 0 if clean else 2

    print(f"Gate 1 {args.mode} run {evidence.run_id}. Evidence {evidence.path}", flush=True)
    result = {}
    clean = False
    spend_ok = False
    started = monotonic()
    connectors_only = args.mode == "connectors"
    hard_deadline = started
    try:
        if args.max_minutes is None:
            estimated_spend = budget.previous_spend(evidence.path.parent)
            args.max_minutes = budget.max_live_minutes(estimated_spend)
            require(args.max_minutes >= 2, "cumulative estimate leaves less than two minutes for a live run")
        seconds = args.max_minutes * 60
        hard_deadline = started + seconds
        deadline = hard_deadline - (CONNECTORS_CLEANUP_SECONDS if connectors_only else LIVE_CLEANUP_SECONDS)
        prior, _ = budget.reserve(evidence, seconds, 1 if connectors_only else 2)
        evidence.record("wall_clock_limit", minutes=args.max_minutes)
        if not connectors_only:
            evidence.progress_clock = started, prior
        api.deadline = deadline
        run = LiveRun(api, evidence, args, started=started, deadline=deadline, prior_spend=prior)
        result = run.connectors() if connectors_only else run.run()
    except KeyboardInterrupt:
        evidence.record("blocked", part=args.mode, error="interrupted")
    except GateError as exc:
        evidence.record("blocked", part=args.mode, error=str(exc))
    except Exception as exc:
        evidence.record("blocked", part=args.mode, error=f"unexpected {type(exc).__name__}")
    finally:
        api.deadline = hard_deadline
        try:
            clean = cleanup(api, evidence)
            if clean:
                total = budget.settle(evidence)
                spend_ok = total is not None and total <= budget.APPROVED_TOTAL
                lock.unlink()
        except GateError as exc:
            evidence.record("blocked", part="cleanup", error=str(exc))
        in_time = monotonic() <= hard_deadline
        if connectors_only:
            passed = bool(clean and in_time and spend_ok and result.get("model_ok") and result.get("box_hash_ok"))
            evidence.record("connectors_result", passed=passed, gate1_passed=False, cleanup_verified=clean,
                            seconds=round(monotonic() - started, 3), **result)
        else:
            passed = bool(clean and in_time and spend_ok
                          and len(result.get("cases", [])) == result.get("correct_cases") == EXPECTED_CASES and all(
                result.get(key) for key in ("history_ok", "clean_reset_ok", "box_replay_ok", "model_ok", "repair_ok")
            ))
            evidence.record("gate", passed=passed, cleanup_verified=clean,
                            seconds=round(monotonic() - started, 3), **result)
    return 0 if passed else 2


def interrupted(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    try:
        raise SystemExit(main())
    except GateError as exc:
        print(f"Gate 1 blocked: {exc}")
        raise SystemExit(2) from None
