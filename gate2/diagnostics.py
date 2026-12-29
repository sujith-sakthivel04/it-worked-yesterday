"""Safe error records shared by the host and controller."""

import re

from gate1.connectors import ConnectorError
from gate1.sprites import ApiError, GateError

CREDENTIAL = re.compile(r"\b(?:FlyV1\s+[^\s,;]+|(?:sk-|gsk_|eyJ)[A-Za-z0-9_.-]{15,})")


class RemoteError(GateError):
    def __init__(self, record):
        self.code = record.get("error_code", "controller_error")
        super().__init__(record.get("message", "controller operation failed"))


def error_record(step, exc, *secrets):
    code = exc.code if isinstance(exc, (ApiError, RemoteError)) else type(exc).__name__
    if isinstance(exc, (GateError, ConnectorError)):
        message = str(exc)
    else:
        message = "Operation interrupted." if isinstance(exc, KeyboardInterrupt) else "Operation failed."
    code = str(code)
    for secret in secrets:
        if secret:
            message = message.replace(secret, "[redacted]")
            code = code.replace(secret, "redacted")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", code):
        code = "operation_failed"
    message = " ".join(CREDENTIAL.sub("[redacted]", message).split())[:400]
    return {"step": step, "error_code": code, "message": message}
