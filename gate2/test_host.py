"""End-to-end offline checks for the PowerShell-facing Gate 2 lifecycle."""

import base64
from contextlib import contextmanager
import json
from pathlib import PurePosixPath
from urllib.parse import parse_qs, urlsplit

import pytest

from gate1.sprites import ApiError, DENY_NETWORK, GateError
from gate2 import adapter, case, controller, fixtures, run, services, spend, transfer
from gate2.lab import CONTROLLER, PATIENT, ROOT, TOKEN_PATH
from gate2.test_case import FakeFly, GOOD_ADAPTER, MemoryBox, Model, NO_FIX, ORIGINAL, SECRET, setup_case

ROOT_SECRET = "fixture-parent-credential"
SETTINGS = ROOT + "/patient/trip_kitty/settings.json"
UID = 1000


class SetupBox(MemoryBox):
    def upload(self, name, blob):
        super().upload(name, blob)
        index = str(100 + list(self.saved).index(name))
        self.items[index] = blob
        return index


class FakePlatform(FakeFly):
    def __init__(self, disk, *, python=b"3.12.10", **kwargs):
        super().__init__(**kwargs)
        disk.mkdir()
        self.disk = disk
        self.python = python
        self.machines = {}
        self.box = SetupBox()
        self.model_factory = Model
        self.pending = None
        self.launches = 0
        self.keeps = []
        self.actions = []
        self.minted = False
        self.revocations = 0
        self.drop_poll = False
        self.drop_start = False
        self.fail_token_stage_delete = False
        self.fail_cleanup_once = False
        self.fail_export = False
        self.changed_upload = False

    def event(self, output=b"", status=0):
        return self.stream({"type": "exec", "exit_status": status,
                            "stdout": base64.b64encode(output).decode()})

    def request(self, method, path, data=None, *, timeout=180):
        parsed = urlsplit(path)
        self.actions.append((method, parsed.path))
        if self.fail_cleanup_once and method == "GET" and parsed.path == "/sprites":
            self.fail_cleanup_once = False
            raise ApiError("inventory", "transport_failed")
        if parsed.path == "/tokens":
            assert method == "POST" and data == run.child_policy()
            self.minted = True
            return {"id": "revocation-id", "token": SECRET}
        if parsed.path == "/tokens/revocation-id":
            assert method == "DELETE" and self.minted
            self.revocations += 1
            return None
        if parsed.path == "/sprites":
            if method == "GET":
                return {"sprites": [{"name": name} for name in [*self.machines, *self.idle]]}
            self.owner, = data["labels"]
            self.machines[data["name"]] = {"status": "cold", "dirs": {}, "files": {}, "labels": [self.owner],
                                           "checkpoints": [], "config": data["config"], "backend": "sprites_2"}
            return self.request("GET", self.path(data["name"]))
        name, *action = parsed.path.strip("/").split("/")[1:]
        if action == ["fork"]:
            assert self.machines[PATIENT]["status"] == "cold" and self.machines[PATIENT]["policy"] == DENY_NETWORK
            assert data["id"] in self.machines[PATIENT]["checkpoints"] and not self.idle
            assert self.revocations == 0
            return super().request(method, path, data, timeout=timeout)
        if name not in self.machines:
            return super().request(method, path, data, timeout=timeout)
        vm = self.machines[name]
        if not action and method == "GET":
            return {"name": name, **vm}
        if not action and method == "PUT":
            vm.update(data)
            return None
        if not action and method == "DELETE":
            del self.machines[name]
            return None
        if action == ["start"]:
            vm["status"] = "running"
            return self.stream({"type": "vm", "status": "running"})
        if action == ["stop"]:
            assert not self.pending or name != CONTROLLER, "a poll failure stopped the detached worker"
            vm["status"] = "cold"
            return self.stream({"type": "sprite_stopped", "status": "stopped"})
        if action == ["policy", "network"]:
            vm["policy"] = data
            return DENY_NETWORK
        if action == ["checkpoint"]:
            vm["checkpoints"].append(data["id"])
            return self.stream({"type": "complete"})
        if action == ["checkpoints"]:
            return [{"id": checkpoint} for checkpoint in vm["checkpoints"]]
        if action == ["fs", "write"]:
            assert method == "PUT"
            query = parse_qs(parsed.query)
            target, = query["path"]
            parent = str(PurePosixPath(target).parent)
            if query.get("mkdirParents") == ["false"]:
                assert vm["dirs"][parent][0] == UID
            else:
                vm["dirs"].setdefault(parent, (0, 0o755))
            mode = int(query.get("mode", ["0644"])[0], 8)
            vm["files"][target] = (0, mode, data + b"changed" if self.changed_upload else data)
            return {"path": target}
        assert action == ["exec"]
        vm["status"] = "running"
        return self.guest(name, vm, data)

    def guest(self, name, vm, data):
        argv = data["argv"]
        assert SECRET not in str(argv) and ROOT_SECRET not in str(argv)
        if argv == ["id", "-u"]:
            return self.event(b"1000\n")
        if argv[:3] == ["chown", "--", "1000"]:
            assert data["user"] == "root"
            staged = argv[3]
            assert vm["files"][staged] == (0, 0o600, SECRET.encode())
            vm["files"][staged] = (UID, 0o600, SECRET.encode())
            return self.event()
        if argv[:2] == ["sh", "-c"]:
            return self.shell(name, vm, argv)
        if argv[:3] == ["python3", "-c", 'import sys; print(".".join(map(str, sys.version_info[:3])))']:
            return self.event(self.python)
        if argv[:3] == [ROOT + "/env/bin/python", "-m", "pip"]:
            vm["pydantic"] = argv[-1].split("==")[1]
            return self.event()
        if argv[:3] == ["sprite-env", "connectors", "find"]:
            return self.event(b'{"match":"restricted"}', status=1)
        if argv == ["sync"]:
            return self.event()
        if argv == ["rm", "-f", TOKEN_PATH]:
            vm["files"].pop(TOKEN_PATH, None)
            (self.disk / ".private" / "case.secret").unlink(missing_ok=True)
            return self.event()
        assert "-B" in argv[:2]
        if "gate2.trial" in argv[3]:
            action, index = argv[4:]
            assert action == "checkpoint" and vm["files"][SETTINGS][0] == UID
            return self.event(fixtures.encode({"checkpoint": fixtures.CHECKPOINTS[int(index)], "pydantic": vm["pydantic"]}))
        assert "gate2.controller" in argv[3]
        return self.controller_command(argv[4:], data["timeout_ms"])

    def shell(self, name, vm, argv):
        _, _, script, label, *args = argv
        if label == "prepare-directories":
            assert script == transfer.MAKE_DIRECTORIES
            for folder in args:
                vm["dirs"].setdefault(folder, (UID, 0o700))
                assert vm["dirs"][folder][0] == UID
        elif label == "prepare-private":
            vm["dirs"][args[0]] = (UID, 0o700)
        elif label == "copy-staged":
            assert script == transfer.COPY
            source, target = args
            owner, mode, blob = vm["files"][source]
            assert mode & (0o400 if owner == UID else 0o004)
            assert vm["dirs"][str(PurePosixPath(target).parent)][0] == UID
            vm["files"][target] = (UID, 0o600, blob)
        elif label == "remove-staged":
            if self.fail_token_stage_delete and vm["files"][args[0]][2] == SECRET.encode():
                return self.event(status=1)
            vm["files"].pop(args[0], None)
        elif label == "verify-file":
            target, expected = args
            owner, mode, blob = vm["files"][target]
            assert owner == UID and mode & 0o600 == 0o600
            if expected == "private":
                assert target == TOKEN_PATH and mode == 0o600 and vm["dirs"][transfer.PRIVATE] == (UID, 0o700)
                assert not any(path.startswith(transfer.STAGING + "/") for path in vm["files"])
            elif expected != fixtures.digest(blob):
                return self.event(status=1)
            if name == CONTROLLER:
                local = self.disk / target.removeprefix(ROOT + "/")
                local.parent.mkdir(parents=True, exist_ok=True)
                local.write_bytes(blob)
                local.chmod(0o600)
        else:
            assert label == "gate2-bootstrap" and vm["dirs"][ROOT][0] == UID
        return self.event()

    @contextmanager
    def claim(self, _root):
        if self.pending:
            raise controller.WorkerBusy
        yield 17

    def spawn(self, argv, **kwargs):
        assert argv[4] == "worker" and kwargs["start_new_session"] and kwargs["pass_fds"] == (17,)
        assert kwargs["stdin"] == kwargs["stdout"] == kwargs["stderr"] == controller.subprocess.DEVNULL
        self.launches += 1
        self.pending = argv[5:9]

    def hold(self, *args):
        self.keeps.append(args)

    def perform(self, *args, **kwargs):
        def scoped_factory(token):
            assert token == SECRET
            return self

        return controller.run_case(*args, **kwargs, api_factory=scoped_factory,
                                   box_factory=lambda _: self.box, model_factory=self.model_factory)

    def controller_command(self, argv, timeout_ms):
        action, *args = argv
        if action == "prepare-recordings":
            folder, namespace = args
            value = controller.recordings(folder, namespace, box=self.box)
        else:
            assert timeout_ms <= 8000
            if action == "start":
                value = controller.start_worker(*args, root=self.disk, claim=self.claim, spawn=self.spawn)
                if self.drop_start:
                    self.drop_start = False
                    raise ApiError("start fixture", "transport_failed")
            elif action == "progress":
                if self.drop_poll:
                    self.drop_poll = False
                    raise ApiError("poll fixture", "transport_failed")
                if self.pending:
                    controller.run_worker(*self.pending, root=self.disk, hold=self.hold, perform=self.perform)
                    self.pending = None
                value = controller.progress(self.disk, args[0], int(args[1]))
            else:
                assert action == "export"
                self.actions.append(("EXPORT", args[0]))
                if self.fail_export:
                    raise ApiError("export fixture", "transport_failed")
                value = controller.export_chunk(self.disk, args[0], int(args[1]))
        return self.event(fixtures.encode(value))


def make_host(tmp_path, **kwargs):
    # The synthetic archive is deterministic. The wire test exercises real capture in test_case.
    api = FakePlatform(tmp_path / "remote", **kwargs)
    host = run.Host(ROOT_SECRET, evidence=tmp_path / "evidence", api_factory=lambda _: api, pause=lambda _: None)
    return host, api


@pytest.fixture
def fast_recordings(monkeypatch):
    monkeypatch.setattr(controller, "capture_reply", fixtures.record_reply)
    # Windows chmod cannot represent Linux mode 0600. FakePlatform enforces it
    # on the simulated filesystem before allowing the controller to open the token.
    monkeypatch.setattr(controller, "token_at", lambda path: path.read_text().strip())


def test_full_fake_setup_three_cases_and_teardown(tmp_path, capsys, fast_recordings):
    host, api = make_host(tmp_path)
    host.setup("0")
    assert api.machines[CONTROLLER]["files"][TOKEN_PATH][:2] == (UID, 0o600)
    assert api.machines[PATIENT]["files"][SETTINGS][0] == UID
    assert all(owner == UID for vm in api.machines.values() for owner, _ in vm["dirs"].values())
    assert "after the upgrade" not in run.DEFAULT_COMPLAINT
    for _ in range(3):
        assert host.one(run.DEFAULT_COMPLAINT, "settle_total")
    host.teardown()
    assert api.launches == 3 and api.keeps == [("--for", "10m"), ("--release",)] * 3
    assert host.meta["streak"] == 3 and not api.idle and api.revocations == 1
    assert {name: vm["status"] for name, vm in api.machines.items()} == {CONTROLLER: "cold", PATIENT: "cold"}
    assert TOKEN_PATH not in api.machines[CONTROLLER]["files"]
    assert all(result["metrics"] == {"forks": 6, "resets": 5, "runs": 39} for result in host.meta["results"].values())
    output = capsys.readouterr().out
    assert "setup.controller.python_version" in output and "setup.patient.checkpoint." in output and "setup.complete" in output
    assert SECRET not in output and ROOT_SECRET not in output
    assert all(secret.encode() not in path.read_bytes() for path in host.evidence.iterdir()
               for secret in (SECRET, ROOT_SECRET))


def test_lost_start_response_and_poll_leave_one_detached_worker(tmp_path, fast_recordings, capsys):
    host, api = make_host(tmp_path)
    host.setup("0")
    api.drop_start = api.drop_poll = True
    assert host.one(run.DEFAULT_COMPLAINT, "settle_total")
    assert api.launches == 1 and api.keeps == [("--for", "10m"), ("--release",)]
    assert "case.start_retry" in capsys.readouterr().out
    assert "case.poll_retry" in (host.evidence / "steps.jsonl").read_text()
    case_id = next(iter(host.meta["results"]))
    assert api.controller_command(["start", case_id, "0", "settle_total", run.DEFAULT_COMPLAINT], 8000)
    assert api.launches == 1


def test_retry_teardown_after_61_seconds_even_over_budget(tmp_path, monkeypatch, fast_recordings):
    host, api = make_host(tmp_path)
    host.setup("0")
    start = spend.time()
    monkeypatch.setattr(spend, "time", lambda: start)
    monkeypatch.setattr(spend, "CAP", 1)
    api.fail_cleanup_once = True
    with pytest.raises(ApiError, match="transport_failed"):
        host.teardown()
    first = host.ledger.total()
    assert api.revocations == 1 and api.machines
    monkeypatch.setattr(spend, "time", lambda: start + 61)
    resumed = run.Host(ROOT_SECRET, evidence=host.evidence, api_factory=lambda _: api, pause=lambda _: None)
    resumed.teardown()
    assert resumed.meta["finished"] and resumed.ledger.total() > first and not api.machines and api.revocations == 1


@pytest.mark.parametrize("fail_export", [False, True])
def test_failed_case_exports_before_deleting_or_reports_copy_failure(tmp_path, fast_recordings, fail_export):
    host, api = make_host(tmp_path, fork_error=403)
    host.setup("0")
    api.fail_export = fail_export
    assert not host.one(run.DEFAULT_COMPLAINT, "settle_total")
    assert not api.machines and api.revocations == 1
    case_id, = host.meta["results"]
    exported = host.evidence / f"case-{case_id}.json"
    assert api.actions.index(("EXPORT", case_id)) < api.actions.index(("DELETE", f"/sprites/{CONTROLLER}"))
    if fail_export:
        assert not exported.exists()
        assert "teardown.evidence_unavailable" in (host.evidence / "steps.jsonl").read_text()
    else:
        value = json.loads(exported.read_bytes())
        assert value["state"] == "FAILED" and value["events"][-1]["step"] == "FAILED"
        assert value["errors"][0]["error_code"] == "fixture_refusal"
        assert "fork" in value["errors"][0]["message"] and SECRET.encode() not in exported.read_bytes()


def test_failed_staged_token_deletion_revokes_child(tmp_path, fast_recordings):
    host, api = make_host(tmp_path)
    api.fail_token_stage_delete = True
    with pytest.raises(GateError, match="could not verify deletion"):
        host.setup("0")
    assert api.revocations == 1 and not api.machines
    assert api.actions.index(("DELETE", "/tokens/revocation-id")) < api.actions.index(("DELETE", f"/sprites/{CONTROLLER}"))
    log = (host.evidence / "steps.jsonl").read_text()
    assert "setup.controller.install_child" in log and "could not verify deletion" in log and SECRET not in log


def test_setup_refuses_old_controller_python_and_cleans_up(tmp_path):
    host, api = make_host(tmp_path, python=b"3.11.9")
    with pytest.raises(GateError, match="Python 3.12 or newer"):
        host.setup("0")
    assert not api.machines and not api.minted
    assert "setup.controller.python_version" in (host.evidence / "steps.jsonl").read_text()


def test_setup_rejects_wrong_file_hash(tmp_path):
    host, api = make_host(tmp_path)
    api.changed_upload = True
    with pytest.raises(GateError, match="guest command failed"):
        host.setup("0")
    assert not api.machines and not api.minted
    assert "setup.controller.upload.core_logic.py" in (host.evidence / "steps.jsonl").read_text()


@pytest.mark.parametrize("source", [
    GOOD_ADAPTER.replace('    if type(reference) is int:', '    if "reference" in data and type(reference) is int:'),
    GOOD_ADAPTER.replace('    if type(reference) is int:', '    if "reference" not in data:\n        return original_read_rate(data)\n    if type(reference) is int:'),
    GOOD_ADAPTER.replace("    data = ", '    """Normalize a numeric rate reference."""\n    data = '),
    '"""Normalize a numeric rate reference."""\n' + GOOD_ADAPTER,
    GOOD_ADAPTER.replace("data", "new_payload"),
])
def test_adapter_accepts_safe_membership_docstrings_and_locals(source):
    assert adapter.accepted(source), adapter.rejection(source)


@pytest.mark.parametrize("body,rule", [
    ("import socket", "not allowed: import"),
    ("new_payload = open('secret')", "not allowed: call"),
    ("new_payload = eval('pass')", "not allowed: call"),
    ("new_payload = exec('pass')", "not allowed: call"),
    ("new_payload = __import__('os')", "not allowed: call"),
    ("new_payload = payload.__class__", "not allowed: attribute"),
    ("new_payload = payload['other']", "not allowed: subscript"),
    ("_hidden = payload", "not allowed: private or reserved local name"),
    ("type = payload", "not allowed: private or reserved local name"),
    ("original_read_rate = payload", "not allowed: private or reserved local name"),
])
def test_adapter_still_rejects_unsafe_code(body, rule):
    source = GOOD_ADAPTER.replace("    data = dict(payload)", "    " + body + "\n    data = dict(payload)")
    assert adapter.rejection(source) == rule and not adapter.accepted(source)


def mock_groq(monkeypatch, responses):
    requests = []
    responses = iter(responses)

    def send(url, *, data, headers):
        assert url == "http://fixture/chat/completions" and headers["Content-Type"] == "application/json"
        request = json.loads(data)
        assert request["model"] == "openai/gpt-oss-20b" and request["reasoning_effort"] == "low"
        requests.append(request)
        response = next(responses)
        if isinstance(response, Exception):
            raise response
        return fixtures.encode({"choices": [{"message": {"content": response}}]})

    monkeypatch.setattr(services.connectors, "groq_connector", lambda: ("groq", "http://fixture"))
    monkeypatch.setattr(services.connectors, "choose_test", lambda *_: {"test": {"type": "settle_total"}})
    monkeypatch.setattr(services.connectors, "send", send)
    return requests


def test_model_receives_exact_prompt_and_last_three_failed_programs(tmp_path, monkeypatch):
    programs = ["import os\n", NO_FIX, "a" * 1300, "???", GOOD_ADAPTER]
    requests = mock_groq(monkeypatch, [json.dumps({"code": code}) for code in programs])
    worker, _, _, _ = setup_case(tmp_path, model=services.Groq())
    result = worker.run()
    assert case.qualified(result) and [row["code"] for row in result["attempts"]] == programs
    system = """You repair a Python app by writing one small adapter. The adapter must make the app accept new_reply and keep accepting old_reply, without changing the original reader.
Return exactly one JSON object of the form {"code": "..."} with the Python source in "code". No Markdown.
A strict checker reads the code before it runs. The code must have exactly two top-level statements:
1. from .reader import read_rate as original_read_rate
2. def read_rate(payload): with no annotations and no decorators
Inside the function use only assignments to plain local names, if, return, comparisons, and/or/not, dict literals and constants. The only calls allowed are dict, type, isinstance, str, original_read_rate, and .get on a local name. The only subscript key allowed is "reference". At most 15 lines.
Local names must not start with an underscore. To copy the payload, use dict(payload), because .copy() is not allowed. Never use raise, try, import, loops, comprehensions, f-strings, regular expressions or any other call. Do not write your own validation. original_read_rate already rejects bad values, so pass every value you do not convert to it unchanged.
Compare old_reply with new_reply to find the field whose type changed. Copy the payload, convert only that field and only when it has the new type, then return original_read_rate(copy). True and False are not numbers here and must reach original_read_rate unchanged.
If earlier_attempts is present, those programs failed for the reason given. Fix that reason and do not repeat them."""
    evidence = {"original_reader": ORIGINAL, "old_reply": fixtures.reply("string"), "new_reply": fixtures.reply("number"),
                "failure_signature": fixtures.SIGNATURE}
    reasons = ["Rejected before running: the only import allowed is: from .reader import read_rate as original_read_rate",
               "Ran, but new_reply still failed with reference:string_type. "
               "The value was not converted before original_read_rate was called.",
               "Rejected before running: the code is longer than 15 lines or 1200 characters.",
               "Rejected before running: invalid Python syntax"]
    for index, request in enumerate(requests):
        expected = evidence.copy()
        if index:
            start = max(0, index - 3)
            expected["earlier_attempts"] = [{"code": programs[i][:1200], "result": reasons[i]} for i in range(start, index)]
        assert request["messages"][0] == {"role": "system", "content": system}
        assert json.loads(request["messages"][1]["content"]) == expected
        assert "both_together" not in str(request) and "read_rate_fixed" not in str(request)


def test_token_in_proposal_is_never_saved_or_sent_back(tmp_path, monkeypatch):
    programs = ["import os\n# " + SECRET, GOOD_ADAPTER + "# " + SECRET, GOOD_ADAPTER]
    requests = mock_groq(monkeypatch, [json.dumps({"code": code}) for code in programs])
    worker, _, box, store = setup_case(tmp_path, model=services.Groq())
    result = worker.run()
    assert case.qualified(result)
    assert [row["code"] for row in result["attempts"]] == ["[redacted]", "[redacted]", GOOD_ADAPTER]
    history = json.loads(requests[-1]["messages"][1]["content"])["earlier_attempts"]
    assert [entry["code"] for entry in history] == ["[redacted]", "[redacted]"]
    assert SECRET not in str(requests) and SECRET.encode() not in next(iter(box.saved.values()))
    assert SECRET.encode() not in (tmp_path / "case.sqlite").read_bytes()
    assert SECRET not in str(store.load(worker.id))


def test_failed_model_request_or_invalid_reply_supplies_empty_code(tmp_path, monkeypatch):
    requests = mock_groq(monkeypatch, [services.connectors.ConnectorError("connector_transport_failed"),
                                     "not JSON", '{"code":42}', json.dumps({"code": GOOD_ADAPTER})])
    worker, _, _, _ = setup_case(tmp_path, model=services.Groq())
    result = worker.run()
    assert case.qualified(result)
    assert [row["code"] for row in result["attempts"]] == ["", "", "", GOOD_ADAPTER]
    history = json.loads(requests[-1]["messages"][1]["content"])["earlier_attempts"]
    assert history == [{"code": "", "result": "No valid JSON reply with a code string was received."}] * 3


def test_rejected_code_survives_export_and_stays_out_of_powershell_summary(tmp_path, fast_recordings, capsys):
    rejected = "import os\n# retained for review"
    host, api = make_host(tmp_path)
    api.model_factory = lambda: Model([rejected] * 6)
    host.setup("0")
    assert not host.one(run.DEFAULT_COMPLAINT, "settle_total")
    case_id, = host.meta["results"]
    exported = json.loads((host.evidence / f"case-{case_id}.json").read_bytes())
    assert [row["code"] for row in exported["attempts"]] == [rejected] * 6
    assert all("code" not in row for row in exported["summary"]["attempts"])
    assert "retained for review" not in capsys.readouterr().out
    assert not api.machines and api.revocations == 1


def test_remaining_retry_reasons_use_plain_sentences():
    expected = {
        "not allowed: Raise": "Rejected before running: raise is not allowed. Do not validate. "
                              "Pass unusual values to original_read_rate, which rejects them.",
        "not allowed: attribute": "Rejected before running: the only method allowed is .get on a local name. "
                                  "Copy with dict(payload).",
        "not allowed: private or reserved local name": "Rejected before running: a local name starts with an underscore "
                                                      "or reuses a built-in name.",
        "not allowed: keyword": 'Rejected before running: keyword arguments are not allowed. Copy with dict(payload), '
                                'then assign copy["reference"].',
        "old_reply": "Ran, but old_reply stopped working.",
        "reject_invalid": "Ran, but an invalid reference was accepted.",
        "upgraded_library": "Ran, but the upgraded_library check failed.",
        "fingerprint": "Ran, but the fingerprint check failed.",
    }
    assert {check: case.attempt_result(check) for check in expected} == expected


def test_gate_error_saved_with_step_code_and_redacted_message(tmp_path, capsys):
    host, _ = make_host(tmp_path)
    with pytest.raises(GateError), host.step("setup.test_diagnostic"):
        raise GateError(f"verify failed with {ROOT_SECRET}")
    output = capsys.readouterr().out
    journal = (host.evidence / "steps.jsonl").read_text()
    assert all("setup.test_diagnostic" in text and "GateError" in text and "verify failed with [redacted]" in text
               and ROOT_SECRET not in text for text in (output, journal))
