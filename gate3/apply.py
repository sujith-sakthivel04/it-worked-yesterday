"""Put a proven fix into a running copy of today, show that it works, and take it out again on request."""

from time import sleep

from gate2.fixtures import digest, encode, reply
from gate2.trial import verdict
from gate3.investigate import measure, possible_replies, steady
from gate3.rename import moves
from gate3.scenario import service_reply

DECIDE_SECONDS = 45
BUSY_SECONDS = 15  # Someone else is waiting for the only worker.
WORK = ("poster", "new_expense")


class NotApplicable(ValueError):
    pass


def plan(selection, proof):
    """What to change, taken only from the finished case. Nothing here comes from the visitor's request."""
    passed = next((row for row in proof.get("attempts", ()) if row.get("failed_check", "") is None), None)
    if passed is None or not proof.get("checks") or not all(proof["checks"].values()):
        raise NotApplicable("This case has no proven fix.")
    if proof.get("outlook"):
        old, new = proof["replies"]["old"], proof["replies"]["new"]
    else:
        old, new = reply("string"), service_reply(selection["choice"], selection["typed"])
        if new is None or proof["reply_hashes"][-1] != digest(encode(new)):
            raise NotApplicable("The saved reply doesn't match this case.")
    change = {"key": passed["key"], "value": passed["previous"]} if "key" in passed else {"code": passed["code"], "moved": moves(old, new) or {}}
    return {"old": old, "new": new, "change": change}


def result_of(value, name="runs"):
    rows = value.get(name) or []
    return verdict(rows) if rows else "?"


def work_kept(value):
    return all(value.get("work", {}).get(name) is True for name in WORK)


class Application:
    def __init__(self, lab, emit, check, decide, *, pause=sleep):
        self.lab, self.emit, self.check, self.decide, self.pause = lab, emit, check, decide, pause

    def phase(self, state, message, **fields):
        self.check()
        self.emit("state", state=state, message=message, **fields)

    def run(self, checkpoint, wanted):
        old, new, change = wanted["old"], wanted["new"], wanted["change"]
        self.phase("OPENING", "I am opening a copy of today for you.")
        with steady(self.lab, checkpoint, self.check) as probe:
            self.emit("computers", opened=1, position=checkpoint)
            self.check()
            before = measure(probe, "show", new, self.check)
            first = result_of(before)
            self.emit("applied", step="before", result=first, kept=work_kept(before))
            if first != "F":
                return self.ended("unverified", "This copy did not fail the way the case did, so I changed nothing.")
            self.phase("APPLYING", "I am putting the fix in.")
            after = probe.run("apply", {"old": old, "new": new, "change": change}, fresh=False)
            works = result_of(after) == "P" and result_of(after, "old_runs") == "P" and work_kept(after)
            self.emit("applied", step="after", result=result_of(after), old=result_of(after, "old_runs"), kept=work_kept(after),
                      files=[name for name in after.get("changed", []) if isinstance(name, str)][:3])
            if not works or len(after.get("changed", [])) != 1:
                return self.ended("rejected", "The fix did not hold on this copy, so I threw the copy away. The shared app didn't change.")
            self.phase("DECIDING", "The fix is in. Keep it, or undo it.")
            choice = self.decide(self.check, self.pause)
            if choice == "undo":
                self.phase("UNDOING", "I am restarting the computer from its saved copy.")
                undone = measure(probe, "undone", new, self.check)
                same = isinstance(before.get("before"), str) and undone.get("before") == before["before"]
                self.emit("applied", step="undone", result=result_of(undone), same=same, kept=work_kept(undone))
                if not same or result_of(undone) != "F":
                    return self.ended("unverified", "I could not confirm that every file went back. This copy is deleted, and the shared app didn't change.")
                return self.ended("undone", "Undone. Every file is exactly as it was before the fix.")
            return self.guard(probe, new, change.get("moved") or {}, choice)

    def guard(self, probe, new, moved, choice):
        """A new version went live, so check it without being asked."""
        self.phase("GUARDING", "A new version is running. I am checking it without being asked.")
        tried = []
        for name, (label, payload) in possible_replies(new if type(new.get("reference")) is str else {**new, "reference": str(new.get("reference"))}).items():
            if name not in ("number", "empty", "letters"):
                continue
            self.check()
            result = result_of(probe.run("again", {"payload": payload, "moved": moved}, fresh=False))
            tried.append({"reply": name, "label": label, "result": result})
            self.emit("guarded", reply=name, label=label, result=result)
        crash = [row["label"] for row in tried if row["result"] == "F"]
        unsure = any(row["result"] == "?" for row in tried)
        said = ("I couldn't finish the guard's checks." if unsure else
                "The guard found " + str(len(crash)) + (" reply" if len(crash) == 1 else " replies") + " that would still be refused." if crash else
                "The guard found nothing that would break it.")
        return self.ended("kept", ("You kept the fix. " if choice == "keep" else "You didn't choose, so the fix stayed in. ") + said, guard=tried)

    @staticmethod
    def ended(outcome, message, **more):
        return {"outcome": outcome, "message": message, **more}
