"""It Worked Yesterday: core decision logic. No Sprite calls in this file.

Results are always "P" (pass), "F" (fail) or "?" (unknown).
"""

RUNS_REQUIRED = 3


def combine(observations):
    """Turn repeated runs into one result.

    observations: list of (result, signature). The signature is a normalised
    reason for a failure, such as "reference:string_type", and None for a pass.
    """
    if len(observations) != RUNS_REQUIRED:
        return "?"
    if all(result == "P" and signature is None for result, signature in observations):
        return "P"
    if not all(result == "F" and isinstance(signature, str) and signature.strip()
               for result, signature in observations):
        return "?"
    return "F" if len({signature for _, signature in observations}) == 1 else "?"


def scan_two_lanes(n, with_own_reply, with_new_reply):
    """Walk back from today over checkpoints 0..n-1, where n-1 is today.

    Lane 1, own reply:   when did the current failure begin?
    Lane 2, today's reply: when did the app stop coping with that reply?

    last_good: latest checkpoint that passes with its own reply.
    baseline: latest checkpoint that passes both. Used for the experiment.
    last_compatible: latest pass for today's reply, even if its own reply failed.
    Both lanes end with an already verified failure at checkpoint n-1.
    """
    lane1, lane2 = {}, {}
    last_good = baseline = None
    for i in range(n - 2, -1, -1):
        lane1[i] = with_own_reply(i)
        lane2[i] = with_new_reply(i)
        if last_good is None and lane1[i] == "P":
            last_good = i
        if lane1[i] == "P" and lane2[i] == "P":
            baseline = i
            break
    # A previous outage can make the own-reply lane fail while this
    # checkpoint still accepts today's reply. Date each lane separately.
    last_compatible = max((i for i, value in lane2.items() if value == "P"),
                          default=None)
    # A missing own-reply observation could hide a joint pass too.
    ambiguous_pair = any(lane1[i] != "F" and lane2[i] != "F"
                         and "?" in (lane1[i], lane2[i]) for i in lane1)
    return {
        "last_compatible": last_compatible,
        "last_good": last_good,
        "failure_began": _bounds(last_good, lane1),
        "baseline": baseline,
        "became_fragile": _bounds(last_compatible, lane2),
        "fragility_known": baseline is not None or (not ambiguous_pair and "?" not in lane2.values()),
        "own_lane": lane1,
        "new_lane": lane2,
    }


def _bounds(good, lane):
    """(earliest, latest) checkpoint where the run of failures can begin."""
    if good is None:
        return None
    unknown = [i for i, result in lane.items() if i > good and result == "?"]
    return good + 1, max(unknown) + 1 if unknown else good + 1


def verdict(old_old, old_new, today_old, today_new):
    """Arguments are app_reply, each "P", "F" or "?"."""
    cells = (old_old, old_new, today_old, today_new)
    if any(cell not in ("P", "F") for cell in cells):
        return "not_sure"
    if today_new == "P":
        return "cannot_reproduce"
    if old_old != "P":
        return "not_sure"
    return {
        ("P", "F"): "your_change",
        ("F", "P"): "outside_change",
        ("P", "P"): "both_together",
        ("F", "F"): "either_one",
    }[(old_new, today_old)]


def investigate(n, run, reply_ids):
    """run(checkpoint, reply) returns a combined result.

    reply is the index of the checkpoint whose recorded reply is replayed.
    reply_ids[i] is the hash of the reply recorded at checkpoint i.
    """
    today = n - 1
    today_new = run(today, today)
    if today_new != "F":
        name = "cannot_reproduce" if today_new == "P" else "not_sure"
        return {"verdict": name}
    found = scan_two_lanes(n, lambda i: run(i, i), lambda i: run(i, today))
    if found["last_good"] is None:
        return {"verdict": "not_sure", **found}

    old_app = found["baseline"]
    if old_app is None:
        old_app = found["last_good"]

    # The service may have changed before the app did. Look for the most
    # recent different reply that today's app still handles.
    old_reply, replies_known, tried = found["last_good"], True, {reply_ids[today]}
    for k in range(n - 2, -1, -1):
        if reply_ids[k] in tried:
            continue
        tried.add(reply_ids[k])
        result = run(today, k)
        if result == "P":
            old_reply = k
            break
        replies_known = replies_known and result == "F"

    cells = (
        run(old_app, old_reply),
        run(old_app, today),
        run(today, old_reply),
        today_new,
    )
    name = verdict(*cells)
    if name in ("outside_change", "either_one") and not found["fragility_known"]:
        name = "not_sure"
    if name in ("your_change", "either_one") and not replies_known:
        name = "not_sure"
    return {
        "verdict": name,
        "old_app": old_app,
        "old_reply": old_reply,
        "cells": cells,
        **found,
    }
