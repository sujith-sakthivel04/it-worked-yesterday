"""Persistent admissions, cancellation, event cursors, and cost reservations."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hmac import compare_digest
import json
from secrets import token_hex, token_urlsafe
import sqlite3
from time import time

from gate2.fixtures import digest, encode
from gate2.spend import estimate
from gate3.scenario import lock_choice

CASE_SECONDS = 300
CASE_ESTIMATE = estimate(CASE_SECONDS, "case")
GATE_CAP = 300_000
SETUP_ALLOWANCE = 66_000
IDLE_ALLOWANCE = 80_000
CLEANUP_ALLOWANCE = 15_000
CASE_BUDGET = GATE_CAP - SETUP_ALLOWANCE - IDLE_ALLOWANCE - CLEANUP_ALLOWANCE
DAILY_LIMIT = CASE_BUDGET // CASE_ESTIMATE
MAX_WAITING = 5
CONFIRM_SECONDS = 120


class QueueError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Queue:
    def __init__(self, path, *, clock=time, daily=DAILY_LIMIT, cost=CASE_ESTIMATE, budget=CASE_BUDGET,
                 total_budget=None):
        self.path, self.clock = path, clock
        self.daily, self.cost, self.budget = daily, cost, budget
        self.total_budget = budget if total_budget is None else total_budget
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, visitor TEXT NOT NULL, cancel_hash TEXT NOT NULL,
                selection TEXT NOT NULL, lock_code TEXT NOT NULL, complaint TEXT NOT NULL,
                created REAL NOT NULL, queued REAL, started REAL, closed REAL, state TEXT NOT NULL,
                cancel INTEGER NOT NULL DEFAULT 0, result TEXT)""")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS visitor_active ON jobs(visitor) WHERE closed IS NULL")
            db.execute("""CREATE TABLE IF NOT EXISTS events (
                case_id TEXT NOT NULL, seq INTEGER NOT NULL, value TEXT NOT NULL, PRIMARY KEY (case_id, seq))""")
            db.execute("CREATE TABLE IF NOT EXISTS budget (day TEXT PRIMARY KEY, cases INTEGER NOT NULL, estimate INTEGER NOT NULL)")

    @contextmanager
    def transaction(self, *, write=True):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db

    def event(self, db, case_id, kind, **fields):
        seq = db.execute("SELECT coalesce(max(seq),0)+1 FROM events WHERE case_id=?", (case_id,)).fetchone()[0]
        db.execute("INSERT INTO events VALUES(?,?,?)", (case_id, seq, encode(
            {"seq": seq, "type": kind, "at": self.clock(), **fields}).decode()))

    def expiry(self, db, now):
        stale = db.execute("SELECT id FROM jobs WHERE closed IS NULL AND state IN ('LISTENING','CONFIRMING') AND created<=?",
                           (now - CONFIRM_SECONDS,)).fetchall()
        for row in stale:
            self.close(db, row["id"], "CANCELLED", {"message": "The case expired before the test was confirmed."})

    def remaining(self, db, now):
        day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
        row = db.execute("SELECT cases,estimate FROM budget WHERE day=?", (day,)).fetchone()
        cases, estimated = tuple(row) if row else (0, 0)
        total = db.execute("SELECT coalesce(sum(estimate),0) FROM budget").fetchone()[0]
        return day, max(0, min(self.daily - cases, (self.budget - estimated) // self.cost,
                               (self.total_budget - total) // self.cost))

    def create(self, visitor, day, choice, raw, complaint):
        now = self.clock()
        case_id, secret = token_hex(20), token_urlsafe(32)
        selection, code = lock_choice(day, choice, raw)
        with self.transaction() as db:
            self.expiry(db, now)
            if db.execute("SELECT 1 FROM jobs WHERE visitor=? AND closed IS NULL", (visitor,)).fetchone():
                raise QueueError(409, "You already have an active case.")
            active = db.execute("SELECT count(*) FROM jobs WHERE closed IS NULL").fetchone()[0]
            if active >= MAX_WAITING + 1:
                raise QueueError(429, "The queue is full. You can watch a recorded case.")
            date, available = self.remaining(db, now)
            if not available:
                raise QueueError(429, "Today's case budget is used up. You can watch a recorded case.")
            db.execute("""INSERT INTO budget VALUES(?,1,?) ON CONFLICT(day)
                       DO UPDATE SET cases=cases+1, estimate=estimate+excluded.estimate""", (date, self.cost))
            db.execute("""INSERT INTO jobs(id,visitor,cancel_hash,selection,lock_code,complaint,created,state)
                       VALUES(?,?,?,?,?,?,?,'LISTENING')""",
                       (case_id, visitor, digest(secret.encode()), encode(selection).decode(), code, complaint, now))
            self.event(db, case_id, "state", state="LISTENING", message="I am choosing a test for the complaint.")
        return case_id, secret

    def choose(self, case_id, supported, failure=None):
        with self.transaction() as db:
            self.expiry(db, self.clock())
            job = self.get(db, case_id)
            if job["state"] == "LISTENING":
                if supported:
                    db.execute("UPDATE jobs SET state='CONFIRMING' WHERE id=?", (case_id,))
                    self.event(db, case_id, "state", state="CONFIRMING",
                               message="I will check the settle-up balances. Does that match your complaint?")
                else:
                    self.close(db, case_id, "NOT_SURE", {"message": failure or
                               "I could not match that complaint to the supported settle-up test."})

    def get(self, db, case_id):
        row = db.execute("SELECT * FROM jobs WHERE id=?", (case_id,)).fetchone()
        if row is None:
            raise QueueError(404, "I could not find that case.")
        return row

    def confirm(self, case_id, visitor):
        with self.transaction() as db:
            row = self.get(db, case_id)
            if row["visitor"] != visitor:
                raise QueueError(404, "I could not find that case.")
            if (row["state"] == "CONFIRMING" and row["created"] > self.clock() - CONFIRM_SECONDS):
                db.execute("UPDATE jobs SET state='QUEUED',queued=? WHERE id=?", (self.clock(), case_id))
                self.event(db, case_id, "state", state="QUEUED", message="The confirmed case is in the queue.")
            elif row["state"] == "CONFIRMING":
                self.close(db, case_id, "CANCELLED", {"message": "The case expired before the test was confirmed."})
        return self.public(case_id, 0)

    def cancel(self, case_id, secret):
        with self.transaction() as db:
            row = self.get(db, case_id)
            if not compare_digest(digest(secret.encode()), row["cancel_hash"]):
                raise QueueError(403, "This cancellation secret does not match the case.")
            if row["closed"] is None and not row["cancel"]:
                db.execute("UPDATE jobs SET cancel=1 WHERE id=?", (case_id,))
                if row["started"] is None:
                    self.close(db, case_id, "CANCELLED", {"message": "The case was cancelled."})
                else:
                    self.event(db, case_id, "cancelling", message="I am stopping the case and closing its computer.")
        return self.public(case_id, 0)

    def claim(self):
        with self.transaction() as db:
            now = self.clock()
            self.expiry(db, now)
            row = db.execute("SELECT * FROM jobs WHERE started IS NOT NULL AND closed IS NULL").fetchone()
            if row:
                return dict(row), True
            row = db.execute("SELECT * FROM jobs WHERE state='QUEUED' ORDER BY queued,rowid LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE jobs SET started=?,state='FREEZING' WHERE id=?", (now, row["id"]))
                return dict(self.get(db, row["id"])), False
        return None, False

    def pending(self):
        with self.transaction() as db:
            self.expiry(db, self.clock())
            return db.execute("SELECT 1 FROM jobs WHERE closed IS NULL AND (state='QUEUED' OR started IS NOT NULL)").fetchone() is not None

    def cancelled(self, case_id):
        with self.transaction(write=False) as db:
            return bool(self.get(db, case_id)["cancel"])

    def emit(self, case_id, kind, **fields):
        with self.transaction() as db:
            if kind == "state":
                db.execute("UPDATE jobs SET state=? WHERE id=?", (fields["state"], case_id))
            self.event(db, case_id, kind, **fields)

    def close(self, db, case_id, state, result):
        result = result.copy()
        row = self.get(db, case_id)
        if row["closed"] is not None:
            return
        if row["started"] is not None:
            result["seconds"] = round(self.clock() - row["started"], 3)
        db.execute("UPDATE jobs SET closed=?,state=?,result=? WHERE id=?",
                   (self.clock(), state, encode(result).decode(), case_id))
        self.event(db, case_id, "state", state=state, message=result["message"])

    def finish(self, case_id, state, result):
        with self.transaction() as db:
            self.close(db, case_id, state, result)

    def health(self):
        with self.transaction() as db:
            now = self.clock()
            self.expiry(db, now)
            count = db.execute("SELECT count(*) FROM jobs WHERE state='QUEUED'").fetchone()[0]
            return {"queue_length": count, "cases_left_today": self.remaining(db, now)[1]}

    def public(self, case_id, since, *, proof=False):
        with self.transaction() as db:
            self.expiry(db, self.clock())
            row = self.get(db, case_id)
            if proof and row["closed"] is None:
                raise QueueError(409, "Proof is available when the case ends.")
            waiting = db.execute("SELECT id FROM jobs WHERE state='QUEUED' ORDER BY queued,rowid").fetchall()
            place = next((i for i, item in enumerate(waiting, 1) if item["id"] == case_id), None)
            if row["state"] == "CONFIRMING":
                place = len(waiting) + 1
            result = {"id": case_id, "state": row["state"], "lock_code": row["lock_code"], "queue_place": place,
                      "test": "settle_total" if row["state"] not in ("LISTENING", "NOT_SURE") else None}
            if row["closed"] is not None:
                terminal = json.loads(row["result"])
                result.update(reveal=json.loads(row["selection"]), message=terminal["message"])
                if proof:
                    result["proof"] = terminal
                else:
                    result.update({key: terminal[key] for key in ("verdict", "verdict_seconds", "seconds", "cells",
                                  "fixed_cells", "fix", "reply_difference", "missing_evidence") if key in terminal})
            result["events"] = [json.loads(event[0]) for event in db.execute(
                "SELECT value FROM events WHERE case_id=? AND seq>? ORDER BY seq", (case_id, since))]
            return result
