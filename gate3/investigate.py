"""Measure sealed checkpoints and recordings without knowing the visitor's choices."""

from contextlib import contextmanager
import sys
from time import monotonic

from core_logic import investigate
from gate2.adapter import rejection
from gate2.case import MAX_ATTEMPTS, batch_result, repair_history
from gate2.fixtures import PROOFS, SIGNATURE, TEST, digest, encode
from gate3.memory import pattern
from gate3.rename import editable, moves, written
from gate3.scenario import Recording, sensitive
from gate3.trial import SIGNATURES

AI_ATTEMPTS = 3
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


class ComputerUnavailable(Exception):
    """The platform declined a temporary computer before evidence was collected."""


@contextmanager
def steady(lab, checkpoint, check):
    """Open a computer. One failed start or one failed delete is tried again, because clouds hiccup."""
    for last in (False, True):
        manager = lab.open(checkpoint)
        try:
            probe = manager.__enter__()
            break
        except (Cancelled, ComputerUnavailable, TimeoutError):
            raise
        except Exception:
            if last:
                raise
            check()
    try:
        yield probe
    except BaseException:
        if not manager.__exit__(*sys.exc_info()):
            raise
    else:
        try:
            manager.__exit__(None, None, None)
        except Exception:
            lab.cleanup()


def measure(probe, action, data, check):
    """Run one measurement. If the computer never answered, restart it and ask once more. A real result is never repeated."""
    result = probe.run(action, data)
    if set(result) - {"probe"} == {"error"}:
        check()
        result = probe.run(action, data)
    return result


def differences(old, new):
    return [{"field": name, "before": old.get(name), "after": new.get(name),
             "was_present": name in old, "is_present": name in new}
            for name in sorted(old.keys() | new.keys())
            if name not in old or name not in new or type(old[name]) is not type(new[name]) or old[name] != new[name]]


def possible_replies(reply):
    """Ways an outside service could change this reply without telling anyone. Only made-up values are used."""
    reference = reply.get("reference")
    changes = {
        "number": ("The reference becomes a number", {"reference": int(reference)}
                   if isinstance(reference, str) and reference.isascii() and reference.isdecimal() else None),
        "letters": ("The reference gains letters", {"reference": "A12"}),
        "rate_text": ("The rate becomes text", {"rate": str(reply["rate"])} if "rate" in reply else None),
        "empty": ("The reference is left empty", {"reference": None}),
        "extra": ("A new field appears", {"provider": "north"}),
    }
    return {name: (label, {**reply, **change}) for name, (label, change) in changes.items() if change is not None}


class Investigator:
    def __init__(self, lab, model, original, emit, check, secret="", *, memory=None, ahead=False):
        self.lab, self.model, self.original, self.emit, self.check = lab, model, original, emit, check
        self.secret = secret
        self.memory, self.ahead = memory, ahead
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
        with steady(self.lab, self.checkpoints[position], self.check) as probe:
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
        batch = measure(probe, "batch", recording.payload, self.check) if probe and recording else {}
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
            # A field that only got a new name can be read again without guessing. Other outside changes are left alone.
            if moves(old, new):
                outcome = self.repair(name, decision)
                details.update(outcome)
                message += (" A field was only renamed, so I added an adapter. It passed all seven checks." if outcome.get("checks")
                            else " I did not find a repair that passed every check.")
        elif name == "not_sure":
            details["missing_evidence"] = ("Today's reply was not recorded." if recordings[-1] is None else
                                           "One or more required runs could not be verified.")
            message += " " + details["missing_evidence"]
        elif name == "cannot_reproduce":
            details["missing_evidence"] = "No repeatable failure was observed."
            if self.ahead:
                details.update(self.look_ahead())
        return {"verdict": name, "message": message, "verdict_seconds": classification, "cells": cells,
                "failure_began": failure_began,
                "attempts": self.attempts, "measurements": self.measurements, "opened": self.opened,
                "reply_hashes": [entry.sha256 if entry else None for entry in recordings], **details}

    def pick_replies(self, options):
        """Always try the reference as a number. The AI picks two more, and a fixed pair is used if it can't."""
        first = [name for name in ("number",) if name in options]
        rest = {name: label for name, (label, _) in options.items() if name not in first}
        try:
            answer = self.model.look_ahead(self.original, self.recordings[self.today].payload, rest)
            chosen = list(dict.fromkeys(name for name in answer if isinstance(name, str) and name in rest))[:2]
        except Exception:
            chosen = []
        by_ai = bool(chosen)
        return first + (chosen or list(rest)[:2]), by_ai

    def try_replies(self, position, names, *, with_today=False):
        """Run possible replies on one clean copy, and today's reply as well when it is still needed."""
        with steady(self.lab, self.checkpoints[position], self.check) as probe:
            self.opened_probe(position)
            for name in names:
                self.check()
                index = self.futures[name]
                row = self.cache[position, self.recordings[index].sha256] = self.observe(position, index, probe)
                self.emit("forecast", position=position + 1, reply=name, label=self.options[name][0], result=row["result"])
            key = position, self.recordings[self.today].sha256
            if with_today and key not in self.cache:
                self.check()
                self.cache[key] = self.observe(position, self.today, probe)
        self.emit("computer_closed", position=position + 1)

    def outcome(self, position, name):
        return self.cache[position, self.recordings[self.futures[name]].sha256]["result"]

    def look_ahead(self):
        """Today's app works. Find out which later replies would break it, and since which copy."""
        found = {"outlook": {"result": "unfinished", "tried": []}}
        try:
            self.explore(found)
        except Cancelled:
            raise
        except Exception:
            # The proven answer stands. An unfinished look ahead never becomes a claim.
            found["outlook"]["unfinished"] = True
        self.emit("outlook", **found["outlook"])
        return found

    def explore(self, found):
        outlook, today = found["outlook"], self.today
        reply = self.recordings[today].payload
        self.phase("LOOKING", "Today's app works. I am testing replies the service could send later.")
        self.options = possible_replies(reply)
        names, by_ai = self.pick_replies(self.options)
        self.recordings = list(self.recordings)
        self.futures = {}
        for name in names:
            self.futures[name] = len(self.recordings)
            payload = self.options[name][1]
            self.recordings.append(Recording(digest(encode(payload)), payload))
        self.emit("forecast_plan", replies=[self.options[name][0] for name in names], by_ai=by_ai)
        outlook["picked_by_ai"] = by_ai
        self.try_replies(today, names)
        broken = [name for name in names if self.outcome(today, name) == "F"]
        outlook["tried"] = [{"reply": name, "label": self.options[name][0], "result": self.outcome(today, name)} for name in names]
        if not broken:
            outlook["result"] = "unfinished" if any(row["result"] == "?" for row in outlook["tried"]) else "steady"
            return
        self.phase("LOOKING", "One of them breaks today's app. I am checking whether an older copy accepts it.")
        self.try_replies(0, broken, with_today=True)
        for row in outlook["tried"]:
            if row["reply"] in broken:
                row["first_copy"] = self.outcome(0, row["reply"])
        mine = [name for name in broken if self.outcome(0, name) == "P"]
        if not mine:
            outlook["result"] = "unfinished" if any(self.outcome(0, name) == "?" for name in broken) else "exposed"
            return
        name = mine[0]
        accepts, breaks = 0, today
        while breaks - accepts > 1:
            middle = (accepts + breaks) // 2
            self.try_replies(middle, [name], with_today=True)
            result = self.outcome(middle, name)
            if result == "?":
                return
            accepts, breaks = (middle, breaks) if result == "P" else (accepts, middle)
        outlook.update(result="fragile", reply=name, label=self.options[name][0], since=breaks + 1,
                       signature=self.cache[today, self.recordings[self.futures[name]].sha256]["signature"])
        found["reply_difference"] = differences(reply, self.options[name][1])
        found["replies"] = {"old": reply, "new": self.options[name][1]}
        old, new = self.snapshot_metadata.get(accepts), self.snapshot_metadata.get(breaks)
        if old and new and old[1] != new[1]:
            outlook["library"] = [old[1], new[1]]
        cells = [self.cache[accepts, self.recordings[today].sha256]["result"], "P", "P", "F"]
        found["cells"] = cells
        self.emit("grid", cells=cells)
        self.emit("fragile", since=breaks + 1, label=outlook["label"], library=outlook.get("library"))
        later = self.futures[name]
        signature = self.cache[today, self.recordings[later].sha256]["signature"]
        if signature == SIGNATURE:
            found.update(self.mend(True, reply, self.options[name][1], signature, ()))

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
        old = self.recordings[decision["old_reply"]].payload
        new = self.recordings[-1].payload
        signature = self.cache[self.today, self.recordings[-1].sha256]["signature"]
        adapter = name != "your_change"
        candidates = () if adapter else self.settings_candidates(decision["old_app"])[:MAX_ATTEMPTS]
        return self.mend(adapter, old, new, signature, candidates)

    def suggest(self, old, new, signature, moved):
        """Adapters to test, best first: one that worked before, a few from the AI, and one written by fixed rules."""
        saved = self.memory.recall(pattern(old, new, signature)) if self.memory else None
        if saved:
            self.emit("recalled", case=saved["case"], saved=saved["saved"])
            yield saved["code"], {"by": "memory", "remembered": {"case": saved["case"], "saved": saved["saved"]}}
        for _ in range(AI_ATTEMPTS):
            try:
                code = self.model.propose(self.original, old, new, signature, repair_history(self.attempts),
                                          **({"moved": moved} if moved else {}))
            except Exception:
                self.emit("notice", message="The AI couldn't be reached. I'll use the fixed rules instead.")
                break
            yield code, {"by": "ai"}
        yield written(moved), {"by": "rules"}

    def mend(self, adapter, old, new, signature, candidates):
        self.phase("FIXING", "I am looking for one narrow repair.")
        moved = moves(old, new) or {}
        shape = pattern(old, new, signature)
        required = PROOFS if adapter else tuple("library_unchanged" if key == "upgraded_library" else key for key in PROOFS)
        for candidate in self.suggest(old, new, signature, moved) if adapter else candidates:
            self.check()
            attempt = {"number": len(self.attempts) + 1}
            self.attempts.append(attempt)
            args = {"old": old, "new": new}
            if adapter:
                code, origin = candidate
                attempt.update(origin)
                blocked = isinstance(code, str) and sensitive(code, self.secret)
                rule = "not allowed: credential or address" if blocked else rejection(code, editable(moved))
                attempt["code"] = "[redacted]" if blocked else code if isinstance(code, str) else ""
                if rule:
                    attempt["failed_check"] = rule
                    self.emit("fix_attempt", number=attempt["number"], result="rejected", failed_check=rule)
                    continue
                args.update(code=code, moved=moved, signature=signature)
            else:
                key, previous, library = candidate
                attempt.update(key=key, previous=previous)
                args.update(key=key, previous=previous, library=library, signature=signature)
            self.phase("PROVING", "I am checking the repair on a clean copy of today.")
            with steady(self.lab, self.checkpoints[self.today], self.check) as probe:
                self.opened_probe(self.today)
                proof = measure(probe, "prove" if adapter else "settings_proof", args, self.check)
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
                if adapter and self.memory and "remembered" not in attempt and self.memory.keep(shape, attempt["code"]):
                    self.emit("remembered")
                return {"checks": {key: checks[key] for key in required}, "fixed_cells": ["P", "P"],
                        "balances_cents": TEST["balances_cents"],
                        "fix": {"kind": "adapter"} if adapter else {"kind": "setting", "key": candidate[0], "value": candidate[1]}}
            self.phase("FIXING", "I am trying another narrow repair.")
        return {}
