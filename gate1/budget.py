"""Conservative Gate 1 estimates across runs, in millionths of a US dollar."""

from datetime import datetime, timezone
import json
from math import ceil

from core_logic import RUNS_REQUIRED
from gate1.sprites import GateError, MAX_CPUS, MAX_DISK_GB, MAX_RAM_GB

APPROVED_TOTAL = 250_000
# Fly list prices. Count hot and cold storage and full CPU/RAM even when a
# Sprite sleeps. The rate also covers the disk of a fork pending verification.
SPRITE_HOURLY = MAX_CPUS * 38_500 + MAX_RAM_GB * 21_875 + MAX_DISK_GB * (683 + 27)
STORAGE_REQUEST_MICROUSD = 5  # Fly lists $1 per 200,000 storage requests.
STORAGE_REQUEST_ALLOWANCE = {1: 2_000, 2: 5_000}
MODEL_ALLOWANCE = 1_000  # The capped GPT-OSS 20B completion and its prompt.


def estimate(seconds, slots, *, storage_requests=None):
    requests = STORAGE_REQUEST_ALLOWANCE[slots] if storage_requests is None else storage_requests
    return MODEL_ALLOWANCE + requests * STORAGE_REQUEST_MICROUSD + ceil(seconds * slots * SPRITE_HOURLY / 3600)


def max_live_minutes(prior):
    remaining_for_runtime = APPROVED_TOTAL - prior - estimate(0, 2)
    return max(0, remaining_for_runtime * 60 // (2 * SPRITE_HOURLY))


def dollars(microusd):
    return f"{microusd / 1_000_000:.6f}"


def journal(path):
    try:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        if any(not isinstance(row, dict) or "event" not in row for row in rows):
            raise ValueError
    except (ValueError, OSError):
        raise GateError(f"cannot read Gate 1 budget evidence in {path.name}") from None
    return rows


def previous_spend(directory):
    total = 0
    for path in directory.glob("*.jsonl"):
        rows = journal(path)
        reservations = [row for row in rows if row["event"] == "spend_reserved"]
        settlements = [row for row in rows if row["event"] == "spend_estimated"]
        if not reservations and not settlements and not any(row["event"] == "intend_create" for row in rows):
            continue
        if len(reservations) != 1 or len(settlements) != 1:
            raise GateError(f"unsettled Gate 1 estimate in {path.name}; verify cleanup before another run")
        recorded = settlements[0].get("estimated_microusd")
        if type(recorded) is not int or recorded < 0:
            raise GateError(f"invalid Gate 1 spend estimate in {path.name}")
        total += recorded
    return total


def reserve(evidence, seconds, slots):
    prior = previous_spend(evidence.path.parent)
    proposed = estimate(seconds, slots)
    if prior + proposed > APPROVED_TOTAL:
        raise GateError(f"estimated total ${dollars(prior + proposed)} exceeds $0.25 across Gate 1 runs")
    evidence.record("spend_reserved", estimated_microusd=proposed, estimated_usd=dollars(proposed),
                    storage_request_allowance=STORAGE_REQUEST_ALLOWANCE[slots],
                    prior_estimated_usd=dollars(prior), prior_estimated_microusd=prior,
                    total_if_used_estimated_usd=dollars(prior + proposed))
    return prior, proposed


def settle(evidence):
    rows = journal(evidence.path)
    if any(row["event"] == "spend_estimated" for row in rows):
        return
    reservations = [row for row in rows if row["event"] == "spend_reserved"]
    if not reservations:
        return
    if not any(row["event"] == "cleanup" and row.get("verified") is True for row in rows):
        raise GateError("cleanup has not verified removal of every Sprite in the spend estimate")
    starts, ends, fly_estimates = {}, {}, {}
    for row in rows:
        if row["event"] == "intend_create":
            starts[row["sprite"]] = datetime.fromisoformat(row["time_utc"])
        elif row["event"] == "sprite_absent":
            ends[row["sprite"]] = datetime.fromisoformat(row["time_utc"])
        elif row["event"] == "fly_sprite_spend_estimate":
            fly_estimates[row["sprite"]] = row["estimated_cents"]
    if starts.keys() - ends.keys() or any(ends[name] < start for name, start in starts.items()):
        raise GateError("incomplete or inconsistent Sprite lifetime evidence")
    seconds = sum((ends[name] - start).total_seconds() for name, start in starts.items())
    observed_fly = sum(fly_estimates.values()) * 10_000
    current = max(estimate(seconds, 1, storage_requests=reservations[0]["storage_request_allowance"]),
                  observed_fly + MODEL_ALLOWANCE) if starts else 0
    total = reservations[0]["prior_estimated_microusd"] + current
    evidence.record("spend_estimated", estimated_microusd=current, estimated_usd=dollars(current),
                    cumulative_estimated_usd=dollars(total),
                    fly_reported_sprite_estimates_usd=dollars(observed_fly) if fly_estimates else None,
                    remaining_budget_estimated_usd=dollars(max(0, APPROVED_TOTAL - total)),
                    budget_exceeded=total > APPROVED_TOTAL,
                    sprite_seconds=round(seconds, 3), settled_at=datetime.now(timezone.utc).isoformat())
    return total


def live_work(rounds, *, native_reset):
    """Nominal counts for the verified two-history fixture, including the pilot."""
    # A round visits four app snapshots and nine pairs in upgrade-first,
    # or two app snapshots and six pairs in service-first.
    case_forks = 4 * rounds["upgrade_first"] + 2 * rounds["service_first"]
    case_trials = RUNS_REQUIRED * (9 * rounds["upgrade_first"] + 6 * rounds["service_first"])
    resets = 1 + case_trials - case_forks
    return {
        "forks": 1 + case_forks + len(rounds) + (0 if native_reset else resets),
        "resets": resets if native_reset else 0,
        "trials": case_trials + 1,
        "repairs": len(rounds),
        "checkpoints": 6,
        "restores": 2,
        "policy_changes": 3,
    }


def project_live_seconds(*, elapsed, work, native_reset, reset, probe_open, probe_delete, test,
                         checkpoint, box, restore, policy, cleanup):
    """Apply observed pilot times to the exact remaining operation counts."""
    forks = work["forks"] - (1 if native_reset else 2)
    resets = work["resets"] - int(native_reset)
    trials = work["trials"] - 1
    # Each repair command includes three loopback checks. The first fork,
    # reset, trial, checkpoint, restore and policy change are already elapsed.
    rate_floor = max(0, (forks - 1) // 8) * 60
    checks = max(rate_floor, forks * (probe_open + probe_delete) + resets * reset
                 + (trials + 3 * work["repairs"]) * test)
    prep = ((work["checkpoints"] - 1) * (checkpoint + box) + (work["restores"] - 1) * restore
            + (work["policy_changes"] - 1) * policy)
    return ceil(elapsed + 1.20 * (checks + prep) + cleanup)
