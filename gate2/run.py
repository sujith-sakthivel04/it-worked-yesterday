"""PowerShell-facing setup, launch, progress and teardown for Gate 2."""

import argparse
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
from time import monotonic, sleep, time
from urllib.parse import quote
from uuid import uuid4

from gate1.budget import dollars
from gate1.sprites import ApiError, DENY_NETWORK, GateError, Sprites
from gate2.diagnostics import RemoteError, error_record
from gate2.fixtures import CHECKPOINTS, VERSIONS, encode
from gate2.lab import CONTROLLER, PATIENT, PROBE_PREFIX, ROOT, TOKEN_PATH, entry, verify_config, verify_isolated
from gate2.spend import CASE_SECONDS, SETUP_SECONDS, TEARDOWN_SECONDS, Ledger
from gate2.transfer import STAGING, install_file, make_directories, prepare_private, save_child as install_child

REPO = Path(__file__).resolve().parents[1]
EVIDENCE = REPO / ".gate2-evidence"
CHILD_TTL = 3 * 60 * 60
MAX_CHILD_SPRITES = 80
BOOTSTRAP = r'''set -eu
cd "$1"
if python3 -c 'import sys; sys.exit(sys.version_info[:2] != (3,12))'; then
    python3 -m venv env
elif command -v uv >/dev/null; then
    uv python install 3.12
    uv venv --seed --python 3.12 env
else
    python3 -m venv bootstrap
    bootstrap/bin/python -m pip install --disable-pip-version-check uv
    bootstrap/bin/uv python install 3.12
    bootstrap/bin/uv venv --seed --python 3.12 env
fi
env/bin/python -m pip download --only-binary=:all: -d wheels -r patient/trip_kitty/requirements.txt pydantic==1.10.27
env/bin/python -m pip download --only-binary=:all: -d wheels -r patient/trip_kitty/requirements.txt pydantic==2.14.4
'''

PATIENT_FILES = ("core_logic.py", "gate2/fixtures.py", "gate2/adapter.py", "gate2/trial.py", "patient/trip_kitty/app.py",
                 "patient/trip_kitty/reader.py", "patient/trip_kitty/settings.json", "patient/trip_kitty/requirements.txt")
CONTROLLER_FILES = ("core_logic.py", "gate1/sprites.py", "gate1/connectors.py", "gate2/fixtures.py", "gate2/adapter.py",
                    "gate2/case.py", "gate2/lab.py", "gate2/services.py", "gate2/controller.py", "gate2/diagnostics.py",
                    "patient/trip_kitty/reader.py")
DEFAULT_COMPLAINT = "Settle-up worked before, now it crashes. Please check how much Asha and Dev owe."


def child_policy():
    return {"description": "It Worked Yesterday Gate 2 controller", "ttl": CHILD_TTL, "name_prefix": "iwy-lab-",
            "max_sprites": MAX_CHILD_SPRITES,
            "sprites": {PATIENT: ["read", "fork"], "*": ["read", "create", "exec", "start", "stop", "destroy"]}}


def write_metadata(path, value):
    temporary = path.with_suffix(".tmp")
    with temporary.open("wb") as handle:
        handle.write(encode(value))
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def save_child(api, controller, meta, save):
    install_child(api, controller, meta, save, child_policy())


class Host:
    def __init__(self, token, *, evidence=EVIDENCE, api_factory=Sprites, pause=sleep):
        self.credential, self.evidence, self.pause = token, evidence, pause
        self.api = api_factory(token)
        evidence.mkdir(exist_ok=True)
        self.path = evidence / "setup.json"
        self.ledger = Ledger(evidence / "spend.sqlite")
        self.meta = json.loads(self.path.read_bytes()) if self.path.is_file() else {}

    def log(self, step, *, exc=None, **fields):
        details = error_record(step, exc, self.credential) if exc is not None else {"step": step, **fields}
        with (self.evidence / "steps.jsonl").open("ab") as handle:
            handle.write(encode({"at": time(), **details}) + b"\n")
        print(encode(details).decode(), flush=True)

    @contextmanager
    def step(self, name):
        self.log(name)
        try:
            yield
        except (Exception, KeyboardInterrupt) as exc:
            self.log(name, exc=exc)
            raise

    def save(self):
        write_metadata(self.path, self.meta)

    def set_deadline(self, wall):
        self.api.deadline = monotonic() + max(0, wall - time())

    def upload(self, sprite, relative, blob):
        install_file(self.api, sprite, f"{ROOT}/{relative}", blob)

    def controller(self, action, *args, timeout=8):
        value = json.loads(self.api.exec(CONTROLLER, entry("gate2.controller", action, *args, python="python3"),
                                         timeout=timeout))
        if isinstance(value, dict) and isinstance(value.get("error"), dict):
            raise RemoteError(value["error"])
        return value

    def setup(self, folder):
        with self.step("setup.reserve"):
            if self.meta and not self.meta.get("finished"):
                raise GateError("an existing Gate 2 setup must be torn down first")
            if not folder.isdecimal():
                raise GateError("invalid Box folder")
            namespace = uuid4().hex[:12]
            name = "setup-" + namespace
            self.set_deadline(self.ledger.reserve(name, "setup", SETUP_SECONDS))
            self.meta = {"namespace": namespace, "owner": f"iwy-gate2-{namespace}", "sprites": [], "results": {},
                         "folder": folder, "streak": 0, "setup_reservation": name}
            self.save()
        try:
            with self.step("setup.inventory"):
                names, _ = self.api.list()
                if len(names) > 1 or set(names) & {CONTROLLER, PATIENT}:
                    raise GateError("not enough free Sprite slots or a Gate 2 name is occupied")
            self.prepare_sprite(CONTROLLER, CONTROLLER_FILES, "controller")
            self.prepare_sprite(PATIENT, PATIENT_FILES, "patient")
            with self.step("setup.patient.dependencies"):
                self.api.exec(PATIENT, ["sh", "-c", BOOTSTRAP, "gate2-bootstrap", ROOT], timeout=300)
            version = None
            for index, checkpoint in enumerate(CHECKPOINTS):
                if version != VERSIONS[index]:
                    with self.step("setup.patient.install_" + VERSIONS[index]):
                        version = VERSIONS[index]
                        self.api.exec(PATIENT, [ROOT + "/env/bin/python", "-m", "pip", "install", "--disable-pip-version-check",
                            "--no-index", "--find-links", ROOT + "/wheels", "-r", ROOT + "/patient/trip_kitty/requirements.txt",
                            "pydantic==" + version], timeout=90)
                with self.step("setup.patient.checkpoint." + checkpoint):
                    result = json.loads(self.api.exec(PATIENT, entry("gate2.trial", "checkpoint", str(index))))
                    if result.get("checkpoint") != checkpoint or result.get("pydantic") != version:
                        raise GateError("patient checkpoint could not be verified")
                    self.api.exec(PATIENT, ["sync"])
                    self.api.checkpoint(PATIENT, checkpoint)
            with self.step("setup.patient.isolate"):
                self.api.request("POST", self.api.path(PATIENT) + "/policy/network", DENY_NETWORK)
                self.api.wait_running(PATIENT)
                verify_isolated(self.api, PATIENT)
            with self.step("setup.patient.sleep"):
                self.api.stop(PATIENT)
            with self.step("setup.controller.record_replies"):
                manifest = self.controller("prepare-recordings", folder, namespace, timeout=150)
                if not isinstance(manifest, list) or [entry["checkpoint"] for entry in manifest] != list(CHECKPOINTS):
                    raise GateError("controller did not record the prepared day in Box")
            with self.step("setup.controller.install_manifest"):
                self.upload(CONTROLLER, "day.json", encode({"recordings": manifest, "owner": self.meta["owner"], "folder": folder}))
            with self.step("setup.controller.private_directory"):
                prepare_private(self.api, CONTROLLER)
            with self.step("setup.controller.install_child"):
                save_child(self.api, CONTROLLER, self.meta, self.save)
            with self.step("setup.controller.sleep"):
                self.api.stop(CONTROLLER)
            with self.step("setup.ready"):
                self.ledger.settle(name)
                self.meta["ready"] = True
                self.save()
                self.log("setup.complete", checkpoint_count=len(manifest), estimated_usd=dollars(self.ledger.total()))
        except (Exception, KeyboardInterrupt):
            try:
                self.teardown()
            except Exception:
                pass  # Teardown logs its own errors. Preserve the setup error for the caller.
            raise

    def prepare_sprite(self, sprite, files, label):
        with self.step(f"setup.{label}.create"):
            self.meta["sprites"].append(sprite)
            self.save()
            observed = self.api.create(sprite, self.meta["owner"])
            if not all(key in (observed.get("config") or {}) for key in ("max_cpus", "max_ram_gb", "max_disk_gb")):
                observed = self.api.get(sprite)
            verify_config(observed, ephemeral=False)
            if self.meta["owner"] not in observed.get("labels", []):
                raise GateError("setup could not verify Sprite ownership")
        with self.step(f"setup.{label}.spend_limit"):
            self.api.set_limit(sprite, 8)
        with self.step(f"setup.{label}.start"):
            self.api.start(sprite)
        if sprite == CONTROLLER:
            with self.step("setup.controller.python_version"):
                version = self.api.exec(sprite, ["python3", "-c", 'import sys; print(".".join(map(str, sys.version_info[:3])))'])
                if not re.fullmatch(rb"[0-9]+\.[0-9]+\.[0-9]+", version.strip()) or tuple(
                        map(int, version.split(b".")[:2])) < (3, 12):
                    raise GateError("controller python3 must be Python 3.12 or newer")
        with self.step(f"setup.{label}.directories"):
            folders = {Path(path).parent.as_posix() for path in files}
            make_directories(self.api, sprite, [ROOT, STAGING, *(f"{ROOT}/{path}" for path in sorted(folders - {"."}))])
        for path in files:
            with self.step(f"setup.{label}.upload.{path}"):
                self.upload(sprite, path, (REPO / path).read_bytes())

    def revoke(self):
        token_id = self.meta.get("child_id")
        if token_id:
            try:
                self.api.request("DELETE", "/tokens/" + quote(token_id, safe=""), timeout=20)
            except ApiError as exc:
                if exc.status != 404:
                    raise
            self.meta.pop("child_id")
            self.save()

    def cleanup_sprites(self, keep):
        with self.step("teardown.inventory"):
            names, _ = self.api.list()
        owned = set(self.meta.get("sprites", []))
        # Only probes inheriting this setup's ownership label may be removed.
        for name in sorted(names, key=lambda value: not value.startswith(PROBE_PREFIX)):
            if name not in owned and not name.startswith(PROBE_PREFIX):
                continue
            with self.step(f"teardown.sprite.{name}"):
                try:
                    sprite = self.api.get(name)
                except ApiError as exc:
                    if exc.status == 404:
                        continue
                    raise
                if self.meta["owner"] not in sprite.get("labels", []):
                    continue
                if keep and name in {CONTROLLER, PATIENT}:
                    if name == CONTROLLER:
                        self.api.exec(CONTROLLER, ["rm", "-f", TOKEN_PATH])
                        sprite = self.api.get(name)
                    if sprite.get("status") == "running":
                        self.api.stop(name)
                else:
                    self.api.delete(name)

    def archive_cases(self):
        case_ids = list(self.meta.get("results", {}))
        if self.meta.get("active_case") and self.meta["active_case"] not in case_ids:
            case_ids.append(self.meta["active_case"])
        if not case_ids:
            return
        sprite = self.api.get(CONTROLLER)
        if self.meta["owner"] not in sprite.get("labels", []):
            raise GateError("controller evidence is unavailable from an owned Sprite")
        for case_id in case_ids:
            try:
                with self.step(f"teardown.copy_case.{case_id}"):
                    blob = bytearray()
                    while len(blob) <= 1_048_576:
                        chunk = self.controller("export", case_id, str(len(blob)))
                        if chunk.get("offset") != len(blob) or not isinstance(chunk.get("done"), bool):
                            raise GateError("controller case export cursor was invalid")
                        data = base64.b64decode(chunk["chunk"], validate=True)
                        blob.extend(data)
                        if chunk["done"]:
                            break
                        if not data:
                            raise GateError("controller case export did not advance")
                    else:
                        raise GateError("controller case export exceeded the evidence limit")
                    document = json.loads(blob)
                    if document.get("case_id") != case_id or not isinstance(document.get("events"), list):
                        raise GateError("controller case export was incomplete")
                    write_metadata(self.evidence / f"case-{case_id}.json", document)
            except (GateError, OSError, ValueError, KeyError, TypeError, AttributeError):
                self.log("teardown.evidence_unavailable", case_id=case_id)

    def teardown(self):
        if not self.meta or self.meta.get("finished"):
            return
        operation = "teardown-" + self.meta["namespace"] + "-" + uuid4().hex[:12]
        with self.step("teardown.reserve"):
            self.set_deadline(self.ledger.reserve(operation, "teardown", TEARDOWN_SECONDS))
        keep = self.meta.get("streak", 0) >= 3 and not self.meta.get("active_case")
        try:
            revoke_error = None
            try:
                with self.step("teardown.revoke_child"):
                    self.revoke()
            except (GateError, OSError) as exc:
                revoke_error = exc
            if not keep:
                try:
                    with self.step("teardown.preserve_evidence"):
                        self.archive_cases()
                except (GateError, OSError, ValueError):
                    self.log("teardown.evidence_unavailable")
            self.api.deadline = monotonic() + TEARDOWN_SECONDS
            self.cleanup_sprites(keep)
            if revoke_error:
                raise revoke_error
            with self.step("teardown.complete"):
                for key in ("setup_reservation", "active_case"):
                    if self.meta.get(key):
                        self.ledger.settle(self.meta[key])
                self.meta["finished"] = True
                self.save()
        finally:
            self.ledger.settle(operation)
            self.log("teardown.estimate", estimated_usd=dollars(self.ledger.total()))

    def one(self, complaint, confirmed, case_id=None):
        with self.step("case.reserve"):
            if not self.meta.get("ready") or self.meta.get("finished"):
                raise GateError("Gate 2 setup is required")
            if self.credential in complaint or re.search(r"\b(?:FlyV1\s|sk-[A-Za-z0-9_-]{15,}|gsk_[A-Za-z0-9_-]{15,})", complaint):
                raise GateError("complaint appears to contain a credential")
            if len(complaint) > 500 or confirmed != "settle_total":
                raise GateError("confirm settle_total and supply a complaint of at most 500 characters")
            case_id = case_id or self.meta.get("active_case") or uuid4().hex[:12]
            if not re.fullmatch(r"[a-f0-9]{12}", case_id):
                raise GateError("invalid case ID")
            if self.meta.get("active_case") not in {None, case_id}:
                raise GateError("the previous case must be resumed or torn down")
            expires = self.ledger.reserve(case_id, "case", CASE_SECONDS)
            self.meta["active_case"] = case_id
            self.save()
            self.set_deadline(expires)
        self.log("case.controller", case_id=case_id, where=CONTROLLER)
        try:
            with self.step("case.start"):
                self.launch(case_id, expires, confirmed, complaint)
            with self.step("case.wait_for_summary"):
                result = self.wait_for_case(case_id, expires)
            with self.step("case.save_summary"):
                self.meta["results"][case_id] = result
                self.meta["streak"] = self.meta["streak"] + 1 if result.get("qualified") is True else 0
                self.meta.pop("active_case")
                self.save()
                self.ledger.settle(case_id)
                for detail in result.get("errors", []):
                    self.log(detail.get("step", "case.worker"), exc=RemoteError(detail))
                print(encode({**result, "streak": self.meta["streak"],
                              "gate2_estimated_usd": dollars(self.ledger.total())}).decode(), flush=True)
            if not result.get("qualified"):
                self.teardown()
            else:
                with self.step("case.controller_sleep"):
                    if self.api.get(CONTROLLER).get("status") == "running":
                        self.api.stop(CONTROLLER)
            return bool(result.get("qualified"))
        except (Exception, KeyboardInterrupt):
            try:
                self.teardown()
            except Exception:
                pass
            raise

    def launch(self, case_id, expires, confirmed, complaint):
        while time() < expires:
            try:
                value = self.controller("start", case_id, str(expires - 40), confirmed, complaint)
                if value != {"case_id": case_id, "accepted": True}:
                    raise GateError("controller did not accept the case")
                return
            except ApiError as exc:
                if exc.code not in {"transport_failed", "exec_stream_lost", "missing_events", "invalid_ndjson", "exec_timeout"}:
                    raise
                self.log("case.start_retry", exc=exc)
                self.pause(2)
        raise GateError("the case reservation elapsed before launch was confirmed")

    def wait_for_case(self, case_id, expires):
        seen = 0
        while time() < expires:
            try:
                value = self.controller("progress", case_id, str(seen))
                rows = value["events"]
                summary = value.get("summary")
                if not isinstance(rows, list) or (summary is not None and (
                        not isinstance(summary, dict) or summary.get("case_id") != case_id)):
                    raise GateError("controller progress response was invalid")
            except (GateError, OSError, ValueError, KeyError, TypeError) as exc:
                self.log("case.poll_retry", exc=exc)
            else:
                for event in rows:
                    print(f"{event['step']} | I think {event['i_think']} I tried {event['i_tried']} I found {event['i_found']}", flush=True)
                seen += len(rows)
                if summary is not None:
                    return summary
            self.pause(2)
        raise GateError("the case reservation elapsed while waiting for the controller summary")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("setup", "case", "three", "teardown"))
    parser.add_argument("--box-folder", default="0")
    parser.add_argument("--complaint", default=DEFAULT_COMPLAINT)
    parser.add_argument("--confirm-test", choices=("settle_total",))
    parser.add_argument("--case-id")
    arguments = parser.parse_args()
    if arguments.mode in {"case", "three"} and arguments.confirm_test is None:
        parser.error("--confirm-test settle_total is required")
    token = os.environ.get("SPRITES_TOKEN", "").strip()
    if not token:
        print("SPRITES_TOKEN is required in this PowerShell process.")
        return 2
    try:
        host = Host(token)
        if arguments.mode == "setup":
            host.setup(arguments.box_folder)
        elif arguments.mode == "teardown":
            host.teardown()
        elif arguments.mode == "case":
            return 0 if host.one(arguments.complaint, arguments.confirm_test, arguments.case_id) else 2
        else:
            for _ in range(3):
                if not host.one(arguments.complaint, arguments.confirm_test):
                    return 2
            host.teardown()
    except (GateError, OSError, ValueError, KeyError, TypeError, KeyboardInterrupt) as exc:
        detail = error_record(arguments.mode, exc, token)
        print(encode(detail).decode(), flush=True)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
