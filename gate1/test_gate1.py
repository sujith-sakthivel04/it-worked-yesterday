"""Offline regression tests for the Gate 1 harness and authorization checks."""

import base64
from contextlib import nullcontext
import io
import json
from email.message import Message
from pathlib import PurePosixPath
import subprocess
import sys
from time import monotonic
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from gate1 import budget, connectors, run
from gate1.guest import digest, encode
from gate1.sprites import ApiError, GateError, Sprites


MODEL = "openai/gpt-oss-20b"
GATEWAY = "http://sprite.internal/v1/gateway/custom_api/connection-id"
RUN_ID = "fea510000001"


@pytest.fixture
def evidence(monkeypatch, tmp_path):
    monkeypatch.setattr(run, "EVIDENCE", tmp_path)
    return run.Evidence(RUN_ID)


def live_runner(evidence, *, mode="live", minutes=41):
    args = SimpleNamespace(mode=mode, model=("groq", MODEL), box_folder="0", spend_limit_cents=3)
    started = monotonic()
    return run.LiveRun(SimpleNamespace(), evidence, args, started=started,
                       deadline=started + minutes * 60 - run.LIVE_CLEANUP_SECONDS, prior_spend=0)


def test_groq_discovers_real_name_and_joins_provider_relative_paths(monkeypatch):
    assert run.parse_model(f"groq:{MODEL}") == ("groq", MODEL)
    queries, calls = [], []

    def find(query):
        queries.append(query)
        if query == connectors.GROQ_API:
            return {"match": "none"}
        return {"match": "connected", "connector": {"name": "Trip Kitty Groq", "gateway_base_url": GATEWAY}}

    def open_request(request, **_):
        calls.append(request)
        document = {"data": [{"id": MODEL}]} if request.get_method() == "GET" else {
            "id": "chatcmpl-01", "model": MODEL,
            "choices": [{"message": {"content": '{"type":"settle_total"}'}}],
        }
        return nullcontext(SimpleNamespace(read=lambda _: json.dumps(document).encode()))

    monkeypatch.setattr(connectors, "find_connector", find)
    monkeypatch.setattr(connectors, "build_opener", lambda *_: SimpleNamespace(open=open_request))
    result = connectors.choose_test("groq", MODEL, run.COMPLAINT)
    assert queries == [connectors.GROQ_API, "api.groq.com"]
    assert [request.full_url for request in calls] == [GATEWAY + "/models", GATEWAY + "/chat/completions"]
    assert [request.get_method() for request in calls] == ["GET", "POST"]
    assert all(request.headers["User-agent"] == connectors.USER_AGENT for request in calls)
    assert all("Authorization" not in request.headers for request in calls)
    payload = json.loads(calls[-1].data)
    assert payload["model"] == MODEL and payload["max_completion_tokens"] == 2048
    assert payload["reasoning_effort"] == "low" and payload["include_reasoning"] is False
    assert result["connector_name"] == "Trip Kitty Groq" and result["model_listed"] is True
    assert result["test"] == {"type": "settle_total"} and result["model"] == MODEL


def test_missing_groq_model_blocks_completion(monkeypatch):
    monkeypatch.setattr(connectors, "groq_connector", lambda: ("Actual Groq", GATEWAY))
    responses = []

    def send(url, **kwargs):
        responses.append((url, kwargs))
        return b'{"data":[{"id":"openai/other"}]}'

    monkeypatch.setattr(connectors, "send", send)
    with pytest.raises(connectors.ConnectorError, match="configured_model_not_listed"):
        connectors.choose_test("groq", MODEL, run.COMPLAINT)
    assert responses == [(GATEWAY + "/models", {})]


def test_groq_rejects_duplicated_version_on_configured_base(monkeypatch):
    monkeypatch.setattr(connectors, "find_connector", lambda _: {
        "match": "connected", "connector": {"name": "Groq", "gateway_base_url": GATEWAY,
                                             "base_api_url": connectors.GROQ_API + "/v1"},
    })
    with pytest.raises(connectors.ConnectorError, match="groq_connector_base_mismatch"):
        connectors.groq_connector()


def test_connector_mode_attempts_one_check_each(evidence, monkeypatch):
    runner = live_runner(evidence, mode="connectors")
    visited = []
    assert runner.patient == "iwy-controller-" + RUN_ID

    def model():
        visited.append("model")
        raise GateError("model unavailable")

    monkeypatch.setattr(runner, "start_controller", lambda slots: visited.append(("start", slots)))
    monkeypatch.setattr(runner, "model", model)
    monkeypatch.setattr(runner, "recording", lambda snapshot: visited.append(("box", snapshot.id)))
    assert runner.connectors() == {"model_ok": False, "box_hash_ok": True}
    assert visited == [("start", 1), "model", ("box", "g1-base")]


def test_live_stops_at_model_failure(evidence, monkeypatch):
    runner = live_runner(evidence)
    visited = []
    monkeypatch.setattr(runner, "start_controller", lambda slots: visited.append(("start", slots)))

    def fail_model():
        visited.append("model")
        raise GateError("model unavailable")

    monkeypatch.setattr(runner, "model", fail_model)
    with pytest.raises(GateError, match="model unavailable"):
        runner.run()
    assert visited == [("start", 2), "model"]


def test_live_stops_on_corrupt_box_download(evidence, monkeypatch):
    runner = live_runner(evidence)
    calls = []

    def invoke(_name, action, *args, **options):
        calls.append(action)
        return {"file_id": "123", "archive_sha256": "0" * 64, "local_file_cleared": True} if action == "box_upload" else {
            "archive_b64": "e30=",
        }

    monkeypatch.setattr(runner, "call", invoke)
    with pytest.raises(GateError, match="archive hash mismatch"):
        runner.recording(run.SNAPSHOTS[0])
    assert calls == ["box_upload", "box_download"]
    assert runner.recordings == {}


def test_cumulative_estimate_prevents_new_run(evidence):
    evidence.record("spend_reserved", prior_estimated_microusd=0)
    evidence.record("spend_estimated", estimated_microusd=230_000)
    second = run.Evidence("fea510000002")
    with pytest.raises(GateError, match=r"exceeds \$0\.25 across Gate 1 runs"):
        budget.reserve(second, run.CONNECTORS_SECONDS, 1)
    assert not second.path.exists()


def test_interrupted_run_keeps_estimate_reserved_until_cleanup(evidence):
    assert budget.reserve(evidence, run.CONNECTORS_SECONDS, 1) == (0, budget.estimate(600, 1))
    name = run.PATIENT_PREFIX + RUN_ID
    evidence.record("intend_create", sprite=name)
    with pytest.raises(GateError, match="unsettled"):
        budget.previous_spend(evidence.path.parent)
    with pytest.raises(GateError, match="cleanup has not verified"):
        budget.settle(evidence)
    evidence.record("sprite_absent", sprite=name)
    evidence.record("cleanup", verified=True)
    total = budget.settle(evidence)
    assert budget.estimate(0, 1) <= total < budget.estimate(600, 1)
    assert budget.previous_spend(evidence.path.parent) == total


def test_settlement_keeps_higher_fly_spend_estimate(evidence):
    budget.reserve(evidence, run.CONNECTORS_SECONDS, 1)
    name = run.PATIENT_PREFIX + RUN_ID
    evidence.record("intend_create", sprite=name)
    evidence.record("fly_sprite_spend_estimate", sprite=name, estimated_cents=4)
    evidence.record("sprite_absent", sprite=name)
    evidence.record("cleanup", verified=True)
    assert budget.settle(evidence) == 40_000 + budget.MODEL_ALLOWANCE
    assert budget.previous_spend(evidence.path.parent) == 40_000 + budget.MODEL_ALLOWANCE


class Inventory:
    def __init__(self, sprites):
        self.sprites = sprites
        self.deleted = []

    def time_remaining(self):
        return 120

    def list(self):
        return set(self.sprites), 3

    def get(self, name):
        if name not in self.sprites:
            raise ApiError("get", "not_found", 404)
        return self.sprites[name]

    def delete(self, name):
        self.deleted.append(name)
        del self.sprites[name]


@pytest.mark.parametrize("refuse_write,wrong_hash,box_corrupt", [
    (False, False, False), (True, False, False), (False, True, False), (True, True, False), (False, False, True),
])
def test_connectors_command_cleans_up_and_settles_estimate(evidence, monkeypatch, tmp_path,
                                                          refuse_write, wrong_hash, box_corrupt):
    guest_disk = tmp_path / "guest_disk"
    body = b'{"reference":"1042"}'
    archive = encode({"body": base64.b64encode(body).decode(), "body_sha256": digest(body)})
    calls, arguments, writes, chunks = [], [], [], []

    def guest_path(path):
        assert PurePosixPath(path).parent == PurePosixPath(run.GUEST_DIR)
        return guest_disk / PurePosixPath(path).name

    class ConnectorInventory(Inventory):
        def create(self, name, owner):
            assert name == run.PATIENT_PREFIX + RUN_ID
            self.sprites[name] = {"name": name, "id": "sprite-controller", "backend": "sprites_2", "labels": [owner],
                                  "config": {"ephemeral_disk": False, "max_cpus": 2, "max_ram_gb": 2, "max_disk_gb": 20}}
            return self.sprites[name]

        def set_limit(self, _name, cents):
            return {"amount_cents": cents, "reached": False}

        def start(self, _name):
            pass

        def write_file(self, _name, path, data):
            writes.append(path)
            if refuse_write:
                raise ApiError("PUT fs/write", "unsupported_on_sprites_2", 409)
            guest_path(path).write_bytes(data)

        def exec(self, _name, argv, *, timeout=30):
            arguments.append(argv)
            if len(argv) > 128 or any(len(argument) > 4_000 for argument in argv):
                raise ApiError("POST exec", "invalid_argv", 400)
            if argv[0] == "mkdir":
                assert argv == ["mkdir", "-p", run.GUEST_DIR]
                guest_disk.mkdir()
                return b""
            assert argv[0] == "python3"
            if argv[1] == "-c":
                script = argv[2]
                if script == run.REMOTE_FILE_SHA256 and wrong_hash:
                    return b"0" * 64 + b"\n"
                if script == run.APPEND_UPLOAD_CHUNK:
                    chunks.append(argv[-1])
                path_count = 2 if script == run.FINISH_UPLOAD else 1
                mapped = [str(guest_path(path)) for path in argv[3:3 + path_count]]
                return subprocess.check_output([sys.executable, "-c", script, *mapped, *argv[3 + path_count:]],
                                               timeout=timeout)
            script = guest_path(argv[1])
            assert script.is_file()
            action = argv[2]
            calls.append((script.name, action))
            if action == "resources":
                result = {"effective_cpus": 2, "effective_memory_bytes": 2 * 1024 ** 3}
            elif action == "choose_test":
                result = {"test": {"type": "settle_total"}, "model_listed": True, "connector_name": "Trip Kitty Groq"}
            elif action == "box_upload":
                result = {"file_id": "123", "local_file_cleared": True, "archive_sha256": digest(archive)}
            else:
                assert action == "box_download"
                result = {"archive_b64": base64.b64encode(b"bad" if box_corrupt else archive).decode()}
            return encode(result)

    other = "unrelated-sprite"
    api = ConnectorInventory({other: {"name": other}})
    monkeypatch.setattr(run, "Sprites", lambda _token: api)
    monkeypatch.setenv("SPRITES_TOKEN", "unused-test-value")
    monkeypatch.setattr("sys.argv", ["run", "connectors", "--run-id", RUN_ID, "--model", f"groq:{MODEL}",
                                    "--spend-limit-cents", "3"])
    assert run.main() == (2 if box_corrupt or wrong_hash else 0)
    expected_files = ["guest.py"] if wrong_hash else ["guest.py", "connectors.py"]
    assert writes == [f"{run.GUEST_DIR}/{file}" for file in expected_files]
    assert sorted(path.name for path in guest_disk.iterdir()) == sorted(expected_files)
    for file in expected_files:
        assert (guest_disk / file).read_bytes() == (run.REPO / "gate1" / file).read_bytes()
    if refuse_write:
        assert len(chunks) > 1 and max(map(len, chunks)) == 2_000
    else:
        assert chunks == []
    assert api.deleted == [run.PATIENT_PREFIX + RUN_ID] and set(api.sprites) == {other}
    rows = budget.journal(evidence.path)
    exec_rows = [row for row in rows if row.get("operation") == "exec"]
    assert len(exec_rows) == len(arguments) and all(row["step"] for row in exec_rows)
    assert exec_rows[0]["step"] == "mkdir"
    hashes = [row for row in rows if row["event"] == "fixture_hash"]
    assert [(row["file"], row["verified"]) for row in hashes] == [(name, not wrong_hash) for name in expected_files]
    assert rows[-1]["event"] == "connectors_result" and rows[-1]["gate1_passed"] is False
    assert rows[-1]["cleanup_verified"] is True
    if wrong_hash:
        assert calls == [] and any("SHA-256 mismatch for guest.py" in row.get("error", "") for row in rows)
    else:
        assert calls == [("guest.py", "resources"), ("connectors.py", "choose_test"),
                         ("connectors.py", "box_upload"), ("connectors.py", "box_download")]
        assert rows[-1]["box_hash_ok"] is not box_corrupt
    assert budget.previous_spend(evidence.path.parent) > 0


def test_cleanup_checks_run_label_and_id_before_delete(evidence):
    controller = run.PATIENT_PREFIX + RUN_ID
    probe = run.PROBE_PREFIX + RUN_ID + "-001"
    unrelated = run.PATIENT_PREFIX + "unrelated"
    owner = "iwy-gate1-run-test"
    api = Inventory({
        controller: {"name": controller, "id": "sprite-1", "labels": [owner]},
        probe: {"name": probe, "id": "replacement", "labels": [owner]},
        unrelated: {"name": unrelated, "id": "sprite-3", "labels": [owner]},
    })
    evidence.record("run_owner", label=owner)
    evidence.record("intend_create", sprite=controller)
    evidence.record("intend_create", sprite=probe)
    evidence.record("owned_sprite", sprite=probe, sprite_id="sprite-2")
    assert run.cleanup(api, evidence) is False
    assert api.deleted == [controller]
    assert set(api.sprites) == {probe, unrelated}


def test_sprite_config_accepts_floats_at_the_caps():
    sizes = {"max_cpus": 2.0, "max_ram_gb": 2.0, "max_disk_gb": 20.0}
    sprite = {"backend": "sprites_2", "config": {"ephemeral_disk": True, **sizes}}
    assert run.checked_config(sprite, ephemeral=True) == sizes


@pytest.mark.parametrize("setting,value", [
    ("max_cpus", 3), ("max_cpus", 2.5), ("max_ram_gb", 3), ("max_ram_gb", 2.5),
    ("max_disk_gb", 20.5), ("max_ram_gb", True), ("max_ram_gb", None),
    ("max_ram_gb", float("nan")), ("max_ram_gb", float("inf")),
])
def test_reject_oversized_or_unverified_fork(setting, value):
    cfg = {"ephemeral_disk": True, "max_cpus": 2, "max_ram_gb": 2, "max_disk_gb": 20, setting: value}
    with pytest.raises(GateError) as error:
        run.checked_config({"backend": "sprites_2", "config": cfg}, ephemeral=True)
    assert f"{setting}={run.diagnostic_value(value)!r}" in str(error.value)


@pytest.mark.parametrize("refreshed_ram", [2.0, 2.5, None])
def test_create_reads_missing_size_once_and_records_only_config(evidence, capsys, refreshed_ram):
    runner = live_runner(evidence)
    created = {"name": runner.patient, "id": "controller-id", "labels": [runner.owner], "backend": "sprites_2",
               "config": {"ephemeral_disk": False, "max_cpus": 2.0, "max_disk_gb": 20.0},
               "unrelated": "response-marker-that-must-not-be-logged"}
    reads = []

    def get(name):
        reads.append(name)
        # The original response must already be journaled when GET begins.
        assert any(row["event"] == "sprite_config_reading" and row["source"] == "create"
                   for row in budget.journal(evidence.path))
        refreshed = dict(created["config"])
        if refreshed_ram is not None:
            refreshed["max_ram_gb"] = refreshed_ram
        return {**created, "config": refreshed}

    runner.api = SimpleNamespace(get=get)
    if refreshed_ram == 2.0:
        assert runner.validate_sprite(runner.patient, created, ephemeral=False, source="create") == "controller-id"
    else:
        with pytest.raises(GateError) as error:
            runner.validate_sprite(runner.patient, created, ephemeral=False, source="create")
        assert f"max_ram_gb={refreshed_ram!r}" in str(error.value)
        [printed] = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert {key: printed[key] for key in ("backend", "ephemeral_disk", "max_cpus", "max_ram_gb", "max_disk_gb")} == {
            "backend": "sprites_2", "ephemeral_disk": False, "max_cpus": 2.0,
            "max_ram_gb": refreshed_ram, "max_disk_gb": 20.0,
        }
    assert reads == [runner.patient]
    rows = [row for row in budget.journal(evidence.path) if row["event"] == "sprite_config_reading"]
    assert [row["source"] for row in rows] == ["create", "get"]
    assert [row["max_ram_gb"] for row in rows] == [None, refreshed_ram]
    assert created["unrelated"] not in evidence.path.read_text(encoding="utf-8")


def test_guest_limits_are_independent_of_config():
    run.check_guest_resources({"effective_cpus": 2, "effective_memory_bytes": 2 * 1024 ** 3})
    with pytest.raises(GateError, match="Guest reading exceeds"):
        run.check_guest_resources({"effective_cpus": 1, "effective_memory_bytes": 2 * 1024 ** 3 + 1})


def test_guest_host_reading_is_recorded_and_warns_after_verified_config(evidence, monkeypatch, capsys):
    runner = live_runner(evidence)
    host = {"effective_cpus": 32, "effective_memory_bytes": 2 * 1024 ** 3}
    monkeypatch.setattr(run, "guest_script", lambda *args, **kwargs: host)
    runner.verify_resources(runner.patient, config_verified=True)
    reading, warning = budget.journal(evidence.path)
    assert reading["event"] == "sprite_resources" and reading["effective_cpus"] == 32
    assert warning["event"] == "sprite_resources_warning"
    assert json.loads(capsys.readouterr().out)["effective_cpus"] == 32


def test_pilot_stops_when_measured_reset_will_not_fit(evidence, monkeypatch):
    runner = live_runner(evidence)
    visited = []
    monkeypatch.setattr(runner, "open_probe", lambda _: visited.append("open"))
    monkeypatch.setattr(runner, "verify_reset", lambda _: 60)
    monkeypatch.setattr(runner, "call", lambda *_: {"marker": True, "reset_row": True})
    monkeypatch.setattr(runner, "restore_checkpoint", lambda _: {"marker": False, "reset_row": False})
    monkeypatch.setattr(runner, "observation", lambda *_: ("P", None))
    monkeypatch.setattr(runner, "close_probe", lambda: visited.append("delete"))
    for operation in ("checkpoint", "checkpoint_sync", "snapshot", "box_upload", "box_download", "policy_change"):
        evidence.record("operation", operation=operation, seconds=1, ok=True)
    with pytest.raises(GateError, match="projected to exceed"):
        runner.pilot(run.SNAPSHOTS[0])
    projection = budget.journal(evidence.path)[-1]
    assert projection["measured_reset_seconds"] == 60 and projection["fits"] is False
    assert visited == ["open", "delete"]


@pytest.mark.parametrize("output,message", [
    (b"restricted", "invalid JSON"), (b'{"match":"connected"}', "not isolated"),
])
def test_probe_rejects_unusable_isolation_evidence(evidence, monkeypatch, output, message):
    runner = live_runner(evidence)
    monkeypatch.setattr(runner, "exec", lambda *_args, **_kwargs: output)
    with pytest.raises(GateError, match=message):
        runner.verify_connector_isolation("probe")


def test_connectors_wall_clock_limit(monkeypatch):
    cmd = ["run", "connectors", "--model", f"groq:{MODEL}", "--spend-limit-cents", "3"]
    monkeypatch.setattr("sys.argv", cmd)
    assert run.arguments().max_minutes == 10
    monkeypatch.setattr("sys.argv", cmd + ["--max-minutes", "11"])
    with pytest.raises(SystemExit) as error:
        run.arguments()
    assert error.value.code == 2


@pytest.mark.parametrize("prior,minutes", [(22_901, 44), (34_500, 42), (35_901, 41)])
def test_longest_live_duration_fits_cumulative_estimate(prior, minutes):
    assert budget.max_live_minutes(prior) == minutes
    assert prior + budget.estimate(minutes * 60, 2) <= budget.APPROVED_TOTAL
    assert prior + budget.estimate((minutes + 1) * 60, 2) > budget.APPROVED_TOTAL


def test_live_default_uses_settled_estimate_before_start(evidence, monkeypatch):
    prior = run.Evidence("cfe510000001")
    prior.record("spend_reserved", prior_estimated_microusd=0)
    prior.record("spend_estimated", estimated_microusd=35_901)
    cmd = ["run", "live", "--model", f"groq:{MODEL}", "--spend-limit-cents", "8"]
    monkeypatch.setattr("sys.argv", cmd + ["--run-id", RUN_ID])
    monkeypatch.setenv("SPRITES_TOKEN", "unused-test-value")
    monkeypatch.setattr(run, "Sprites", lambda _token: Inventory({}))
    seen = []
    monkeypatch.setattr(run.LiveRun, "run", lambda self: seen.append(self.args.max_minutes) or {})
    assert run.main() == 2
    assert seen == [41]
    reserve = next(row for row in budget.journal(evidence.path) if row["event"] == "spend_reserved")
    assert reserve["estimated_microusd"] == budget.estimate(41 * 60, 2)


def test_write_file_sends_bytes_and_an_absolute_path(monkeypatch):
    client = Sprites("unused-test-value")
    path = "/home/sprite/file with spaces.py"
    payload = b"\x00\xff\n"

    def open_request(request, **_):
        url = urlsplit(request.full_url)
        assert request.method == "PUT" and url.path == "/v1/sprites/controller/fs/write"
        assert parse_qs(url.query) == {"path": [path]}
        assert request.get_header("Content-type") == "application/octet-stream"
        assert request.data == payload
        response = io.BytesIO(encode({"path": path, "size": len(payload)}))
        response.status = 200
        response.headers = Message()
        response.headers["Content-Type"] = "application/json"
        return response

    monkeypatch.setattr(client.opener, "open", open_request)
    assert client.write_file("controller", path, payload)["size"] == len(payload)


@pytest.mark.parametrize("argv,diagnostic", [
    (["x"] * 128 + ["private-sample"], "position 129 and has 14 characters"),
    (["python3", "private-sample" + "x" * 3_987], "argument 2 has 4001 characters"),
])
def test_exec_rejects_limit_before_request_and_omits_content(monkeypatch, argv, diagnostic):
    client = Sprites("unused-test-value")
    monkeypatch.setattr(client, "request", lambda *args, **kwargs: pytest.fail("exec reached HTTP"))
    with pytest.raises(GateError) as error:
        client.exec("controller", argv)
    assert diagnostic in str(error.value)
    assert "private-sample" not in str(error.value)


def test_exec_failure_identifies_the_step(evidence, monkeypatch):
    runner = live_runner(evidence)

    def refuse_exec(*args, **kwargs):
        raise ApiError("POST exec", "invalid_argv", 400)

    monkeypatch.setattr(runner.api, "exec", refuse_exec, raising=False)
    with pytest.raises(GateError, match="mkdir: POST exec: invalid_argv"):
        runner.exec(runner.patient, ["mkdir", "-p", run.GUEST_DIR], step="mkdir")
    [attempt] = budget.journal(evidence.path)
    assert attempt["step"] == "mkdir" and attempt["code"] == "invalid_argv" and not attempt["ok"]


def test_elapsed_platform_deadline_refuses_http_request():
    client = Sprites("unused-test-value")
    client.deadline = monotonic() - 1
    with pytest.raises(GateError, match="time limit reached"):
        client.get("unused")
