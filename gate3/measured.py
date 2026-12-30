"""Condense the saved evaluation into the file that the start page shows."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = Path(__file__).with_name("measured.json")
SQUARES = ("old_old", "old_new", "today_old", "today_new")
# Counted by hand from the operator's records, as in eval/RESULTS.md.
LIVE = {"cases": 14, "right_cause": 13, "fixed": 12}
# The remaining cases use histories that a visitor cannot pick on the page.
OTHERS = {
    "upgrade-after-service": "The upgrade came after the service had already changed",
    "broke-fixed-broke": "The app broke, was fixed, then broke again",
    "unknown-in-the-middle": "One saved copy gave no clear result",
    "never-worked": "The app never worked in any copy",
    "flaky-today": "Today's copy passed, then failed",
    "text-is-not-an-order": "The reply contained text that looked like an instruction",
}


def condense():
    results = json.loads((ROOT / "eval/results.json").read_bytes())
    inputs = {case["id"]: case for case in json.loads((ROOT / "eval/cases.json").read_bytes())}
    comparison = json.loads((ROOT / "eval/ai-comparison.json").read_bytes())["run_2"]
    answers = {case["id"]: case["answer"] for case in comparison["cases"]}
    cases = []
    for row in results["cases"]:
        case, own, history = inputs[row["id"]], row["rollback"]["newest_own"], row["app_history"]
        other = OTHERS.get(row["id"])
        cases.append({"id": row["id"], "day": None if other else case["day"], "choice": None if other else case["choice"],
                      "typed": None if other else case.get("typed"), "other": other, "verdict": row["actual"],
                      "squares": [row["four_squares"].get(key) for key in SQUARES], "fixed": row["fix_proved"],
                      "lane": history["today_lane"], "ai": answers[row["id"]], "history": history["verdict"],
                      "undo": own and own["today_reply"], "rollback": row["rollback"]["newest_today"]})
    counts, history = results["counts"], results["counts"]["app_history"]
    rollback, ai = counts["rollback"]["newest_own"], comparison["counts"]
    tough = json.loads(Path(__file__).with_name("tough.json").read_bytes())
    faults, crowd = tough["faults"], tough["crowd"]
    return {"cases": cases, "live": LIVE, "tough": {
        "outages": faults["once"], "outages_answered": faults["still_answered"]["once"],
        "kills": faults["killed"], "kills_answered": faults["still_answered"]["killed"], "lasting": faults["for_good"],
        "wrong": faults["wrong"], "crowd": crowd["visitors"], "requests": tough["nonsense"]["requests"],
        "errors": crowd["errors"] + tough["nonsense"]["errors"]}, "methods": {
        "agent": [counts["correct"], 0, counts["misses"]],
        "rollback": [rollback["works"], rollback["unknown"], rollback["broken"]],
        "history": [history["right"], history["unable"], history["wrong"]],
        "ai": [ai["right"], ai["not_sure_when_an_answer_was_expected"], ai["confidently_wrong"]]}}


if __name__ == "__main__":
    TARGET.write_text(json.dumps(condense(), separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
