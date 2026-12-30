"""Deploy exactly the manifest into an isolated directory and verify startup."""

import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from shutil import copyfile
from time import monotonic, sleep, time
from urllib.request import ProxyHandler, build_opener

import pytest

from gate1 import connectors
from gate1.sprites import GateError
from gate3 import live, run
from gate3.queue import CASE_ESTIMATE, GATE_CAP
from gate3.test_run import Platform


def copy_manifest(path, manifest):
    for relative in manifest:
        destination = path / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        copyfile(run.REPO / relative, destination)
    assert sorted(file.relative_to(path).as_posix() for file in path.rglob("*") if file.is_file()) == sorted(manifest)


def isolated(path, statement, *args, **options):
    bootstrap = """import pathlib, sys
root = pathlib.Path.cwd()
repo = pathlib.Path(sys.argv[1])
assert all(not pathlib.Path(p).resolve().is_relative_to(repo) or
           pathlib.Path(p).resolve().is_relative_to(pathlib.Path(sys.prefix)) for p in sys.path if p)
sys.path.insert(0, str(root))
"""
    env = {k: v for k, v in os.environ.items() if k not in ("SPRITES_TOKEN", "PYTHONPATH")}
    return subprocess.Popen([sys.executable, "-I", "-B", "-c", bootstrap + statement, str(run.REPO), *args],
                            cwd=path, env=env, **options)


def test_exact_service_manifest_starts_the_real_private_server(tmp_path):
    copy_manifest(tmp_path, run.SERVICE_SOURCE)
    private = tmp_path / ".private"
    private.mkdir()
    token = private / "case.secret"
    token.write_text("offline-fixture-token", encoding="utf-8")
    token.chmod(0o600)
    (tmp_path / "gate3-day.json").write_text(json.dumps({"owner": "offline", "case_budget": CASE_ESTIMATE,
        "baseline": {}, "folder": "0", "public_origin": "https://offline-123.sprites.app",
        "token_expires": time() + 600}), encoding="utf-8")
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    # Windows chmod represents user write access but cannot represent POSIX owner-only mode.
    statement = """import os
if os.name == 'nt':
    from types import SimpleNamespace
    import gate2.controller
    gate2.controller.stat = SimpleNamespace(S_IMODE=lambda mode: 0o600)
from gate3.startup import serve
raise SystemExit(serve(root, host='127.0.0.1', port=int(sys.argv[2])))
"""
    with isolated(tmp_path, statement, str(port), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
        opener = build_opener(ProxyHandler({}))
        base = f"http://127.0.0.1:{port}"
        try:
            until = monotonic() + 15
            while True:
                try:
                    with opener.open(base + "/api/health", timeout=2) as response:
                        assert json.load(response)["ready"] is True
                    break
                except OSError:
                    assert server.poll() is None and monotonic() < until, "Staged server did not start."
                    sleep(.15)
            with opener.open(base, timeout=2) as page:
                assert b"It Worked Yesterday" in page.read()
            with opener.open(base + "/app.js", timeout=2) as script:
                assert script.headers["Content-Security-Policy"]
            for name in ("day.js", "title.woff2", "text.woff2", "api/measured"):
                with opener.open(base + "/" + name, timeout=2) as part:
                    assert part.read()
            assert json.loads((private / "http-startup.json").read_text())["error"] is None
        finally:
            server.terminate()
            server.wait(timeout=5)


def test_exact_patient_manifest_imports_the_trial_module(tmp_path):
    copy_manifest(tmp_path, run.PATIENT_SOURCE)
    with isolated(tmp_path, """import gate3.trial
assert pathlib.Path(gate3.trial.__file__).is_relative_to(root)
assert callable(gate3.trial.checkpoint)
""", stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        out, err = process.communicate(timeout=15)
        assert process.returncode == 0, (out, err)


def test_retry_after_teardown_preserves_spend_and_refuses_before_creation(tmp_path, monkeypatch):
    platform = Platform()
    platform.sprites.clear()
    deployment = run.Deployment("fixture-token", api_factory=lambda _: platform, evidence=tmp_path)
    attempts = []

    def fail_create(*_args):
        attempts.append(deployment.meta["case_budget"])
        deployment.meta["sprites"].append(run.CONTROLLER)
        raise GateError("fixture stopped setup")

    monkeypatch.setattr(deployment, "prepare_sprite", fail_create)
    with pytest.raises(GateError, match="fixture stopped"):
        deployment.setup("0", 6)
    first = deployment.ledger.total()
    assert deployment.meta["finished"] and first > 0
    with pytest.raises(GateError, match="fixture stopped"):
        deployment.setup("0", 6)
    assert attempts[1] == attempts[0] - first and deployment.ledger.total() > first
    now = time()
    with deployment.ledger.connection() as db:
        db.execute("INSERT INTO reservations VALUES(?,?,?,?,?,?)", ("prior", "deployment", now, now, GATE_CAP, GATE_CAP))
    with pytest.raises(GateError, match="Less than one case"):
        deployment.setup("0", 6)
    assert len(attempts) == 2


def test_live_deployment_settlement_is_idempotent_and_reserves_only_spend(tmp_path, monkeypatch):
    deployment = run.Deployment("fixture-token", api_factory=lambda _: Platform(), evidence=tmp_path)
    deployment.meta = {"namespace": "one", "ready": True, "service_attempted": True,
                       "case_budget": 4 * CASE_ESTIMATE, "idle_allowance": 100_000,
                       "access_started": time(), "ttl_hours": 6}
    calls = []

    def seal(action):
        calls.append(action)
        return CASE_ESTIMATE

    monkeypatch.setattr(deployment, "gate3", seal)
    deployment.settle_deployment()
    deployment.settle_deployment()
    assert calls == ["seal"] and deployment.ledger.total() == 100_000 + CASE_ESTIMATE


def test_startup_preflight_and_private_error_before_failed_teardown(tmp_path, monkeypatch):
    platform = Platform()
    platform.sprites.clear()
    deployment = run.Deployment("fixture-token", api_factory=lambda _: platform, evidence=tmp_path)
    order = []

    def prepare(name, *_args):
        deployment.meta["sprites"].append(name)
        platform.sprites[name] = {"labels": [deployment.meta["owner"]], "status": "cold",
                                  "url": "https://offline-123.sprites.app", "url_settings": {"auth": "sprite"}}

    def submit(method, path, data=None, **_args):
        if path.endswith("/services/http"):
            order.append("put service")
        elif "logs?follow" in path:
            return [{"data": 'IWY_HTTP_STARTUP {"uid":1001,"error":"PermissionError","token":"fixture-token"}'}]

    def gate3(action, *_args, **_kwargs):
        if action == "baseline":
            return {"id": "offline", "sha256": "0" * 64}
        order.append(action)
        return True

    monkeypatch.setattr(platform, "request", submit)
    monkeypatch.setattr(platform, "exec", lambda *_a, **_k: b'{"uid":1000,"error":null}', raising=False)
    monkeypatch.setattr(platform, "stop", lambda *_args: None, raising=False)
    monkeypatch.setattr(platform, "wait_running", lambda *_args: None, raising=False)
    monkeypatch.setattr(run, "verify_isolated", lambda *_args: None)
    monkeypatch.setattr(run, "prepare_private", lambda *_args: None)
    monkeypatch.setattr(run, "save_child", lambda *_args: None)
    monkeypatch.setattr(deployment, "upload", lambda *_args: None)
    monkeypatch.setattr(deployment, "prepare_days", lambda: None)
    monkeypatch.setattr(deployment, "prepare_sprite", prepare)
    monkeypatch.setattr(deployment, "check_lifetime", lambda *_args: None)
    monkeypatch.setattr(deployment, "gate3", gate3)

    def not_ready():
        raise GateError("not ready")

    def teardown():
        (log,) = tmp_path.glob("http-startup-*.json")
        assert json.loads(log.read_bytes()) == {"uid": 1001, "error": "PermissionError"}
        order.append("teardown")

    monkeypatch.setattr(deployment, "wait_ready", not_ready)
    monkeypatch.setattr(deployment, "teardown", teardown)
    with pytest.raises(GateError, match="not ready"):
        deployment.setup("0", 6)
    assert order == ["preflight", "put service", "teardown"]


def test_probe_name_collision_has_distinct_names_and_cleanup(tmp_path, monkeypatch):
    platform = Platform()
    monkeypatch.setattr(live, "Sprites", lambda *_args: platform)
    short = "0123456789ab"
    first = live.DayLab("fixture", tmp_path, platform.owner, short + "1" * 28, "monday", 0)
    second = live.DayLab("fixture", tmp_path, platform.owner, short + "2" * 28, "monday", 0)
    one = first.store.allocate_probe(first.case_id, first.prefix)
    two = second.store.allocate_probe(second.case_id, second.prefix)
    assert first.prefix != second.prefix and short in one and short in two and max(len(one), len(two)) < 42
    platform.sprites.update({name: {"name": name, "labels": [platform.owner]} for name in (one, two)})
    with pytest.raises(GateError, match="unowned"):
        first.delete(two)
    first.cleanup()
    assert one not in platform.sprites and two in platform.sprites
    second.cleanup()
    assert two not in platform.sprites


@pytest.mark.parametrize("bad, reason", [("timeout", "connector_lookup_timed_out"), (b"", "connector_discovery_failed")])
def test_connector_lookup_retries_then_reports_a_safe_reason(monkeypatch, bad, reason):
    calls = []
    good = subprocess.CompletedProcess([], 0, b'{"match":"connected"}')
    answers = []

    def lookup(command, **options):
        calls.append(command)
        answer = answers.pop(0)
        if answer == "timeout":
            raise subprocess.TimeoutExpired(command, options["timeout"])
        return answer if answer is good else subprocess.CompletedProcess([], 1, answer)

    monkeypatch.setattr(connectors.subprocess, "run", lookup)
    monkeypatch.setattr(connectors, "sleep", lambda _: None)
    answers[:] = [bad, good]
    assert connectors.find_connector("box") == {"match": "connected"} and len(calls) == 2
    answers[:] = [bad] * 3
    with pytest.raises(connectors.ConnectorError, match=reason):
        connectors.find_connector("box")
    assert len(calls) == 5


def test_box_baseline_retries_once_and_the_operator_sees_the_reason(tmp_path, monkeypatch, capsys):
    files, uploads = {}, []

    class Box:
        def __init__(self, folder):
            assert folder == "0"

        def upload(self, name, blob):
            uploads.append(name)
            if len(uploads) in failing:
                raise connectors.ConnectorError("connector_http_503")
            files["7"] = blob
            return "7"

        def download(self, file_id):
            return files[file_id]

    monkeypatch.setattr(live, "Box", Box)
    monkeypatch.setattr(live, "sleep", lambda _: None)
    monkeypatch.setattr(sys, "argv", ["-c", "baseline", "0", "a" * 12])
    failing = {1}
    assert live.main() == 0 and set(json.loads(capsys.readouterr().out)) == {"id", "sha256"}
    assert len(uploads) == 2 and len(set(uploads)) == 1
    failing = {3, 4}
    assert live.main() == 0
    platform = Platform()
    reply = capsys.readouterr().out.encode()
    monkeypatch.setattr(platform, "exec", lambda *_a, **_k: reply, raising=False)
    deployment = run.Deployment("fixture-token", api_factory=lambda _: platform, evidence=tmp_path)
    with pytest.raises(GateError, match="connector_http_503"):
        deployment.gate3("baseline", "0", "a" * 12)


def test_box_is_checked_before_the_patient_is_created(tmp_path, monkeypatch):
    platform = Platform()
    platform.sprites.clear()
    deployment = run.Deployment("fixture-token", api_factory=lambda _: platform, evidence=tmp_path)
    created = []

    def gate3(action, *_args, **_kwargs):
        assert action == "baseline"
        raise GateError("box unavailable")

    monkeypatch.setattr(platform, "exec", lambda *_a, **_k: b"", raising=False)
    monkeypatch.setattr(deployment, "prepare_sprite", lambda name, *_args: created.append(name))
    monkeypatch.setattr(deployment, "gate3", gate3)
    with pytest.raises(GateError, match="box unavailable"):
        deployment.setup("0", 6)
    assert created == [run.CONTROLLER]
