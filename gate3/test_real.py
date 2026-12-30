"""Opt-in comparison matrix using real checkpoint copies and pinned libraries."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from time import monotonic
from uuid import uuid4

import pytest

from gate2.fixtures import PROOFS, reply
from gate3.investigate import Investigator
from gate3.local import LocalBox, LocalLab, LocalModel, interpreters, prepare
from gate3.queue import Queue
from gate3.scenario import freeze
from gate2.run import REPO

MATRIX = (
    ("monday", "unchanged", None, "cannot_reproduce"),
    ("monday", "number", None, "both_together"),
    ("monday", "renamed", None, "outside_change"),
    ("monday", "not_recorded", None, "not_sure"),
    ("tuesday", "unchanged", None, "your_change"),
    ("tuesday", "number", None, "your_change"),
    ("tuesday", "renamed", None, "either_one"),
    ("tuesday", "not_recorded", None, "not_sure"),
    ("monday", "typed", "7781", "both_together"),
    ("monday", "typed", '"7781"', "cannot_reproduce"),
    ("monday", "typed", '"A12"', "outside_change"),
    ("monday", "typed", "null", "outside_change"),
    ("monday", "typed", "true", "outside_change"),
    ("monday", "typed", "10.5", "outside_change"),
    ("monday", "own", '{"money":"INR","rate":83.2,"id":1042}', "outside_change"),
)


@pytest.mark.skipif(os.environ.get("IWY_GATE3_REAL") != "1", reason="opt-in two-interpreter comparison matrix")
def test_real_comparison_matrix(tmp_path):
    from gate3.scenario import record

    snapshots = prepare(tmp_path, interpreters())
    original = (REPO / "patient/trip_kitty/reader.py").read_text(encoding="utf-8")

    def run(entry):
        day, choice, raw, expected = entry
        case_id = uuid4().hex
        box = LocalBox(tmp_path / ("box-" + case_id))
        baseline = record(box, "historical", reply("string"))
        started = monotonic()
        records = freeze(box, baseline, case_id, {"day": day, "choice": choice, "typed": raw})
        queue = Queue(tmp_path / f"{case_id}.sqlite")
        complaint = "Settle-up worked before, now it crashes."
        job, _ = queue.create("offline", day, choice, raw, complaint)
        queue.choose(job, True)
        queue.confirm(job, "offline")
        queue.claim()
        lab = LocalLab(tmp_path, snapshots, case_id, day, None)
        engine = Investigator(lab, LocalModel(), original, lambda kind, **data: queue.emit(job, kind, **data), lambda: None)
        result = engine.run((1, 2, 3, 4, 5, 6), records, complaint)
        state = {"not_sure": "NOT_SURE", "cannot_reproduce": "CANNOT_REPRODUCE"}.get(result["verdict"], "CLOSED")
        queue.finish(job, state, result)
        snapshot = queue.public(job, 0, proof=True)
        events = [(event["type"], event) for event in snapshot["events"]]
        assert not lab.path.exists()
        return entry, result, events, round(monotonic() - started, 2), snapshot

    with ThreadPoolExecutor(max_workers=2) as pool:
        observed = list(pool.map(run, MATRIX))
    for (day, choice, raw, expected), result, events, elapsed, _ in observed:
        print(f"{day} {choice} {raw or '-'}: {result['verdict']} · verdict {result['verdict_seconds']:.2f}s · full {elapsed:.2f}s", flush=True)
    for (day, choice, raw, expected), result, events, _, _snapshot in observed:
        assert result["verdict"] == expected, (day, choice, raw, result)
        lanes = [(event["position"], event["lane"]) for kind, event in events if kind == "measurement"]
        assert len(lanes) == len(set(lanes))
        if expected in {"your_change", "both_together"}:
            keys = PROOFS if day == "monday" else tuple("library_unchanged" if k == "upgraded_library" else k for k in PROOFS)
            assert result["checks"] == dict.fromkeys(keys, True) and result["fixed_cells"] == ["P", "P"]
            assert any(kind == "fixed_grid" for kind, _ in events)
            if day == "tuesday":
                assert [row["key"] for row in result["attempts"]] == ["notice", "currency"]
                assert result["attempts"][0]["failed_check"] and result["attempts"][1]["failed_check"] is None
        elif choice == "renamed" and day == "monday" or choice == "own":
            assert all(result["checks"].values()) and result["fixed_cells"] == ["P", "P"], (raw, result["attempts"])
        else:
            assert result["attempts"] == [] and "fix" not in result
        if choice == "not_recorded":
            assert all(row["result"] == "?" for row in result["measurements"])
            assert result["reply_hashes"][-1] is None
    if destination := os.environ.get("IWY_GATE3_SAVE_EVENTS"):
        output = Path(destination)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps([snapshot for *_, snapshot in observed], ensure_ascii=True), encoding="utf-8")


@pytest.mark.skipif(os.environ.get("IWY_GATE3_REAL") != "1", reason="opt-in two-interpreter comparison matrix")
def test_real_fix_goes_in_and_out(tmp_path):
    """The real demo app: broken, fixed, checked by the guard, and exactly as before after an undo."""
    from gate3.apply import Application
    from gate3.local import written
    from gate3.rename import moves
    from gate3.scenario import service_reply

    snapshots = prepare(tmp_path, interpreters())
    old = reply("string")
    code = lambda new: {"code": written(moves(old, new)), "moved": moves(old, new)}
    plans = [("monday", reply("number"), None), ("monday", service_reply("renamed", None), None),
             ("tuesday", old, {"key": "currency", "value": "INR"})]
    for number, (day, new, change) in enumerate(plans):
        for choice in ("undo", "keep"):
            events = []
            lab = LocalLab(tmp_path, snapshots, f"apply-{number}-{choice}", day, None)
            engine = Application(lab, lambda kind, **data: events.append((kind, data)), lambda: None, lambda *_: choice)
            result = engine.run(6, {"old": old, "new": new, "change": change or code(new)})
            assert result["outcome"] == {"undo": "undone", "keep": "kept"}[choice], (day, new, events, result)
            applied = [data for kind, data in events if kind == "applied"]
            assert applied[1]["files"] == ["settings.json" if change else "adapter.py"] and all(row["kept"] for row in applied)
            if choice == "keep":
                assert {row["reply"]: row["result"] for row in result["guard"]} == {"number": "P", "empty": "F", "letters": "F"}
