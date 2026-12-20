"""Hotel-scoped account directory. Changes append revisions, including archives."""
import sqlite3
from datetime import date
import ledger
import openings
from contextlib import closing
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field


class Account(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["Checking", "Savings", "Credit card", "Loan", "Cash", "Petty cash", "Other"]
    institution: str = Field(default="", max_length=100)
    last4: str = Field(default="", pattern=r"^([0-9]{4})?$")
    archived: bool = Field(default=False, strict=True)
    opening: openings.Opening | None = None
    version: int = Field(default=0, ge=0, strict=True)


def directory(path: Path, profile_store):
    router = APIRouter(prefix="/api/accounts")

    book = ledger.Ledger(path)

    def access(account_id=None, change=None, through=None, yearly=False):
        hotel = profile_store()
        if not hotel:
            raise HTTPException(409, "Set up your hotel first.")
        hotel_id = hotel["id"]
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("""CREATE TABLE IF NOT EXISTS account_revision (
                hotel_id TEXT NOT NULL REFERENCES hotel(id),
                id TEXT NOT NULL, version INTEGER NOT NULL,
                name TEXT NOT NULL, kind TEXT NOT NULL, institution TEXT NOT NULL,
                last4 TEXT NOT NULL, archived INTEGER NOT NULL,
                recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(hotel_id,id,version))""")
            db.executescript(ledger.SCHEMA + openings.SCHEMA)
            db.execute("BEGIN IMMEDIATE" if change else "BEGIN")
            hotel = db.execute("SELECT * FROM hotel WHERE id=?", (hotel_id,)).fetchone()
            cutoff = min(through or date.max, openings.today(hotel))
            rows = db.execute("""SELECT * FROM account_revision a
                WHERE hotel_id=? AND version=(SELECT MAX(version) FROM account_revision
                    WHERE hotel_id=a.hotel_id AND id=a.id)
                ORDER BY name COLLATE NOCASE""", (hotel_id,))
            current = {r["id"]: dict(r) | {"archived": bool(r["archived"])} for r in rows}
            if not change:
                return openings.attach(db, hotel, list(current.values()), cutoff, yearly)
            old = current.get(account_id)
            values = change.model_dump(exclude={"version", "opening"})
            revised = False
            if change.opening is not None:
                if change.archived or (old and old["archived"]):
                    raise HTTPException(409, "Restore the account before changing its balance.")
                details, units = change.opening.normalize(hotel, change.kind)
                previous = openings.latest(db, hotel_id).get(account_id)
                revised = not previous or any(previous[k] != v for k,v in details.items() if k != "verified")
            if old and not revised and all(old[k] == v for k, v in values.items()):
                return openings.attach(db, hotel, [old], cutoff)[0]
            if change.version != (old["version"] if old else 0):
                raise HTTPException(409, "This account changed. Reload before editing.")
            if old and old["kind"] != change.kind:
                mapped = db.execute("""SELECT 1 FROM sqlite_master
                    WHERE type='table' AND name='ledger_account'""").fetchone()
                if mapped and db.execute("""SELECT 1 FROM ledger_account
                        WHERE hotel_id=? AND financial_id=?""", (hotel_id, account_id)).fetchone():
                    raise HTTPException(409, "The account type is linked to the ledger and cannot change.")
            if not old and change.archived:
                raise HTTPException(422, "Create an active account first.")
            if old and old["archived"] and change.archived:
                raise HTTPException(409, "Restore this account before editing.")
            if any(key != account_id and row["name"].casefold() == change.name.casefold()
                   for key, row in current.items()):
                raise HTTPException(409, "That name is already used. Check archived accounts or choose another name.")
            row = db.execute("""INSERT INTO account_revision
                (hotel_id,id,version,name,kind,institution,last4,archived)
                VALUES (:hotel_id,:id,:version,:name,:kind,:institution,:last4,:archived)
                RETURNING *""", dict(values, hotel_id=hotel_id, id=account_id,
                                     version=change.version + 1)).fetchone()
            if revised:
                openings.record(db, book, hotel, row, details, units, previous)
            result = dict(row) | {"archived": change.archived}
            return openings.attach(db, hotel, [result], cutoff)[0]

    @router.get("")
    def accounts(through: date | None = None, yearly: bool = False):
        return access(through=through, yearly=yearly)

    @router.put("/{account_id}")
    def save(account_id: UUID, account: Account):
        try:
            return access(str(account_id), account)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return router
