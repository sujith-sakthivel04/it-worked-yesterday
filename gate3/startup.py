"""Minimal service startup reporting with no exception text or credentials."""

import json
import os
from pathlib import Path
import sys

LOG = ".private/http-startup.json"
PREFIX = "IWY_HTTP_STARTUP "
ERRORS = frozenset({"ModuleNotFoundError", "ImportError", "PermissionError", "FileNotFoundError", "GateError",
                    "JSONDecodeError", "KeyError", "ValueError", "OSError", "SystemExit", "startup_error"})


def report(root, error=None):
    uid = os.geteuid() if hasattr(os, "geteuid") else None
    value = {"uid": uid, "error": error}
    try:
        fd = os.open(root / LOG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle)
    except OSError:
        # A different service user might not be able to enter the private directory.
        print(PREFIX + json.dumps(value), file=sys.stderr, flush=True)


def serve(root, *, host="0.0.0.0", port=8080):
    report(root)
    try:
        import uvicorn
        from gate3.live import application

        uvicorn.run(application(root), host=host, port=port, access_log=False)
    except (Exception, SystemExit) as exc:
        name = type(exc).__name__
        report(root, name if name in ERRORS else "startup_error")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(serve(Path.cwd()))
