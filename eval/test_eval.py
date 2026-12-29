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


def test_ai_baseline_waits_and_repeats_only_a_rate_limited_question(monkeypatch, capsys):
    from gate3 import run as deployment

    waits, calls = [], []
    replies = [{"error": "x", "reason": "connector_http_429"}, {"verdict": "not_sure"},
               {"error": "x", "reason": "unusable_answer"}]

    class Api:
        def exec(self, *args, **kwargs):
            calls.append(args)
            return json.dumps(replies.pop(0))

    target = object.__new__(deployment.Deployment)
    target.api = Api()
    target.owned = lambda: None
    target.upload = lambda *args: None
    fixed = cases.load()[:2]
    monkeypatch.setattr(cases, "load", lambda: fixed)
    monkeypatch.setattr(deployment, "make_directories", lambda *args: None)
    monkeypatch.setattr(deployment, "sleep", waits.append)
    target.ask_ai()
    result = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert len(calls) == 3 and waits == [30, deployment.AI_PAUSE]
    assert result["counts"] == {"right": 0, "wrong": 1, "unable": 1}


def test_ai_baseline_reports_a_safe_reason(monkeypatch, capsys):
    def refuse(delta):
        raise connectors.ConnectorError("connector_http_429")

    monkeypatch.setattr(ai, "ask", refuse)
    monkeypatch.setattr(ai.sys, "argv", ["ai", '{"library":null,"settings":[],"reply":[]}'])
    ai.main()
    assert json.loads(capsys.readouterr().out)["reason"] == "connector_http_429"
