"""Exercise the Gate 1 fixture under both pinned interpreters using local processes."""

import argparse
import io
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic

from core_logic import RUNS_REQUIRED, combine
from gate1.guest import encode, digest
from gate1.run import (HISTORIES, REPO, SNAPSHOTS, VERSIONS, archive_record, correct_case, investigate_grouped,
                       normalize, state_matches)
from gate1.sprites import ApiError, decode_events


def guest(python, folder, action, *args):
    command = [python, str(folder / "guest.py"), action, json.dumps(args)]
    return json.loads(subprocess.check_output(command, timeout=10))


def check_stream():
    response = io.BytesIO(b'{"type":"fork"}\n{"type":"error","error":{"code":"storage_busy"}}\n')
    try:
        decode_events("fork", response)
    except ApiError as error:
        assert error.code == "storage_busy"
    else:
        raise AssertionError("HTTP 200 operation accepted a terminal error")


def check(executables):
    started = monotonic()
    recordings = {}
    folders = {}
    check_stream()
    with TemporaryDirectory() as location:
        for item in SNAPSHOTS:
            folder = Path(location) / item.id
            folder.mkdir()
            folders[item.id] = folder
            shutil.copyfile(REPO / "gate1" / "guest.py", folder / "guest.py")
            shutil.copyfile(REPO / "reference_fix.py", folder / "reference_fix.py")
            python = executables[item.version]
            state = guest(python, folder, "snapshot", item.id, item.today)
            assert state_matches(state, item), state
            archive = encode(guest(python, folder, "capture", item.variant))
            recordings[item.id] = archive_record(archive, digest(archive), "local_smoke")

        def observation(app, source):
            record = recordings[source.id]
            values = record["replay"]
            reply = guest(executables[app.version], folders[app.id], "trial",
                          values["recording_b64"], values["expected_digest"])
            return normalize(reply, record)

        for item in SNAPSHOTS:
            assert observation(item, item)[0] == item.result

        for name, expected in HISTORIES.items():
            history, _, _, _, old_reply = expected
            def run(app, source):
                return combine([observation(history[app], history[source]) for _ in range(RUNS_REQUIRED)])

            result, _ = investigate_grouped([recordings[item.id]["archive_sha256"] for item in history], run)
            assert correct_case(result, expected), result
            today = history[-1]
            old = recordings[history[old_reply].id]
            new = recordings[today.id]
            proof = guest(executables[today.version], folders[today.id], "check_fix",
                          {"string": old["replay"], "number": new["replay"]})
            assert normalize(proof["fixed"]["string"], old) == ("P", None)
            assert normalize(proof["fixed"]["number"], new) == ("P", None)
            assert normalize(proof["failure_returned"], new) == ("F", "reference:string_type")
            assert proof["invalid_rejected"] == proof["invalid_total"] == 12
            assert proof["accepted"] == {"0042": "0042", "0": "0"}
            assert proof["during"]["adapter"] is True
            assert state_matches({**proof["during"], "adapter": False}, today)
            assert state_matches(proof["removed"], today)
            damaged = guest(executables[today.version], folders[today.id], "trial",
                            new["replay"]["recording_b64"], "0" * 64)
            assert damaged == {"result": "?", "signature": None, "reason": "archive_hash_mismatch"}
            print(json.dumps({"execution": "local_only", "order": name, **result}), flush=True)
    print(f"Local smoke passed in {monotonic() - started:.2f}s with Pydantic {VERSIONS[1]} and {VERSIONS[2]}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v1", required=True)
    parser.add_argument("--v2", required=True)
    args = parser.parse_args()
    check({1: args.v1, 2: args.v2})
