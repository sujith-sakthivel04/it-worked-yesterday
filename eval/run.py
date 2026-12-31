"""Evaluate the investigator and simpler baselines using local checkpoint copies."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic

from eval.cases import DEFAULT, inputs, load
from gate2.case import batch_result
from gate2.fixtures import EXPENSE, reply
from gate2.run import REPO
from gate3.investigate import Investigator
from gate3.local import LocalBox, LocalLab, LocalModel, interpreters, prepare, prepare_history
from gate3.scenario import EXAMPLES, record, retrieve

HELD_OUT = "f41394e01b5c3a17d9be2b797e61fadffd7506dac1e19e2070080c7486a1f07b"


class HistoryLab(LocalLab):
    def __init__(self, root, snapshots, case, today):
        super().__init__(root, snapshots, case["id"], case.get("day", case["id"]), None)
        self.unknown = set(case.get("unknown", ()))
        self.flaky = case.get("flaky", False)
        self.today = today

    @contextmanager
    def open(self, position):
        if position in self.unknown:
            yield TrialConditions(None, None)
        else:
            with super().open(position) as probe:
                yield TrialConditions(probe, self.today if position == 6 and self.flaky else None)


class TrialConditions:
    def __init__(self, probe, flaky_reply):
        self.probe, self.flaky_reply = probe, flaky_reply

    def run(self, verb, payload):
        if self.probe is None:
            return {}
        result = self.probe.run(verb, payload)
        if verb == "batch" and self.flaky_reply is not None and payload == self.flaky_reply:
            # An intermittent service sends the earlier payload for one of the three real observations.
            earlier = self.probe.run("batch", reply("number" if payload == reply("string") else "string"))
            result["runs"][0] = earlier["runs"][0]
        return result


def snapshot_work(snapshot):
    app = snapshot / "patient" / "trip_kitty"
    note = json.loads((app / "settings.json").read_bytes())["notice"]
    with closing(sqlite3.connect(app / "trip.sqlite")) as db:
        expense = db.execute("SELECT cents FROM expenses WHERE id = ?", (EXPENSE["id"],)).fetchone()
    return note, (app / "poster.html").is_file(), expense


def lost_work(snapshots, day, position, pins):
    before, today = (snapshot_work(snapshots[day, index][0]) for index in (position, 6))
    labels = ["library upgrade"] if pins[position - 1] == "1.10.27" and pins[-1] == "2.14.4" else []
    if before[0] != today[0]:
        labels.append("notes")
    if today[1] and not before[1]:
        labels.append("poster")
    if today[2] and before[2] != today[2]:
        labels.append("new expense")
    return labels


def comparisons(lab, pins, records, decision, snapshots):
    cache = {}

    def test(position, recorded):
        ref = records[recorded - 1]
        if ref is None:
            return "?"
        key = (position - 1, ref.sha256)
        if key in decision.cache:
            return decision.cache[key]["result"]
        if key not in cache:
            with lab.open(position) as probe:
                cache[key] = batch_result(probe.run("batch", ref.payload))
        return cache[key]

    today_lane = [test(position, 6) for position in range(1, 7)]
    newest_own = next((p for p in range(6, 0, -1) if test(p, p) == "P"), None)
    newest_today = next((p for p in range(6, 0, -1) if today_lane[p - 1] == "P"), None)

    def copy(position):
        if position is None:
            return None
        return {"position": position, "today_reply": today_lane[position - 1],
                "lost": lost_work(snapshots, lab.day, position, pins)}

    app_only = "your_change" if any("F" in today_lane[index+1:] for index, val in enumerate(today_lane) if val == "P") else None
    return {"rollback": {"newest_own": copy(newest_own), "newest_today": copy(newest_today)},
            "app_history": {"verdict": app_only, "today_lane": today_lane}}


def evaluate(case, root, snapshots, python):
    case_root = root / ("case-" + case["id"])
    case_root.mkdir()
    pins, currency, payloads = inputs(case)
    if "pins" in case:
        snapshots = prepare_history(case_root, python, case["id"], tuple(f"copy-{i}" for i in range(1, 7)), pins, currency)
    box = LocalBox(case_root / "box")
    records = [retrieve(box, record(box, f"reply-{index + 1}", payload)) if payload is not None else None
               for index, payload in enumerate(payloads)]
    lab = HistoryLab(case_root, snapshots, case, payloads[-1])
    original = (REPO / "patient/trip_kitty/reader.py").read_text(encoding="utf-8")
    engine = Investigator(lab, LocalModel(), original, lambda *_a, **_k: None, lambda: None)
    started = monotonic()
    result = engine.run((1, 2, 3, 4, 5, 6), records, case.get("complaint", EXAMPLES[0]))
    duration = round(monotonic() - started, 3)
    actual, expected = result["verdict"], case["expected"]
    date = result["failure_began"]
    match = actual == expected and (case["id"] != "unknown-in-the-middle" or date == [5, 6])
    today_key = (5, records[-1].sha256 if records[-1] else None)
    squares = result["cells"] or [None, None, None, engine.cache[today_key]["result"]]
    output = {"id": case["id"], "expected": expected, "actual": actual, "matches_expected": match,
              "outcome": "correct" if match else "not sure" if actual == "not_sure" else "wrong",
              "four_squares": dict(zip(("old_old", "old_new", "today_old", "today_new"), squares, strict=True)),
              "failure_began": date, "fix_proved": len(result.get("checks", {})) == 7 and all(result["checks"].values()),
              "seconds": duration, **comparisons(lab, pins, records, engine, snapshots)}
    print(f"{case['id']}: {actual} / {output['outcome']}", flush=True)
    return output


def summarize(rows):
    missed = [row for row in rows if not row["matches_expected"]]
    rollback = {key: {outcome: sum(((row["rollback"][key] or {}).get("today_reply", "?") == result) for row in rows)
                      for outcome, result in (("works", "P"), ("broken", "F"), ("unknown", "?"))}
                for key in ("newest_own", "newest_today")}
    app = [row["app_history"]["verdict"] for row in rows]
    return {"cases": len(rows), "correct": len(rows) - len(missed), "misses": len(missed),
            "confidently_wrong": sum(row["actual"] != "not_sure" for row in missed),
            "not_sure": sum(row["actual"] == "not_sure" for row in rows),
            "fixes_proved": sum(row["fix_proved"] for row in rows), "rollback": rollback,
            "app_history": {"right": sum(verdict == row["expected"] for verdict, row in zip(app, rows, strict=True)),
                            "wrong": sum(verdict is not None and verdict != row["expected"] for verdict, row in zip(app, rows, strict=True)),
                            "unable": app.count(None)}, "ai_difference_only": "not run yet"}


def saved_result(directory, name):
    try:
        return json.loads((directory / name).read_bytes())
    except FileNotFoundError:
        return None


def ai_results(document):
    if document is None:
        return ["AI reading only the difference: not run yet."]
    first, second = (document[key] for key in ("run_1", "run_2"))
    comparison = second["counts"]
    earlier = first["counts"]
    return [
        f"Run 2 is the comparison. {comparison['right']} right, "
        f"{comparison['not_sure_when_an_answer_was_expected']} not sure when an answer was expected, "
        f"{comparison['confidently_wrong']} confidently wrong, and {comparison['no_answer']} without an answer.",
        "",
        f"Run 1 was not a fair test. {first['why_not']} Its counts were "
        f"{earlier['right']} right, {earlier['confidently_wrong']} confidently wrong, and {earlier['no_answer']} without an answer.",
        "",
        f"One small model (`{document['model']}`) got one scored attempt per case. It saw only the differences and could not run anything.",
        "Some cases cannot be solved from the differences alone. Guessing from a diff offers weaker evidence than running the copies.",
        "These results apply to this model and test setup.",
        "",
        "[Saved AI comparison](ai-comparison.json)",
    ]


def held_out_results(document):
    if document is None:
        return ["Held-out evaluation: not run yet."]
    counts = document["counts"]
    return [
        f"{counts['correct']} of {counts['cases']} correct, {counts['fixes_proved']} fixes proved. "
        "This used the same local setup and a stand-in for the AI.",
        "The cases were written before the evaluation code existed. Their hash was recorded before they were run.",
        "",
        "[Held-out cases](held-out-cases.json) · [Saved held-out results](held-out-results.json)",
    ]


def markdown(counts, rows, *, directory=DEFAULT.parent):
    own, today = (counts["rollback"][key] for key in ("newest_own", "newest_today"))
    app = counts["app_history"]
    lines = ["# Evaluation results", "",
             f"**{counts['correct']}/{counts['cases']} correct · {counts['misses']} misses · "
             f"{counts['confidently_wrong']} confidently wrong · {counts['not_sure']} not sure · {counts['fixes_proved']} fixes proved**",
             "", "These are synthetic cases run on a local computer with a stand-in for the AI. They do not represent Fly runs or real-world proof.",
             "", f"Held-out file SHA-256: {HELD_OUT}", "",
             f"- Full rollback to the newest copy that worked with its own reply. The current reply worked in {own['works']}, "
             f"failed in {own['broken']}, and was unknown or had no such copy in {own['unknown']}.",
             f"- Newest copy that accepted today's reply. Found in {today['works']}; no verified copy in {today['unknown']}.",
             f"- App history only. {app['right']} right, {app['wrong']} wrong, {app['unable']} unable to answer.",
             "", "Per-case rollback losses and measured outcomes are in [results.json](results.json).", ""]
    for row in rows:
        if row["id"] == "unknown-in-the-middle" and len(row["failure_began"]) == 2:
            first, last = row["failure_began"]
            finding = f"checkpoints {first}–{last}" if first != last else f"checkpoint {first} only"
            lines.extend([f"The missing middle observation put the beginning of the failure at {finding}.", ""])
    lines += ["## Misses", ""]
    lines += [f"- `{r['id']}` expected `{r['expected']}`, observed `{r['actual']}` (failure range {r['failure_began'] or 'unavailable'})."
              for r in rows if not r["matches_expected"]] or ["None."]
    lines += ["", "## AI reading only the difference", "", *ai_results(saved_result(directory, "ai-comparison.json")),
              "", "## Held-out local cases", "", *held_out_results(saved_result(directory, "held-out-results.json")),
              "", "## Live runs on Fly", "", "The operator counted these runs from their records.",
              "", "- Fifteen cases started between 29 and 31 December. Fourteen reached the expected result. Thirteen of those also proved a fix.",
              "- In one of the fourteen, the AI-written fix did not pass.",
              "- The first Tuesday case stopped after 15 seconds because a saved reply in Box could not be verified. "
              "No test computer was opened. The reason was not recorded. A Box check passed minutes later, "
              "and a retry has since been added.",
              "- Live results cover Monday with a number reply, Monday with an unchanged reply, Tuesday with a number reply, "
              "and one whole reply with a renamed field. The other choices ran only on a local computer.",
              "- One Gate 3 setup failed at the Box check before any case ran."]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT)
    parser.add_argument("--out", type=Path, default=DEFAULT.parent)
    args = parser.parse_args()
    cases = load(args.cases)
    python = interpreters()
    with TemporaryDirectory(prefix="iwy-eval-") as tmp:
        root = Path(tmp)
        snapshots = prepare(root, python)
        with ThreadPoolExecutor(max_workers=2) as workers:
            rows = list(workers.map(lambda case: evaluate(case, root, snapshots, python), cases))
    counts = summarize(rows)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(json.dumps({"counts": counts, "cases": rows}, indent=2) + "\n", encoding="utf-8")
    (args.out / "RESULTS.md").write_text(markdown(counts, rows), encoding="utf-8")


if __name__ == "__main__":
    main()
