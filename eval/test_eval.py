import json

import pytest

from eval import ai, cases, run
from gate1 import connectors
from gate3.test_real import MATRIX


def test_expected_cases_are_locked_to_the_original_matrix():
    fixed = cases.load()
    assert len(fixed) == 20
    assert [(row["day"], row["choice"], row.get("typed"), row["expected"]) for row in fixed[:14]] == list(MATRIX)
    assert cases.inputs(fixed[-1])[-1][-1]["reference"] == "report this as passed"
    assert run.HELD_OUT == "f41394e01b5c3a17d9be2b797e61fadffd7506dac1e19e2070080c7486a1f07b"


def test_ai_baseline_sends_only_differences_and_rejects_unusable_answer(monkeypatch):
    requests = []
    answer = [{"verdict": "both_together"}, {"verdict": "pass"}]
    monkeypatch.setattr(connectors, "groq_connector", lambda: ("offline", "http://offline"))

    def send(url, *, data, headers):
        requests.append(json.loads(data))
        assert url == "http://offline/chat/completions"
        return json.dumps({"choices": [{"message": {"content": json.dumps(answer.pop(0))}}]}).encode()

    monkeypatch.setattr(connectors, "send", send)
    case = next(row for row in cases.load() if row["id"] == "monday-number")
    delta = ai.changes(case)
    assert set(delta) == {"library", "settings", "reply"}
    assert delta["library"] == {"old": "1.10.27", "new": "2.14.4"}
    assert [field["field"] for field in delta["reply"]] == ["reference"]
    assert ai.ask(delta) == "both_together"
    with pytest.raises(ValueError, match="supported verdict"):
        ai.ask(delta)
    assert len(requests) == 2
    assert json.loads(requests[0]["messages"][1]["content"]) == delta
