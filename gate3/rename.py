"""Find fields that kept their value under a new name, and write the plain adapter for them without an AI."""

import re

FIELDS = ("currency", "rate", "reference")  # Everything the original reader needs.
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,29}\Z")


def moves(old, new):
    """Each needed field that is gone, with the one new field that carries its value. None when that isn't clear."""
    gone = [field for field in FIELDS if field in old and field not in new]
    added = [field for field in new if field not in old]
    found = {}
    for field in gone:
        same = [name for name in added if NAME.match(name) and type(new[name]) is not bool and str(new[name]) == str(old[field])]
        if len(same) != 1 or same[0] in found.values():
            return None
        found[field] = same[0]
    return found


def editable(moved):
    """The only fields an adapter may write. Anything wider could hide a wrong value."""
    return tuple(dict.fromkeys(("reference", *(moved or ()))))


def written(moved):
    """The adapter that follows from the difference alone. It is tested like any other suggestion."""
    lines = ["from .reader import read_rate as original_read_rate", "def read_rate(payload):", "    copy = dict(payload)"]
    for field, name in (moved or {}).items():
        lines += [f"    if {field!r} not in copy and {name!r} in copy:", f"        copy[{field!r}] = copy.get({name!r})"]
    lines += ['    ref = copy.get("reference")', "    if type(ref) is int:", '        copy["reference"] = str(ref)',
              "    return original_read_rate(copy)"]
    return "\n".join(lines) + "\n"
