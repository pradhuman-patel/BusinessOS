from imports import import_routes
from ledger import Ledger
from accounts import directory
import os
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from uuid import uuid4
from zoneinfo import available_timezones

import pycountry
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

ZONES = sorted(available_timezones() - {"localtime", "Factory"})
CURRENCIES = dict(sorted((c.alpha_3, c.name) for c in pycountry.currencies
                         if c.alpha_3 not in {"XXX", "XTS"}))


class Profile(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    location: str = Field(min_length=1, max_length=200)
    timezone: str
    currency: str
    start_date: date
    rooms: int = Field(strict=True, gt=0, le=9007199254740991)

    @field_validator("start_date", mode="before")
    @classmethod
    def calendar_date(cls, value):
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError("Use YYYY-MM-DD")
        return value

    @field_validator("timezone", "currency")
    @classmethod
    def recognized(cls, value, info):
        if value not in (ZONES if info.field_name == "timezone" else CURRENCIES):
            raise ValueError("Choose a listed option")
        return value


def create_app(path: Path):
    api = FastAPI()
    api.state.ledger = Ledger(path)
    api.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])

    @api.exception_handler(sqlite3.Error)
    @api.exception_handler(OSError)
    async def storage_error(request: Request, exc: Exception):
        return JSONResponse({"detail": "Local storage unavailable"}, status_code=503)

    def profile_store(profile=None):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("""CREATE TABLE IF NOT EXISTS hotel (
                slot INTEGER PRIMARY KEY CHECK(slot=1), id TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL, location TEXT NOT NULL, timezone TEXT NOT NULL,
                currency TEXT NOT NULL, start_date TEXT NOT NULL, rooms INTEGER NOT NULL CHECK(rooms>0)
            )""")
            if profile is not None:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='journal'").fetchone():
                    conflict = db.execute("""SELECT 1 FROM hotel h JOIN journal j ON h.id=j.hotel_id
                        WHERE h.currency!=? OR j.effective_date<? LIMIT 1""",
                        (profile.currency, profile.start_date.isoformat())).fetchone()
                    if conflict:
                        raise HTTPException(409, "Profile change conflicts with posted activity.")
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='opening_revision'").fetchone():
                    if db.execute("""SELECT 1 FROM opening_revision WHERE currency!=? OR as_of<? LIMIT 1""",
                                  (profile.currency, profile.start_date.isoformat())).fetchone():
                        raise HTTPException(409, "Profile change conflicts with verified openings.")
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='bank_run'").fetchone():
                    if db.execute("SELECT 1 FROM bank_run WHERE currency!=? LIMIT 1",(profile.currency,)).fetchone():
                        raise HTTPException(409,"Currency is locked by processed transactions.")
                db.execute("""INSERT INTO hotel
                    VALUES (1,:id,:name,:location,:timezone,:currency,:start_date,:rooms)
                    ON CONFLICT(slot) DO UPDATE SET name=excluded.name, location=excluded.location,
                    timezone=excluded.timezone, currency=excluded.currency,
                    start_date=excluded.start_date, rooms=excluded.rooms""",
                    dict(id=str(uuid4()), **profile.model_dump(mode="json")))
            row = db.execute("SELECT id,name,location,timezone,currency,start_date,rooms FROM hotel").fetchone()
            return dict(row) if row else None

    @api.get("/api/setup")
    def setup():
        return {"profile": profile_store(), "zones": ZONES, "currencies": CURRENCIES}

    @api.put("/api/profile")
    def save(profile: Profile):
        return profile_store(profile)

    api.include_router(directory(path, profile_store))
    for router in import_routes(path, profile_store):
        api.include_router(router)

    dist = Path(__file__).resolve().parents[1] / "client" / "dist"
    if dist.is_dir():
        api.mount("/", StaticFiles(directory=dist, html=True))
    return api


app = create_app(Path(os.getenv("BUSINESSOS_DB", Path.home() / ".businessos" / "hotel.sqlite3")))
