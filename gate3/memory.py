"""Proven fixes kept in Box, so a later case can test one again before asking the AI."""

from datetime import datetime, timezone
import json

from gate2.adapter import accepted
from gate2.fixtures import digest, encode
from gate3.rename import editable
from gate3.scenario import sensitive


def kind(payload, field):
    return type(payload[field]).__name__ if field in payload else "missing"


def pattern(old, new, signature):
    """What broke and how the reply's shape changed. Values stay out of it."""
    changed = [[field, kind(old, field), kind(new, field)] for field in sorted(old.keys() | new.keys())
               if kind(old, field) != kind(new, field)]
    return {"signature": signature, "changed": changed}


class Memory:
    def __init__(self, box, case_id, secret=""):
        self.box, self.case_id, self.secret = box, case_id, secret

    @staticmethod
    def name(shape):
        return f"iwy-gate3-fix-{digest(encode(shape))[:20]}.json"

    def recall(self, shape):
        """Return a saved fix, or None. A saved fix is only a suggestion until it passes every check again."""
        try:
            found = self.box.find(self.name(shape))
            if found is None:
                return None
            note = json.loads(self.box.download(found))
            code, saved = note["code"], note["saved"]
            gone = [field for field, _, now in shape["changed"] if now == "missing"]
            if (note["pattern"] != shape or not accepted(code, editable(gone)) or sensitive(code, self.secret)
                    or not isinstance(note["case"], str)):
                return None
            return {"code": code, "case": note["case"][:12], "saved": datetime.fromisoformat(saved).date().isoformat()}
        except Exception:
            return None  # Memory only saves time. The case continues without it.

    def keep(self, shape, code):
        """Save the first proven fix for this shape. A different saved fix is never replaced."""
        try:
            name = self.name(shape)
            if self.box.find(name) is not None:
                return False
            self.box.upload(name, encode({"pattern": shape, "code": code, "case": self.case_id,
                                          "saved": datetime.now(timezone.utc).date().isoformat()}))
            return True
        except Exception:
            return False
