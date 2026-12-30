"""Private snapshot mapping, reply validation, and verified recordings."""

import base64
from dataclasses import dataclass
import json
from math import isfinite
import re
from secrets import token_hex

from gate2.fixtures import CHECKPOINTS, REPLY_PATH, VERSIONS, capture_payload, digest, encode, reply
from gate3.rename import NAME

SETTINGS = tuple(f"settings-{suffix}" for suffix in (1, 2, 3, 4, 5, "today"))
TIMES = ("09:10", "10:00", "11:30", "13:15", "15:40", "Now")
NOTES = ("Morning copy", "Notes edited", "Late morning copy", "Packing note", "Meetup note", "Poster and expense")
DAYS = {"monday": CHECKPOINTS, "tuesday": SETTINGS}
PINS = {"monday": VERSIONS, "tuesday": (VERSIONS[0],) * 6}
CHOICES = ("unchanged", "number", "renamed", "not_recorded", "typed", "own")
CHOICE_NAMES = ("Same as before", "The reference arrives as a number", "A field was renamed",
                "Nothing was recorded", "Type your own value", "Write the whole reply")
EXAMPLES = (
    "Settle-up worked before, now it crashes.",
    "Please check how much Asha and Dev owe.",
    "The trip balances no longer load. Can you check settle-up?",
)
SENSITIVE = re.compile(
    r"(?i)(?:\b(?:FlyV1\s+|fm2_|gsk_|sk-)[A-Za-z0-9_.:-]+|https?://|sprite\.internal|"
    r"\bapi\.sprites\.dev\b|[A-Z]:[\\/]|(?:^|[\s\"'])/(?:[^/\s\"']+/)+[^\s\"']*)"
)


class EvidenceError(ValueError):
    pass


def sensitive(text, secret=""):
    return bool((secret and secret in text) or SENSITIVE.search(text))


def typed_value(raw):
    hint = 'Enter one JSON value. Put quotes around text, like "A12".'
    if type(raw) is not str or len(raw) > 40:
        raise ValueError("Enter at most 40 characters for the typed value.")
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError(hint) from None
    if (type(value) not in (str, int, float, bool, type(None))
            or (type(value) is float and not isfinite(value))):
        raise ValueError(hint)
    if type(value) is str and sensitive(value):
        raise ValueError("Use a made-up reference without credentials, addresses, or file paths.")
    return value


def own_reply(raw):
    """A visitor's whole reply. It is only ever data: small, flat, and replayed to the demo app by a local server."""
    if type(raw) is not str or len(raw) > 300:
        raise ValueError("Keep the reply under 300 characters.")

    def once(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError
        return dict(pairs)

    try:
        value = json.loads(raw, object_pairs_hook=once)
    except (ValueError, RecursionError):
        raise ValueError('Write one JSON object, like {"currency": "INR", "price": 83.2, "reference": "1042"}.') from None
    if type(value) is not dict or not 1 <= len(value) <= 8:
        raise ValueError("Use one JSON object with one to eight fields.")
    for name, item in value.items():
        if not NAME.match(name):
            raise ValueError("Field names can use letters, digits, - and _, up to 30 characters.")
        if type(item) not in (str, int, float, bool, type(None)) or type(item) is str and len(item) > 40:
            raise ValueError("Each field needs plain text up to 40 characters, a number, true, false or null.")
        if type(item) in (int, float) and not (isfinite(item) and abs(item) <= 1_000_000_000):
            raise ValueError("Keep numbers under a billion.")
        if sensitive(name) or type(item) is str and sensitive(item):
            raise ValueError("Use made-up values without credentials, addresses, or file paths.")
    return value


def public_days():
    return [{"id": name, "name": name.title(), "checkpoints": [
        {"position": i, "time": at, "note": note}
        for i, (at, note) in enumerate(zip(TIMES, NOTES, strict=True), 1)
    ]} for name in DAYS]


def public_replies():
    return [{"id": choice, "label": name, "reply": service_reply(choice, "null")}
            for choice, name in zip(CHOICES, CHOICE_NAMES, strict=True)]


def lock_choice(day, choice, raw, *, salt=None):
    locked = {"day": day, "choice": choice, "typed": raw, "salt": salt or token_hex(24)}
    return locked, digest(encode(locked))


def service_reply(choice, raw):
    if choice == "own":
        return own_reply(raw) if raw != "null" else None
    if choice == "not_recorded":
        return None
    payload = reply("number" if choice == "number" else "string")
    if choice == "renamed":
        payload["price"] = payload.pop("rate")
    if choice == "typed":
        payload["reference"] = typed_value(raw)
    return payload


@dataclass(frozen=True)
class Recording:
    sha256: str
    payload: dict


def retrieve(box, entry):
    try:
        blob = box.download(entry["id"])
        if digest(blob) != entry["sha256"]:
            raise ValueError
        archive = json.loads(blob)
        body = base64.b64decode(archive["body_b64"], validate=True)
        payload = json.loads(body)
        if (archive["request"] != REPLY_PATH or archive["status"] != 200
                or archive["media_type"] != "application/json" or digest(body) != archive["body_sha256"]
                or type(payload) is not dict or encode(payload) != encode(archive["reply"])):
            raise ValueError
    except (KeyError, TypeError, ValueError, OSError):
        raise EvidenceError("A recording could not be verified against its hash.") from None
    return Recording(digest(body), payload)


def record(box, name, payload):
    archive = capture_payload(payload)
    return {"id": box.upload(name, archive), "sha256": digest(archive)}


def freeze(box, baseline, case_id, selection):
    payload = service_reply(selection["choice"], selection["typed"])
    history = retrieve(box, baseline)
    if payload is None:
        return (history,) * 5 + (None,)
    today = retrieve(box, record(box, f"iwy-gate3-reply-{case_id}.json", payload))
    return (history,) * 5 + (today,)
