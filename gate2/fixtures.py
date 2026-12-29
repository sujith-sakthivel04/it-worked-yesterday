"""Pinned Upgrade day and the independent settlement test contract."""

import base64
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread
from urllib.request import ProxyHandler, build_opener

from core_logic import RUNS_REQUIRED

CHECKPOINTS = ("upgrade-1", "upgrade-2", "upgrade-3", "upgrade-4", "upgrade-5", "upgrade-today")
VERSIONS = ("1.10.27", "1.10.27", "2.14.4", "2.14.4", "2.14.4", "2.14.4")
REPLY_NAMES = ("string",) * 5 + ("number",)
REPLY_PATH = "/rates?from=USD&to=INR"
TEST = {"type": "settle_total", "trip": "gate2-frozen", "balances_cents": {"Asha": 4160, "Dev": -4160}}
POSTER = '<!doctype html><title>Trip poster</title><h1>Coimbatore weekend</h1><p>Our trip, 2026.</p>\n'
EXPENSE = {"id": "today-booking", "trip": "weekend", "title": "Late checkout", "payer": "Dev",
           "cents": 2713, "currency": "INR"}
SIGNATURE = "reference:string_type"
PROOFS = ("new_reply", "old_reply", "reject_invalid", "upgraded_library", "poster", "new_expense", "failure_returns")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def digest(data):
    return sha256(data).hexdigest()


def reply(name):
    return {"currency": "INR", "rate": 83.2, "reference": 1042 if name == "number" else "1042"}


def record_reply(name):
    return archive(encode(reply(name)))


def archive(body):
    return encode({"request": REPLY_PATH, "status": 200, "media_type": "application/json",
                   "reply": json.loads(body), "body_sha256": digest(body), "body_b64": base64.b64encode(body).decode()})


@contextmanager
def replay(payload):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path != REPLY_PATH:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(encode(payload))

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def capture_reply(name):
    return capture_payload(reply(name))


def capture_payload(payload):
    with replay(payload) as url, build_opener(ProxyHandler({})).open(url + REPLY_PATH, timeout=3) as response:
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise ValueError("synthetic service returned an unexpected response")
        return archive(response.read())
