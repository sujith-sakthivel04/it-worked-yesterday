"""Difference-only comparison. The CLI is invoked on an authorized controller."""

import json
import sys

from eval.cases import NOTICES, inputs
from gate1 import connectors
from gate2.fixtures import encode
from gate2.services import MODEL
from gate3.investigate import MESSAGES, differences


RULE = """Trip Kitty is a small travel-expense app. Its settle-up page reads an exchange-rate reply from an outside service.
Settle-up worked earlier today. You see only what changed since the first copy of the day: the Pydantic version ("library"), the app settings and the service's reply. An empty list or null means no change. You cannot run anything.
Choose the most likely state of settle-up now:
your_change: the user's change breaks it with either reply.
outside_change: the new reply breaks the old app, and today's app still works with the old reply.
both_together: each change works alone, but the two together break it.
either_one: the user's change breaks it alone, and the new reply also breaks it alone.
cannot_reproduce: settle-up still works today.
not_sure: the evidence is missing or is not enough to tell.
Return exactly one JSON object with a "verdict" key and one of these six names."""


def changes(case):
    pins, currencies, replies = inputs(case)
    initial = {"notice": NOTICES[0], "currency": currencies[0]}
    today = {"notice": NOTICES[-1], "currency": currencies[-1]}
    return {
        "library": {"old": pins[0], "new": pins[-1]} if pins[0] != pins[-1] else None,
        "settings": differences(initial, today),
        "reply": "Today's reply is missing." if replies[-1] is None else differences(replies[0], replies[-1]),
    }


def ask(changeset):
    _, base = connectors.groq_connector()
    rule = RULE
    payload = {
        "model": MODEL, "max_completion_tokens": 1024, "reasoning_effort": "low", "include_reasoning": False,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": rule},
                     {"role": "user", "content": encode(changeset).decode()}],
    }
    response = json.loads(connectors.send(base + "/chat/completions", data=encode(payload),
                                         headers={"Content-Type": "application/json"}))
    result = json.loads(response["choices"][0]["message"]["content"])
    if not isinstance(result, dict) or set(result) != {"verdict"} or result["verdict"] not in MESSAGES:
        raise ValueError("The AI answer is not a supported verdict.")
    return result["verdict"]


def main():
    try:
        changeset = json.loads(sys.argv[1])
        if not isinstance(changeset, dict) or set(changeset) != {"library", "settings", "reply"}:
            raise ValueError
        result = {"verdict": ask(changeset)}
    except connectors.ConnectorError as exc:
        result = {"error": "The difference-only request did not return a usable verdict.", "reason": str(exc)}
    except (IndexError, KeyError, TypeError, ValueError):
        result = {"error": "The difference-only request did not return a usable verdict.", "reason": "unusable_answer"}
    print(encode(result).decode())


if __name__ == "__main__":
    main()
