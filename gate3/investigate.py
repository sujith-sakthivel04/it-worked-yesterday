"""Measure sealed checkpoints and recordings without knowing the visitor's choices."""

from time import monotonic

from core_logic import investigate
from gate2.adapter import rejection
from gate2.case import MAX_ATTEMPTS, batch_result, repair_history
from gate2.fixtures import PROOFS, TEST
from gate3.scenario import sensitive
from gate3.trial import SIGNATURES

MESSAGES = {
    "cannot_reproduce": "Settle-up worked in all three attempts on today's copy.",
    "not_sure": "I could not verify enough evidence to tell what broke settle-up.",
    "outside_change": "The old app also broke with today's reply. The reply changed, and the old reply still works today.",
    "either_one": "Undoing only your change is not enough. The old app fails with today's reply, and today's app fails with the old reply.",
    "your_change": "Today's app fails with both replies. The earlier app works with both.",
    "both_together": "The earlier app accepts today's reply, and today's app accepts the earlier reply. Together the changes broke settle-up.",
}


class Cancelled(Exception):
    pass


def differences(old, new):
    return [{"field": name, "before": old.get(name), "after": new.get(name),
             "was_present": name in old, "is_present": name in new}
            for name in sorted(old.keys() | new.keys())
            if name not in old or name not in new or type(old[name]) is not type(new[name]) or old[name] != new[name]]


class Investigator:
    def __init__(self, lab, model, original, emit, check, secret=""):
        self.lab, self.model, self.original, self.emit, self.check = lab, model, original, emit, check
        self.secret = secret
        self.measurements = []
        self.attempts = []
        self.opened = 0
        self.cache = {}
        self.shown = set()
        self.snapshot_metadata = {}

    def phase(self, state, message):
        self.check()
        self.emit("state", state=state, message=message)
        self.check()

    def opened_probe(self, position):
        self.opened += 1
        self.emit("computers", opened=self.opened, position=position + 1)
        self.check()

    def read(self, position, index):
        self.check()
        recording = self.recordings[index]
        key = position, recording.sha256 if recording else None
        if key not in self.cache:
            self.collect(position, index)
        row = self.cache[key]
        self.send_measurement(position, index, row)
        return row["result"]

    def send_measurement(self, position, index, row):
        lanes = (["own", "today"] if index == position == self.today else
                 ["own"] if index == position else ["today"] if index == self.today else [])
        for lane in lanes:
            if (position, lane) in self.shown:
                continue
            self.shown.add((position, lane))
            self.emit("measurement", position=position + 1, lane=lane, result=row["result"],
                      seconds=row["seconds"], signature=row["signature"])

    def collect(self, position, requested):
        indices = ([self.today, *range(self.today - 1, -1, -1)] if position == self.today
                   else [position, self.today, requested])
        if self.recordings[requested] is None:
            self.cache[position, None] = self.observe(position, requested, None)
            return
        self.check()
        with self.lab.open(self.checkpoints[position]) as probe:
            self.opened_probe(position)
            for index in indices:
                self.check()
                record = self.recordings[index]
                key = position, record.sha256 if record else None
                if key not in self.cache:
                    self.cache[key] = self.observe(position, index, probe)
                self.send_measurement(position, index, self.cache[key])
                if position == self.today and index == self.today and self.cache[key]["result"] != "F":
                    break
        self.emit("computer_closed", position=position + 1)

    def observe(self, position, index, probe):
        recording = self.recordings[index]
        measured_at = monotonic()
        batch = probe.run("batch", recording.payload) if probe and recording else {}
        self.check()
        runs = batch.get("runs", [])
        result = batch_result(batch)
        signature = runs[0]["signature"] if result == "F" else None
        if result == "F" and signature not in SIGNATURES:
            result, signature = "?", None
        if result != "?" and isinstance(batch.get("settings"), dict) and isinstance(batch.get("library"), str):
            self.snapshot_metadata[position] = (batch["settings"], batch["library"])
        evidence = {"position": position + 1, "reply_position": index + 1,
                    "reply_sha256": recording.sha256 if recording else None, "result": result,
                    "signature": signature, "seconds": round(monotonic() - measured_at, 3),
                    "probe": batch.get("probe"),
                    "runs": [{"result": row.get("result") if row.get("result") in ("P", "F", "?") else "?",
                              "signature": row.get("signature") if row.get("signature") in SIGNATURES else None,
                              "seconds": row.get("seconds")} for row in runs]}
        self.measurements.append(evidence)
        return evidence

    def run(self, checkpoints, recordings, complaint):
        self.checkpoints, self.recordings = checkpoints, recordings
        self.today = len(checkpoints) - 1
        self.phase("REPRODUCING", "I am testing today's copy three times with the recorded reply.")
        start = monotonic()
        result = self.read(self.today, self.today)
        if result == "F":
            self.phase("SCANNING", "I am walking back through both reply lanes.")
        decision = investigate(len(checkpoints), self.read, [record.sha256 if record else None for record in recordings])
        failure_began = [index + 1 for index in decision.get("failure_began") or ()]
        self.phase("COMPARING", "I have compared the measured results.")
        name = decision["verdict"]
        classification = round(monotonic() - start, 3)
        cells = list(decision.get("cells", []))
        if cells:
            self.emit("grid", cells=cells)
        self.emit("verdict", verdict=name, message=MESSAGES[name], seconds=classification)
        details = {}
        message = MESSAGES[name]
        if name in {"both_together", "your_change"}:
            outcome = self.repair(name, decision)
            details.update(outcome)
            message += (" The repair passed all seven checks and preserved today's work." if outcome.get("checks")
                        else " I did not find a repair that passed every check.")
        elif name == "outside_change":
            old, new = recordings[decision["old_reply"]].payload, recordings[-1].payload
            details["reply_difference"] = differences(old, new)
            details["replies"] = {"old": old, "new": new}
        elif name == "not_sure":
            details["missing_evidence"] = ("Today's reply was not recorded." if recordings[-1] is None else
                                           "One or more required runs could not be verified.")
            message += " " + details["missing_evidence"]
        elif name == "cannot_reproduce":
            details["missing_evidence"] = "No repeatable failure was observed."
        return {"verdict": name, "message": message, "verdict_seconds": classification, "cells": cells,
                "failure_began": failure_began,
                "attempts": self.attempts, "measurements": self.measurements, "opened": self.opened,
                "reply_hashes": [entry.sha256 if entry else None for entry in recordings], **details}

    def settings_candidates(self, old_position):
        if old_position not in self.snapshot_metadata or self.today not in self.snapshot_metadata:
            return []
        before, _ = self.snapshot_metadata[old_position]
        after, library = self.snapshot_metadata[self.today]
        observed = before
        last_changed = {}
        for position in sorted(index for index in self.snapshot_metadata if index > old_position):
            settings, _ = self.snapshot_metadata[position]
            for key in settings.keys() & observed.keys():
                if type(settings[key]) is not type(observed[key]) or settings[key] != observed[key]:
                    last_changed[key] = position
            observed = settings
        keys = [key for key in before.keys() & after.keys()
                if type(after[key]) is not type(before[key]) or after[key] != before[key]]
        return [(key, before[key], library) for key in sorted(keys, key=lambda key: (-last_changed.get(key, 0), key))]

    def repair(self, name, decision):
        self.phase("FIXING", "I am looking for one narrow repair.")
        old = self.recordings[decision["old_reply"]].payload
        new = self.recordings[-1].payload
        signature = self.cache[self.today, self.recordings[-1].sha256]["signature"]
        adapter = name == "both_together"
        candidates = range(MAX_ATTEMPTS) if adapter else self.settings_candidates(decision["old_app"])[:MAX_ATTEMPTS]
        required = PROOFS if adapter else tuple("library_unchanged" if key == "upgraded_library" else key for key in PROOFS)
        for candidate in candidates:
            self.check()
            attempt = {"number": len(self.attempts) + 1}
            self.attempts.append(attempt)
            args = {"old": old, "new": new}
            if adapter:
                # Use only completed attempts as feedback. The new attempt has no result yet.
                try:
                    code = self.model.propose(self.original, old, new, signature, repair_history(self.attempts[:-1]))
                except Exception:
                    code = None
                self.check()
                blocked = isinstance(code, str) and sensitive(code, self.secret)
                rule = "not allowed: credential or address" if blocked else rejection(code)
                attempt["code"] = "[redacted]" if blocked else code if isinstance(code, str) else ""
                if rule:
                    attempt["failed_check"] = rule
                    self.emit("fix_attempt", number=attempt["number"], result="rejected", failed_check=rule)
                    continue
                args["code"] = code
            else:
                key, previous, library = candidate
                attempt.update(key=key, previous=previous)
                args.update(key=key, previous=previous, library=library, signature=signature)
            self.phase("PROVING", "I am checking the repair on a clean copy of today.")
            with self.lab.open(self.checkpoints[self.today]) as probe:
                self.opened_probe(self.today)
                proof = probe.run("prove" if adapter else "settings_proof", args)
            self.emit("computer_closed", position=self.today + 1)
            self.check()
            checks = proof.get("checks", {})
            same = proof.get("fingerprint_unchanged") is True
            for key in required:
                value = checks.get(key)
                self.emit("proof_check", attempt=attempt["number"], check=key, passed=value if type(value) is bool else None)
            failed = next((key for key in required if checks.get(key) is not True), None)
            if not same:
                failed = "fingerprint"
            attempt.update(failed_check=failed, proof={k: proof[k] for k in (
                "checks", "runs", "probe", "fingerprint_unchanged") if k in proof})
            self.emit("fix_attempt", number=attempt["number"], result="rejected" if failed else "passed",
                      failed_check=failed)
            if not failed:
                self.emit("fixed_grid", cells=["P", "P"])
                return {"checks": {key: checks[key] for key in required}, "fixed_cells": ["P", "P"],
                        "balances_cents": TEST["balances_cents"],
                        "fix": {"kind": "adapter"} if adapter else {"kind": "setting", "key": candidate[0], "value": candidate[1]}}
            self.phase("FIXING", "I am trying another narrow repair.")
        return {}
