"""Local Gate 2 reservations, independent of Gate 1's evidence and budget."""

from contextlib import closing
from math import ceil
import sqlite3
from time import time

from gate1.budget import SPRITE_HOURLY
from gate1.sprites import GateError

CAP = 300_000
SETUP_SECONDS = 480
CASE_SECONDS = 360
TEARDOWN_SECONDS = 60
ALLOWANCES = {"setup": 20_000, "case": 12_000, "teardown": 5_000}
PROCESS_SECONDS = .85
FINGERPRINT_PAIR_SECONDS = .5


def estimate(seconds, kind):
    return ceil(seconds * 2 * SPRITE_HOURLY / 3600) + ALLOWANCES[kind]


def projection():
    # Measured Gate 1 means for fork, start, delete, reset, Box and trial calls.
    # Allow five seconds per fork for checks and .5 seconds per before/after fingerprint pair.
    open_and_delete = 2.41 + 3.46 + 4.37 + 5
    verdict_seconds = (5 * open_and_delete + 5 * 7.08 + 10 * (1.22 + FINGERPRINT_PAIR_SECONDS)
                       + 30 * PROCESS_SECONDS + 6 * 1.54 + 1.77)
    complete_seconds = verdict_seconds + open_and_delete + 1.22 + 9 * PROCESS_SECONDS + 2 * FINGERPRINT_PAIR_SECONDS + 1.77 + 2.16
    return {"verdict_seconds": ceil(verdict_seconds * 1.2), "full_seconds": ceil(complete_seconds * 1.2),
            "four_case_reservation": estimate(SETUP_SECONDS, "setup") + 4 * estimate(CASE_SECONDS, "case")
            + estimate(TEARDOWN_SECONDS, "teardown")}


class Ledger:
    def __init__(self, path):
        self.path = path
        with closing(self.connection()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS reservations (id TEXT PRIMARY KEY, kind TEXT, started REAL, "
                       "deadline REAL, estimate INTEGER, settled INTEGER)")

    def connection(self):
        return sqlite3.connect(self.path, timeout=20)

    def reserve(self, operation, kind, seconds):
        with closing(self.connection()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            observed = db.execute("SELECT deadline, settled FROM reservations WHERE id=?", (operation,)).fetchone()
            if observed:
                if observed[1] is not None or observed[0] <= time():
                    raise GateError("the operation no longer has an active time reservation")
                return observed[0]
            active = db.execute("SELECT count(*) FROM reservations WHERE settled IS NULL AND kind != 'teardown'").fetchone()[0]
            if active and kind != "teardown":
                raise GateError("another Gate 2 reservation is unresolved")
            total = db.execute("SELECT coalesce(sum(coalesce(settled, estimate)),0) FROM reservations").fetchone()[0]
            deadline, planned = time() + seconds, estimate(seconds, kind)
            held_cleanup = estimate(TEARDOWN_SECONDS, "teardown") if kind != "teardown" else 0
            if kind != "teardown" and total + planned + held_cleanup > CAP:
                raise GateError("the estimated cumulative Gate 2 spend would exceed $0.30")
            db.execute("INSERT INTO reservations VALUES (?, ?, ?, ?, ?, NULL)", (operation, kind, time(), deadline, planned))
        return deadline

    def settle(self, operation):
        with closing(self.connection()) as db, db:
            value = db.execute("SELECT kind,started,settled FROM reservations WHERE id=?", (operation,)).fetchone()
            if value and value[2] is None:
                db.execute("UPDATE reservations SET settled=? WHERE id=?", (estimate(max(0, time() - value[1]), value[0]), operation))

    def total(self):
        with closing(self.connection()) as db:
            return db.execute("SELECT coalesce(sum(coalesce(settled,estimate)),0) FROM reservations").fetchone()[0]
