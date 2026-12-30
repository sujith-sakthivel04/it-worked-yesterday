"""Lifetime allowances and setup reservations for the judging deployment."""

from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from math import ceil
from time import time

from gate1.budget import SPRITE_HOURLY, dollars
from gate1.sprites import GateError, MAX_DISK_GB
from gate2.spend import estimate
from gate3.queue import CASE_ESTIMATE, CLEANUP_ALLOWANCE, SETUP_ALLOWANCE

MAX_CAP = 5_000_000
MAX_TTL = 240
MAX_DAILY_CASES = 40
MIN_SETUP = SETUP_ALLOWANCE
PROBES_PER_CASE = 24  # A normal case opens 6 or 7. Retries and one restart can add more.
COLD_PER_HOUR = 2 * MAX_DISK_GB * 27
AWAKE_EXTRA_PER_HOUR = 2 * SPRITE_HOURLY - COLD_PER_HOUR
CASE_CONTROLLER_COST = ceil((CASE_ESTIMATE - estimate(0, "case")) / 2)


def cap_micros(text):
    try:
        value = Decimal(text)
        micros = value * 1_000_000
        if not micros.is_finite() or not 0 < micros <= MAX_CAP or micros != micros.to_integral_value():
            raise ValueError
        return int(micros)
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Use a positive US dollar amount up to $5.00 with at most six decimal places.") from None


def idle_allowance(hours):
    # Both capped disks are charged cold throughout, with a 5% full awake allowance beyond case reservations.
    return (hours * (20 * COLD_PER_HOUR + AWAKE_EXTRA_PER_HOUR) + 19) // 20


def reserve_setup(ledger, operation, seconds, cap, idle):
    with closing(ledger.connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM reservations WHERE settled IS NULL AND kind != 'teardown'").fetchone():
            raise GateError("A previous setup reservation is still unresolved.")
        previous = db.execute("SELECT coalesce(sum(coalesce(settled,estimate)),0) FROM reservations").fetchone()[0]
        setup = max(MIN_SETUP, estimate(seconds, "setup"))
        case_budget = cap - previous - setup - idle - CLEANUP_ALLOWANCE
        if case_budget < CASE_ESTIMATE:
            raise GateError(f"Less than one case fits within the remaining ${dollars(cap)} budget.")
        now = time()
        deadline = now + seconds
        db.execute("INSERT INTO reservations VALUES(?,?,?,?,?,NULL)", (operation, "setup", now, deadline, setup))
        return deadline, case_budget


def persistent_limit_cents(label, idle, case_budget):
    amount = (MIN_SETUP + idle) // 2
    if label == "controller":
        amount += case_budget // CASE_ESTIMATE * CASE_CONTROLLER_COST
    return max(1, amount // 10_000)


def utc(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
