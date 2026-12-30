"""Condense the saved evaluation into the file that the start page shows."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = Path(__file__).with_name("measured.json")
SQUARES = ("old_old", "old_new", "today_old", "today_new")
# Counted by hand from the operator's records, as in eval/RESULTS.md.
LIVE = {"cases": 7, "right_cause": 6, "fixed": 5}


def condense():
    results = json.loads((ROOT / "eval/results.json").read_bytes())
    inputs = {case["id"]: case for case in json.loads((ROOT / "eval/cases.json").read_bytes())}
    comparison = json.loads((ROOT / "eval/ai-comparison.json").read_bytes())["run_2"]
    answers = {case["id"]: case["answer"] for case in comparison["cases"]}
    cases = []
    for row in results["cases"]:
        case = inputs[row["id"]]
        if "day" not in case or row["id"] in {"unknown-in-the-middle", "flaky-today", "text-is-not-an-order"}:
            continue
        cases.append({"id": row["id"], "day": case["day"], "choice": case["choice"], "typed": case.get("typed"),
                      "verdict": row["actual"], "squares": [row["four_squares"][key] for key in SQUARES],
                      "fixed": row["fix_proved"], "ai": answers[row["id"]], "rollback": row["rollback"]["newest_today"]})
    counts, history = results["counts"], results["counts"]["app_history"]
    rollback, ai = counts["rollback"]["newest_own"], comparison["counts"]
    return {"cases": cases, "live": LIVE, "methods": {
        "agent": [counts["correct"], 0, counts["misses"]],
        "rollback": [rollback["works"], rollback["unknown"], rollback["broken"]],
        "history": [history["right"], history["unable"], history["wrong"]],
        "ai": [ai["right"], ai["not_sure_when_an_answer_was_expected"], ai["confidently_wrong"]]}}


if __name__ == "__main__":
    TARGET.write_text(json.dumps(condense(), indent=1) + "\n", encoding="utf-8", newline="\n")
