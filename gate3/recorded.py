"""Public recording projection. Internal connector identifiers never enter it."""

from gate2.fixtures import TEST, digest, encode
from gate3.investigate import MESSAGES
from gate3.scenario import sensitive


# Kept by the operator after an export. The first is the first choice on the page.
RECORDINGS = ("recorded-monday.json", "recorded-early-warning.json", "recorded-tuesday.json")


def scrub(value, secret=""):
    if isinstance(value, str):
        return "[redacted]" if sensitive(value, secret) else value
    if isinstance(value, list):
        return [scrub(item, secret) for item in value]
    if isinstance(value, dict):
        return {key: scrub(item, secret) for key, item in value.items()
                if not sensitive(key, secret) and key not in {"box_id", "box_case_id", "connector_name", "cancel_secret",
                                                            "cancel_hash", "token", "gateway_base_url"}}
    return value


def from_gate2(value):
    verdict = value["verdict"]
    result = {"source": "Gate 2 live", "verdict": verdict["verdict"], "cells": verdict["cells"],
              "message": MESSAGES[verdict["verdict"]], "checks": value["proofs"],
              "fixed_cells": ["P", "P"] if value["proofs"]["old_reply"] and value["proofs"]["new_reply"] else [],
              "seconds": value["seconds"], "attempts": value["attempts"], "opened": value["closed_metrics"]["forks"],
              "measurements": []}
    if value.get("complaint"):
        result["complaint"] = value["complaint"]
    if all(value["proofs"].values()) and result["fixed_cells"] == ["P", "P"]:
        result["balances_cents"] = TEST["balances_cents"]
    positions = {row["checkpoint"]: index for index, row in enumerate(value["checkpoints"], 1)}
    for row in value["pairs"].values():
        result["measurements"].append({"position": positions[row["checkpoint"]],
                                       "reply_position": positions[row["reply_checkpoint"]],
                                       "reply_sha256": row["reply_sha256"], "result": row["result"],
                                       "runs": row["batch"]["runs"], "probe": row["batch"].get("probe")})
    return scrub(result)


def chunk(blob, offset, size=12_000):
    import base64

    piece = blob[offset:offset + size]
    return {"offset": offset, "chunk": base64.b64encode(piece).decode(), "done": offset + len(piece) == len(blob),
            "sha256": digest(blob)}


def recording_reply(saved, secret=""):
    """One saved case, or the set that setup chose for the visitor to pick from."""
    clean = scrub(saved, secret)
    return {"label": "Recorded case", "recorded": True,
            **({"cases": clean["cases"]} if "cases" in clean else {"case": clean})}


def encoded_record(value):
    return encode(scrub(value))
