"""Controller-side lifecycle for one isolated probe at a time."""

import base64
from contextlib import contextmanager
import json
from time import monotonic, sleep

from gate1.sprites import ApiError, DENY_NETWORK, GateError, MAX_CPUS, MAX_DISK_GB, MAX_RAM_GB
from gate2.diagnostics import error_record
from gate2.fixtures import encode

CONTROLLER = "iwy-controller-main"
PATIENT = "iwy-lab-patient"
PROBE_PREFIX = "iwy-lab-probe-"
ROOT = "/home/sprite/iwy-gate2"
PYTHON = ROOT + "/env/bin/python"
TOKEN_PATH = ROOT + "/.private/case.secret"


def entry(module, *arguments, python=PYTHON):
    command = f"import runpy,sys; sys.path.insert(0,{ROOT!r}); runpy.run_module({module!r},run_name='__main__')"
    return [python, "-B", "-c", command, *arguments]


def verify_config(sprite, *, ephemeral):
    config = sprite.get("config") or {}
    if sprite.get("backend") != "sprites_2" or config.get("ephemeral_disk") is not ephemeral:
        raise GateError("Sprite backend or disk type mismatch")
    for key, cap in {"max_cpus": MAX_CPUS, "max_ram_gb": MAX_RAM_GB, "max_disk_gb": MAX_DISK_GB}.items():
        reading = config.get(key)
        if type(reading) not in (int, float) or not 0 < reading <= cap:
            raise GateError(f"Sprite size check failed for {key}")


def verify_isolated(api, name):
    for connector in ("box", "api.groq.com"):
        try:
            response = json.loads(api.exec(name, ["sprite-env", "connectors", "find", connector], allow_nonzero=True))
        except ValueError:
            raise GateError("isolation discovery returned invalid JSON") from None
        if not isinstance(response, dict) or response.get("match") not in {"restricted", "available", "none"}:
            raise GateError("a lab Sprite can reach a controller connector")


class Lab:
    def __init__(self, api, store, case_id, owner, deadline):
        self.api, self.store, self.case_id, self.owner = api, store, case_id, owner
        self.deadline = deadline
        self.prefix = f"{PROBE_PREFIX}{case_id}-"
        self.isolation_checked = False

    def cleanup(self):
        for name in self.store.probes(self.case_id):
            self.delete(name)

    def delete(self, name):
        if not name.startswith(self.prefix):
            raise GateError("probe cleanup refused an unowned name")
        try:
            sprite = self.api.get(name)
        except ApiError as exc:
            if exc.status == 404:
                return
            raise
        if self.owner not in sprite.get("labels", []) or sprite.get("name") != name:
            raise GateError("probe cleanup refused an unowned Sprite")
        self.api.delete(name)

    @contextmanager
    def open(self, checkpoint):
        if monotonic() >= self.deadline:
            raise GateError("case time budget elapsed")
        names, _ = self.api.list()
        if any(name.startswith(self.prefix) for name in names):
            raise GateError("an earlier probe still exists")
        name = self.store.allocate_probe(self.case_id, self.prefix)
        try:
            self.api.fork(PATIENT, checkpoint, name)
            sprite = self.api.get(name)
            verify_config(sprite, ephemeral=True)
            if self.owner not in sprite.get("labels", []):
                raise GateError("probe ownership was not inherited")
            rules = self.api.request("GET", self.api.path(name) + "/policy/network").get("rules", [])
            if len(rules) != 1 or rules[0].get("domain") != "*" or rules[0].get("action") != "deny":
                raise GateError("probe egress policy was not inherited")
            if sprite.get("status") == "running":
                self.api.stop(name)
            self.api.start(name)
            if not self.isolation_checked:
                verify_isolated(self.api, name)
                self.isolation_checked = True
            self.store.count(self.case_id, "forks")
            yield Probe(self, name)
        finally:
            # A lost fork response can leave a newly allocated Sprite behind.
            saved = self.api.deadline
            self.api.deadline = max(saved or 0, monotonic() + 40)
            try:
                self.delete(name)
            finally:
                self.api.deadline = saved


class Probe:
    module = "gate2.trial"

    def __init__(self, lab, name):
        self.lab, self.name, self.used = lab, name, False

    def run(self, action, data, *, fresh=True):
        api = self.lab.api
        if self.used and fresh:
            api.stop(self.name)
            api.start(self.name)
            self.lab.store.count(self.lab.case_id, "resets")
        self.used = True
        argument = base64.b64encode(encode(data)).decode()
        try:
            output = api.exec(self.name, entry(self.module, action, argument), timeout=100)
            result = json.loads(output)
            if not isinstance(result, dict):
                raise ValueError
        except (GateError, ValueError) as exc:
            result = {"error": error_record(f"probe.{action}", exc)}
        rows = result.get("runs", [])
        count = len(rows) if isinstance(rows, list) else sum(map(len, rows.values()))
        self.lab.store.count(self.lab.case_id, "runs", count)
        return {**result, "probe": self.name}
