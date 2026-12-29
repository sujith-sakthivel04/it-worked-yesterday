"""Independent regression tests for the two dates and the evidence contract."""
from itertools import product
from core_logic import scan_two_lanes, combine, investigate
from test_core_logic import case


def test_prior_outage():
    # Actual last pass at C3. C2 already accepts today's numeric reply.
    result = case([(1, "INR"), (1, "INR"), (2, "INR"), (2, "INR")],
                  ["same", "renamed", "same", "number"])
    assert result["verdict"] == "both_together"
    assert result["failure_began"] == (3, 3)
    assert result["became_fragile"] == (2, 2)
    assert result["baseline"] == 0
    assert result["last_compatible"] == 1


def test_missing_own_can_hide_interaction():
    # C1 has a missing historical response but handles the current one.
    # C2 works only with its own reply. C3 fails today.
    grid = ["??P", "?PF", "?PF"]
    result = investigate(3, lambda i, k: grid[i][k], [None, "old", "new"])
    assert result["verdict"] == "not_sure"


def test_signature_contract():
    for sig in ["", "  ", None, 0]:
        assert combine([("F", sig)] * 3) == "?"
    assert combine([("P", "crash")] * 3) == "?"
    assert combine([("F", "reference:string_type")] * 3) == "F"


def expected(lane):
    passes = [i for i, result in enumerate(lane) if result == "P"]
    if not passes:
        return None
    starts = set()
    for replacements in product("PF", repeat=lane.count("?")):
        it = iter(replacements)
        resolved = [next(it) if x == "?" else x for x in lane]
        starts.add(max(i for i, x in enumerate(resolved) if x == "P") + 1)
    return min(starts), max(starts)


def test_independent_lanes():
    # 81 x 81 lane pairs. Today's verified result is F for both lanes.
    histories = [p + ("F",) for p in product("PF?", repeat=4)]
    oracle = {h: expected(h) for h in histories}
    for own, new in product(histories, repeat=2):
        result = scan_two_lanes(5, own.__getitem__, new.__getitem__)
        assert result["failure_began"] == oracle[own], (own, new, result)
        assert result["became_fragile"] == oracle[new], (own, new, result)
        assert result["baseline"] == max(
            (i for i in range(4) if own[i] == new[i] == "P"), default=None)


def test_dates_in_simulated_histories():
    states = list(product((1, 2), ("INR", "inr"), ("same", "number", "renamed")))
    trials = 0
    for history in product(states, repeat=4):
        result = case([x[:2] for x in history], [x[2] for x in history])
        if result.get("baseline") is None:
            continue
        trials += 1
        reply = history[-1][2]
        # Calculate last compatibility directly from the simulated contract.
        passing = [i for i, (version, currency, _) in enumerate(history)
                   if currency == "INR" and reply != "renamed"
                   and (reply == "same" or version == 1)]
        expected_start = max(passing) + 1
        assert result["became_fragile"] == (expected_start,) * 2, history
    assert trials == 4182
