"""Plain lines that show what each temporary computer did. They never carry a reply, a path or a checkpoint name."""

from gate2.fixtures import digest, encode
from gate3.scenario import TIMES

WORDS = {"P": "works", "F": "broken", "?": "unknown"}


def opened(source, position, name):
    return f"fork {source} at {TIMES[position - 1]} as {name}"


def asked(action, data):
    if action in ("batch", "show", "undone", "again"):
        return f"python -m gate3.trial {action} reply:{digest(encode(data))[:12]}"
    change = "settings.json" if action == "settings_proof" or "key" in data.get("change", ()) else "adapter.py"
    return f"python -m gate3.trial {action} {change}"


def run_lines(rows):
    for number, row in enumerate(rows, 1):
        word = WORDS.get(row.get("result"), "unknown")
        yield f"run {number}  {word}  {row.get('seconds', 0):.2f} s" + (f"  {row['signature']}" if row.get("signature") else "")


def answered(action, result):
    if "error" in result:
        return ["The run could not be verified."]
    if action == "batch":
        lines = list(run_lines(result.get("runs", [])))
        same = result.get("before") == result.get("after")
        return [*lines, f"files {str(result.get('after'))[:12]}  {'unchanged' if same else 'changed'}"]
    if action in ("show", "undone", "again", "apply"):
        lines = [f"changed {name}" for name in result.get("changed", [])]
        lines += [*run_lines(result.get("runs", [])), *run_lines(result.get("old_runs", []))]
        return [*lines, f"files {result['before'][:12]}"] if "before" in result else lines
    lines = [f"{'pass' if passed is True else 'fail'}  {name}" for name, passed in result.get("checks", {}).items()]
    return lines or ["The change was not accepted."]


def silent(**_fields):
    """Used where nobody is watching, such as the offline evaluation."""
