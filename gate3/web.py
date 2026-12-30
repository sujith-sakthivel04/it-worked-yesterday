"""The same restricted browser API in live and local mode."""

from contextlib import asynccontextmanager
import json
from pathlib import Path
import re
from secrets import token_hex

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from gate3.queue import QueueError
from gate3.recorded import recording_reply
from gate3.scenario import CHOICES, DAYS, EXAMPLES, own_reply, public_days, public_replies, sensitive, typed_value

BODY_LIMIT = 3072
COMPLAINT_LIMIT = 320
ID = re.compile(r"[0-9a-f]{40}\Z")
CANCEL_SECRET = re.compile(r"[A-Za-z0-9_-]{43}\Z")
APPLICABLE = re.compile(r"\b(?:settl\w*|owe\w*|balance\w*|split\w*)\b", re.I)
ASSETS = Path(__file__).parent
COOKIE = "iwy_visitor"
STATIC = {"app.css": "text/css", "app.js": "application/javascript", "day.js": "application/javascript",
          "stage.js": "application/javascript", "moments.js": "application/javascript", "fix.js": "application/javascript",
          "icon.svg": "image/svg+xml", "type.woff2": "font/woff2"}
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; font-src 'self'; "
                               "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def reject_duplicates(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


async def body(request, required, optional=(), *, local=False, public_origin=None):
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise QueueError(415, "Send a JSON object.")
    origin = request.headers.get("origin")
    if local:
        allowed = not origin or origin in {scheme + "://" + request.headers.get("host", "").lower()
                                           for scheme in ("http", "https")}
    else:
        allowed = bool(public_origin) and origin == public_origin
    if not allowed:
        raise QueueError(403, "Use the form on this site.")
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > BODY_LIMIT:
            raise QueueError(413, "That request is too large.")
    try:
        value = json.loads(content, object_pairs_hook=reject_duplicates)
    except (ValueError, RecursionError):
        raise QueueError(422, "Send a valid JSON object.") from None
    if type(value) is not dict or set(required) - value.keys() or value.keys() - set((*required, *optional)):
        raise QueueError(422, "The request does not have the expected fields.")
    return value


def case_identifier(case_id):
    if not ID.fullmatch(case_id):
        raise QueueError(404, "I could not find that case.")
    return case_id


def visitor(request):
    value = request.cookies.get(COOKIE, "")
    return value if ID.fullmatch(value) else None


def create_app(queue, model, supervisor, *, local=False, public_origin=None, ready=lambda: True,
               recorded=lambda: None, secret=""):
    async def read_body(request, required, optional=()):
        return await body(request, required, optional, local=local, public_origin=public_origin)

    @asynccontextmanager
    async def lifespan(_app):
        supervisor.start()
        try:
            yield
        finally:
            supervisor.stop()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def security(request, call_next):
        try:
            response = await call_next(request)
        except Exception:
            response = JSONResponse({"message": "I could not complete that request."}, status_code=503)
        response.headers.update(HEADERS)
        return response

    @app.exception_handler(QueueError)
    async def error(_request, exc):
        result = {"message": str(exc)}
        if exc.field:
            result["field"] = exc.field
        if exc.status == 429:
            result["recorded"] = "/api/recorded"
        return JSONResponse(result, status_code=exc.status)

    @app.get("/", response_class=HTMLResponse)
    def home():
        page = (ASSETS / "index.html").read_text(encoding="utf-8")
        return page.replace("<!-- mode -->", '<span class="mode">LOCAL TEST</span>' if local else "")

    def asset(name, media_type):
        @app.get("/" + name, name=name)
        def send():
            content = (ASSETS / name).read_bytes()
            return Response(content if media_type.startswith("font/") else content.replace(b"\r\n", b"\n"), media_type=media_type)

    for name, media_type in STATIC.items():
        asset(name, media_type)

    @app.get("/api/measured")
    def measured():
        return Response((ASSETS / "measured.json").read_bytes(), media_type="application/json")

    @app.get("/api/health")
    def health():
        return {"ready": bool(ready() and queue.ready()), **queue.health(), **({"mode": "LOCAL TEST"} if local else {})}

    @app.get("/api/days")
    def days():
        return {"days": public_days(), "replies": public_replies(), "examples": EXAMPLES}

    @app.post("/api/cases", status_code=201)
    async def create(request: Request):
        from starlette.concurrency import run_in_threadpool

        value = await read_body(request, ("day", "choice", "complaint"), ("typed",))
        day, choice, complaint, raw = value["day"], value["choice"], value["complaint"], value.get("typed")
        if type(day) is not str or day not in DAYS or type(choice) is not str or choice not in CHOICES:
            raise QueueError(422, "Choose one of the displayed days and replies.")
        if (type(complaint) is not str or not complaint.strip() or len(complaint) > COMPLAINT_LIMIT
                or sensitive(complaint, secret)):
            raise QueueError(422, f"Enter a complaint of 1 to {COMPLAINT_LIMIT} characters without private details.")
        if choice == "typed":
            try:
                parsed = typed_value(raw)
                if type(parsed) is str and sensitive(parsed, secret):
                    raise ValueError("Use a made-up reference without private details.")
            except ValueError as exc:
                raise QueueError(422, str(exc), field="typed") from None
        elif choice == "own":
            try:
                own_reply(raw)
                if sensitive(raw, secret):
                    raise ValueError("Use made-up values without private details.")
            except ValueError as exc:
                raise QueueError(422, str(exc), field="own") from None
        elif raw is not None:
            raise QueueError(422, "Provide a typed value only for the typed reply.")
        if not ready() or not queue.ready():
            raise QueueError(503, "The case worker is unavailable. You can watch a recorded case.")
        visitor_id = visitor(request) or token_hex(20)
        case_id, cancel_secret = queue.create(visitor_id, day, choice, raw, complaint.strip())
        try:
            test = await run_in_threadpool(model.choose, complaint.strip())
        except Exception:
            # There is one kind of test, and the visitor still has to confirm it.
            if APPLICABLE.search(complaint):
                queue.emit(case_id, "notice", message="The AI couldn't be reached, so fixed rules chose the test.")
                queue.choose(case_id, True)
            else:
                queue.choose(case_id, False, "I could not reach the model to choose a test.")
        else:
            queue.choose(case_id, test == {"type": "settle_total"} and bool(APPLICABLE.search(complaint)))
        status = queue.public(case_id, 0)
        result = JSONResponse({**status, "cancel_secret": cancel_secret,
                               **({"examples": EXAMPLES} if status["state"] == "NOT_SURE" else {})}, status_code=201)
        result.set_cookie(COOKIE, visitor_id, httponly=True, samesite="strict", secure=not local)
        return result

    @app.post("/api/cases/{case_id}/confirm")
    async def confirm(case_id: str, request: Request):
        value = await read_body(request, ("test",))
        if value["test"] != "settle_total":
            raise QueueError(422, "Confirm the settle-up test.")
        return queue.confirm(case_identifier(case_id), visitor(request))

    @app.post("/api/cases/{case_id}/apply", status_code=201)
    async def put_in(case_id: str, request: Request):
        await read_body(request, ())
        if not ready():
            raise QueueError(503, "The case worker is unavailable. Try again later.")
        new_id, new_secret = queue.apply(case_identifier(case_id), visitor(request))
        return {**queue.public(new_id, 0), "cancel_secret": new_secret}

    @app.post("/api/cases/{case_id}/decide")
    async def decide(case_id: str, request: Request):
        value = await read_body(request, ("secret", "choice"))
        if type(value["secret"]) is not str or not CANCEL_SECRET.fullmatch(value["secret"]):
            raise QueueError(403, "This secret does not match the case.")
        if value["choice"] not in ("keep", "undo"):
            raise QueueError(422, "Choose keep or undo.")
        return queue.decide(case_identifier(case_id), value["secret"], value["choice"])

    @app.get("/api/cases/{case_id}")
    def status(case_id: str, request: Request):
        params = request.query_params.multi_items()
        if params and (len(params) != 1 or params[0][0] != "since" or not re.fullmatch(r"[0-9]{1,9}", params[0][1])):
            raise QueueError(422, "Use a nonnegative event cursor.")
        return queue.public(case_identifier(case_id), int(params[0][1]) if params else 0)

    @app.post("/api/cases/{case_id}/cancel")
    async def cancel(case_id: str, request: Request):
        value = await read_body(request, ("secret",))
        if type(value["secret"]) is not str or not CANCEL_SECRET.fullmatch(value["secret"]):
            raise QueueError(403, "This cancellation secret does not match the case.")
        return queue.cancel(case_identifier(case_id), value["secret"])

    @app.get("/api/cases/{case_id}/proof")
    def proof(case_id: str):
        return queue.public(case_identifier(case_id), 0, proof=True)

    @app.get("/api/recorded")
    def replay_saved():
        saved = recorded()
        if saved is None:
            raise QueueError(404, "There is no saved recorded case yet.")
        return recording_reply(saved, secret)

    return app
