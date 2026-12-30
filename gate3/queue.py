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
AI_DAILY_LIMIT = 40
CLEANUP_LIMIT = 5
APPLY_COST = estimate(180, "case")
APPLY_LIMIT = 3  # Times one case's fix can be put in.


class QueueError(ValueError):
    def __init__(self, status, message, *, field=None):
        super().__init__(message)
        self.status = status
        self.field = field


class Queue:
    def __init__(self, path, *, clock=time, daily=DAILY_LIMIT, cost=CASE_ESTIMATE, budget=CASE_BUDGET,
                 total_budget=None, ai_daily=AI_DAILY_LIMIT):
        self.path, self.clock = path, clock
        self.daily, self.cost, self.budget = daily, cost, budget
        self.total_budget = budget if total_budget is None else total_budget
        self.ai_daily = ai_daily
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, visitor TEXT NOT NULL, cancel_hash TEXT NOT NULL,
                selection TEXT NOT NULL, lock_code TEXT NOT NULL, complaint TEXT NOT NULL,
                created REAL NOT NULL, queued REAL, started REAL, closed REAL, state TEXT NOT NULL,
                cancel INTEGER NOT NULL DEFAULT 0, result TEXT,
                kind TEXT NOT NULL DEFAULT 'case', source TEXT, decision TEXT, decide_by REAL, cost INTEGER,
                restarts INTEGER NOT NULL DEFAULT 0)""")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS visitor_active ON jobs(visitor) WHERE closed IS NULL")
            db.execute("""CREATE TABLE IF NOT EXISTS events (
                case_id TEXT NOT NULL, seq INTEGER NOT NULL, value TEXT NOT NULL, PRIMARY KEY (case_id, seq))""")
            db.execute("CREATE TABLE IF NOT EXISTS budget (day TEXT PRIMARY KEY, cases INTEGER NOT NULL, estimate INTEGER NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS ai_choices (day TEXT PRIMARY KEY, requests INTEGER NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS worker_health (
                id INTEGER PRIMARY KEY CHECK(id=1), failures INTEGER NOT NULL, retry_at REAL NOT NULL)""")
            db.execute("INSERT OR IGNORE INTO worker_health VALUES (1,0,0)")
            db.execute("CREATE TABLE IF NOT EXISTS admissions_seal (id INTEGER PRIMARY KEY CHECK(id=1))")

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
        day = self.utc_day(now)
        row = db.execute("SELECT cases,estimate FROM budget WHERE day=?", (day,)).fetchone()
        cases, estimated = tuple(row) if row else (0, 0)
        total = db.execute("SELECT coalesce(sum(estimate),0) FROM budget").fetchone()[0]
        return day, max(0, min(self.daily - cases, (self.budget - estimated) // self.cost,
                               (self.total_budget - total) // self.cost))

    @staticmethod
    def utc_day(at):
        return datetime.fromtimestamp(at, timezone.utc).date().isoformat()

    @staticmethod
    def worker_status(db):
        return db.execute("SELECT failures,retry_at FROM worker_health WHERE id=1").fetchone()

    def ready(self):
        with self.transaction(write=False) as db:
            return self.admitting(db)

    def admitting(self, db):
        return (self.worker_status(db)["failures"] < CLEANUP_LIMIT
                and db.execute("SELECT 1 FROM admissions_seal").fetchone() is None)

    def seal_admissions(self):
        with self.transaction() as db:
            db.execute("INSERT OR IGNORE INTO admissions_seal VALUES (1)")
            return db.execute("SELECT coalesce(sum(estimate),0) FROM budget").fetchone()[0]

    def cleanup_failed(self, case_id):
        with self.transaction() as db:
            failures = self.worker_status(db)["failures"] + 1
            retry_at = self.clock() + min(60, 5 * 2 ** min(failures - 1, CLEANUP_LIMIT))
            db.execute("UPDATE worker_health SET failures=?,retry_at=? WHERE id=1", (failures, retry_at))
            if failures >= CLEANUP_LIMIT:
                self.close(db, case_id, "FAILED", {"message": "I could not close the computer. The worker has stopped taking cases."})
                waiting = db.execute("SELECT id FROM jobs WHERE closed IS NULL AND started IS NULL").fetchall()
                for row in waiting:
                    self.close(db, row["id"], "FAILED", {"message": "The worker is unavailable. Watch a recorded case."})
            else:
                self.event(db, case_id, "notice", message="I could not close the computer yet. I will try again.")

    def cleanup_succeeded(self):
        with self.transaction() as db:
            db.execute("UPDATE worker_health SET failures=0,retry_at=0 WHERE id=1 AND failures<?", (CLEANUP_LIMIT,))

    def can_claim(self, db, now):
        status = self.worker_status(db)
        return status["failures"] < CLEANUP_LIMIT and status["retry_at"] <= now

    def create(self, visitor, day, choice, raw, complaint):
        now = self.clock()
        case_id, secret = token_hex(20), token_urlsafe(32)
        selection, code = lock_choice(day, choice, raw)
        with self.transaction() as db:
            self.expiry(db, now)
            if not self.admitting(db):
                raise QueueError(503, "The case worker is unavailable. You can watch a recorded case.")
            if db.execute("SELECT 1 FROM jobs WHERE visitor=? AND closed IS NULL", (visitor,)).fetchone():
                raise QueueError(409, "You already have an active case.")
            active = db.execute("SELECT count(*) FROM jobs WHERE closed IS NULL").fetchone()[0]
            if active >= MAX_WAITING + 1:
                raise QueueError(429, "The queue is full. You can watch a recorded case.")
            date, available = self.remaining(db, now)
            if not available:
                raise QueueError(429, "Today's case budget is used up. You can watch a recorded case.")
            choices = db.execute("SELECT requests FROM ai_choices WHERE day=?", (date,)).fetchone()
            if choices and choices["requests"] >= self.ai_daily:
                raise QueueError(429, "Today's limit for choosing tests is used up. You can watch a recorded case.")
            db.execute("""INSERT INTO ai_choices VALUES(?,1) ON CONFLICT(day)
                       DO UPDATE SET requests=requests+1""", (date,))
            db.execute("""INSERT INTO budget VALUES(?,1,?) ON CONFLICT(day)
                       DO UPDATE SET cases=cases+1, estimate=estimate+excluded.estimate""", (date, self.cost))
            db.execute("""INSERT INTO jobs(id,visitor,cancel_hash,selection,lock_code,complaint,created,state)
                       VALUES(?,?,?,?,?,?,?,'LISTENING')""",
                       (case_id, visitor, digest(secret.encode()), encode(selection).decode(), code, complaint, now))
            self.event(db, case_id, "state", state="LISTENING", message="I am choosing a test for the complaint.")
        return case_id, secret

    def apply(self, source, visitor):
        """Queue one more computer for a fix that a finished case already proved."""
        from gate3.apply import NotApplicable, plan

        now = self.clock()
        case_id, secret = token_hex(20), token_urlsafe(32)
        with self.transaction() as db:
            self.expiry(db, now)
            row = self.get(db, source)
            if row["visitor"] != visitor or row["kind"] != "case":
                raise QueueError(404, "I could not find that case.")
            if row["closed"] is None:
                raise QueueError(409, "The fix is ready when the case ends.")
            try:
                plan(json.loads(row["selection"]), json.loads(row["result"]))
            except (KeyError, NotApplicable):
                raise QueueError(409, "This case has no proven fix to put in.") from None
            if not self.admitting(db):
                raise QueueError(503, "The case worker is unavailable. Try again later.")
            if db.execute("SELECT 1 FROM jobs WHERE visitor=? AND closed IS NULL", (visitor,)).fetchone():
                raise QueueError(409, "You already have an active case.")
            if db.execute("SELECT count(*) FROM jobs WHERE source=? AND started IS NOT NULL", (source,)).fetchone()[0] >= APPLY_LIMIT:
                raise QueueError(429, "You've put this fix in three times. Start a new case to see more.")
            if db.execute("SELECT count(*) FROM jobs WHERE closed IS NULL").fetchone()[0] >= MAX_WAITING + 1:
                raise QueueError(429, "The queue is full. Try again in a few minutes.")
            date = self.utc_day(now)
            spent = db.execute("SELECT coalesce(sum(estimate),0), coalesce(sum(CASE WHEN day=? THEN estimate END),0) FROM budget", (date,)).fetchone()
            if spent[0] + APPLY_COST > self.total_budget or spent[1] + APPLY_COST > self.budget:
                raise QueueError(429, "Today's budget is used up. The case above still shows the proof.")
            db.execute("""INSERT INTO budget VALUES(?,0,?) ON CONFLICT(day)
                       DO UPDATE SET estimate=estimate+excluded.estimate""", (date, APPLY_COST))
            db.execute("""INSERT INTO jobs(id,visitor,cancel_hash,selection,lock_code,complaint,created,queued,state,kind,source,cost)
                       VALUES(?,?,?,?,?,?,?,?,'QUEUED','apply',?,?)""",
                       (case_id, visitor, digest(secret.encode()), row["selection"], row["lock_code"], row["complaint"], now, now, source, APPLY_COST))
            self.event(db, case_id, "state", state="QUEUED", message="Your copy is next in line.")
        return case_id, secret

    def source(self, case_id):
        with self.transaction(write=False) as db:
            row = self.get(db, self.get(db, case_id)["source"])
            return json.loads(row["selection"]), json.loads(row["result"])

    def ask(self, case_id, seconds, busy_seconds):
        """Open the choice between keeping and undoing. It is shorter while someone else waits."""
        with self.transaction() as db:
            waiting = db.execute("SELECT count(*) FROM jobs WHERE state='QUEUED' AND closed IS NULL").fetchone()[0]
            until = self.clock() + (busy_seconds if waiting else seconds)
            db.execute("UPDATE jobs SET decide_by=? WHERE id=?", (until, case_id))
            self.event(db, case_id, "decide", by=until)
            return until

    def decision(self, case_id):
        with self.transaction(write=False) as db:
            return self.get(db, case_id)["decision"]

    def decide(self, case_id, secret, choice):
        with self.transaction() as db:
            row = self.get(db, case_id)
            if not compare_digest(digest(secret.encode()), row["cancel_hash"]):
                raise QueueError(403, "This secret does not match the case.")
            if row["state"] != "DECIDING" or row["closed"] is not None or row["decision"] not in (None, choice):
                raise QueueError(409, "The time to choose is over.")
            db.execute("UPDATE jobs SET decision=? WHERE id=?", (choice, case_id))
        return self.public(case_id, 0)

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
                               "I could not match that complaint to the supported settle-up test.",
                               "reason": "model_unavailable" if failure else "complaint_unmatched"})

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
            if not self.can_claim(db, now):
                return None, False
            row = db.execute("SELECT * FROM jobs WHERE started IS NOT NULL AND closed IS NULL").fetchone()
            if row:
                return dict(row), True
            row = db.execute("SELECT * FROM jobs WHERE state='QUEUED' ORDER BY queued,rowid LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE jobs SET started=?,state='FREEZING' WHERE id=?", (now, row["id"]))
                return dict(self.get(db, row["id"])), False
        return None, False

    def start_again(self, case_id):
        """A worker that died mid-case may start that case over, once."""
        with self.transaction() as db:
            row = self.get(db, case_id)
            if row["restarts"] or row["cancel"] or row["kind"] != "case":
                return False
            db.execute("UPDATE jobs SET restarts=1 WHERE id=?", (case_id,))
            self.event(db, case_id, "notice", message="The worker restarted. I am starting this case again on fresh computers.")
            return True

    def pending(self):
        with self.transaction() as db:
            now = self.clock()
            self.expiry(db, now)
            if not self.can_claim(db, now):
                return False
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
        else:
            db.execute("""UPDATE budget SET cases=max(0,cases-?),estimate=max(0,estimate-?) WHERE day=?""",
                       (row["kind"] == "case", row["cost"] or self.cost, self.utc_day(row["created"])))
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
            spent = db.execute("SELECT coalesce(sum(estimate),0) FROM budget").fetchone()[0]
            return {"queue_length": count, "cases_left_today": self.remaining(db, now)[1],
                    "cases_left_total": max(0, (self.total_budget - spent) // self.cost),
                    "estimated_case_spend_micros": spent}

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
                      "started_at": row["started"], "server_time": self.clock(),
                      "test": "settle_total" if row["state"] not in ("LISTENING", "NOT_SURE") else None}
            if row["kind"] == "apply":
                result.update(kind="apply", source=row["source"])
                if row["state"] == "DECIDING":
                    result["decide_by"] = row["decide_by"]
            if row["state"] == "CONFIRMING":
                result["confirm_by"] = row["created"] + CONFIRM_SECONDS
            if row["closed"] is not None:
                terminal = json.loads(row["result"])
                result.update(reveal=json.loads(row["selection"]), message=terminal["message"], complaint=row["complaint"])
                if "reason" in terminal:
                    result["reason"] = terminal["reason"]
                if proof:
                    result["proof"] = terminal
                else:
                    result.update({key: terminal[key] for key in ("verdict", "verdict_seconds", "seconds", "cells",
                                  "fixed_cells", "fix", "outcome", "guard", "reply_difference", "missing_evidence", "outlook") if key in terminal})
            result["events"] = [json.loads(event[0]) for event in db.execute(
                "SELECT value FROM events WHERE case_id=? AND seq>? ORDER BY seq", (case_id, since))]
            return result
