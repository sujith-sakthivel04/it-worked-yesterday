"""The harness that breaks the service on purpose must find nothing wrong, and must notice when something is."""

import json
from pathlib import Path

from gate3 import runtime, tough


def test_no_outage_or_restart_ever_misleads_or_leaves_a_computer_open(monkeypatch):
    monkeypatch.setattr(runtime, "PAUSES", (0, 0))
    found = tough.faults()
    assert found["wrong"] == [] and found["services"] == ["box", "fly.delete", "fly.open", "fly.run", "groq"]
    saved = json.loads(Path(tough.TARGET).read_bytes())["faults"]
    # The page shows the saved numbers, so they must still be true.
    assert {key: found[key] for key in ("cases", "once", "killed", "still_answered")} == {
        key: saved[key] for key in ("cases", "once", "killed", "still_answered")} and saved["wrong"] == 0


def test_the_harness_notices_a_leftover_computer(monkeypatch):
    monkeypatch.setattr(runtime, "PAUSES", (0, 0))
    monkeypatch.setattr(tough.Computers, "cleanup", lambda self: None)
    monkeypatch.setattr(tough, "TRUTH", {"number": "both_together"})
    assert any("left open" in row[-1] for row in tough.faults()["wrong"])


def test_a_crowd_and_nonsense_cause_no_server_errors():
    crowd = tough.crowd(40)
    assert crowd["errors"] == 0 and crowd["admitted"] == crowd["places"] and crowd["admitted"] + crowd["told_to_wait"] == 40
    assert tough.nonsense(300, seed=11)["errors"] == 0
