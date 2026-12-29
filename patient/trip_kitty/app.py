"""Trip Kitty's expense and settlement routes."""

from contextlib import closing
import csv
from decimal import Decimal, ROUND_HALF_UP
from html import escape
import io
import json
import os
from pathlib import Path
import sqlite3
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import ValidationError

from .reader import read_rate as original_read_rate

ROOT = Path(__file__).resolve().parent
PEOPLE = ("Asha", "Dev")


def initialize(database):
    with closing(sqlite3.connect(database)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS expenses (id TEXT PRIMARY KEY, trip TEXT, title TEXT, payer TEXT, "
                   "cents INTEGER CHECK(cents > 0), currency TEXT)")
        db.executemany("INSERT OR IGNORE INTO expenses VALUES (?, ?, ?, ?, ?, ?)", [
            ("base", "weekend", "Train snack", "Asha", 100, "USD"),
            ("frozen", "gate2-frozen", "Test snack", "Asha", 100, "USD"),
        ])
        db.commit()
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def create_app(database=None, rates_url=None):
    database = Path(database or os.environ.get("TRIP_KITTY_DB", ROOT / "trip.sqlite"))
    rates_url = rates_url or os.environ.get("TRIP_KITTY_RATES", "http://127.0.0.1:8099")
    settings = json.loads((ROOT / "settings.json").read_text(encoding="utf-8"))
    application = FastAPI(title=settings["title"], docs_url=None, redoc_url=None)
    reader = original_read_rate
    if (ROOT / "adapter.py").is_file():
        from .adapter import read_rate as reader

    def expenses(trip):
        with closing(sqlite3.connect(database)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("SELECT * FROM expenses WHERE trip=? ORDER BY id", (trip,))]

    @application.get("/api/expenses")
    def expense_list(trip: str = "weekend"):
        return expenses(trip)

    @application.post("/api/expenses", status_code=201)
    def add_expense(item: dict):
        required = ("id", "trip", "title", "payer", "cents", "currency")
        if (set(item) != set(required) or type(item["cents"]) is not int or not 0 < item["cents"] <= 100_000_000
                or not all(isinstance(item[key], str) and 0 < len(item[key]) <= 100 for key in required if key != "cents")
                or item["payer"] not in PEOPLE or item["currency"] not in {"INR", "USD"}):
            raise HTTPException(422, "invalid expense")
        try:
            with closing(sqlite3.connect(database)) as db, db:
                db.execute("INSERT INTO expenses VALUES (?, ?, ?, ?, ?, ?)", tuple(item[key] for key in required))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "expense already exists") from None
        return item

    @application.get("/expenses.csv")
    def export(trip: str = "weekend"):
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=["id", "trip", "title", "payer", "cents", "currency"])
        writer.writeheader()
        writer.writerows(expenses(trip))
        return Response(buffer.getvalue(), media_type="text/csv")

    @application.get("/settle")
    def settle(request: Request, trip: str = "weekend"):
        try:
            with build_opener(ProxyHandler({})).open(rates_url + "/rates?from=USD&to=INR", timeout=3) as reply:
                rate = reader(json.load(reply))
        except ValidationError as exc:
            errors = exc.errors()
            if len(errors) == 1 and errors[0]["loc"] == ("reference",) and errors[0]["type"] == "string_type":
                raise HTTPException(422, "reference:string_type") from None
            raise HTTPException(422, "rate:invalid") from None
        except ValueError as exc:
            if str(exc) == "reference must contain digits only":
                raise HTTPException(422, "reference:digits_only") from None
            raise
        except URLError:
            raise HTTPException(502, "rate:unavailable") from None
        if rate.currency != settings["currency"]:
            raise HTTPException(422, "currency:mismatch")
        balances = dict.fromkeys(PEOPLE, 0)
        for item in expenses(trip):
            cents = item["cents"]
            if item["currency"] == "USD":
                cents = int((Decimal(cents) * Decimal(str(rate.rate))).quantize(Decimal("1"), ROUND_HALF_UP))
            first, second = divmod(cents, 2)
            balances[PEOPLE[0]] -= first + second
            balances[PEOPLE[1]] -= first
            balances[item["payer"]] += cents
        if request.headers.get("accept") == "application/json":
            return {"balances_cents": balances, "reference": rate.reference}
        rows = "".join(f"<li>{name}: {balance / 100:.2f} {escape(rate.currency)}</li>" for name, balance in balances.items())
        return HTMLResponse(f"<title>{escape(settings['title'])}</title><h1>Settle up</h1><ul>{rows}</ul>")

    @application.get("/poster", response_class=HTMLResponse)
    def poster():
        asset = ROOT / "poster.html"
        if not asset.is_file():
            raise HTTPException(404, "poster unavailable")
        return asset.read_text(encoding="utf-8")

    return application


app = create_app()
