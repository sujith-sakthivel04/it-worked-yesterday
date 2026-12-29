"""Offline Gate 2 cases using the documented Fly events exercised in Gate 1."""

import base64
from collections import deque
import json
from time import monotonic

import pytest

from gate1.sprites import ApiError, DENY_NETWORK, GateError, Sprites, decode_events
from gate2 import adapter, case, fixtures, run, spend
from gate2.lab import Lab, PATIENT

GOOD_ADAPTER = '''from .reader import read_rate as original_read_rate
def read_rate(payload):
    data = dict(payload)
    reference = data.get("reference")
    if type(reference) is int:
        data["reference"] = str(reference)
    return original_read_rate(data)
'''
NO_FIX = '''from .reader import read_rate as original_read_rate
def read_rate(payload):
    return original_read_rate(payload)
'''
OWNER = "fixture-owner"
SECRET = "fixture-secret-value-keep-out-of-artifact"
ORIGINAL = (run.REPO / "patient/trip_kitty/reader.py").read_text(encoding="utf-8")


class MemoryBox:
    def __init__(self):
        self.items = {str(index): fixtures.record_reply(variant) for index, variant in enumerate(fixtures.REPLY_NAMES)}
        self.saved = {}

    def download(self, index):
        return self.items[index]

    def upload(self, name, blob):
        self.saved.setdefault(name, blob)
        assert self.saved[name] == blob
        return "700"


class Model:
    def __init__(self, proposals=()):
        self.proposals = deque(proposals)
        self.histories = []

    def choose(self, _complaint):
        return {"type": "settle_total"}

    def propose(self, original, old, new, failure, earlier_attempts):
        assert original == ORIGINAL and "read_rate_fixed" not in original
        assert old == fixtures.reply("string") and new == fixtures.reply("number") and failure == fixtures.SIGNATURE
        self.histories.append(earlier_attempts)
        return self.proposals.popleft() if self.proposals else GOOD_ADAPTER


class FakeFly(Sprites):
    def __init__(self, *, fork_error=None, changed=False, execute=None, owner=OWNER):
        super().__init__(SECRET)
        self.idle = {}
        self.fork_error, self.changed, self.execute = fork_error, changed, execute
        self.owner = owner
        self.calls = []

    @staticmethod
    def stream(*events):
        return decode_events("fixture", [fixtures.encode(event) + b"\n" for event in events])

    def request(self, method, path, data=None, *, timeout=180):
        pieces = path.split("?")[0].strip("/").split("/")
        self.calls.append((method, path))
        if pieces == ["sprites"]:
            return {"sprites": [{"name": PATIENT}, *({"name": n} for n in self.idle)]}
        name, *action = pieces[1:]
        if action == ["fork"]:
            assert name == PATIENT and data["ephemeral_disk"] is True
            if self.fork_error is not None:
                raise ApiError("fork", "fixture_refusal", self.fork_error)
            probe = data["new_sprite_name"]
            self.idle[probe] = {"checkpoint": data["id"], "status": "cold", "clean": True}
            return self.stream({"type": "fork", "sprite": {"name": probe}})
        if name not in self.idle:
            raise ApiError("get", "not_found", 404)
        vm = self.idle[name]
        if not action and method == "GET":
            return {"name": name, "labels": [self.owner], "status": vm["status"], "backend": "sprites_2",
                    "config": {"max_cpus": 2, "max_ram_gb": 2.0, "max_disk_gb": 20.0, "ephemeral_disk": True}}
        if not action and method == "DELETE":
            del self.idle[name]
            return None
        if action == ["policy", "network"]:
            return DENY_NETWORK
        if action == ["stop"]:
            assert vm["status"] == "running" and data["cold"]
            vm.update(status="cold", clean=True)
            return self.stream({"type": "sprite_stopped", "status": "stopped"})
        if action == ["start"]:
            assert vm["status"] == "cold" and data["cold"]
            vm["status"] = "running"
            return self.stream({"type": "vm", "status": "running"})
        assert action == ["exec"] and vm["clean"] and vm["status"] == "running"
        if data["argv"][0] == "sprite-env":
            return self.stream({"type": "exec", "exit_status": 1,
                                "stdout": base64.b64encode(b'{"match":"restricted"}').decode()})
        vm["clean"] = False
        verb, argument = data["argv"][-2:]
        values = json.loads(base64.b64decode(argument))
        if self.execute:
            response = self.execute(vm["checkpoint"], verb, argument)
        elif verb == "batch":
            fails = type(values["reference"]) is int and fixtures.CHECKPOINTS.index(vm["checkpoint"]) >= 2
            response = {"before": "a" * 64, "after": ("b" if self.changed else "a") * 64,
                        "runs": [{"result": "F" if fails else "P", "signature": fixtures.SIGNATURE if fails else None}] * 3}
        else:
            assert verb == "prove" and adapter.accepted(values["code"])
            checks = dict.fromkeys(fixtures.PROOFS, True)
            checks["new_reply"] = values["code"] == GOOD_ADAPTER
            response = {"checks": checks, "fingerprint_unchanged": True,
                        "runs": {key: [{"result": "P"}] * 3 for key in ("new_reply", "old_reply", "failure_returns")}}
        return self.stream({"type": "exec", "exit_status": 0,
                            "stdout": base64.b64encode(fixtures.encode(response)).decode()})


def setup_case(tmp_path, case_id="1a2b3c4d5e6f", *, fly=None, box=None, model=None, hook=lambda *_: None):
    api = fly or FakeFly()
    box = box if box is not None else MemoryBox()
    model = model or Model()
    store = case.Store(tmp_path / "case.sqlite")
    store.start(case_id, "Settle-up fails for the weekend trip", "settle_total")
    manifest = [{"checkpoint": name, "box_id": str(index), "sha256": fixtures.digest(fixtures.record_reply(variant))}
                for index, (name, variant) in enumerate(zip(fixtures.CHECKPOINTS, fixtures.REPLY_NAMES, strict=True))]
    lab = Lab(api, store, case_id, OWNER, monotonic() + 300)
    worker = case.Case(case_id, store, lab, box, model, manifest, ORIGINAL, secret=SECRET, observe=hook)
    return worker, api, box, store


def test_three_complete_cases_are_clean_and_bounded(tmp_path, capsys):
    api = FakeFly()
    box = MemoryBox()
    for index in range(1, 4):
        worker, _, _, _ = setup_case(tmp_path, f"{index:012x}", fly=api, box=box)
        result = worker.run()
        assert case.qualified(result)
        assert result["closed_metrics"] == {"forks": 6, "resets": 5, "runs": 39}
        assert [event["step"] for event in result["events"]] == [*case.STATES, "CLOSED"]
        assert len(result["pairs"]) == 10 and not api.idle
    assert len(box.saved) == 3
    assert all(SECRET.encode() not in blob for blob in box.saved.values())
    assert SECRET not in capsys.readouterr().out
    assert SECRET.encode() not in (tmp_path / "case.sqlite").read_bytes()


class LostWorker(BaseException):
    pass


@pytest.mark.parametrize("interrupted", case.STATES)
def test_resume_mid_step_without_losing_evidence(tmp_path, interrupted):
    model = Model()

    def crash(state, moment):
        if (state, moment) == (interrupted, "mid"):
            raise LostWorker

    first, api, box, store = setup_case(tmp_path, model=model, hook=crash)
    with pytest.raises(LostWorker):
        first.run()
    assert store.load(first.id)[0] == interrupted
    second, _, _, _ = setup_case(tmp_path, fly=api, box=box, model=model)
    assert case.qualified(second.run())
    assert not api.idle and len(box.saved) == 1


@pytest.mark.parametrize("fault,expected", [
    ("missing", "NOT_SURE"), ("hash", "NOT_SURE"), ("fingerprint", "NOT_SURE"),
    ("fork", "FAILED"), ("token", "FAILED"),
])
def test_evidence_and_api_faults_fail_closed(tmp_path, fault, expected):
    box = MemoryBox()
    if fault == "missing":
        box.items.pop("2")
    if fault == "hash":
        box.items["2"] = b"changed"
    api = FakeFly(fork_error={"fork": 503, "token": 403}.get(fault), changed=fault == "fingerprint")
    worker, _, _, _ = setup_case(tmp_path, fly=api, box=box)
    result = worker.run()
    assert result["state"] == expected and result["attempts"] == [] and not api.idle


def test_model_adapter_is_right_only_on_third_attempt(tmp_path):
    rejected = "import os\n"
    model = Model([rejected, NO_FIX, GOOD_ADAPTER])
    worker, _, box, _ = setup_case(tmp_path, model=model)
    result = worker.run()
    assert case.qualified(result)
    assert [row["failed_check"] for row in result["attempts"]] == ["not allowed: import", "new_reply", None]
    first = {"code": rejected,
             "result": "Rejected before running: the only import allowed is: from .reader import read_rate as original_read_rate"}
    second = {"code": NO_FIX, "result": "Ran, but new_reply still failed with reference:string_type. "
                                      "The value was not converted before original_read_rate was called."}
    assert model.histories == [[], [first], [first, second]]
    assert [row["code"] for row in result["attempts"]] == [rejected, NO_FIX, GOOD_ADAPTER]
    assert SECRET.encode() not in next(iter(box.saved.values()))


@pytest.mark.parametrize("invalid", ["???", "import os\n", NO_FIX])
def test_model_never_passes_after_six_failures(tmp_path, invalid):
    worker, _, _, _ = setup_case(tmp_path, model=Model([invalid] * 6))
    result = worker.run()
    assert result["state"] == "FAILED" and len(result["attempts"]) == 6 and "fix" not in result


def test_child_goes_in_private_body_and_only_id_is_persisted():
    class FakeAPI:
        calls = []

        def path(self, name):
            return "/sprites/" + name

        def request(self, method, path, data, **_):
            self.calls.append((method, path, data))
            if path == "/tokens":
                return {"id": "revocation-id", "token": SECRET}
            if method == "PUT":
                assert "/fs/write" in path and "mode=0600" in path
            else:
                assert data["user"] == "root" and data["argv"][:3] == ["chown", "--", "1000"]
                return [{"type": "exec", "exit_status": 0}]

        def exec(self, _name, argv, **_):
            assert SECRET not in str(argv)
            if argv == ["id", "-u"]:
                return b"1000"

    api, state, snapshots = FakeAPI(), {}, []
    run.save_child(api, "iwy-controller-main", state, lambda: snapshots.append(state.copy()))
    policy = api.calls[0][2]
    assert policy["ttl"] == 10_800 and policy["name_prefix"] == "iwy-lab-" and policy["max_sprites"] == 80
    assert policy["sprites"][PATIENT] == ["read", "fork"]
    assert api.calls[1][2] == SECRET.encode() and snapshots == [{"child_id": "revocation-id"}]


def test_budget_reserves_cleanup_and_counts_unresolved_work(tmp_path):
    ledger = spend.Ledger(tmp_path / "spend.sqlite")
    ledger.reserve("setup", "setup", spend.SETUP_SECONDS)
    with pytest.raises(GateError, match="unresolved"):
        ledger.reserve("case", "case", spend.CASE_SECONDS)
    ledger.settle("setup")
    with pytest.raises(GateError, match=r"\$0.30"):
        ledger.reserve("expensive", "case", 9000)
    assert spend.estimate(spend.SETUP_SECONDS, "setup") + 4 * spend.estimate(spend.CASE_SECONDS, "case") + spend.estimate(60, "teardown") < spend.CAP
    assert spend.projection() == {"verdict_seconds": 199, "full_seconds": 234, "four_case_reservation": 221_446}


def test_recorder_keeps_the_actual_http_bytes():
    assert fixtures.capture_reply("number") == fixtures.record_reply("number")


def test_resume_after_box_receives_terminal_artifact(tmp_path):
    class LostReplyBox(MemoryBox):
        first = True

        def upload(self, name, blob):
            result = super().upload(name, blob)
            if self.first:
                self.first = False
                raise LostWorker
            return result

    box = LostReplyBox()
    worker, api, _, store = setup_case(tmp_path, box=box)
    with pytest.raises(LostWorker):
        worker.run()
    assert store.load(worker.id)[0] == "CLOSED"
    resumed, _, _, _ = setup_case(tmp_path, fly=api, box=box)
    assert case.qualified(resumed.run()) and len(box.saved) == 1
