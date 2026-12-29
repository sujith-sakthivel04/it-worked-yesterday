"""Difference-only comparison. The CLI is invoked on an authorized controller."""

import json
import sys

from eval.cases import NOTICES, inputs
from gate1 import connectors
from gate2.fixtures import encode
from gate2.services import MODEL
from gate3.investigate import MESSAGES, differences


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
    rule = ('For the Trip Kitty settle-up case, classify the cause from these differences alone. '
            'Return exactly one JSON object with a "verdict" key and one of these values: ' + ", ".join(MESSAGES) + ".")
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
    except (IndexError, KeyError, TypeError, ValueError, connectors.ConnectorError):
        result = {"error": "The difference-only request did not return a usable verdict."}
    print(encode(result).decode())


if __name__ == "__main__":
    main()
