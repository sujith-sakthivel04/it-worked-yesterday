from itertools import combinations, product

import pytest

from core_logic import combine, investigate, scan_two_lanes, verdict

GOOD = {"currency": "INR", "rate": 83.2, "reference": "1042"}


# --- repeated runs -------------------------------------------------------
@pytest.mark.parametrize("obs, want", [
    ([("P", None)] * 3, "P"),
    ([("F", "a")] * 3, "F"),
    ([("P", None)], "?"),
    ([("F", "a")] * 2, "?"),
    ([("F", "a"), ("F", "b"), ("F", "a")], "?"),
    ([("P", None), ("P", None), ("F", "a")], "?"),
    ([("F", None)] * 3, "?"),
    ([], "?"),
])
def test_combine(obs, want):
    assert combine(obs) == want


# --- when did it begin ---------------------------------------------------
def test_repeated_breaks_455():
    count = 0
    for a, b, c in combinations(range(1, 16), 3):
        h = ["P" if i < a or b <= i < c else "F" for i in range(16)]
        r = scan_two_lanes(16, h.__getitem__, h.__getitem__)
        assert r["last_good"] == c - 1 and r["failure_began"] == (c, c)
        count += 1
    assert count == 455


def test_unknowns_729():
    for middle in product("PF?", repeat=6):
        h = ("P",) + middle + ("F",)
        r = scan_two_lanes(8, h.__getitem__, h.__getitem__)
        holes = [i for i, x in enumerate(h) if x == "?"]
        starts = set()
        for fill in product("PF", repeat=len(holes)):
            g = list(h)
            for i, x in zip(holes, fill):
                g[i] = x
            starts.add(max(i for i, x in enumerate(g) if x == "P") + 1)
        assert r["failure_began"] == (min(starts), max(starts))


# --- verdict table -------------------------------------------------------
def test_verdict_table():
    assert verdict(*"PPFF") == "your_change"
    assert verdict(*"PFPF") == "outside_change"
    assert verdict(*"PPPF") == "both_together"
    assert verdict(*"PFFF") == "either_one"
    assert all(verdict(*c) == "not_sure" for c in product("PF?", repeat=4) if "?" in c)


# --- whole investigation over simulated days -----------------------------
def works(library, setting, reply):
    """Behaviour confirmed separately with real pydantic 1 and 2."""
    if reply is None:
        return "?"
    if setting != "INR" or reply == "renamed":
        return "F"
    return "F" if library == 2 and reply == "number" else "P"


def case(apps, replies):
    return investigate(len(apps), lambda i, k: works(*apps[i], replies[k]), replies)


@pytest.mark.parametrize("n", [4, 5, 6, 8])
def test_combined_failure_wherever_the_upgrade_happened(n):
    for upgrade in range(1, n):
        for api in range(1, n):
            apps = [(2 if i >= upgrade else 1, "INR") for i in range(n)]
            replies = ["number" if i >= api else "same" for i in range(n)]
            r = case(apps, replies)
            assert r["verdict"] == "both_together"
            assert r["became_fragile"] == (upgrade, upgrade)
            assert r["failure_began"] == (max(upgrade, api),) * 2


@pytest.mark.parametrize("change", [1, 2, 3, 4])
@pytest.mark.parametrize("day, reply, want", [
    ("upgrade", "same", "cannot_reproduce"), ("upgrade", "number", "both_together"),
    ("upgrade", "renamed", "outside_change"), ("upgrade", None, "not_sure"),
    ("settings", "same", "your_change"), ("settings", "number", "your_change"),
    ("settings", "renamed", "either_one"), ("settings", None, "not_sure"),
    ("quiet", "same", "cannot_reproduce"), ("quiet", "number", "cannot_reproduce"),
    ("quiet", "renamed", "outside_change"), ("quiet", None, "not_sure"),
])
def test_prepared_days(change, day, reply, want):
    changed = {"upgrade": (2, "INR"), "settings": (1, "inr"), "quiet": (1, "INR")}[day]
    apps = [changed if i >= change else (1, "INR") for i in range(5)]
    assert case(apps, ["same"] * 4 + [reply])["verdict"] == want


def test_unknown_history_is_not_blamed_on_the_service():
    apps = [(1, "INR"), (2, "INR"), (2, "INR")]
    replies = ["same", "same", "number"]
    run = lambda i, k: "?" if i == 0 else works(*apps[i], replies[k])
    assert investigate(3, run, replies)["verdict"] == "not_sure"


def test_nothing_ever_worked():
    assert investigate(4, lambda i, k: "F", ["same"] * 4)["verdict"] == "not_sure"


def test_random_histories_never_blame_the_wrong_side():
    """Every 4-checkpoint history of library, setting and reply."""
    states = list(product((1, 2), ("INR", "inr"), ("same", "number", "renamed")))
    checked = 0
    for history in product(states, repeat=4):
        apps = [(a, b) for a, b, _ in history]
        replies = [c for _, _, c in history]
        r = case(apps, replies)
        if r["verdict"] in ("cannot_reproduce", "not_sure"):
            continue
        checked += 1
        old, k = apps[r["old_app"]], replies[r["old_reply"]]
        truth = verdict(works(*old, k), works(*old, replies[-1]), works(*apps[-1], k), "F")
        assert r["verdict"] == truth
        if r["verdict"] == "outside_change":
            # no saved, working copy could have handled today's reply
            assert not any(works(*a, c) == "P" and works(*a, replies[-1]) == "P"
                           for a, c in zip(apps[:-1], replies[:-1]))
        if r["verdict"] == "your_change":
            # today's app handles none of the recorded replies
            assert all(works(*apps[-1], c) == "F" for c in replies)
    assert checked > 1000


# --- the compatibility fix (needs pydantic 2) ------------------------------
@pytest.mark.parametrize("value, want", [("1042", "1042"), (1042, "1042"), ("0042", "0042"), (0, "0")])
def test_fix_accepts(value, want):
    from reference_fix import read_rate_fixed
    assert read_rate_fixed({**GOOD, "reference": value}).reference == want


@pytest.mark.parametrize("value", [True, None, -1, 10.5, 1042.0, "", "abc", "-1", "1.2", " 42", "42\n", "\u0664\u0662", [1], {}])
def test_fix_rejects(value):
    from reference_fix import read_rate_fixed
    with pytest.raises(ValueError):
        read_rate_fixed({**GOOD, "reference": value})
