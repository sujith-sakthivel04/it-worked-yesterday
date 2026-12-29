"""Drive the full live runner through a fake of the documented Fly API."""

import base64
from copy import deepcopy
from itertools import product
import json
from pathlib import PurePosixPath
from urllib.parse import parse_qs, urlsplit

import pytest

from core_logic import investigate
from gate1 import budget, run, sprites
from gate1.guest import digest, encode, simulated_response


class Clock:
    def __init__(self):
        self.seconds = 0

    def monotonic(self):
        return self.seconds

    def sleep(self, seconds):
        self.seconds += seconds


class FakeFly(sprites.Sprites):
    def __init__(self, clock):
        super().__init__("unused-test-value")
        self.clock = clock
        self.inventory = {}
        self.events = []
        self.box_files = {}
        self.restart_polls = 0
        self.restricted_queries = []
        self.spend_limits_set = []
        self.probe_policies_checked = []
        self.resource_reads = []
        self.counts = dict.fromkeys(("forks", "resets", "trials", "repairs", "checkpoints", "restores", "policy_changes"), 0)

    @staticmethod
    def stream(*events):
        return sprites.decode_events("fake stream", [encode(event) + b"\n" for event in events])

    @staticmethod
    def metadata(vm):
        return {key: vm[key] for key in ("name", "id", "backend", "config", "labels", "status", "spend_limit")}

    def vm(self, name, *, labels, config, seed=None, policy=None):
        disk = deepcopy(seed) if seed else {"files": {}, "marker": False, "reset_row": False,
                                           "package_present": False, "adapter": False}
        vm = {"name": name, "id": "id-" + name, "backend": "sprites_2", "labels": labels, "config": config,
              "status": "cold", "spend_limit": {}, "disk": disk, "seed": seed, "policy": policy or [],
              "restart_pending": 0, "starts": 0, "used": False, "synced": False, "checkpoints": {}}
        self.inventory[name] = vm
        return vm

    def request(self, method, path, data=None, *, timeout=180):
        self.clock.sleep(0.35)
        self.time_remaining()
        url = urlsplit(path)
        parts = url.path.strip("/").split("/")
        if parts == ["sprites"]:
            if method == "GET":
                return {"sprites": [self.metadata(vm) for vm in self.inventory.values()], "running_limit": 3}
            assert method == "POST" and data["start"] is False
            config = {**data["config"], "max_ram_gb": 2.0, "max_disk_gb": 20.0}
            return self.metadata(self.vm(data["name"], labels=data["labels"], config=config))

        name, suffix = parts[1], parts[2:]
        if name not in self.inventory:
            raise sprites.ApiError(method, "not_found", 404)
        vm = self.inventory[name]
        if method == "GET" and not suffix:
            if vm["restart_pending"]:
                self.restart_polls += 1
                vm["restart_pending"] -= 1
                if not vm["restart_pending"]:
                    vm["status"] = "running"
            return self.metadata(vm)
        assert not vm["restart_pending"], f"{suffix} sent before {name} finished restarting"

        if not suffix:
            if method == "DELETE":
                del self.inventory[name]
                return None
            assert method == "PUT" and data["spend_limit"]["amount_cents"] == 8
            vm["spend_limit"] = {"amount_cents": 8, "month_spend_cents": 0, "reached": False}
            self.spend_limits_set.append(name)
            return self.metadata(vm)
        if suffix == ["fs", "write"]:
            assert method == "PUT" and isinstance(data, bytes)
            vm["disk"]["files"][parse_qs(url.query)["path"][0]] = data
            return {"size": len(data)}
        if suffix == ["start"]:
            assert data == {"cold": True} and vm["status"] == "cold"
            if vm["seed"] is not None:
                if vm["starts"]:
                    self.counts["resets"] += 1
                    self.events.append(("reset", vm["seed"]["label"]))
                vm["disk"] = deepcopy(vm["seed"])
            vm["starts"] += 1
            vm["used"] = False
            vm["status"] = "running"
            return self.stream({"type": "sprite_status", "status": "starting"}, {"type": "vm", "status": "running"})
        if suffix == ["stop"]:
            assert vm["status"] == "running" and data == {"cold": True}
            vm["status"] = "cold"
            return self.stream({"type": "sprite_status", "status": "stopping"},
                               {"type": "sprite_stopped", "status": "stopped"})
        if suffix == ["policy", "network"]:
            if method == "GET":
                if vm["seed"]:
                    self.probe_policies_checked.append(name)
                return {"rules": vm["policy"]}
            assert vm["status"] == "running" and method in {"POST", "DELETE"}
            vm["policy"] = [] if method == "DELETE" else data["rules"]
            vm["status"] = "starting"
            vm["restart_pending"] = 2
            self.counts["policy_changes"] += 1
            return {"rules": vm["policy"]}
        if suffix == ["checkpoint"]:
            assert vm["synced"] and vm["disk"]["label"] == data["id"]
            self.counts["checkpoints"] += 1
            vm["checkpoints"][data["id"]] = deepcopy(vm["disk"])
            return self.stream({"type": "info"}, {"type": "complete"})
        if suffix == ["checkpoints"]:
            return [{"id": key} for key in vm["checkpoints"]]
        if suffix[0] == "checkpoints" and suffix[2:] == ["restore"]:
            assert suffix[1] in vm["checkpoints"]
            if suffix[1] == "g1-base":
                assert vm["disk"]["marker"] is True and vm["disk"]["reset_row"] is True
            self.counts["restores"] += 1
            self.events.append(("restore", suffix[1]))
            vm["disk"] = deepcopy(vm["checkpoints"][suffix[1]])
            return self.stream({"type": "info"}, {"type": "complete"})
        if suffix == ["fork"]:
            assert vm["policy"] == sprites.DENY_NETWORK["rules"] and data["ephemeral_disk"] is True
            self.counts["forks"] += 1
            self.events.append(("fork", data["id"]))
            probe = self.vm(data["new_sprite_name"], labels=vm["labels"],
                            config={**vm["config"], "ephemeral_disk": True},
                            seed=vm["checkpoints"][data["id"]], policy=vm["policy"])
            return self.stream({"type": "fork", "sprite": self.metadata(probe)})
        assert suffix == ["exec"] and vm["status"] == "running"
        output, status = self.execute(vm, data["argv"])
        return self.stream({"type": "exec_status", "status": "running"}, {
            "type": "exec", "exit_status": status, "stdout": base64.b64encode(output).decode("ascii"),
        })

    @staticmethod
    def state(vm):
        disk = vm["disk"]
        today = disk["today"]
        return {"label": disk["label"], "today": today, "pydantic": disk["pydantic"], "python": "3.12.5",
                "reader_sha256": digest(disk["files"][run.GUEST_DIR + "/reference_fix.py"]),
                "poster": run.POSTER_TEXT if today else None, "expense_cents": run.TODAY_EXPENSE if today else None,
                **{key: disk[key] for key in ("marker", "reset_row", "package_present", "adapter")}}

    @staticmethod
    def replay(vm, values, *, fixed=False):
        data = base64.b64decode(values["recording_b64"])
        assert digest(data) == values["expected_digest"]
        recording = json.loads(data)
        body = base64.b64decode(recording["body"])
        assert digest(body) == recording["body_sha256"]
        payload = json.loads(body)
        if "rate" not in payload:
            return {"result": "F", "signature": "rate:missing"}
        if type(payload["reference"]) is int and vm["disk"]["pydantic"] == run.VERSIONS[2] and not fixed:
            return {"result": "F", "signature": "reference:string_type"}
        return {"result": "P", "signature": None, "balances_cents": run.BALANCES,
                "replayed_body_sha256": recording["body_sha256"], "reference": str(payload["reference"])}

    def execute(self, vm, argv):
        disk = vm["disk"]
        if argv[0] in {"mkdir", "sh", "sync"}:
            if argv[0] == "sync":
                vm["synced"] = True
            return b"", 0
        if argv[1:3] == ["-c", run.REMOTE_FILE_SHA256]:
            return digest(disk["files"][argv[3]]).encode(), 0
        if argv[1:3] == ["-m", "pip"]:
            if argv[-1].startswith("pydantic=="):
                disk["pydantic"] = argv[-1].split("==")[1]
            else:
                assert argv[-1] == "idna==3.11"
                disk["package_present"] = True
            return b"", 0
        if argv[:3] == ["sprite-env", "connectors", "find"]:
            assert vm["seed"] and vm["policy"] == sprites.DENY_NETWORK["rules"]
            self.restricted_queries.append((vm["name"], argv[3]))
            return b'{"match":"restricted"}', 1

        script, action, args = PurePosixPath(argv[1]).name, argv[2], json.loads(argv[3])
        assert argv[1] in disk["files"] and script in {"guest.py", "connectors.py"}
        if action == "resources":
            self.resource_reads.append(vm["name"])
            result = {"effective_cpus": 2, "effective_memory_bytes": 2 * 1024 ** 3}
        elif action == "choose_test":
            result = {"test": {"type": "settle_total"}, "model_listed": True, "connector_name": "Fake Groq"}
        elif action == "box_upload":
            assert not vm["policy"]
            recording = simulated_response(args[0])
            recording["body_sha256"] = digest(base64.b64decode(recording["body"]))
            file_id = str(len(self.box_files) + 1)
            archive = encode(recording)
            self.box_files[file_id] = archive
            result = {"file_id": file_id, "local_file_cleared": True, "archive_sha256": digest(archive)}
        elif action == "box_download":
            assert not vm["policy"]
            result = {"archive_b64": base64.b64encode(self.box_files[args[0]]).decode()}
        elif action == "snapshot":
            vm["synced"] = False
            disk.update(label=args[0], today=args[1])
            result = self.state(vm)
        elif action == "state":
            result = self.state(vm)
        elif action == "dirty":
            disk.update(marker=True, reset_row=True)
            result = self.state(vm)
        else:
            assert vm["seed"] and vm["policy"] == sprites.DENY_NETWORK["rules"]
            assert not vm["used"] and not disk["marker"] and not disk["package_present"] and not disk["reset_row"]
            vm["used"] = True
            if action == "trial":
                self.counts["trials"] += 1
                result = self.replay(vm, {"recording_b64": args[0], "expected_digest": args[1]})
            else:
                assert action == "check_fix"
                self.counts["repairs"] += 1
                files, = args
                result = {"during": {**self.state(vm), "adapter": True}, "removed": self.state(vm),
                          "fixed": {key: self.replay(vm, value, fixed=True) for key, value in files.items()},
                          "failure_returned": self.replay(vm, files["number"]),
                          "invalid_rejected": 12, "invalid_total": 12, "accepted": {"0042": "0042", "0": "0"}}
        return encode(result), 0


def test_full_live_flow_matches_projected_work(tmp_path, monkeypatch):
    clock = Clock()
    api = FakeFly(clock)
    for module in (run, sprites):
        monkeypatch.setattr(module, "monotonic", clock.monotonic)
        monkeypatch.setattr(module, "sleep", clock.sleep)
    monkeypatch.setattr(run, "EVIDENCE", tmp_path)
    monkeypatch.setattr(run, "Sprites", lambda _token: api)
    monkeypatch.setenv("SPRITES_TOKEN", "unused-test-value")
    run_id = "fed000000001"
    monkeypatch.setattr("sys.argv", ["run", "live", "--model", "groq:openai/gpt-oss-20b", "--spend-limit-cents", "8",
                                    "--max-minutes", "42", "--run-id", run_id])

    assert run.main() == 0
    records = budget.journal(tmp_path / f"{run_id}.jsonl")
    projection = next(row for row in records if row["event"] == "run_projection")
    assert projection["fits"] and projection["planned_work"] == api.counts == {
        "forks": 17, "resets": 86, "trials": 100, "repairs": 2, "checkpoints": 6, "restores": 2, "policy_changes": 3,
    }
    assert api.events[:3] == [("fork", "g1-base"), ("reset", "g1-base"), ("restore", "g1-base")]
    assert api.restart_polls == 6
    assert len(api.probe_policies_checked) == 17 and len(api.spend_limits_set) == 18
    assert len(api.resource_reads) == 2
    assert api.resource_reads[0].startswith(run.PATIENT_PREFIX)
    assert len(api.restricted_queries) == 3 and {name for name, _ in api.restricted_queries} == {api.resource_reads[1]}
    assert api.inventory == {}

    groups = {}
    for row in records:
        if row["event"] == "observation" and row["context"] != "pilot":
            groups.setdefault((row["context"], row["checkpoint_id"]), []).append(row)
    assert len(groups) == 14 and all(len({row["sprite"] for row in rows}) == 1 for rows in groups.values())
    assert all(all(sum(row["response_checkpoint_id"] == source for row in rows) == 3
                   for source in {row["response_checkpoint_id"] for row in rows}) for rows in groups.values())
    assert all(row["result"] != "?" for rows in groups.values() for row in rows)
    assert any(row["event"] == "progress" and row["projected_finish_utc"] for row in records)
    assert records[-1]["passed"] is True and records[-1]["correct_cases"] == 4
    assert records[-1]["completed_work"] == {"forks": 17, "resets": 86, "trials": 100, "repairs": 2}


@pytest.mark.parametrize("reply_ids", [("a", "b", "c"), ("a", "a", "b"), ("a", "b", "b")])
def test_grouped_schedule_preserves_corrected_core_with_unknowns(reply_ids):
    for row_values in product("PF?", repeat=9):
        grid = [row_values[offset:offset + 3] for offset in range(0, 9, 3)]
        opened = []

        def measure(app, reply):
            if not opened or app != opened[-1]:
                assert app not in opened
                opened.append(app)
            return grid[app][reply]

        actual, _ = run.investigate_grouped(reply_ids, measure)
        assert actual == investigate(3, lambda app, reply: grid[app][reply], reply_ids)
