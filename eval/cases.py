"""Strict case-file loading and the inputs shared by all comparisons."""

import json
from pathlib import Path

from gate3.investigate import MESSAGES
from gate3.scenario import CHOICES, EXAMPLES, PINS, service_reply

DEFAULT = Path(__file__).with_name("cases.json")
NOTICES = ("Coimbatore weekend", "Weekend notes", "Weekend notes", "Packing list", "Meeting spot", "Meeting spot")


def inputs(case):
    if "pins" in case:
        return case["pins"], case["currency"], [service_reply(choice, None) for choice in case["replies"]]
    day = case["day"]
    currency = ["INR"] * 6 if day == "monday" else ["INR"] * 2 + ["inr"] * 4
    return PINS[day], currency, [service_reply("unchanged", None) for _ in range(5)] + [
        service_reply(case["choice"], case.get("typed"))]


def load(path=DEFAULT):
    cases = json.loads(Path(path).read_bytes())
    if not isinstance(cases, list) or not cases:
        raise ValueError("Provide a nonempty JSON array of evaluation cases.")
    seen = set()
    for index, case in enumerate(cases, 1):
        try:
            check(case)
            if case["id"] in seen:
                raise ValueError
            seen.add(case["id"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"Invalid or duplicate evaluation case at row {index}.") from None
    return cases


def check(case):
    import re

    common = {"id", "expected", "unknown", "flaky", "complaint"}
    history = {"pins", "currency", "replies"}
    if not isinstance(case, dict) or set(case) - (common | (history if "pins" in case else {"day", "choice", "typed"})):
        raise ValueError
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]{0,63}", case["id"]) or case["expected"] not in MESSAGES:
        raise ValueError
    unknown = case.get("unknown", [])
    if not isinstance(unknown, list) or any(type(position) is not int or not 1 <= position <= 6 for position in unknown):
        raise ValueError
    if type(case.get("flaky", False)) is not bool or not isinstance(case.get("complaint", EXAMPLES[0]), str):
        raise ValueError
    if "pins" in case:
        for field, allowed in (("pins", ("1.10.27", "2.14.4")), ("currency", ("INR", "inr")),
                               ("replies", ("unchanged", "number"))):
            values = case[field]
            if not isinstance(values, list) or len(values) != 6 or any(value not in allowed for value in values):
                raise ValueError
    elif case["day"] not in PINS or case["choice"] not in CHOICES or ("typed" in case) != (case["choice"] == "typed"):
        raise ValueError
    inputs(case)
