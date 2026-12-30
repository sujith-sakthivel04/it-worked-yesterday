"""The look ahead, the memory in Box and the plain console lines."""

import json

import pytest

from gate2.fixtures import SIGNATURE, encode, reply
from gate3.console import answered, asked
from gate3.investigate import possible_replies
from gate3.local import ADAPTER, LocalBox
from gate3.memory import Memory, pattern
from gate3.queue import Queue
from gate3.test_web import MeasuredProbe, enqueue, worker

SHAPE = pattern(reply("string"), reply("number"), SIGNATURE)


def finished(queue, case_id):
    value = queue.public(case_id, 0, proof=True)
    return value, value["proof"], [row["type"] for row in value["events"]]


def test_a_working_app_is_tested_against_later_replies_and_repaired_early(tmp_path):
    queue = Queue(tmp_path / "queue.sqlite")
    runtime, lab, _, box = worker(tmp_path, queue)
    case_id, _ = enqueue(queue, choice="unchanged")
    assert runtime.work()
    value, proof, kinds = finished(queue, case_id)
    assert value["state"] == "CANNOT_REPRODUCE" and proof["verdict"] == "cannot_reproduce"
    ahead = proof["outlook"]
    assert ahead["result"] == "fragile" and ahead["reply"] == "number" and ahead["since"] == 3
    assert proof["cells"] == ["P", "P", "P", "F"] and proof["fixed_cells"] == ["P", "P"]
    assert all(proof["checks"].values()) and len(proof["checks"]) == 7
    assert ahead["signature"] == SIGNATURE and [row["field"] for row in proof["reply_difference"]] == ["reference"]
    assert queue.public(case_id, 0)["outlook"] == ahead and value["events"][-2]["type"] == "outlook"
    assert {"forecast_plan", "forecast", "fragile", "remembered", "fixed_grid"} <= set(kinds)
    # Today's copy, the oldest copy, two more to find the change, and one for the proof.
    assert lab.opened == 6 and box.find(Memory.name(SHAPE))


def test_a_later_case_tests_the_saved_fix_before_asking_the_model(tmp_path):
    queue = Queue(tmp_path / "queue.sqlite")
    runtime, _, _, _ = worker(tmp_path, queue)
    first, _ = enqueue(queue, choice="unchanged")
    assert runtime.work()
    runtime.model.propose = lambda *_: pytest.fail("The saved fix was not tried first.")
    second, _ = enqueue(queue)
    assert runtime.work()
    _, proof, kinds = finished(queue, second)
    assert proof["verdict"] == "both_together" and proof["fixed_cells"] == ["P", "P"]
    assert "recalled" in kinds and "remembered" not in kinds
    assert proof["attempts"][0]["remembered"]["case"] == first[:12]


@pytest.mark.parametrize("change", ({"code": "import os"}, {"pattern": {}}, {"saved": "soon"}, {"case": 4}, {"code": None}))
def test_a_damaged_memory_is_ignored(tmp_path, change):
    box = LocalBox(tmp_path / "box")
    note = {"pattern": SHAPE, "code": ADAPTER, "case": "a" * 40, "saved": "2026-12-30", **change}
    box.upload(Memory.name(SHAPE), encode(note))
    assert Memory(box, "b" * 40).recall(SHAPE) is None


def test_box_trouble_never_stops_a_case(tmp_path):
    class Silent(LocalBox):
        def find(self, _name):
            raise OSError("Box is away")

    queue = Queue(tmp_path / "queue.sqlite")
    runtime, *_ = worker(tmp_path, queue, factory=Silent)
    case_id, _ = enqueue(queue)
    assert runtime.work()
    _, proof, kinds = finished(queue, case_id)
    assert proof["fixed_cells"] == ["P", "P"] and not {"recalled", "remembered"} & set(kinds)


def test_trouble_while_looking_ahead_keeps_the_proven_answer(tmp_path, monkeypatch):
    queue = Queue(tmp_path / "queue.sqlite")
    runtime, lab, *_ = worker(tmp_path, queue)
    plain, count = lab.open, iter(range(9))

    def failing(position):
        if next(count):
            raise TimeoutError
        return plain(position)

    monkeypatch.setattr(lab, "open", failing)
    case_id, _ = enqueue(queue, choice="unchanged")
    assert runtime.work()
    value, proof, _ = finished(queue, case_id)
    assert value["state"] == "CANNOT_REPRODUCE" and proof["outlook"]["result"] == "unfinished"
    assert not proof["cells"] and "fixed_cells" not in proof


@pytest.mark.parametrize("breaks, expected", ((lambda _: False, "steady"), (lambda _: True, "exposed")))
def test_replies_that_break_nothing_or_everything_do_not_blame_a_change(tmp_path, monkeypatch, breaks, expected):
    def run(self, _kind, payload):
        failed = payload != reply("string") and breaks(self.position)
        return {"before": "a" * 64, "after": "a" * 64, "runs": [
            {"result": "F" if failed else "P", "signature": "rate:invalid" if failed else None, "seconds": .01}] * 3}

    monkeypatch.setattr(MeasuredProbe, "run", run)
    queue = Queue(tmp_path / "queue.sqlite")
    runtime, *_ = worker(tmp_path, queue)
    case_id, _ = enqueue(queue, choice="unchanged")
    assert runtime.work()
    _, proof, _ = finished(queue, case_id)
    assert proof["outlook"]["result"] == expected and "since" not in proof["outlook"] and not proof["attempts"]


@pytest.mark.parametrize("answer", (["made up"], "empty", None, [["empty"]], OSError))
def test_a_bad_model_answer_falls_back_to_the_fixed_pair(tmp_path, answer):
    def pick(*_):
        if answer is OSError:
            raise OSError
        return answer

    queue = Queue(tmp_path / "queue.sqlite")
    runtime, *_ = worker(tmp_path, queue)
    runtime.model.look_ahead = pick
    case_id, _ = enqueue(queue, choice="unchanged")
    assert runtime.work()
    _, proof, _ = finished(queue, case_id)
    assert proof["outlook"]["picked_by_ai"] is False
    assert [row["reply"] for row in proof["outlook"]["tried"]] == ["number", "letters", "rate_text"]


def test_possible_replies_handle_text_that_is_not_a_number():
    assert "number" not in possible_replies({**reply("string"), "reference": "A12"})
    assert "number" not in possible_replies({**reply("string"), "reference": "١"})


def test_console_lines_name_no_reply_and_no_path():
    rows = [{"result": "F", "signature": SIGNATURE, "seconds": 1.204}]
    shown = [asked("batch", reply("number")), *answered("batch", {"before": "a", "after": "a", "runs": rows}),
             asked("prove", {"code": ADAPTER}), *answered("prove", {"checks": {"poster": True}}), *answered("batch", {"error": {}})]
    text = json.dumps(shown)
    assert "1042" not in text and "/home" not in text and "original_read_rate" not in text
    assert "run 1  broken  1.20 s  " + SIGNATURE in shown
