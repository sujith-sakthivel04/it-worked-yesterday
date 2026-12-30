"""Offline operator checks for Gate 2 retirement and versioned Fly settings."""

import json
from pathlib import Path

import pytest

from gate1.sprites import GateError
from gate2.fixtures import PROOFS, digest, encode
from gate2.lab import CONTROLLER, PATIENT
from gate3 import live, run
from gate3.recorded import chunk


class Platform:
    def __init__(self):
        self.deadline = None
        self.owner = "iwy-gate2-afafafafafaf"
        self.sprites = {name: {"labels": [self.owner], "status": "cold", "url_settings": {"auth": "sprite"},
                               "url": "https://controller-demo.sprites.app"} for name in (CONTROLLER, PATIENT)}
        self.removed = []
        self.puts = []

    def list(self):
        return set(self.sprites), 3

    def get(self, name):
        return self.sprites[name]

    def delete(self, name):
        del self.sprites[name]
        self.removed.append(name)

    @staticmethod
    def path(name):
        return "/sprites/" + name

    def request(self, method, path, data):
        assert method == "PUT" and path == self.path(CONTROLLER)
        self.puts.append(data)
        self.sprites[CONTROLLER].update(data)


def old_case(case_id):
    return {"case_id": case_id, "state": "CLOSED", "verdict": {"verdict": "both_together", "cells": list("PPPF"),
            "became_fragile": [2, 2], "failure_began": [5, 5]}, "proofs": dict.fromkeys(PROOFS, True),
            "box_case_id": "private-link-id", "closed_metrics": {"forks": 6},
            "attempts": [], "measurements": [], "checkpoints": [], "pairs": {}, "seconds": 106}


def test_retirement_requires_three_checked_copies_before_deleting(tmp_path, monkeypatch):
    archive = tmp_path / "gate2"
    archive.mkdir()
    monkeypatch.setattr(run, "GATE2_EVIDENCE", archive)
    platform = Platform()
    (archive / "setup.json").write_bytes(encode({"streak": 3, "owner": platform.owner}))
    host = run.Deployment("fixture-token", api_factory=lambda _: platform, evidence=tmp_path / "gate3")
    seen = []

    def retrieve(case_id):
        seen.append(case_id)
        assert not platform.removed
        return encode(old_case(case_id))

    def broken_copy(case_id):
        if case_id == run.GATE2_CASES[1]:
            raise GateError("Case export hash did not match.")
        return retrieve(case_id)

    monkeypatch.setattr(host, "copy_gate2_case", broken_copy)
    with pytest.raises(GateError, match="hash"):
        host.gate2_archive()
    assert not platform.removed and not list(archive.glob("case-*.json"))
    seen.clear()
    monkeypatch.setattr(host, "copy_gate2_case", retrieve)
    recorded = host.gate2_archive()
    assert tuple(seen) == run.GATE2_CASES and set(platform.removed) == {CONTROLLER, PATIENT}
    assert len(list(archive.glob("case-*.json"))) == 3
    assert recorded["fixed_cells"] == ["P", "P"] and "private-link-id" not in str(recorded)
    assert host.gate2_archive() == recorded


def test_urls_use_separate_fly_auth_updates(tmp_path):
    platform = Platform()
    host = run.Deployment("fixture-token", api_factory=lambda _: platform, evidence=tmp_path / "gate3")
    host.meta["owner"] = platform.owner
    assert host.set_url("public") == "https://controller-demo.sprites.app"
    host.set_url("sprite")
    assert platform.puts == [{"url_settings": {"auth": "public"}}, {"url_settings": {"auth": "sprite"}}]


def test_export_checks_hash_of_all_chunks():
    blob = encode({"case": "A" * 34_000})
    assert run.fetch_chunks(lambda offset: chunk(blob, offset), check_hash=None) == blob

    def corrupt(offset):
        return {**chunk(blob, offset), "sha256": digest(b"different")}

    with pytest.raises(GateError, match="hash"):
        run.fetch_chunks(corrupt, check_hash=None)
    assert json.loads(run.fetch_chunks(lambda offset: chunk(blob, offset), check_hash=lambda: digest(blob)))["case"]


def test_detached_worker_keeps_inherited_lock_and_never_needs_public_exec(tmp_path):
    from contextlib import contextmanager
    from gate2.controller import WorkerBusy

    class Queue:
        def pending(self):
            return True

    children = []

    @contextmanager
    def lock(_root):
        if children:
            raise WorkerBusy
        yield 12

    def spawn(argv, **fields):
        children.append((argv, fields))

    for _ in range(2):
        live.launch(Queue(), tmp_path, claim=lock, spawn=spawn)
    (argv, fields), = children
    assert argv[-4:] == ["-m", "gate3.live", "worker", "12"]
    assert fields["pass_fds"] == (12,) and fields["start_new_session"] and fields["cwd"] == Path(tmp_path)


def test_local_page_shows_the_same_recordings_as_the_live_one(tmp_path):
    from gate3.local import local_recording

    for name in ("recorded-tuesday.json", "recorded-monday.json", "recorded.json"):
        (tmp_path / name).write_text(json.dumps({"id": name}), encoding="utf-8")
    assert local_recording(tmp_path) == {"cases": [{"id": "recorded-monday.json"}, {"id": "recorded-tuesday.json"}]}
