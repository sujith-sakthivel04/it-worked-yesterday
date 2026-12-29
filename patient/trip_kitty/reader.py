"""Original Trip Kitty rate reader, shared by both dependency versions."""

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
