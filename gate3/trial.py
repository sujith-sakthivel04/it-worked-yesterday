"""Real Trip Kitty trials on a clean checkpoint fork."""

import base64
from importlib.metadata import version
import json
import sys

from gate2 import trial
from gate2.fixtures import SIGNATURE, TEST, encode

CURRENCY = "currency:mismatch"
SIGNATURES = frozenset((CURRENCY, SIGNATURE, "rate:invalid", "reference:digits_only"))
SETTINGS_FILE = trial.APP / "settings.json"


def metadata():
    return {"settings": json.loads(SETTINGS_FILE.read_bytes()), "library": version("pydantic")}


def batch(payload):
    trial.use_probe()
    before = trial.fingerprint()
    observed = trial.runs(payload, module="gate3.trial")
    return {"before": before, "after": trial.fingerprint(), "runs": observed, **metadata()}


def checkpoint(index, lower=False, *, currency=None):
    if lower or currency is not None:
        settings = metadata()["settings"]
        settings["currency"] = "inr" if lower else currency
        SETTINGS_FILE.write_bytes(encode(settings))
    return {**trial.checkpoint(index), **metadata()}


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
        fresh = trial.runs(new, module="gate3.trial")
        historic = trial.runs(old, module="gate3.trial")
        checks = trial.check_preservation(trial.invalid_references(new), new)
        checks.pop("upgraded_library")
        checks["library_unchanged"] = version("pydantic") == library
        unchanged = (trial.fingerprint() == patched and json.loads(SETTINGS_FILE.read_bytes()) == patched_settings)
    finally:
        SETTINGS_FILE.write_bytes(before)
    removed = trial.runs(new, module="gate3.trial")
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
    data = json.loads(base64.b64decode(raw) if verb in {"batch", "prove", "settings_proof"} else raw)
    if verb == "one":
        result = trial.one(TEST["trip"], data, extra_signatures=(CURRENCY,))
    elif verb == "checkpoint":
        result = checkpoint(**data)
    elif verb == "initial_clean":
        result = initial_clean()
    elif verb == "prove":
        result = trial.prove(**data)
    elif verb == "settings_proof":
        result = settings_proof(**data)
    else:
        result = batch(data)
    print(encode(result).decode())
