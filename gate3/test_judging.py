"""Judging limits, non-waking status, and an unavailable probe."""

import json
from time import time

import pytest

from gate1.sprites import ApiError, GateError
from gate3 import live, run
from gate3.judging import PROBES_PER_CASE, cap_micros, idle_allowance
from gate3.queue import CASE_ESTIMATE, Queue, QueueError
from gate3.test_run import Platform
from gate3.test_web import enqueue, site, worker


def test_total_budget_survives_midnight_and_a_second_visitor_queues(tmp_path):
    clock = [86399.]
    path = tmp_path / "queue.sqlite"
    queue = Queue(path, daily=2, budget=5 * CASE_ESTIMATE, clock=lambda: clock[0])
    first, _ = enqueue(queue, "visitor one")
    assert queue.claim()[0]["id"] == first
    second, _ = enqueue(queue, "visitor two")
    assert queue.public(second, 0)["queue_place"] == 1
    assert queue.health()["cases_left_today"] == 0
    with pytest.raises(QueueError, match="budget"):
        enqueue(queue, "visitor three")
    queue.finish(first, "CLOSED", {"message": "Finished."})
    assert queue.claim()[0]["id"] == second
    queue.finish(second, "CLOSED", {"message": "Finished."})
    clock[0] += 1
    reopened = Queue(path, daily=2, budget=5 * CASE_ESTIMATE, clock=lambda: clock[0])
    assert reopened.health()["cases_left_today"] == 2
    for index in range(3):
        if index == 2:
            clock[0] += 86400
        job, _ = enqueue(reopened)
        reopened.claim()
        reopened.finish(job, "CLOSED", {"message": "Finished."})
    clock[0] += 86400
    assert reopened.health()["estimated_case_spend_micros"] == 5 * CASE_ESTIMATE
    assert reopened.health()["cases_left_total"] == 0
    with pytest.raises(QueueError, match="budget"):
        enqueue(reopened)


def test_judging_budget_can_cover_240_hours_and_rejects_over_five(tmp_path):
    assert idle_allowance(240) == 240 * idle_allowance(1)
    assert cap_micros("5.00") == 5_000_000
    with pytest.raises(ValueError):
        cap_micros("5.01")
    platform = Platform()
    platform.sprites.clear()
    deployment = run.Deployment("unused", api_factory=lambda _: platform, evidence=tmp_path)
    with pytest.raises(GateError, match="Less than one case"):
        deployment.setup("0", 240)
    assert not deployment.meta and deployment.ledger.total() == 0


@pytest.mark.parametrize("accepted", [False, True])
def test_lifetime_is_checked_after_box_and_before_patient_and_final_quota_uses_cap(tmp_path, monkeypatch, accepted):
    platform = Platform()
    platform.sprites.clear()
    deployment = run.Deployment("unused", api_factory=lambda _: platform, evidence=tmp_path)
    order = []

    def prepare(name, *_):
        order.append(name)

    def connector(action, *_args, **kwargs):
        assert action == "baseline"
        order.append("box")
        return {"id": "42", "sha256": "0" * 64}

    def request(method, path, data=None, **kwargs):
        if method == "POST" and path == "/tokens":
            order.append("lifetime")
            assert data["ttl"] == 240 * 3600 and data["sprites"] == {"*": ["read"]}
            if not accepted:
                raise ApiError("mint", "ttl_refused", 400)
            return {"id": "temporary-grant"}
        if method == "DELETE" and path == "/tokens/temporary-grant":
            order.append("revoke")

    def final_token(_api, _controller, _meta, _save, policy):
        order.append("worker-limit")
        assert policy["ttl"] == 240 * 3600
        assert policy["max_sprites"] == deployment.meta["case_budget"] // CASE_ESTIMATE * PROBES_PER_CASE > PROBES_PER_CASE
        raise GateError("End the offline fixture.")

    monkeypatch.setattr(platform, "exec", lambda *_a, **_k: b"", raising=False)
    monkeypatch.setattr(platform, "stop", lambda *_a, **_k: None, raising=False)
    monkeypatch.setattr(platform, "wait_running", lambda *_a, **_k: None, raising=False)
    monkeypatch.setattr(platform, "request", request)
    monkeypatch.setattr(deployment, "prepare_sprite", prepare)
    monkeypatch.setattr(deployment, "prepare_days", lambda: None)
    monkeypatch.setattr(deployment, "gate3", connector)
    monkeypatch.setattr(run, "verify_isolated", lambda *_: None)
    monkeypatch.setattr(run, "prepare_private", lambda *_: None)
    monkeypatch.setattr(run, "save_child", final_token)
    with pytest.raises(GateError, match="End the offline fixture" if accepted else "refused the 240-hour child lifetime"):
        deployment.setup("0", 240, cap=cap_micros("5"), cases_per_day=1)
    assert order == [run.CONTROLLER, "box", "lifetime"] + (["revoke", run.PATIENT, "worker-limit"] if accepted else [])
    assert deployment.meta["finished"]


def test_status_caches_counts_and_never_execs_if_controller_is_asleep(tmp_path, monkeypatch):
    platform = Platform()
    host = run.Deployment("unused", api_factory=lambda _: platform, evidence=tmp_path)
    host.meta.update(owner=platform.owner, case_budget=5 * CASE_ESTIMATE, token_expires=time() + 600)
    calls = []

    def usage(action):
        calls.append(action)
        return {"cases_left_today": 2, "cases_left_total": 4, "estimated_case_spend_micros": CASE_ESTIMATE}

    monkeypatch.setattr(host, "gate3", usage)
    platform.sprites[run.CONTROLLER]["status"] = "running"
    awake = host.status()
    assert awake["access_ends_utc"].endswith("Z") and awake["cases_left_today"] == 2
    disk_host = run.Deployment("unused", api_factory=lambda _: platform, evidence=tmp_path)
    monkeypatch.setattr(disk_host, "gate3", usage)
    platform.sprites[run.CONTROLLER]["status"] = "suspended"
    asleep = disk_host.status()
    assert calls == ["usage"] and asleep["using_saved_values"] and "asleep" in asleep["message"]
    for key in ("cases_left_today", "cases_left_total", "estimated_spend_usd", "as_of_utc"):
        assert asleep[key] == awake[key]


@pytest.mark.parametrize("error", [ApiError("fork", "insufficient_credit", 402), ApiError("fork", "plan_limit", 403)])
def test_credit_or_plan_denial_ends_case_without_inventing_evidence(tmp_path, monkeypatch, error):
    platform = Platform()
    queue = Queue(tmp_path / "queue.sqlite")
    job, _ = enqueue(queue)
    runtime, _, _, _ = worker(tmp_path, queue)

    def refused(*args):
        raise error

    def missing(name):
        raise ApiError("get", "not_found", 404)

    monkeypatch.setattr(platform, "fork", refused, raising=False)
    monkeypatch.setattr(platform, "get", missing)
    monkeypatch.setattr(live, "Sprites", lambda _: platform)
    runtime.lab_factory = lambda case, day, deadline: live.DayLab("fixture", tmp_path, platform.owner, case, day, deadline)
    assert runtime.work()
    client = site(queue)
    response = client.get(f"/api/cases/{job}").json()
    assert response["state"] == "NOT_SURE" and response["reason"] == "computer_unavailable"
    assert "Watch a recorded case" in response["message"]
    assert not any(event["type"] in ("measurement", "fixed_grid") for event in response["events"])
    assert "Watch a recorded case" in client.get("/").text
