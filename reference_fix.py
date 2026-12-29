"""Trip Kitty's reply reader, and the compatibility fix.

The digits-only rule is part of the original app in every version, so the
fix keeps validation instead of adding or removing any.
"""
import re

from pydantic import BaseModel


class Rate(BaseModel):
    currency: str
    rate: float
    reference: str


def read_rate(payload):
    """Original code. The same file runs with pydantic 1 and pydantic 2."""
    rate = Rate(**payload)
    if not re.fullmatch(r"[0-9]{1,20}", rate.reference):
        raise ValueError("reference must contain digits only")
    return rate


def read_rate_fixed(payload):
    """The fix: accept a whole-number reference, then apply the same rules."""
    payload = dict(payload)
    if type(payload.get("reference")) is int:
        payload["reference"] = str(payload["reference"])
    return read_rate(payload)
