"""Internal posting boundary for reviewed activities. All amounts are minor units."""
import sqlite3
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_UNITS = 2**63 - 1
SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger_account (
    hotel_id TEXT REFERENCES hotel(id) NOT NULL,
    code TEXT NOT NULL, class TEXT NOT NULL
        CHECK(class IN ('asset','liability','equity','income','expense')),
    financial_id TEXT,
    PRIMARY KEY(hotel_id,code), UNIQUE(hotel_id,financial_id)
);
CREATE TABLE IF NOT EXISTS journal (
    hotel_id TEXT REFERENCES hotel(id) NOT NULL,
    id TEXT NOT NULL, effective_date TEXT NOT NULL, currency TEXT NOT NULL,
    source TEXT NOT NULL, actor TEXT NOT NULL, description TEXT NOT NULL,
    reversal_of TEXT, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(hotel_id,id), UNIQUE(hotel_id,source), UNIQUE(hotel_id,reversal_of),
    FOREIGN KEY(hotel_id,reversal_of) REFERENCES journal(hotel_id,id)
);
CREATE TABLE IF NOT EXISTS journal_line (
    hotel_id TEXT NOT NULL, entry_id TEXT NOT NULL, position INTEGER NOT NULL,
    code TEXT NOT NULL, side TEXT NOT NULL CHECK(side IN ('debit','credit')),
    units INTEGER NOT NULL CHECK(typeof(units)='integer' AND units>0),
    PRIMARY KEY(hotel_id,entry_id,position),
    FOREIGN KEY(hotel_id,code) REFERENCES ledger_account(hotel_id,code),
    FOREIGN KEY(hotel_id,entry_id) REFERENCES journal(hotel_id,id)
        DEFERRABLE INITIALLY DEFERRED
);
-- Lines precede the header in one transaction. The header seals the entry.
CREATE TRIGGER IF NOT EXISTS validate_journal BEFORE INSERT ON journal
BEGIN
    SELECT RAISE(ABORT,'Currency mismatch') WHERE NEW.currency !=
        (SELECT currency FROM hotel WHERE id=NEW.hotel_id);
    SELECT RAISE(ABORT,'Unbalanced journal') WHERE NOT EXISTS (
        SELECT 1 FROM journal_line WHERE hotel_id=NEW.hotel_id AND entry_id=NEW.id
        GROUP BY entry_id HAVING count(DISTINCT code)>=2
        AND sum(CASE side WHEN 'debit' THEN units ELSE 0 END)
          = sum(CASE side WHEN 'credit' THEN units ELSE 0 END));
END;
CREATE TRIGGER IF NOT EXISTS sealed_journal BEFORE INSERT ON journal_line
WHEN EXISTS (SELECT 1 FROM journal WHERE hotel_id=NEW.hotel_id AND id=NEW.entry_id)
BEGIN SELECT RAISE(ABORT,'Posted entry is sealed'); END;
"""
for table in ("journal", "journal_line", "ledger_account"):
    for operation in ("UPDATE", "DELETE"):
        SCHEMA += f"""
        CREATE TRIGGER IF NOT EXISTS prevent_{operation}_{table} BEFORE {operation} ON {table}
        BEGIN SELECT RAISE(ABORT,'Ledger records are immutable'); END;
        """


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)


class Line(Record):
    code: str = Field(min_length=1, max_length=100)
    side: Literal["debit", "credit"]
    units: int = Field(strict=True, gt=0, le=MAX_UNITS)


class Posting(Record):
    hotel_id: str = Field(min_length=1)
    source: str = Field(min_length=1, max_length=200)
    actor: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=500)
    effective_date: date = Field(strict=True)
    currency: str = Field(pattern="^[A-Z]{3}$")


class Entry(Posting):
    lines: tuple[Line, ...] = Field(min_length=2)

    @model_validator(mode="after")
    def balanced(self):
        debit = sum(line.units for line in self.lines if line.side == "debit")
        credit = sum(line.units for line in self.lines if line.side == "credit")
        if debit != credit or debit > MAX_UNITS:
            raise ValueError("Debits and credits must match within the storage limit")
        if len({line.code for line in self.lines}) < 2:
            raise ValueError("Use at least two distinct ledger accounts")
        return self


class Ledger:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def _transaction(self, hotel_id):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA recursive_triggers=ON")
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            hotel = db.execute("SELECT * FROM hotel WHERE id=?", (hotel_id,)).fetchone()
            if not hotel:
                raise ValueError("Unknown hotel")
            yield db, hotel

    def register(self, hotel_id, code, classification, financial_id=None):
        """Map a financial account once, or register a standalone chart code."""
        if not isinstance(code, str) or not 1 <= len(code.strip()) <= 100:
            raise ValueError("Invalid ledger code")
        code = code.strip()
        if classification not in {"asset", "liability", "income", "expense", "equity"}:
            raise ValueError("Invalid classification")
        with self._transaction(hotel_id) as (db, _):
            self.register_in(db, hotel_id, code, classification, financial_id)

    @staticmethod
    def register_in(db, hotel_id, code, classification, financial_id=None):
        if financial_id is not None:
            if not db.execute("""SELECT 1 FROM sqlite_master WHERE type='table'
                                AND name='account_revision'""").fetchone():
                raise ValueError("Active hotel account required")
            account = db.execute("""SELECT kind, archived FROM account_revision
                WHERE hotel_id=? AND id=? ORDER BY version DESC LIMIT 1""",
                (hotel_id, financial_id)).fetchone()
            if not account or account["archived"]:
                raise ValueError("Active hotel account required")
            kind = account["kind"]
            allowed = {"liability"} if kind in {"Credit card", "Loan"} else {"asset"}
            if kind == "Other":
                allowed = {"asset", "liability"}
            if classification not in allowed:
                raise ValueError("Classification conflicts with account type")
        previous = db.execute("""SELECT * FROM ledger_account WHERE hotel_id=?
            AND (code=? OR financial_id=?)""", (hotel_id, code, financial_id)).fetchone()
        values = (hotel_id, code, classification, financial_id)
        if previous:
            if tuple(previous) != values:
                raise ValueError("Account mapping conflict")
            return
        db.execute("INSERT INTO ledger_account VALUES (?,?,?,?)", values)

    @staticmethod
    def _lines(db, hotel_id, entry_id):
        return tuple(Line(**row) for row in db.execute("""SELECT code,side,units
            FROM journal_line WHERE hotel_id=? AND entry_id=? ORDER BY position""",
            (hotel_id, entry_id)))

    def post(self, entry: Entry):
        with self._transaction(entry.hotel_id) as (db, hotel):
            return self.post_in(db, hotel, entry, None)

    def reverse(self, entry_id: str, reason: Posting):
        with self._transaction(reason.hotel_id) as (db, hotel):
            return self.reverse_in(db, hotel, entry_id, reason)

    def reverse_in(self, db, hotel, entry_id, reason):
        lines = self._lines(db, reason.hotel_id, entry_id)
        if not lines:
            raise ValueError("Original entry not found for this hotel")
        flipped = [Line(code=line.code, units=line.units,
                        side="credit" if line.side == "debit" else "debit") for line in lines]
        return self.post_in(db, hotel, Entry(**reason.model_dump(), lines=flipped), entry_id)

    def post_in(self, db, hotel, entry, original=None):
        if entry.currency != hotel["currency"]:
            raise ValueError("Use the hotel's currency")
        if entry.effective_date < date.fromisoformat(hotel["start_date"]):
            raise ValueError("Posting predates the financial start date")
        header = entry.model_dump(mode="json", exclude={"lines"}) | {"reversal_of": original}
        previous = db.execute("SELECT * FROM journal WHERE hotel_id=? AND source=?",
                              (entry.hotel_id, entry.source)).fetchone()
        if previous:
            if (all(previous[k] == v for k, v in header.items())
                    and self._lines(db, entry.hotel_id, previous["id"]) == entry.lines):
                return previous["id"]
            raise ValueError("Source already posted with different details")
        if original:
            row = db.execute("""SELECT effective_date, reversal_of FROM journal
                WHERE hotel_id=? AND id=?""", (entry.hotel_id, original)).fetchone()
            if row["reversal_of"] or row["effective_date"] > header["effective_date"]:
                raise ValueError("Invalid reversal target or date")
            if db.execute("SELECT 1 FROM journal WHERE hotel_id=? AND reversal_of=?",
                          (entry.hotel_id, original)).fetchone():
                raise ValueError("Entry already reversed")
        entry_id = str(uuid4())
        for index, line in enumerate(entry.lines):
            account = db.execute("SELECT financial_id FROM ledger_account WHERE hotel_id=? AND code=?",
                                 (entry.hotel_id, line.code)).fetchone()
            if not account:
                raise ValueError("Unknown ledger account for this hotel")
            if account["financial_id"] and not original:
                current = db.execute("""SELECT archived FROM account_revision WHERE hotel_id=?
                    AND id=? ORDER BY version DESC LIMIT 1""",
                    (entry.hotel_id, account["financial_id"])).fetchone()
                if not current or current["archived"]:
                    raise ValueError("Cannot post new activity to an archived account")
            db.execute("INSERT INTO journal_line VALUES (?,?,?,?,?,?)",
                       (entry.hotel_id, entry_id, index, line.code, line.side, line.units))
        db.execute("""INSERT INTO journal
            (id,hotel_id,effective_date,currency,source,actor,description,reversal_of)
            VALUES (:id,:hotel_id,:effective_date,:currency,:source,:actor,:description,:reversal_of)""",
            header | {"id": entry_id})
        return entry_id

    def history(self, hotel_id):
        with self._transaction(hotel_id) as (db, _):
            return [dict(row) | {"lines": self._lines(db, hotel_id, row["id"])}
                    for row in db.execute("SELECT * FROM journal WHERE hotel_id=? ORDER BY rowid",
                                          (hotel_id,))]

    def movement(self, hotel_id, through: date):
        """Net posted movement in normal account direction, excluding unposted accounts."""
        with self._transaction(hotel_id) as (db, hotel):
            return self.movement_in(db, hotel, through)

    @staticmethod
    def movement_in(db, hotel, through):
        hotel_id = hotel["id"]
        totals = {}
        rows = db.execute("""SELECT code,class,side,units FROM journal_line l
            JOIN ledger_account USING(hotel_id,code)
            JOIN journal j ON j.id=l.entry_id AND j.hotel_id=l.hotel_id
            WHERE l.hotel_id=? AND j.effective_date<=?""", (hotel_id, through.isoformat()))
        for row in rows:
            debit_normal = row["class"] in ("asset", "expense")
            sign = 1 if debit_normal == (row["side"] == "debit") else -1
            totals[row["code"]] = totals.get(row["code"], 0) + sign * row["units"]
        return {"currency": hotel["currency"], "minor_units": totals}
