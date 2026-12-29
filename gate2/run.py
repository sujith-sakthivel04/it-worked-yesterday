"""PowerShell-facing setup, launch, progress and teardown for Gate 2."""

import argparse
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import json
import os
from pathlib import Path
import re
from time import monotonic, time
from urllib.parse import quote, urlencode
from uuid import uuid4

from gate1.budget import dollars
from gate1.sprites import ApiError, DENY_NETWORK, GateError, Sprites
from gate2.fixtures import CHECKPOINTS, VERSIONS, digest, encode
from gate2.lab import CONTROLLER, PATIENT, PROBE_PREFIX, ROOT, TOKEN_PATH, entry, verify_config, verify_isolated
from gate2.spend import CASE_SECONDS, SETUP_SECONDS, TEARDOWN_SECONDS, Ledger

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
                    "gate2/case.py", "gate2/lab.py", "gate2/services.py", "gate2/controller.py", "patient/trip_kitty/reader.py")
DEFAULT_COMPLAINT = "Settle-up began failing after the upgrade. Please check how much Asha and Dev owe."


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
    minted = api.request("POST", "/tokens", child_policy())
    token_id, token = minted["id"], minted["token"]
    if not isinstance(token_id, str) or not token_id or not isinstance(token, str) or not token or token_id == token:
        raise GateError("Fly did not return a valid child credential")
    meta["child_id"] = token_id
    save()
    endpoint = api.path(controller) + "/fs/write?" + urlencode({"path": TOKEN_PATH, "mode": "0600", "mkdirParents": "false"})
    api.request("PUT", endpoint, token.encode(), timeout=30)
    api.exec(controller, ["sh", "-c", 'test "$(stat -c %a "$1")" = 600', "check-mode", TOKEN_PATH])


class Host:
    def __init__(self, token, *, evidence=EVIDENCE, api_factory=Sprites):
        self.api_factory, self.credential = api_factory, token
        self.api = api_factory(token)
        evidence.mkdir(exist_ok=True)
        self.path = evidence / "setup.json"
        self.ledger = Ledger(evidence / "spend.sqlite")
        self.meta = json.loads(self.path.read_bytes()) if self.path.is_file() else {}

    def save(self):
        write_metadata(self.path, self.meta)

    def set_deadline(self, wall):
        self.api.deadline = monotonic() + max(0, wall - time())

    def upload(self, sprite, relative, blob):
        target = f"{ROOT}/{relative}"
        self.api.write_file(sprite, target, blob)
        result = self.api.exec(sprite, ["python3", "-B", "-c",
            "import hashlib, pathlib, sys; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())", target])
        if result.strip() != digest(blob).encode():
            raise GateError("uploaded fixture hash mismatch")

    def setup(self, folder):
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
            names, _ = self.api.list()
            if len(names) > 1 or set(names) & {CONTROLLER, PATIENT}:
                raise GateError("not enough free Sprite slots or a Gate 2 name is occupied")
            for sprite, files in ((CONTROLLER, CONTROLLER_FILES), (PATIENT, PATIENT_FILES)):
                self.meta["sprites"].append(sprite)
                self.save()
                observed = self.api.create(sprite, self.meta["owner"])
                if not all(key in (observed.get("config") or {}) for key in ("max_cpus", "max_ram_gb", "max_disk_gb")):
                    observed = self.api.get(sprite)
                verify_config(observed, ephemeral=False)
                if self.meta["owner"] not in observed.get("labels", []):
                    raise GateError("setup could not verify Sprite ownership")
                self.api.set_limit(sprite, 8)
                self.api.start(sprite)
                for path in files:
                    self.upload(sprite, path, (REPO / path).read_bytes())
            self.api.exec(PATIENT, ["sh", "-c", BOOTSTRAP, "gate2-bootstrap", ROOT], timeout=300)
            version = None
            for index, checkpoint in enumerate(CHECKPOINTS):
                if version != VERSIONS[index]:
                    version = VERSIONS[index]
                    self.api.exec(PATIENT, [ROOT + "/env/bin/python", "-m", "pip", "install", "--disable-pip-version-check",
                        "--no-index", "--find-links", ROOT + "/wheels", "-r", ROOT + "/patient/trip_kitty/requirements.txt",
                        "pydantic==" + version], timeout=90)
                result = json.loads(self.api.exec(PATIENT, entry("gate2.trial", "checkpoint", str(index))))
                if result.get("checkpoint") != checkpoint or result.get("pydantic") != version:
                    raise GateError("patient checkpoint could not be verified")
                self.api.exec(PATIENT, ["sync"])
                self.api.checkpoint(PATIENT, checkpoint)
                print(encode({"checkpoint": checkpoint, "pydantic": version}).decode(), flush=True)
            self.api.request("POST", self.api.path(PATIENT) + "/policy/network", DENY_NETWORK)
            self.api.wait_running(PATIENT)
            verify_isolated(self.api, PATIENT)
            self.api.stop(PATIENT)
            manifest = json.loads(self.api.exec(CONTROLLER, entry("gate2.controller", "prepare-recordings", folder,
                                                                  namespace, python="python3"), timeout=150))
            if not isinstance(manifest, list) or [entry["checkpoint"] for entry in manifest] != list(CHECKPOINTS):
                raise GateError("controller did not record the prepared day in Box")
            self.upload(CONTROLLER, "day.json", encode({"recordings": manifest, "owner": self.meta["owner"], "folder": folder}))
            self.api.exec(CONTROLLER, ["mkdir", "-m", "700", ROOT + "/.private"])
            save_child(self.api, CONTROLLER, self.meta, self.save)
            self.api.stop(CONTROLLER)
            self.meta["ready"] = True
            self.save()
            self.ledger.settle(name)
            print(encode({"setup": "ready", "checkpoint_count": len(manifest),
                          "gate2_estimated_usd": dollars(self.ledger.total())}).decode(), flush=True)
        except BaseException:
            self.teardown()
            raise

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
        names, _ = self.api.list()
        owned = set(self.meta.get("sprites", []))
        # Only probes inheriting this setup's ownership label may be removed.
        for name in sorted(names, key=lambda value: not value.startswith(PROBE_PREFIX)):
            if name not in owned and not name.startswith(PROBE_PREFIX):
                continue
            sprite = self.api.get(name)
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

    def teardown(self):
        if not self.meta or self.meta.get("finished"):
            return
        operation = "teardown-" + self.meta["namespace"]
        self.set_deadline(self.ledger.reserve(operation, "teardown", TEARDOWN_SECONDS))
        keep = self.meta.get("streak", 0) >= 3
        # Revocation stops the controller's authority before host-side cleanup.
        self.revoke()
        self.cleanup_sprites(keep)
        for key in ("setup_reservation", "active_case"):
            if self.meta.get(key):
                self.ledger.settle(self.meta[key])
        self.ledger.settle(operation)
        self.meta["finished"] = True
        self.save()
        print(encode({"teardown": "asleep" if keep else "deleted", "gate2_estimated_usd": dollars(self.ledger.total())}).decode(),
              flush=True)

    def one(self, complaint, confirmed, case_id=None):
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
        command = entry("gate2.controller", "case", case_id, str(expires - 40), confirmed, complaint, python="python3")
        worker = self.api_factory(self.credential)
        worker.deadline = self.api.deadline
        pool = ThreadPoolExecutor(max_workers=1)
        future = pool.submit(worker.exec, CONTROLLER, command, timeout=CASE_SECONDS - 5)
        seen = 0
        try:
            print(encode({"case_id": case_id, "where": CONTROLLER}).decode(), flush=True)
            while True:
                try:
                    result = json.loads(future.result(timeout=4))
                    break
                except TimeoutError:
                    seen = self.progress(case_id, seen)
            self.progress(case_id, seen)
            if not isinstance(result, dict) or result.get("case_id") != case_id:
                raise GateError("controller did not return a case summary")
            self.api.stop(CONTROLLER)
            self.meta["results"][case_id] = result
            self.meta["streak"] = self.meta["streak"] + 1 if result.get("qualified") is True else 0
            self.meta.pop("active_case")
            self.save()
            self.ledger.settle(case_id)
            print(encode({**result, "streak": self.meta["streak"],
                          "gate2_estimated_usd": dollars(self.ledger.total())}).decode(), flush=True)
            if not result.get("qualified"):
                self.teardown()
            return bool(result.get("qualified"))
        except KeyboardInterrupt:
            self.teardown()
            raise
        except (GateError, OSError, ValueError):
            self.api.deadline = monotonic() + 65
            controller = self.api.get(CONTROLLER)
            if self.meta["owner"] in controller.get("labels", []) and controller.get("status") == "running":
                self.api.stop(CONTROLLER)
            for name in self.api.list()[0]:
                if name.startswith(f"{PROBE_PREFIX}{case_id}-") and self.meta["owner"] in self.api.get(name).get("labels", []):
                    self.api.delete(name)
            if expires <= time():
                self.teardown()
            raise
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    def progress(self, case_id, seen):
        try:
            value = json.loads(self.api.exec(CONTROLLER, entry("gate2.controller", "progress", case_id, python="python3"), timeout=8))
            rows = value.get("events", [])
        except (GateError, ValueError):
            return seen
        for event in rows[seen:]:
            print(f"{event['step']} | I think {event['i_think']} I tried {event['i_tried']} I found {event['i_found']}", flush=True)
        return len(rows)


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
    host = Host(token)
    try:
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
    except (GateError, OSError, ValueError, KeyError, KeyboardInterrupt) as exc:
        print(f"Gate 2 stopped ({type(exc).__name__}). Inspect the last progress event and preserve the evidence.")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
