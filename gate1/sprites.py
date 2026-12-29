"""Small client for the versioned Sprites 2 API used by Gate 1."""

import base64
import http.client
import json
import re
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


API = "https://api.sprites.dev/v1"
VERSION = "2026-12-01"
DENY_NETWORK = {"rules": [{"domain": "*", "action": "deny"}]}
MAX_CPUS = 2
MAX_RAM_GB = 2
MAX_DISK_GB = 20
MAX_WRITE_BYTES = 16 * 1024 * 1024
MAX_EXEC_ARGS = 128
MAX_EXEC_ARG_CHARS = 4_000


class GateError(RuntimeError):
    """A reportable failure without service response bodies or credentials."""


class ApiError(GateError):
    def __init__(self, operation, code, status=None, retry_after=None):
        self.code = code
        self.status = status
        self.retry_after = retry_after
        super().__init__(f"{operation}: {code}" + (f" (HTTP {status})" if status else ""))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def error_code(event):
    if not isinstance(event, dict):
        return "service_error"
    error = event.get("error")
    code = error.get("code") if isinstance(error, dict) else event.get("code")
    if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{1,63}", code):
        return code
    return "service_error"


def decode_events(operation, response, check_time=lambda: None):
    try:
        events = []
        for line in response:
            check_time()
            if line.strip():
                events.append(json.loads(line))
    except (ValueError, UnicodeError):
        raise ApiError(operation, "invalid_ndjson") from None
    if not events or not all(isinstance(event, dict) for event in events):
        raise ApiError(operation, "missing_events")
    for event in events:
        if event.get("type") == "error" or event.get("error"):
            raise ApiError(operation, error_code(event))
    return events


class Sprites:
    def __init__(self, token):
        self.headers = {"Authorization": f"Bearer {token}", "Sprites-Api-Version": VERSION}
        self.opener = build_opener(NoRedirect())
        self.deadline = None

    def time_remaining(self):
        if self.deadline is None:
            return float("inf")
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise GateError("Gate 1 platform time limit reached")
        return remaining

    def request(self, method, path, data=None, *, timeout=180):
        operation = f"{method} {path.split('?')[0]}"
        raw = isinstance(data, bytes)
        body = data if raw or data is None else json.dumps(data).encode("utf-8")
        request = Request(
            API + path,
            data=body,
            headers={**self.headers, "Accept": "application/json",
                     "Content-Type": "application/octet-stream" if raw else "application/json"},
            method=method,
        )
        try:
            with self.opener.open(request, timeout=min(timeout, self.time_remaining())) as response:
                self.time_remaining()
                if response.status == 204:
                    return None
                if response.headers.get_content_type() == "application/x-ndjson":
                    return decode_events(operation, response, self.time_remaining)
                document = json.load(response)
                self.time_remaining()
                if isinstance(document, dict) and document.get("error"):
                    raise ApiError(operation, error_code(document), response.status)
                return document
        except HTTPError as exc:
            with exc:
                try:
                    code = error_code(json.load(exc))
                except (ValueError, UnicodeError):
                    code = "unexpected_http_response"
                retry_after = exc.headers.get("Retry-After", "")
                raise ApiError(operation, code, exc.code,
                               int(retry_after) if retry_after.isdecimal() else None) from None
        except (URLError, OSError, http.client.HTTPException):
            raise ApiError(operation, "transport_failed") from None
        except (ValueError, UnicodeError):
            raise ApiError(operation, "invalid_json") from None

    @staticmethod
    def path(name):
        return f"/sprites/{quote(name, safe='')}"

    def list(self):
        names = set()
        query = {"max_results": 100}
        while True:
            # This endpoint also offers a never-ending NDJSON change feed.
            page = self.request("GET", "/sprites?" + urlencode(query))
            if not isinstance(page, dict) or not isinstance(page.get("sprites"), list):
                raise GateError("invalid Sprite inventory")
            names.update(sprite["name"] for sprite in page["sprites"])
            token = page.get("next_continuation_token")
            if not page.get("has_more") and not token:
                return names, page.get("running_limit")
            if not token or token == query.get("continuation_token"):
                raise GateError("incomplete Sprite inventory")
            query["continuation_token"] = token

    def get(self, name):
        return self.request("GET", self.path(name), timeout=20)

    def available(self, name):
        try:
            return self.get(name) is not None
        except ApiError as exc:
            if exc.status == 404:
                return False
            raise

    def create(self, name, owner):
        return self.request("POST", "/sprites", {
            "name": name, "start": False, "url_settings": {"auth": "sprite"}, "labels": [owner],
            "config": {"ephemeral_disk": False, "max_cpus": MAX_CPUS, "max_ram_gb": MAX_RAM_GB,
                       "max_disk_gb": MAX_DISK_GB, "auto_idle": True},
        })

    def set_limit(self, name, cents):
        self.request("PUT", self.path(name), {"spend_limit": {"amount_cents": cents}})
        limit = self.get(name).get("spend_limit") or {}
        if limit.get("amount_cents") != cents or limit.get("reached"):
            raise GateError("per-Sprite spend limit could not be verified")
        return {key: limit.get(key) for key in ("amount_cents", "month_spend_cents", "reached")}

    def checkpoint_ids(self, name):
        checkpoints = self.request("GET", self.path(name) + "/checkpoints")
        if not isinstance(checkpoints, list):
            raise GateError("invalid checkpoint listing")
        return {checkpoint["id"] for checkpoint in checkpoints}

    def checkpoint(self, name, checkpoint_id):
        events = self.request("POST", self.path(name) + "/checkpoint",
                              {"id": checkpoint_id, "comment": checkpoint_id})
        final = events[-1] if isinstance(events, list) and events else {}
        complete = final.get("type") == "complete" or (
            final.get("type") == "info" and any(line.strip() == f"ID: {checkpoint_id}"
                                                for line in str(final.get("data", "")).splitlines())
        )
        if not complete:
            raise GateError("checkpoint stream did not confirm completion")
        if checkpoint_id not in self.checkpoint_ids(name):
            raise GateError("checkpoint ID missing after checkpoint creation")

    def restore(self, name, checkpoint_id):
        path = self.path(name) + "/checkpoints/" + quote(checkpoint_id, safe="") + "/restore"
        self.require_event(self.request("POST", path, {}), "complete")

    def fork(self, name, checkpoint_id, probe):
        result = self.require_event(self.request("POST", self.path(name) + "/fork", {
            "id": checkpoint_id, "new_sprite_name": probe, "ephemeral_disk": True,
        }), "fork")
        sprite = result.get("sprite", {})
        if sprite.get("name", result.get("sprite_name")) != probe:
            raise GateError("fork returned an unexpected Sprite name")

    @staticmethod
    def require_event(events, kind):
        if isinstance(events, list):
            for event in reversed(events):
                if event.get("type") == kind:
                    return event
        raise GateError(f"missing {kind} event")

    def start(self, name):
        event = self.require_event(self.request("POST", self.path(name) + "/start", {"cold": True}), "vm")
        if event.get("status") != "running":
            raise GateError("cold start did not confirm a running Sprite")

    def wait_running(self, name):
        deadline = monotonic() + min(180, self.time_remaining())
        while True:
            status = self.get(name).get("status")
            if status == "running":
                return
            delay = deadline - monotonic()
            if delay <= 0:
                raise GateError("Sprite did not return to running after the network policy change")
            sleep(min(1, delay, self.time_remaining()))

    def stop(self, name):
        event = self.require_event(self.request("POST", self.path(name) + "/stop", {"cold": True}),
                                   "sprite_stopped")
        if event.get("status") not in {"stopped", "cold"}:
            raise GateError("cold stop did not confirm a stopped Sprite")

    def delete(self, name):
        deadline = monotonic() + min(35, self.time_remaining())
        try:
            self.request("DELETE", self.path(name), timeout=30)
        except ApiError as exc:
            if exc.status != 404 and exc.code not in {"name_being_deleted", "transport_failed"}:
                raise
        while True:
            if not self.available(name):
                return
            if monotonic() >= deadline:
                raise GateError(f"deletion of {name} could not be verified")
            sleep(min(2, self.time_remaining()))

    def write_file(self, name, path, data):
        if not path.startswith("/") or not isinstance(data, bytes) or len(data) > MAX_WRITE_BYTES:
            raise GateError("fs/write requires an absolute path and at most 16 MiB of raw bytes")
        endpoint = self.path(name) + "/fs/write?" + urlencode({"path": path})
        return self.request("PUT", endpoint, data, timeout=30)

    def exec(self, name, argv, *, timeout=30, allow_nonzero=False):
        for position, argument in enumerate(argv, start=1):
            if not isinstance(argument, str):
                raise GateError(f"exec argument {position} must be text")
            length = len(argument)
            if position > MAX_EXEC_ARGS:
                raise GateError(f"exec received {len(argv)} arguments with a limit of {MAX_EXEC_ARGS}. "
                                f"First excess argument is at position {position} and has {length} characters.")
            if length > MAX_EXEC_ARG_CHARS:
                raise GateError(f"exec argument {position} has {length} characters with a limit of {MAX_EXEC_ARG_CHARS}")
        timeout_ms = min(timeout * 1000, max(1, int(min(timeout, self.time_remaining()) * 1000) - 250))
        events = self.request("POST", self.path(name) + "/exec", {
            "argv": argv, "timeout_ms": timeout_ms, "stream": False,
            "max_output_bytes": 32768, "output_encoding": "base64",
        }, timeout=timeout + 20)
        final = self.require_event(events, "exec")
        code = final.get("exit_status")
        if type(code) is not int or (code != 0 and not allow_nonzero) or final.get("truncated"):
            raise GateError(f"guest command failed on {name} (exit {code})")
        try:
            return base64.b64decode(final.get("stdout", ""), validate=True)
        except ValueError:
            raise GateError("unexpected guest output encoding") from None
