"""Operator commands for an explicitly authorized Gate 3 deployment."""

import argparse
import base64
from contextlib import closing
import json
import os
import re
from time import monotonic, sleep, time
from urllib.parse import urlsplit
from uuid import uuid4

from gate1.budget import dollars
from gate1.sprites import ApiError, DENY_NETWORK, GateError
from gate2.case import qualified
from gate2.diagnostics import RemoteError
from gate2.fixtures import digest, encode
from gate2.lab import CONTROLLER, PATIENT, PYTHON, ROOT, entry, verify_isolated
from gate2.run import BOOTSTRAP, CONTROLLER_FILES, EVIDENCE as GATE2_EVIDENCE, PATIENT_FILES, REPO, Host, child_policy, write_metadata
from gate2.transfer import make_directories, prepare_private, save_child
from gate3.judging import (MAX_CAP, MAX_DAILY_CASES, MAX_TTL, PROBES_PER_CASE, cap_micros,
                           idle_allowance, persistent_limit_cents, reserve_setup, utc)
from gate3.queue import CASE_ESTIMATE, DAILY_LIMIT, GATE_CAP, IDLE_ALLOWANCE
from gate3.recorded import encoded_record, from_gate2
from gate3.scenario import DAYS, PINS
from gate3.startup import ERRORS, LOG, PREFIX

AI_PAUSE = 12  # seconds between comparison questions, to stay under the free per-minute limit

EVIDENCE = REPO / ".gate3-evidence"
# Kept by the operator after an export. The first is the first choice on the page.
RECORDINGS = ("recorded-monday.json", "recorded-early-warning.json", "recorded-tuesday.json")
GATE2_CASES = ("3f3f0614244c", "a17728df95ff", "50a663657461")
SETUP_SECONDS = 600
STATUS = {"cold", "stopped", "suspended", "warm_stopped"}
PATIENT_SOURCE = (*PATIENT_FILES, "gate3/__init__.py", "gate3/rename.py", "gate3/trial.py")
SERVICE_SOURCE = (*CONTROLLER_FILES, "gate2/trial.py", "gate2/spend.py", "gate1/budget.py", *("gate3/" + file for file in (
    "__init__.py", "apply.py", "console.py", "investigate.py", "live.py", "memory.py", "queue.py", "recorded.py", "rename.py", "runtime.py", "scenario.py", "trial.py",
    "startup.py", "web.py", "index.html", "app.css", "app.js", "day.js", "fix.js", "moments.js", "stage.js",
    "icon.svg", "type.woff2", "measured.json")))
HEALTH = ("import json,urllib.request; print(json.load(urllib.request.urlopen("
          "'http://127.0.0.1:8080/api/health',timeout=3))['ready'])")


def fetch_chunks(fetch, *, check_hash):
    data = bytearray()
    expected = None
    while len(data) < 1_048_576:
        part = fetch(len(data))
        if part.get("offset") != len(data) or type(part.get("done")) is not bool:
            raise GateError("Case export cursor could not be checked.")
        piece = base64.b64decode(part["chunk"], validate=True)
        if (not piece and not (part["done"] and data)) or ("sha256" in part and expected not in (None, part["sha256"])):
            raise GateError("Case export did not advance consistently.")
        expected = part.get("sha256")
        data.extend(piece)
        if part["done"]:
            blob = bytes(data)
            if (check_hash() if check_hash else expected) != digest(blob):
                raise GateError("Case export hash did not match.")
            return blob
    raise GateError("Case export exceeded the evidence limit.")


def sprite_origin(url):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not re.fullmatch(r"[a-z0-9.-]+\.sprites\.app", parsed.netloc)
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise GateError("Fly did not return the expected Sprite HTTPS address.")
    return f"https://{parsed.netloc}"


def startup_entry(text):
    try:
        value = json.loads(text)
        uid, error = value["uid"], value["error"]
        if (uid is None or type(uid) is int and 0 <= uid <= 2**32 - 1) and (error is None or error in ERRORS):
            return {"uid": uid, "error": error}
    except (KeyError, ValueError, TypeError):
        pass
    return None


class Deployment(Host):
    def __init__(self, token, **kwargs):
        kwargs.setdefault("evidence", EVIDENCE)
        super().__init__(token, **kwargs)

    def gate2_archive(self):
        saved_setup = GATE2_EVIDENCE / "setup.json"
        names, _ = self.api.list()
        found = names & {CONTROLLER, PATIENT}
        receipt_path = self.evidence / "gate2-retirement.json"
        if receipt_path.is_file():
            receipt = json.loads(receipt_path.read_bytes())
            self.verify_gate2_receipt(receipt)
        elif not found or not saved_setup.is_file():
            if found:
                raise GateError("An occupied Sprite name could not be matched to Gate 2.")
            return None
        else:
            old = json.loads(saved_setup.read_bytes())
            if found != {CONTROLLER, PATIENT} or old.get("streak", 0) < 3:
                raise GateError("The two sleeping Gate 2 Sprites could not be verified.")
            owner = old["owner"]
            for name in found:
                sprite = self.api.get(name)
                if owner not in sprite.get("labels", []) or sprite.get("status") not in STATUS:
                    raise GateError("An occupied Sprite did not match the sleeping Gate 2 owner.")
            checked = {}
            try:
                for case_id in GATE2_CASES:
                    checked[case_id] = self.copy_gate2_case(case_id)
            finally:
                if self.api.get(CONTROLLER).get("status") == "running":
                    self.api.stop(CONTROLLER)
            for case_id, blob in checked.items():
                GATE2_EVIDENCE.joinpath(f"case-{case_id}.json").write_bytes(blob)
            receipt = {"owner": owner, "cases": {key: digest(blob) for key, blob in checked.items()}}
            self.verify_gate2_receipt(receipt)
            write_metadata(receipt_path, receipt)
        if found:
            for name in found:
                if receipt["owner"] not in self.api.get(name).get("labels", []):
                    raise GateError("An occupied Sprite did not match the archived Gate 2 owner.")
            for name in sorted(found):
                self.api.delete(name)
        return from_gate2(json.loads(GATE2_EVIDENCE.joinpath(f"case-{GATE2_CASES[0]}.json").read_bytes()))

    def verify_gate2_receipt(self, receipt):
        if set(receipt["cases"]) != set(GATE2_CASES):
            raise GateError("The Gate 2 archive is incomplete.")
        for case_id, value in receipt["cases"].items():
            blob = GATE2_EVIDENCE.joinpath(f"case-{case_id}.json").read_bytes()
            case = json.loads(blob)
            if digest(blob) != value or case.get("case_id") != case_id or not qualified(case):
                raise GateError("A Gate 2 case copy could not be verified.")

    def copy_gate2_case(self, case_id):
        def checksum():
            data = self.api.exec(CONTROLLER, ["sha256sum", "--", f"{ROOT}/export-{case_id}.json"], timeout=8)
            return data.decode().split()[0]

        return fetch_chunks(lambda offset: self.controller("export", case_id, str(offset)), check_hash=checksum)

    def gate3(self, *args, timeout=8):
        payload = json.loads(self.api.exec(CONTROLLER, entry("gate3.live", *args, python=PYTHON), timeout=timeout))
        if isinstance(payload, dict) and "error" in payload:
            raise RemoteError(payload["error"])
        return payload

    def ask_ai(self):
        from eval.ai import changes
        from eval.cases import load

        self.owned()
        cases = load()
        make_directories(self.api, CONTROLLER, [f"{ROOT}/eval"])
        for name in ("__init__.py", "cases.py", "ai.py"):
            path = f"eval/{name}"
            self.upload(CONTROLLER, path, (REPO / path).read_bytes())
        answers = []
        for case in cases:
            for attempt in range(3):
                if answers or attempt:
                    sleep(30 * attempt or AI_PAUSE)
                try:
                    raw = self.api.exec(CONTROLLER, entry("eval.ai", encode(changes(case)).decode(), python=PYTHON), timeout=115)
                    result = json.loads(raw)
                except (GateError, ValueError):
                    result = {"error": "The difference-only request did not complete."}
                # Retry only when no answer arrived. A wrong answer is never asked again.
                if result.get("reason") != "connector_http_429":
                    break
            print(f"{len(answers) + 1}/{len(cases)} {case['id']}: {result.get('verdict') or result.get('reason', 'no_answer')}", flush=True)
            answers.append({"id": case["id"], "expected": case["expected"], **result})
        counts = {"right": sum(item.get("verdict") == item["expected"] for item in answers),
                  "wrong": sum("verdict" in item and item["verdict"] != item["expected"] for item in answers),
                  "unable": sum("verdict" not in item for item in answers)}
        print(encode({"counts": counts, "cases": answers}).decode())

    def check_lifetime(self, ttl_hours):
        policy = {"description": "Gate 3 lifetime check", "ttl": ttl_hours * 3600,
                  "name_prefix": "iwy-lab-", "max_sprites": 1, "sprites": {"*": ["read"]}}
        try:
            result = self.api.request("POST", "/tokens", policy)
        except ApiError as exc:
            raise GateError(f"Fly refused the {ttl_hours}-hour child lifetime before patient creation ({exc.code}).") from None
        if (not isinstance(result, dict) or not isinstance(result.get("id"), str) or not result["id"]
                or result["id"] == result.get("token")):
            raise GateError("Fly did not confirm that the requested child lifetime was accepted. The patient was not created.")
        self.meta["child_id"] = result["id"]
        self.save()
        self.revoke()

    def saved_recordings(self):
        from gate3.static import verified_recording

        try:
            return [verified_recording(path) for path in (self.evidence / name for name in RECORDINGS) if path.is_file()]
        except (OSError, ValueError) as exc:
            raise GateError(f"A saved recording could not be used. {exc}") from None

    def prepare_sprite(self, sprite, files, label):
        super().prepare_sprite(sprite, files, label)
        self.api.set_limit(sprite, persistent_limit_cents(label, self.meta["idle_allowance"], self.meta["case_budget"]))

    def setup(self, folder, ttl_hours, *, cap=GATE_CAP, cases_per_day=DAILY_LIMIT):
        if self.meta and not self.meta.get("finished"):
            raise GateError("Finish the previous teardown before trying another setup.")
        if not folder.isdecimal() or not 1 <= ttl_hours <= MAX_TTL:
            raise GateError("Supply a Box folder ID and a child lifetime from 1 to 240 hours.")
        if not 0 < cap <= MAX_CAP or not 1 <= cases_per_day <= MAX_DAILY_CASES:
            raise GateError("Use a cap up to $5.00 and a daily limit from 1 to 40 cases.")
        recordings = self.saved_recordings()
        idle = idle_allowance(ttl_hours)
        namespace = uuid4().hex[:12]
        reservation = "gate3-setup-" + namespace
        deadline, case_budget = reserve_setup(self.ledger, reservation, SETUP_SECONDS, cap, idle)
        total_cases = case_budget // CASE_ESTIMATE
        self.set_deadline(deadline)
        self.meta = {"namespace": namespace, "owner": "iwy-gate3-" + namespace, "sprites": [],
                     "setup_reservation": reservation, "folder": folder, "ready": False, "case_budget": case_budget,
                     "cap_micros": cap, "ttl_hours": ttl_hours, "cases_per_day": cases_per_day, "idle_allowance": idle,
                     "last_usage": {"cases_left_today": min(cases_per_day, total_cases), "cases_left_total": total_cases,
                                    "estimated_case_spend_micros": 0, "as_of_utc": utc(time())}}
        self.save()
        try:
            gate2_recording = self.gate2_archive()
            names, _ = self.api.list()
            if len(names) > 1 or names & {CONTROLLER, PATIENT}:
                raise GateError("The three-Sprite topology cannot be reserved.")
            self.prepare_sprite(CONTROLLER, SERVICE_SOURCE, "controller")
            with self.step("setup.controller.python_environment"):
                self.api.exec(CONTROLLER, ["sh", "-c",
                    'set -eu; cd "$1"; python3 -m venv env; env/bin/python -m pip install --disable-pip-version-check '
                    'fastapi==0.119.1 uvicorn==0.38.0 pydantic==2.14.4', "bootstrap", ROOT], timeout=180)
            # Check Box before paying for the patient.
            with self.step("setup.verify_box_baseline"):
                baseline = self.gate3("baseline", folder, namespace, timeout=180)
                if not isinstance(baseline, dict) or set(baseline) != {"id", "sha256"}:
                    raise GateError("The verified historical recording was not returned.")
            with self.step("setup.verify_child_lifetime"):
                self.check_lifetime(ttl_hours)
            self.prepare_sprite(PATIENT, PATIENT_SOURCE, "patient")
            with self.step("setup.patient.python_environment"):
                self.api.exec(PATIENT, ["sh", "-c", BOOTSTRAP, "bootstrap", ROOT], timeout=300)
            self.prepare_days()
            with self.step("setup.patient_isolation"):
                self.api.request("POST", self.api.path(PATIENT) + "/policy/network", DENY_NETWORK)
                self.api.wait_running(PATIENT)
                verify_isolated(self.api, PATIENT)
                self.api.stop(PATIENT)
            with self.step("setup.controller_worker"):
                policy = {**child_policy(), "description": "It Worked Yesterday Gate 3 controller",
                          "ttl": ttl_hours * 3600, "max_sprites": total_cases * PROBES_PER_CASE}
                prepare_private(self.api, CONTROLLER)
                starts = time()
                save_child(self.api, CONTROLLER, self.meta, self.save, policy)
                self.meta["token_expires"] = starts + policy["ttl"]
                self.meta["access_started"] = starts
                self.meta["public_origin"] = sprite_origin(self.owned().get("url", ""))
                self.upload(CONTROLLER, "gate3-day.json", encode(
                    {"owner": self.meta["owner"], "folder": folder, "baseline": baseline,
                     "case_budget": case_budget, "cases_per_day": cases_per_day, "public_origin": self.meta["public_origin"],
                     "token_expires": self.meta["token_expires"]}))
                if recordings:
                    self.upload(CONTROLLER, "gate3-recorded.json", encoded_record({"cases": recordings}))
                elif gate2_recording:
                    self.upload(CONTROLLER, "gate3-recorded.json", encoded_record(gate2_recording))
                    write_metadata(self.evidence / "recorded.json", gate2_recording)
            with self.step("setup.service_preflight"):
                if self.gate3("preflight") is not True:
                    raise GateError("The controller could not import the service and read its scoped credential.")
            with self.step("setup.replace_http_service"):
                self.set_url("sprite")
                self.meta["service_attempted"] = True
                self.save()
                endpoint = self.api.path(CONTROLLER) + "/services/http"
                self.api.request("PUT", endpoint, {"endpoint": {"port": 8080, "protocol": "http"},
                    "process": {"argv": [PYTHON, "-B", "-m", "gate3.startup"], "cwd": ROOT},
                    "desired_state": "running", "restart": "always"})
                self.wait_ready()
                self.meta["ready"] = True
                self.ledger.settle(reservation)
                self.cache_usage(self.meta["last_usage"])
        except (Exception, KeyboardInterrupt):
            if self.meta.get("service_attempted") and not self.meta["ready"]:
                try:
                    self.save_startup_log()
                except OSError:
                    self.log("setup.startup_log_unavailable")
            if self.meta.get("sprites"):
                self.teardown()
            else:
                self.ledger.settle(reservation)
                self.meta["finished"] = True
                self.save()
            raise

    def save_startup_log(self):
        self.api.deadline = monotonic() + 12
        value = None
        try:
            raw = self.api.exec(CONTROLLER, ["cat", f"{ROOT}/{LOG}"], timeout=5)
            value = startup_entry(raw)
        except (GateError, OSError):
            pass
        if value is None or value["error"] is None:
            try:
                path = self.api.path(CONTROLLER) + "/services/http/logs?follow=false"
                lines = self.api.request("GET", path, timeout=5)
                for line in reversed(lines if isinstance(lines, list) else []):
                    data = line.get("data", "")
                    if isinstance(data, str) and data.startswith(PREFIX):
                        report = startup_entry(data[len(PREFIX):])
                        if report:
                            value = report
                            break
            except (GateError, OSError):
                pass
        write_metadata(self.evidence / f"http-startup-{self.meta['namespace']}.json",
                       value or {"uid": None, "error": "startup_error"})

    def settle_deployment(self):
        if not self.meta.get("service_attempted"):
            return
        operation = f"gate3-use-{self.meta['namespace']}"
        with closing(self.ledger.connection()) as db:
            if db.execute("SELECT 1 FROM reservations WHERE id=?", (operation,)).fetchone():
                return
        if self.meta.get("ready"):
            budget = self.meta["case_budget"]
            try:
                spent = self.gate3("seal")
                if type(spent) is not int or not 0 <= spent <= budget:
                    spent = budget
            except (GateError, OSError, ValueError):
                spent = budget
            with closing(self.ledger.connection()) as db, db:
                now = time()
                planned = self.meta.get("idle_allowance", IDLE_ALLOWANCE) + spent
                db.execute("INSERT OR IGNORE INTO reservations VALUES(?,?,?,?,?,?)",
                           (operation, "deployment", now, now, planned, planned))

    def idle_to_date(self, now):
        if "access_started" not in self.meta:
            return self.meta.get("idle_allowance", IDLE_ALLOWANCE)
        lifetime = self.meta["ttl_hours"] * 3600
        elapsed = min(lifetime, max(0, now - self.meta["access_started"]))
        return int(self.meta["idle_allowance"] * elapsed / lifetime)

    def cache_usage(self, counters):
        now = time()
        daily, total, spent = (counters.get(key) for key in (
            "cases_left_today", "cases_left_total", "estimated_case_spend_micros"))
        budget = self.meta["case_budget"]
        if (any(type(amount) is not int or amount < 0 for amount in (daily, total, spent))
                or daily > total or spent + total * CASE_ESTIMATE > budget):
            raise GateError("The controller did not return a valid spend snapshot.")
        self.meta["last_usage"] = {"cases_left_today": daily, "cases_left_total": total,
                                    "estimated_case_spend_micros": spent, "as_of_utc": utc(now),
                                    "estimated_spend_usd": dollars(self.ledger.total() + self.idle_to_date(now) + spent)}
        self.save()

    def status(self):
        sprite = self.owned()
        running = sprite.get("status") == "running"
        message = None if running else "The controller is asleep or stopped. Showing the last saved values."
        if running:
            try:
                self.cache_usage(self.gate3("usage"))
            except (GateError, OSError, TypeError, ValueError, AttributeError):
                message = "Could not refresh the counters. Showing the last saved values."
        snapshot = self.meta.get("last_usage", {})
        return {"status": sprite.get("status"), "access": sprite.get("url_settings", {}).get("auth"),
                "access_ends_utc": utc(self.meta["token_expires"]), "using_saved_values": message is not None,
                "cases_left_today": snapshot.get("cases_left_today"), "cases_left_total": snapshot.get("cases_left_total"),
                "estimated_spend_usd": snapshot.get("estimated_spend_usd", dollars(self.ledger.total())),
                "as_of_utc": snapshot.get("as_of_utc"), "message": message}

    def prepare_days(self):
        for day in ("tuesday", "monday"):
            if day == "monday":
                with self.step("setup.clean_patient_for_second_day"):
                    self.api.exec(PATIENT, ["sh", "-c", 'set -eu; rm -rf -- "$1"; mkdir -- "$1"',
                                           "recreate-patient", ROOT + "/patient/trip_kitty"])
                    for path in PATIENT_FILES:
                        if path.startswith("patient/"):
                            self.upload(PATIENT, path, (REPO / path).read_bytes())
            installed = None
            for index, (checkpoint, pin) in enumerate(zip(DAYS[day], PINS[day], strict=True)):
                with self.step(f"setup.checkpoint.{day}.{index + 1}"):
                    if pin != installed:
                        self.api.exec(PATIENT, [PYTHON, "-m", "pip", "install", "--disable-pip-version-check", "--no-index",
                            "--find-links", ROOT + "/wheels", "-r", ROOT + "/patient/trip_kitty/requirements.txt",
                            "pydantic==" + pin], timeout=90)
                        installed = pin
                    if index == 0 and json.loads(self.api.exec(PATIENT, entry("gate3.trial", "initial_clean", "null"))) is not True:
                        raise GateError("The patient still contained changes from the other day.")
                    reading = json.loads(self.api.exec(PATIENT, entry("gate3.trial", "checkpoint",
                        encode({"index": index, "lower": day == "tuesday" and index == 2}).decode())))
                    expected = "inr" if day == "tuesday" and index >= 2 else "INR"
                    if reading["library"] != pin or reading["settings"]["currency"] != expected:
                        raise GateError("Checkpoint preparation could not be verified.")
                    self.api.exec(PATIENT, ["sync"])
                    self.api.checkpoint(PATIENT, checkpoint)
            if not set(DAYS["tuesday"]).issubset(self.api.checkpoint_ids(PATIENT)):
                raise GateError("Settings-day checkpoints could not be verified.")

    def owned(self):
        sprite = self.api.get(CONTROLLER)
        if self.meta.get("owner") not in sprite.get("labels", []):
            raise GateError("The controller ownership label does not match.")
        return sprite

    def set_url(self, auth):
        source = self.owned()
        if auth == "public":
            origin = sprite_origin(source.get("url", ""))
            if self.meta.get("public_origin", origin) != origin:
                raise GateError("The Sprite URL changed from the origin configured at setup.")
        self.api.request("PUT", self.api.path(CONTROLLER), {"url_settings": {"auth": auth}})
        sprite = self.owned()
        if sprite.get("url_settings", {}).get("auth") != auth:
            raise GateError("The requested URL access could not be verified.")
        url = sprite.get("url", "")
        if auth == "public":
            return sprite_origin(url)
        return url

    def wait_ready(self):
        until = monotonic() + 25
        while monotonic() < until:
            try:
                if self.api.exec(CONTROLLER, [PYTHON, "-c", HEALTH], timeout=6).strip() == b"True":
                    return
            except GateError:
                pass
            sleep(1)
        raise GateError("The HTTP service did not become ready.")

    def export_case(self, case_id):
        if not re.fullmatch(r"[a-f0-9]{40}", case_id or ""):
            raise GateError("Supply the ID of a finished live case.")
        self.owned()
        blob = fetch_chunks(lambda offset: self.gate3("export", case_id, str(offset)), check_hash=None)
        result = json.loads(blob)
        if result.get("id") != case_id or result.get("source") != "Gate 3 live":
            raise GateError("The live case export could not be verified.")
        clean = encoded_record(json.loads(blob))
        self.upload(CONTROLLER, "gate3-recorded.json", clean)
        write_metadata(self.evidence / "recorded.json", json.loads(clean))
        print("Saved recorded case.", flush=True)

    def teardown(self):
        if self.meta and not self.meta.get("finished"):
            try:
                with self.step("teardown.close_controller"):
                    self.api.deadline = monotonic() + 45
                    names, _ = self.api.list()
                    if CONTROLLER in names and self.meta.get("owner") in self.api.get(CONTROLLER).get("labels", []):
                        self.set_url("sprite")
                        self.settle_deployment()
                        if self.api.get(CONTROLLER).get("status") == "running":
                            self.api.stop(CONTROLLER)
            except GateError:
                pass  # Always attempt scoped revocation and owned-Sprite cleanup.
            if self.meta.get("service_attempted") and self.meta.get("ready"):
                self.settle_deployment()
        return super().teardown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("setup", "open", "close", "status", "export", "teardown", "ask-ai"))
    parser.add_argument("--box-folder", default="0")
    parser.add_argument("--ttl-hours", type=int, default=6)
    parser.add_argument("--cap-usd", type=cap_micros, default=GATE_CAP)
    parser.add_argument("--cases-per-day", type=int, default=4)
    parser.add_argument("--case-id")
    args = parser.parse_args()
    token = os.environ.get("SPRITES_TOKEN", "").strip()
    if not token:
        print("SPRITES_TOKEN must be available in this PowerShell session.")
        return 2
    try:
        operation = Deployment(token)
        if args.command == "setup":
            operation.setup(args.box_folder, args.ttl_hours, cap=args.cap_usd, cases_per_day=args.cases_per_day)
        elif args.command == "teardown":
            operation.teardown()
        else:
            if not operation.meta.get("ready") or operation.meta.get("finished"):
                raise GateError("Gate 3 setup must finish first.")
            if args.command == "open":
                print(operation.set_url("public"))
            elif args.command == "close":
                operation.set_url("sprite")
                print("The URL is private.")
            elif args.command == "status":
                print(encode(operation.status()).decode())
            elif args.command == "ask-ai":
                operation.ask_ai()
            else:
                operation.export_case(args.case_id)
    except (Exception, KeyboardInterrupt) as exc:
        from gate2.diagnostics import error_record

        print(encode(error_record("gate3." + args.command, exc, token)).decode())
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
