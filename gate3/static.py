"""Build a recording-only backup that can be hosted in a subfolder."""

import argparse
from html import escape
import json
from pathlib import Path
import re
from shutil import copyfile
from urllib.parse import urlsplit

from gate2.fixtures import digest, encode
from gate3.investigate import MESSAGES
from gate3.recorded import scrub
from gate3.scenario import CHOICES, DAYS, EXAMPLES, own_reply, public_days, public_replies, typed_value
from gate3.web import HEADERS, STATIC

SOURCE = Path(__file__).resolve().parent
ASSETS = tuple(STATIC)
FINISHED = {"CLOSED", "NOT_SURE", "CANNOT_REPRODUCE"}


def https_url(raw):
    if not raw:
        return None
    try:
        url = urlsplit(raw)
        if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
                or "\\" in raw or any(char.isspace() or ord(char) < 32 for char in raw)):
            raise ValueError
        return raw
    except ValueError:
        raise ValueError("The live version must use an HTTPS address without credentials.") from None


def invalid_constant(_value):
    raise ValueError("Non-finite JSON is not a recording.")


def verified_recording(path):
    value = json.loads(path.read_bytes(), parse_constant=invalid_constant)
    try:
        reveal = value["reveal"]
        proof = value["proof"]
        state, verdict = value["state"], proof["verdict"]
        events = value["events"]
        if (value["source"] != "Gate 3 live" or not re.fullmatch(r"[0-9a-f]{40}", value["id"])
                or state not in FINISHED or verdict not in MESSAGES
                or state != {"not_sure": "NOT_SURE", "cannot_reproduce": "CANNOT_REPRODUCE"}.get(verdict, "CLOSED")
                or set(reveal) != {"day", "choice", "typed", "salt"} or reveal["day"] not in DAYS
                or reveal["choice"] not in CHOICES or not re.fullmatch(r"[0-9a-f]{48}", reveal["salt"])
                or digest(encode(reveal)) != value["lock_code"] or not events or events[-1].get("state") != state
                or any(type(event.get("at")) not in (int, float) for event in events)
                or any(left["at"] > right["at"] for left, right in zip(events, events[1:]))):
            raise ValueError
        if reveal["choice"] == "typed":
            typed_value(reveal["typed"])
        elif reveal["choice"] == "own":
            own_reply(reveal["typed"])
        elif reveal["typed"] is not None:
            raise ValueError
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        raise ValueError("Use a finished Gate 3 live export with ordered events and a matching choice lock.") from None
    if scrub(value) != value:
        raise ValueError("The recording contains private information. Export a scrubbed version first.")
    return value


def build(out, paths, live_url=None):
    live_url = https_url(live_url)
    if not 1 <= len(paths) <= 4:
        raise ValueError("Supply one to four finished recordings.")
    recordings = [verified_recording(path) for path in paths]
    if len({value["id"] for value in recordings}) != len(recordings):
        raise ValueError("Supply each recording only once.")
    page = (SOURCE / "index.html").read_text(encoding="utf-8")
    policy = "; ".join(part for part in HEADERS["Content-Security-Policy"].split("; ")
                       if not part.startswith(("frame-ancestors", "form-action"))) + "; form-action 'none'"
    page = page.replace('<html lang="en">', '<html lang="en" data-mode="recorded">', 1)
    page = page.replace("<head>", '<head>\n  <meta http-equiv="Content-Security-Policy" content="' + escape(policy, quote=True) +
                        '">\n  <meta name="referrer" content="no-referrer">', 1)
    page = page.replace("<!-- mode -->", '<span class="mode">Recorded real run</span>', 1)
    if live_url:
        page = page.replace("<!-- live-version -->", '<a class="live-link" rel="noreferrer" href="' +
                            escape(live_url, quote=True) + '">Try the live version</a>', 1)
    out.mkdir(parents=True, exist_ok=True)
    api = out / "api"
    api.mkdir(exist_ok=True)
    (out / "index.html").write_text(page, encoding="utf-8")
    for name in ASSETS:
        copyfile(SOURCE / name, out / name)
    (api / "days.json").write_bytes(encode({"days": public_days(), "replies": public_replies(), "examples": EXAMPLES}))
    copyfile(SOURCE / "measured.json", api / "measured.json")
    (api / "recorded.json").write_bytes(encode({"recorded": True, "cases": recordings}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--recording", action="append", type=Path)
    parser.add_argument("--live-url")
    args = parser.parse_args()
    paths = args.recording or [SOURCE.parent / ".gate3-evidence/recorded.json"]
    try:
        build(args.out, paths, args.live_url)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
