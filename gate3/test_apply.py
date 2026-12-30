"""Renamed fields, whole replies written by a visitor, and putting a proven fix in or out."""

from contextlib import contextmanager
import json

import pytest

from gate2.adapter import accepted, rejection
from gate2.fixtures import PROOFS, digest, encode, reply
from gate2.services import adapter_message
from gate3 import apply as putting
from gate3.local import LocalBox
from gate3.queue import APPLY_COST, APPLY_LIMIT, Queue, QueueError
from gate3.rename import editable, moves, written
from gate3.scenario import own_reply
from gate3.test_web import COMPLAINT, MeasuredProbe, enqueue, site, worker

RENAMED = {"currency": "INR", "price": 83.2, "reference": "1042"}


def test_a_renamed_field_is_found_only_when_its_value_moved_to_one_new_name():
    old = reply("string")
    assert moves(old, RENAMED) == {"rate": "price"}
    assert moves(old, reply("number")) == {} and moves(old, {**old, "extra": 1}) == {}
    assert moves(old, {"currency": "INR", "price": 90, "reference": "1042"}) is None
    assert moves(old, {"currency": "INR", "a": 83.2, "b": 83.2, "reference": "1042"}) is None
    assert moves(old, {"currency": "INR", "reference": "1042"}) is None
    assert moves(old, {"money": "INR", "price": 83.2, "ref": 1042}) == {"currency": "money", "rate": "price", "reference": "ref"}
    assert moves(old, {"currency": "INR", "x'] = 1 #": 83.2, "reference": "1042"}) is None


def test_the_rule_written_adapter_passes_the_same_policy_as_the_ai():
    for moved in ({}, {"rate": "price"}, {"currency": "money", "rate": "price", "reference": "ref"}):
        assert rejection(written(moved), editable(moved)) is None
    assert not accepted(written({"rate": "price"}))
    assert "RENAMED" not in adapter_message() + adapter_message({"rate": "price"})
    assert '.get("price")' in adapter_message({"rate": "price"}) and '"reference" and "rate"' in adapter_message({"rate": "price"})


@pytest.mark.parametrize("raw", ("[]", "{}", "1", "nope", '{"a":1,"a":2}', '{"a":[1]}', '{"a b":1}', '{"a":NaN}', '{"a":1e999}',
                                 '{"a":"' + "x" * 41 + '"}', '{"a":"https://example.com"}', '{"a":"gsk_secret"}',
                                 json.dumps({f"f{i}": i for i in range(9)}), "x" * 301, None, 4, "[" * 300))
def test_a_visitors_reply_is_small_flat_data(raw):
    with pytest.raises(ValueError):
        own_reply(raw)


def test_the_page_accepts_a_whole_reply_and_keeps_it_hidden_until_the_end(tmp_path):
    queue = Queue(tmp_path / "queue.sqlite")
    client = site(queue)
    bad = client.post("/api/cases", json={"day": "monday", "choice": "own", "complaint": COMPLAINT, "typed": "[]"})
    assert bad.status_code == 422 and bad.json()["field"] == "own"
    good = client.post("/api/cases", json={"day": "monday", "choice": "own", "complaint": COMPLAINT, "typed": json.dumps(RENAMED)})
    assert good.status_code == 201 and "price" not in good.text


class LiveProbe(MeasuredProbe):
    """Behaves like the demo app: the fix changes one file, and a restart takes it out."""
    works_after = True
    returns = True

    def __init__(self, position):
        super().__init__(position)
        self.fixed = False

    def run(self, kind, payload, *, fresh=True):
        row = lambda good: [{"result": "P" if good else "F", "signature": None if good else "reference:string_type", "seconds": .01}] * 3
        kept = {"poster": True, "new_expense": True}
        if kind in ("show", "undone"):
            self.fixed = self.fixed and not self.returns
            return {"before": ("b" if self.fixed else "a") * 64, "runs": row(self.fixed), "work": kept}
        if kind == "apply":
            self.fixed = True
            return {"changed": ["adapter.py"], "runs": row(self.works_after), "old_runs": row(True), "work": kept}
        if kind == "again":
            return {"runs": row(payload["payload"]["reference"] not in (None, "A12"))}
        return super().run(kind, payload)


@pytest.fixture
def fixed_case(tmp_path, monkeypatch):
    queue = Queue(tmp_path / "queue.sqlite", daily=9, budget=1_000_000)
    runtime, lab, _, _ = worker(tmp_path, queue)

    @contextmanager
    def open_(position):
        lab.opened += 1
        yield LiveProbe(position)

    monkeypatch.setattr(lab, "open", open_)
    case_id, _ = enqueue(queue)
    assert runtime.work()
    return queue, runtime, case_id


def choose(queue, monkeypatch, choice):
    secrets = {}
    plain = queue.ask

    def ask(case_id, *seconds):
        until = plain(case_id, *seconds)
        if choice:
            queue.decide(case_id, secrets[case_id], choice)
            return until
        return 0

    monkeypatch.setattr(queue, "ask", ask)
    return secrets


@pytest.mark.parametrize("choice, outcome, steps", (("undo", "undone", ["before", "after", "undone"]), ("keep", "kept", ["before", "after"]),
                                                    (None, "kept", ["before", "after"])))
def test_a_fix_goes_in_and_comes_out_on_request(fixed_case, monkeypatch, choice, outcome, steps):
    queue, runtime, case_id = fixed_case
    secrets = choose(queue, monkeypatch, choice)
    spent = queue.health()["estimated_case_spend_micros"]
    new_id, secrets_new = queue.apply(case_id, "fixture")
    secrets[new_id] = secrets_new
    assert queue.health()["estimated_case_spend_micros"] == spent + APPLY_COST
    assert runtime.work()
    value = queue.public(new_id, 0)
    assert (value["state"], value["outcome"], value["kind"], value["source"]) == ("CLOSED", outcome, "apply", case_id)
    assert [row["step"] for row in value["events"] if row["type"] == "applied"] == steps
    assert "decide" in [row["type"] for row in value["events"]]
    if outcome == "kept":
        assert [row["result"] for row in value["guard"]] == ["P", "F", "F"]
    else:
        assert value["events"][-2]["same"] is True


def test_a_fix_that_fails_on_the_copy_is_never_offered(fixed_case, monkeypatch):
    queue, runtime, case_id = fixed_case
    monkeypatch.setattr(LiveProbe, "works_after", False)
    new_id, _ = queue.apply(case_id, "fixture")
    assert runtime.work()
    value = queue.public(new_id, 0)
    assert (value["state"], value["outcome"]) == ("FAILED", "rejected") and "DECIDING" not in str(value["events"])


def test_an_undo_that_leaves_something_behind_is_reported(fixed_case, monkeypatch):
    queue, runtime, case_id = fixed_case
    monkeypatch.setattr(LiveProbe, "returns", False)
    secrets = choose(queue, monkeypatch, "undo")
    new_id, secrets[""] = queue.apply(case_id, "fixture")
    secrets[new_id] = secrets[""]
    assert runtime.work()
    value = queue.public(new_id, 0)
    assert (value["state"], value["outcome"]) == ("FAILED", "unverified")


def test_only_the_owner_can_put_a_proven_fix_in_and_only_a_few_times(fixed_case, tmp_path, monkeypatch):
    queue, runtime, case_id = fixed_case
    secrets = choose(queue, monkeypatch, "keep")
    with pytest.raises(QueueError, match="find that case"):
        queue.apply(case_id, "someone else")
    for _ in range(APPLY_LIMIT):
        new_id, secret = queue.apply(case_id, "fixture")
        secrets[new_id] = secret
        with pytest.raises(QueueError, match="already have"):
            queue.apply(case_id, "fixture")
        assert runtime.work()
        with pytest.raises(QueueError, match="over"):
            queue.decide(new_id, secret, "undo")
        with pytest.raises(QueueError, match="find that case"):
            queue.apply(new_id, "fixture")
    with pytest.raises(QueueError, match="three times"):
        queue.apply(case_id, "fixture")
    broken, _ = queue.create("fixture", "monday", "not_recorded", None, COMPLAINT)
    queue.choose(broken, True)
    queue.confirm(broken, "fixture")
    with pytest.raises(QueueError, match="when the case ends"):
        queue.apply(broken, "fixture")
    assert runtime.work()
    with pytest.raises(QueueError, match="no proven fix"):
        queue.apply(broken, "fixture")


def test_a_cancelled_place_in_line_gives_its_money_back(fixed_case):
    queue, _, case_id = fixed_case
    before = queue.health()
    new_id, secret = queue.apply(case_id, "fixture")
    queue.cancel(new_id, secret)
    assert queue.health() == before


def test_a_restart_during_an_undo_window_closes_the_copy(fixed_case):
    queue, runtime, case_id = fixed_case
    new_id, _ = queue.apply(case_id, "fixture")
    queue.claim()
    assert runtime.work()
    value = queue.public(new_id, 0)
    assert value["state"] == "FAILED" and "restarted" in value["message"]


def test_the_choice_is_short_while_someone_waits(fixed_case):
    queue, _, case_id = fixed_case
    new_id, _ = queue.apply(case_id, "fixture")
    queue.claim()
    alone = queue.ask(new_id, 45, 15) - queue.clock()
    enqueue(queue, "another")
    assert alone > 40 and queue.ask(new_id, 45, 15) - queue.clock() < 16


def test_the_plan_uses_only_what_the_case_proved(fixed_case):
    queue, _, case_id = fixed_case
    selection, proof = queue.source(queue.apply(case_id, "fixture")[0])
    wanted = putting.plan(selection, proof)
    assert wanted["new"] == reply("number") and wanted["change"]["moved"] == {}
    for change in ({"checks": {**proof["checks"], "poster": False}}, {"attempts": []}, {"reply_hashes": ["0" * 64]}):
        with pytest.raises(putting.NotApplicable):
            putting.plan(selection, {**proof, **change})


def test_the_ai_being_away_still_ends_with_a_proven_fix(tmp_path):
    queue = Queue(tmp_path / "queue.sqlite")
    runtime, *_ = worker(tmp_path, queue)

    def away(*_, **__):
        raise OSError

    runtime.model.propose = away
    case_id, _ = enqueue(queue)
    assert runtime.work()
    proof = queue.public(case_id, 0, proof=True)["proof"]
    assert [row["by"] for row in proof["attempts"]] == ["rules"] and all(proof["checks"].values())


def test_a_bad_ai_answer_runs_out_before_the_rules_write_the_fix(tmp_path):
    queue = Queue(tmp_path / "queue.sqlite")
    runtime, *_ = worker(tmp_path, queue)
    runtime.model.propose = lambda *_, **__: "import os"
    case_id, _ = enqueue(queue)
    assert runtime.work()
    proof = queue.public(case_id, 0, proof=True)["proof"]
    assert [row["by"] for row in proof["attempts"]] == ["ai"] * 3 + ["rules"] and set(proof["checks"]) == set(PROOFS)


def test_the_page_can_put_in_and_undo(fixed_case):
    queue, runtime, case_id = fixed_case
    client = site(queue)
    assert client.post(f"/api/cases/{case_id}/apply", json={}).status_code == 404
    from gate3.web import COOKIE
    client.cookies.set(COOKIE, "f" * 40)
    with queue.transaction() as db:
        db.execute("UPDATE jobs SET visitor=? WHERE id=?", ("f" * 40, case_id))
    made = client.post(f"/api/cases/{case_id}/apply", json={}).json()
    path = f"/api/cases/{made['id']}/decide"
    assert made["state"] == "QUEUED" and client.post(path, json={"secret": "x", "choice": "undo"}).status_code == 403
    assert client.post(path, json={"secret": made["cancel_secret"], "choice": "both"}).status_code == 422
    assert client.post(path, json={"secret": made["cancel_secret"], "choice": "undo"}).status_code == 409
    assert digest(encode(queue.source(made["id"])[0])) == made["lock_code"]
    assert LocalBox
