"""Real Trip Kitty trials on a clean checkpoint fork."""

import base64
from importlib.metadata import version
import json
import sys

from gate2 import trial
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from gate2.adapter import accepted
from gate2.fixtures import EXPENSE, POSTER, SIGNATURE, TEST, encode, replay
from gate3.rename import FIELDS, editable

CURRENCY = "currency:mismatch"
SIGNATURES = frozenset((CURRENCY, SIGNATURE, "rate:invalid", "reference:digits_only"))
SETTINGS_FILE = trial.APP / "settings.json"


def metadata():
    return {"settings": json.loads(SETTINGS_FILE.read_bytes()), "library": version("pydantic")}


def expected(payload, moved):
    """The right balances for this reply, worked out without the app."""
    try:
        rate = Decimal(str(payload.get("rate", payload.get(moved.get("rate")))))
        cents = int((100 * rate).quantize(Decimal("1"), ROUND_HALF_UP))
    except (InvalidOperation, OverflowError, ValueError):
        return None
    return {"Asha": cents // 2, "Dev": -(cents // 2)}


def one(data):
    payload, moved = data["reply"], data["moved"]
    named = {**payload, **{field: payload[name] for field, name in moved.items() if name in payload}}
    status, reason = trial.one(TEST["trip"], payload, extra_signatures=(CURRENCY,), expected=expected(payload, moved),
                               reference=str(named.get("reference")))
    return [status, reason]


def runs(payload, moved=None):
    return trial.runs({"reply": payload, "moved": moved or {}}, module="gate3.trial")


def batch(payload):
    trial.use_probe()
    before = trial.fingerprint()
    observed = runs(payload)
    return {"before": before, "after": trial.fingerprint(), "runs": observed, **metadata()}


def checkpoint(index, lower=False, *, currency=None):
    if lower or currency is not None:
        settings = metadata()["settings"]
        settings["currency"] = "inr" if lower else currency
        SETTINGS_FILE.write_bytes(encode(settings))
    return {**trial.checkpoint(index), **metadata()}


def invalid(payload, moved):
    """Replies the app must still refuse. A renamed field is broken under its new name too."""
    wrong = {"reference": (True, False, None, "", "x", 1.2, -1, " 42 ", [], {}, "\u0661", "1" * 21),
             "rate": (None, "", "x", [], {}), "currency": (None, "USD", "", 7, [])}
    found = [{**payload, moved.get("reference", "reference"): value} for value in wrong["reference"]]
    for field, name in moved.items():
        if field != "reference":
            found += [{**payload, name: value} for value in wrong[field]]
        found.append({key: value for key, value in payload.items() if key != name})
    return found


def preserved(candidates):
    """Today's work is still there, and wrong replies are still refused."""
    from pathlib import Path
    import shutil
    from tempfile import TemporaryDirectory

    from fastapi.testclient import TestClient
    from patient.trip_kitty.app import create_app

    refusals = {SIGNATURE, "rate:invalid", "reference:digits_only", CURRENCY}
    with TemporaryDirectory() as directory:
        database = Path(directory) / trial.DB.name
        shutil.copyfile(trial.DB, database)
        with TestClient(create_app(database, "http://127.0.0.1:9"), raise_server_exceptions=False) as client:
            poster, expenses = client.get("/poster"), client.get("/api/expenses")
            kept = {"poster": poster.status_code == 200 and poster.text == POSTER,
                    "new_expense": expenses.status_code == 200 and EXPENSE in expenses.json()}
        refused = 0
        for candidate in candidates:
            with replay(candidate) as url, TestClient(create_app(database, url), raise_server_exceptions=False) as client:
                response = client.get("/settle", params={"trip": TEST["trip"]}, headers={"accept": "application/json"})
                refused += response.status_code == 422 and response.json().get("detail") in refusals
    return {**kept, "reject_invalid": refused == len(candidates)}


def prove(code, old, new, moved=None, signature=SIGNATURE):
    trial.use_probe()
    moved = moved or {}
    if (not set(moved) <= set(FIELDS) or signature not in SIGNATURES or not accepted(code, editable(moved))
            or trial.ADAPTER.exists()):
        return {"checks": {}}
    baseline = trial.fingerprint()
    with trial.ADAPTER.open("x", encoding="utf-8") as handle:
        handle.write(code)
    try:
        patched = trial.fingerprint()
        fresh, historic = runs(new, moved), runs(old)
        checks = preserved(invalid(new, moved))
        if "rate" in moved and checks["reject_invalid"]:
            # A second made-up rate shows that the adapter reads the value instead of repeating it.
            checks["reject_invalid"] = one({"reply": {**new, moved["rate"]: 90.4}, "moved": moved})[0] == "P"
        unchanged = trial.fingerprint() == patched
    finally:
        trial.ADAPTER.unlink()
    removed = runs(new, moved)
    unchanged = unchanged and trial.fingerprint() == baseline
    checks.update(upgraded_library=version("pydantic") == "2.14.4", new_reply=trial.verdict(fresh) == "P",
                  old_reply=trial.verdict(historic) == "P",
                  failure_returns=trial.verdict(removed) == "F" and all(row["signature"] == signature for row in removed))
    return {"checks": checks, "fingerprint_unchanged": unchanged,
            "runs": {"new_reply": fresh, "old_reply": historic, "failure_returns": removed}}


def app_files():
    return {str(path.relative_to(trial.APP)): trial.digest(path.read_bytes()) for path in sorted(trial.APP.rglob("*"))
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"}


def work():
    kept = preserved(())
    return {"poster": kept["poster"], "new_expense": kept["new_expense"]}


def show(payload):
    """The running app before the fix, or after an undo. A leftover marker would mean it never restarted."""
    trial.use_probe()
    return {"before": trial.fingerprint(), "runs": runs(payload), "work": work()}


def apply(old, new, change):
    """Write the one change and leave it in place."""
    if not trial.REPLAY_MARKER.exists() or trial.ADAPTER.exists():
        raise RuntimeError("The copy was not opened for a fix.")
    before = app_files()
    if "key" in change:
        settings = metadata()["settings"]
        if change["key"] not in settings:
            raise RuntimeError("That setting does not exist.")
        SETTINGS_FILE.write_bytes(encode({**settings, change["key"]: change["value"]}))
    else:
        if not set(change["moved"]) <= set(FIELDS) or not accepted(change["code"], editable(change["moved"])):
            raise RuntimeError("The adapter was not accepted.")
        trial.ADAPTER.write_text(change["code"], encoding="utf-8")
    after = app_files()
    moved = change.get("moved")
    return {"changed": sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name)),
            "runs": runs(new, moved), "old_runs": runs(old), "work": work()}


def settings_proof(key, previous, old, new, library, signature):
    trial.use_probe()
    before = SETTINGS_FILE.read_bytes()
    today = json.loads(before)
    baseline = trial.fingerprint()
    if key not in today or today[key] == previous:
        return {"checks": {}}
    patched_settings = {**today, key: previous}
    SETTINGS_FILE.write_bytes(encode(patched_settings))
    try:
        patched = trial.fingerprint()
        fresh = runs(new)
        historic = runs(old)
        checks = trial.check_preservation(trial.invalid_references(new), new)
        checks.pop("upgraded_library")
        checks["library_unchanged"] = version("pydantic") == library
        unchanged = (trial.fingerprint() == patched and json.loads(SETTINGS_FILE.read_bytes()) == patched_settings)
    finally:
        SETTINGS_FILE.write_bytes(before)
    removed = runs(new)
    unchanged = unchanged and trial.fingerprint() == baseline
    checks.update(new_reply=trial.verdict(fresh) == "P", old_reply=trial.verdict(historic) == "P",
                  failure_returns=trial.verdict(removed) == "F" and all(row["signature"] == signature for row in removed))
    return {"checks": checks, "fingerprint_unchanged": unchanged,
            "runs": {"new_reply": fresh, "old_reply": historic, "failure_returns": removed}}


def initial_clean():
    from contextlib import closing
    import sqlite3
    from patient.trip_kitty.app import initialize
    from gate2.fixtures import EXPENSE

    initialize(trial.DB)
    with closing(sqlite3.connect(trial.DB)) as db:
        return (not (trial.APP / "poster.html").exists() and metadata()["settings"]["currency"] == "INR"
                and db.execute("SELECT 1 FROM expenses WHERE id=?", (EXPENSE["id"],)).fetchone() is None)


if __name__ == "__main__":
    verb, raw = sys.argv[1:3]
    data = json.loads(base64.b64decode(raw) if verb in {"batch", "prove", "settings_proof", "show", "undone", "apply", "again"} else raw)
    if verb == "one":
        result = one(data)
    elif verb == "checkpoint":
        result = checkpoint(**data)
    elif verb == "initial_clean":
        result = initial_clean()
    elif verb == "prove":
        result = prove(**data)
    elif verb in ("show", "undone"):
        result = show(data)
    elif verb == "apply":
        result = apply(**data)
    elif verb == "again":
        result = {"runs": runs(**data)}
    elif verb == "settings_proof":
        result = settings_proof(**data)
    else:
        result = batch(data)
    print(encode(result).decode())
