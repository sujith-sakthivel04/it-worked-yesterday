"""Durable, replayable state machine for the single Gate 2 Upgrade-day case."""

import base64
from contextlib import closing
import json
import re
import sqlite3
from subprocess import TimeoutExpired
from time import monotonic, time

from core_logic import combine, investigate
from gate1.connectors import ConnectorError
from gate1.sprites import GateError
from gate2.adapter import accepted, rejection
from gate2.diagnostics import error_record
from gate2.fixtures import CHECKPOINTS, PROOFS, REPLY_NAMES, REPLY_PATH, SIGNATURE, TEST, digest, encode, reply

STATES = ("LISTENING", "CONFIRMING", "FREEZING", "REPRODUCING", "SCANNING", "COMPARING", "FIXING", "PROVING")
TERMINAL = {"CLOSED", "CANNOT_REPRODUCE", "NOT_SURE", "FAILED", "CANCELLED"}
MAX_ATTEMPTS = 6
ATTEMPT_RESULTS = {
    "not allowed: Raise": "Rejected before running: raise is not allowed. Do not validate. Pass unusual values to original_read_rate, which rejects them.",
    "not allowed: import": "Rejected before running: the only import allowed is: from .reader import read_rate as original_read_rate",
    "not allowed: attribute": "Rejected before running: the only method allowed is .get on a local name. Copy with dict(payload).",
    "not allowed: private or reserved local name": "Rejected before running: a local name starts with an underscore or reuses a built-in name.",
    "not allowed: keyword": 'Rejected before running: keyword arguments are not allowed. Copy with dict(payload), then assign copy["reference"].',
    "adapter length limit": "Rejected before running: the code is longer than 15 lines or 1200 characters.",
    "new_reply": "Ran, but new_reply still failed with reference:string_type. The value was not converted before original_read_rate was called.",
    "old_reply": "Ran, but old_reply stopped working.",
    "reject_invalid": "Ran, but an invalid reference was accepted.",
    "expected JSON code string": "No valid JSON reply with a code string was received.",
    "proposal_interrupted": "The attempt was interrupted before its result was recorded.",
}


def attempt_result(check):
    if check in ATTEMPT_RESULTS:
        return ATTEMPT_RESULTS[check]
    if check in PROOFS or check == "fingerprint":
        return f"Ran, but the {check} check failed."
    return f"Rejected before running: {check}"


def repair_history(attempts):
    failed = [row for row in attempts if row["failed_check"] is not None]
    return [{"code": row.get("code", "")[:1200], "result": attempt_result(row["failed_check"])}
            for row in failed[-3:]]


class Store:
    def __init__(self, path):
        self.path = path
        with closing(self.connection()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS cases (id TEXT PRIMARY KEY, state TEXT, data TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS probes (case_id TEXT, name TEXT PRIMARY KEY)")
            db.execute("CREATE TABLE IF NOT EXISTS metrics (case_id TEXT, kind TEXT, total INTEGER, UNIQUE(case_id, kind))")

    def connection(self):
        return sqlite3.connect(self.path, timeout=20)

    def start(self, case_id, complaint, confirmed):
        with closing(self.connection()) as db, db:
            db.execute("INSERT OR IGNORE INTO cases VALUES (?, ?, ?)", (case_id, "LISTENING", encode({
                "complaint": complaint, "confirmed": confirmed, "events": [], "pairs": {}, "attempts": [], "started_at": time(),
            }).decode()))

    def load(self, case_id):
        with closing(self.connection()) as db:
            row = db.execute("SELECT state, data FROM cases WHERE id=?", (case_id,)).fetchone()
        if not row:
            raise GateError("case was not found")
        return row[0], json.loads(row[1])

    def save(self, case_id, state, data):
        with closing(self.connection()) as db, db:
            db.execute("UPDATE cases SET state=?, data=? WHERE id=?", (state, encode(data).decode(), case_id))

    def allocate_probe(self, case_id, prefix):
        with closing(self.connection()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            index = db.execute("SELECT count(*) FROM probes WHERE case_id=?", (case_id,)).fetchone()[0] + 1
            name = f"{prefix}{index}"
            db.execute("INSERT INTO probes VALUES (?, ?)", (case_id, name))
        return name

    def probes(self, case_id):
        with closing(self.connection()) as db:
            return [row[0] for row in db.execute("SELECT name FROM probes WHERE case_id=?", (case_id,))]

    def count(self, case_id, kind, amount=1):
        with closing(self.connection()) as db, db:
            db.execute("INSERT INTO metrics VALUES (?, ?, ?) ON CONFLICT(case_id,kind) "
                       "DO UPDATE SET total=total+excluded.total", (case_id, kind, amount))

    def metrics(self, case_id):
        with closing(self.connection()) as db:
            values = dict(db.execute("SELECT kind,total FROM metrics WHERE case_id=?", (case_id,)))
        return {kind: values.get(kind, 0) for kind in ("forks", "resets", "runs")}


def batch_result(batch):
    before = batch.get("before")
    if not isinstance(before, str) or not re.fullmatch(r"[0-9a-f]{64}", before) or before != batch.get("after"):
        return "?"
    return combine([(row.get("result"), row.get("signature")) for row in batch.get("runs", [])])


def qualified(result):
    verdict = result.get("verdict", {})
    return (result.get("state") == "CLOSED" and verdict.get("verdict") == "both_together"
            and list(verdict.get("cells", [])) == list("PPPF")
            and list(verdict.get("became_fragile", [])) == [2, 2] and list(verdict.get("failure_began", [])) == [5, 5]
            and all(result.get("proofs", {}).get(name) is True for name in PROOFS) and bool(result.get("box_case_id")))


class Case:
    def __init__(self, case_id, store, lab, box, model, manifest, original, *, secret="", observe=lambda *_: None):
        self.id, self.store, self.lab, self.box, self.model = case_id, store, lab, box, model
        self.manifest, self.original, self.secret, self.observe = manifest, original, secret, observe
        self.replies = None
        self.state, self.data = store.load(case_id)

    def run(self):
        cleanup_ok = True
        try:
            self.lab.cleanup()
            while self.state not in TERMINAL:
                if monotonic() >= self.lab.deadline:
                    self.advance("FAILED", "The case has a time budget.", "Checked the deadline.", "The deadline elapsed.")
                    break
                self.observe(self.state, "before")
                getattr(self, self.state.lower())()
        except KeyboardInterrupt:
            self.advance("CANCELLED", "The owner may stop the case.", "Interrupted the active step.", "The case was cancelled.")
        except (ConnectorError, GateError, KeyError, OSError, TypeError, ValueError) as exc:
            error = error_record(self.state, exc, self.secret)
            self.data.setdefault("errors", []).append(error)
            self.advance("FAILED", "The current step needs verified evidence.", "Ran the required operation.",
                         f"{error['step']} stopped ({error['error_code']}). {error['message']}")
        finally:
            try:
                self.lab.cleanup()
            except (GateError, OSError) as exc:
                self.data.setdefault("errors", []).append(error_record("case.cleanup", exc, self.secret))
                cleanup_ok = False
        if not cleanup_ok:
            self.advance("FAILED", "The run needs verified probe cleanup.", "Tried to remove the case probes.",
                         "Probe cleanup could not be verified.")
        return self.publish()

    def advance(self, next_state, think, tried, found):
        self.observe(self.state, "mid")
        self.data["events"].append({"step": self.state, "i_think": think, "i_tried": tried, "i_found": found,
                                    "elapsed_seconds": round(time() - self.data["started_at"], 3)})
        self.state = next_state
        self.store.save(self.id, self.state, self.data)
        self.observe(self.state, "after")

    def listening(self):
        self.advance("CONFIRMING", "A diagnostic test can turn the complaint into evidence.", "Recorded the complaint.",
                     "The complaint is ready for test selection.")

    def confirming(self):
        chosen = self.model.choose(self.data["complaint"])
        if chosen != {"type": self.data["confirmed"]} or chosen != {"type": TEST["type"]}:
            self.advance("NOT_SURE", "The test must match the owner's confirmation.", "Asked Groq to select a test.",
                         "It did not select the confirmed test supported by this day.")
            return
        self.data["test"] = TEST
        self.advance("FREEZING", "The confirmed test can measure settlement balances.", "Asked Groq to select a test.",
                     "Groq selected the confirmed settle_total test.")

    def recordings(self):
        if self.replies is not None:
            return self.replies
        values = []
        for index, entry in enumerate(self.manifest):
            blob = self.box.download(entry["box_id"])
            if digest(blob) != entry["sha256"]:
                raise ValueError("recording archive mismatch")
            archive = json.loads(blob)
            payload = archive["reply"]
            body = base64.b64decode(archive["body_b64"], validate=True)
            if (archive["request"] != REPLY_PATH or archive["status"] != 200 or archive["media_type"] != "application/json"
                    or digest(body) != archive["body_sha256"] or encode(json.loads(body)) != encode(payload)
                    or encode(payload) != encode(reply(REPLY_NAMES[index]))):
                raise ValueError("recording body mismatch")
            values.append(payload)
        self.replies = values
        return values

    def freezing(self):
        self.replies = None  # Start with an empty process-local recording cache.
        try:
            if [entry["checkpoint"] for entry in self.manifest] != list(CHECKPOINTS):
                raise ValueError("checkpoint manifest mismatch")
            self.recordings()
        except (ConnectorError, KeyError, OSError, TypeError, ValueError) as exc:
            self.data.setdefault("errors", []).append(error_record("FREEZING", exc, self.secret))
            self.advance("NOT_SURE", "Each checkpoint needs its recorded reply.", "Downloaded and checked the Box recordings.",
                         "A recording was missing, inconsistent, or unreadable.")
            return
        self.data["checkpoints"] = self.manifest
        self.advance("REPRODUCING", "The prepared today checkpoint is the frozen copy.", "Retrieved all six recordings from Box.",
                     "Archive hashes and request-body hashes matched.")

    def pair_key(self, app, source):
        return f"{self.manifest[app]['checkpoint']}:{self.manifest[source]['sha256']}"

    def measure(self, app, sources):
        pairs = dict.fromkeys(self.data["pairs"])
        missing = []
        for index in sources:
            key = self.pair_key(app, index)
            if key not in pairs:
                missing.append((key, index))
                pairs[key] = None
        if not missing:
            return
        replies = self.recordings()
        checkpoint = self.manifest[app]["checkpoint"]
        with self.lab.open(checkpoint) as probe:
            for key, index in missing:
                batch = probe.run("batch", replies[index])
                if "error" in batch:
                    self.data.setdefault("errors", []).append({"case_state": self.state, **batch["error"]})
                self.data["pairs"][key] = {"checkpoint": checkpoint, "reply_checkpoint": self.manifest[index]["checkpoint"],
                                           "reply_sha256": self.manifest[index]["sha256"], "test_sha256": digest(encode(TEST)),
                                           "result": batch_result(batch), "batch": batch}
                self.store.save(self.id, self.state, self.data)

    def reproducing(self):
        today = len(CHECKPOINTS) - 1
        # Hold today's fork for the distinct historical reply once the fault reproduces.
        key = self.pair_key(today, today)
        if key not in self.data["pairs"] or self.data["pairs"][key]["result"] == "F":
            self.measure(today, [today, today - 1])
        evidence = self.data["pairs"][self.pair_key(today, today)]
        result = evidence["result"]
        runs = evidence["batch"].get("runs", [])
        if result == "F" and all(row["signature"] == SIGNATURE for row in runs):
            self.data["failure_signature"] = SIGNATURE
            next_state, finding = "SCANNING", "All three trials reproduced the same reference failure."
        elif result == "P":
            next_state, finding = "CANNOT_REPRODUCE", "All three trials passed."
        else:
            next_state, finding = "NOT_SURE", "The complaint did not produce three matching observations."
        self.advance(next_state, "The complaint should reproduce on the frozen checkpoint.",
                     "Ran the test three times against today's recording.", finding)

    def decision(self, *, collect=False):
        today = len(CHECKPOINTS) - 1

        def lookup(app, source):
            key = self.pair_key(app, source)
            if collect and key not in self.data["pairs"]:
                self.measure(app, [app, today])
            return self.data["pairs"].get(key, {}).get("result", "?")

        return investigate(len(CHECKPOINTS), lookup, [entry["sha256"] for entry in self.manifest])

    def scanning(self):
        observed = self.decision(collect=True)
        finding = "No jointly passing baseline was verified." if observed.get("baseline") is None else (
            f"The latest jointly passing copy was checkpoint {observed['baseline'] + 1}."
        )
        self.advance("COMPARING", "Earlier checkpoints can separate fragility from the failure.",
                     "Walked backward with each checkpoint's reply and today's reply.", finding)

    def comparing(self):
        result = self.data["verdict"] = self.decision()
        self.advance("FIXING" if result["verdict"] == "both_together" else "NOT_SURE",
                     "The four cells can separate the two changes.", "Classified the measured cells with the corrected logic.",
                     f"The verdict was {result['verdict']}.")

    def fixing(self):
        attempts = self.data["attempts"]
        if len(attempts) >= MAX_ATTEMPTS:
            self.advance("FAILED", "A repair must meet every check.", "Reviewed the recorded attempts.",
                         "No proposed adapter passed within six attempts.")
            return
        verdict = self.data["verdict"]
        replies = self.recordings()
        earlier_attempts = repair_history(attempts)
        attempt = {"number": len(attempts) + 1, "failed_check": "proposal_interrupted", "code": ""}
        attempts.append(attempt)
        self.store.save(self.id, self.state, self.data)
        try:
            source = self.model.propose(self.original, replies[verdict["old_reply"]], replies[-1],
                                        self.data["failure_signature"], earlier_attempts)
        except (ConnectorError, TimeoutExpired, OSError, TypeError, ValueError, KeyError, IndexError) as exc:
            self.data.setdefault("errors", []).append(error_record("FIXING", exc, self.secret))
            source = None
        if isinstance(source, str) and self.secret and self.secret in source:
            attempt["code"] = "[redacted]"
            rule = "not allowed: credential"
        else:
            source = source if isinstance(source, str) and source.strip() else None
            attempt["code"] = source or ""
            rule = rejection(source)
        if rule:
            attempt["failed_check"] = rule
        self.store.save(self.id, self.state, self.data)
        if rule:
            self.advance("FIXING", "An adapter must stay inside the allowlist.", "Checked Groq's proposal before execution.",
                         f"The adapter was rejected. {rule}.")
            return
        self.data["candidate"] = source
        self.advance("PROVING", "A narrow adapter might accept both valid reply formats.", "Checked the proposed adapter syntax.",
                     "The proposal passed policy and is ready for an isolated probe.")

    def proving(self):
        replies = self.recordings()
        verdict = self.data["verdict"]
        source = self.data["candidate"]
        if not accepted(source):
            raise GateError("stored adapter no longer passes policy")
        attempt = self.data["attempts"][-1]
        if "proof" not in attempt:
            with self.lab.open(CHECKPOINTS[-1]) as probe:
                attempt["proof"] = probe.run("prove", {"code": source, "old": replies[verdict["old_reply"]], "new": replies[-1]})
            if "error" in attempt["proof"]:
                self.data.setdefault("errors", []).append({"case_state": self.state, **attempt["proof"]["error"]})
            self.store.save(self.id, self.state, self.data)
        proof = attempt["proof"]
        checks = proof.get("checks", {})
        failed = next((name for name in PROOFS if checks.get(name) is not True), None)
        if proof.get("fingerprint_unchanged") is not True:
            failed = "fingerprint"
        attempt["failed_check"] = failed
        self.data.pop("candidate")
        if failed:
            self.advance("FIXING", "The repair must preserve behavior and the prepared day.", "Ran the seven proof checks.",
                         f"The adapter failed {failed}.")
            return
        self.data.update(fix=source, proofs=checks)
        self.advance("CLOSED", "A compatible repair should survive all seven checks.",
                     "Tested both replies and removed the adapter for the final check.", "All seven checks passed.")

    def publish(self):
        if "closed_metrics" not in self.data:
            self.data["events"].append({"step": self.state, "i_think": "The outcome needs a durable record.",
                                        "i_tried": "Assembled the available evidence for Box.",
                                        "i_found": f"The case ended in {self.state}.",
                                        "elapsed_seconds": round(time() - self.data["started_at"], 3)})
            self.data.update(closed_metrics=self.store.metrics(self.id), seconds=round(time() - self.data["started_at"], 3))
            self.store.save(self.id, self.state, self.data)
        artifact = {"case_id": self.id, "state": self.state, **self.data}
        if not self.data.get("box_case_id"):
            file_id = self.box.upload(f"iwy-gate2-case-{self.id}.json", encode(artifact))
            self.data["box_case_id"] = file_id
            self.store.save(self.id, self.state, self.data)
        return {**artifact, "box_case_id": self.data["box_case_id"]}
