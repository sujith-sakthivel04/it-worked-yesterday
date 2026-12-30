import json

import pytest

from eval import ai, cases, run
from gate1 import connectors
from gate3.test_real import MATRIX


def test_expected_cases_are_locked_to_the_original_matrix():
    fixed = cases.load()
    assert len(fixed) == 20
    assert [(row["day"], row["choice"], row.get("typed"), row["expected"]) for row in fixed[:14]] == list(MATRIX[:14])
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


def test_report_uses_saved_comparison_counts(tmp_path):
    local = json.loads((cases.DEFAULT.parent / "results.json").read_bytes())
    comparison = {
        "model": "fixture-model",
        "run_1": {"why_not": "The answer choices were not defined.",
                  "counts": {"right": 2, "confidently_wrong": 8, "no_answer": 10}},
        "run_2": {"counts": {"right": 3, "not_sure_when_an_answer_was_expected": 4,
                              "confidently_wrong": 11, "no_answer": 2}},
    }
    (tmp_path / "ai-comparison.json").write_text(json.dumps(comparison), encoding="utf-8")
    (tmp_path / "held-out-results.json").write_text(json.dumps({
        "counts": {"correct": 7, "cases": 9, "fixes_proved": 2},
    }), encoding="utf-8")
    report = run.markdown(local["counts"], local["cases"], directory=tmp_path)
    assert "Run 2 is the comparison. 3 right, 4 not sure when an answer was expected, 11 confidently wrong, and 2 without an answer." in report
    assert "Run 1 was not a fair test. The answer choices were not defined. Its counts were 2 right, 8 confidently wrong, and 10 without an answer." in report
    assert "7 of 9 correct, 2 fixes proved" in report
    assert report.index("## Live runs on Fly") > report.index("## Held-out local cases")
    assert report.startswith("# Evaluation results\n\n**20/20 correct")


def test_report_marks_missing_saved_runs_as_not_run(tmp_path):
    local = json.loads((cases.DEFAULT.parent / "results.json").read_bytes())
    report = run.markdown(local["counts"], local["cases"], directory=tmp_path)
    assert "AI reading only the difference: not run yet." in report
    assert "Held-out evaluation: not run yet." in report
    assert "## Live runs on Fly" in report


def test_committed_report_rebuilds_from_unchanged_inputs():
    from hashlib import sha256

    directory = cases.DEFAULT.parent
    local = json.loads((directory / "results.json").read_bytes())
    assert sha256((directory / "held-out-cases.json").read_bytes()).hexdigest() == run.HELD_OUT
    assert run.markdown(local["counts"], local["cases"]) == (directory / "RESULTS.md").read_text(encoding="utf-8")
