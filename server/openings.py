"""Verified opening snapshots. Use the same transaction as the account revision."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from babel.numbers import get_currency_precision
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ledger import Entry, Ledger, Line, MAX_UNITS, Posting

SCHEMA = """
CREATE TABLE IF NOT EXISTS opening_revision (
    hotel_id TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL,
    amount TEXT NOT NULL, as_of TEXT NOT NULL, source TEXT NOT NULL,
    notes TEXT NOT NULL, currency TEXT NOT NULL, entry_id TEXT,
    verified_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(hotel_id,id,version),
    FOREIGN KEY(hotel_id,id,version) REFERENCES account_revision(hotel_id,id,version),
    FOREIGN KEY(hotel_id,entry_id) REFERENCES journal(hotel_id,id)
);
CREATE TRIGGER IF NOT EXISTS opening_no_update BEFORE UPDATE ON opening_revision
BEGIN SELECT RAISE(ABORT,'Opening records are immutable'); END;
CREATE TRIGGER IF NOT EXISTS opening_no_delete BEFORE DELETE ON opening_revision
BEGIN SELECT RAISE(ABORT,'Opening records are immutable'); END;
"""


class Opening(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    amount: str = Field(pattern=r"^-?[0-9]{1,19}(\.[0-9]{1,4})?$")
    as_of: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    currency: str
    source: str = Field(min_length=1, max_length=160)
    notes: str = Field(default="", max_length=500)
    verified: StrictBool

    def normalize(self, hotel, kind):
        if not self.verified or self.currency != hotel["currency"]:
            raise ValueError("Verify the opening balance in the hotel currency.")
        if not date.fromisoformat(hotel["start_date"]) <= date.fromisoformat(self.as_of) <= today(hotel):
            raise ValueError("Choose a date from the financial start date through today.")
        digits = get_currency_precision(self.currency)
        whole, _, fraction = self.amount.lstrip("-").partition(".")
        if len(fraction) > digits:
            raise ValueError(f"{self.currency} accepts up to {digits} decimal places.")
        units = int(whole + fraction.ljust(digits, "0"))
        if units > MAX_UNITS:
            raise ValueError("Amount exceeds the ledger limit.")
        if self.amount.startswith("-") and units:
            if kind not in ("Checking", "Savings", "Other"):
                raise ValueError("Enter a non-negative opening amount.")
            units = -units
        normalized = str(int(whole)) + ("." + fraction.ljust(digits, "0") if digits else "")
        return self.model_dump() | {"amount": ("-" if units < 0 else "") + normalized}, units


def today(hotel):
    return datetime.now(ZoneInfo(hotel["timezone"])).date()


def latest(db, hotel_id):
    rows = db.execute("""SELECT * FROM opening_revision o WHERE hotel_id=?
        AND version=(SELECT max(version) FROM opening_revision
        WHERE hotel_id=o.hotel_id AND id=o.id)""", (hotel_id,))
    return {row["id"]: dict(row) for row in rows}


def attach(db, hotel, accounts, through):
    openings = latest(db, hotel["id"])
    totals = Ledger.movement_in(db, hotel, through)["minor_units"]
    for row in accounts:
        opening = openings.get(row["id"])
        row["opening"] = None
        row["balance_minor"] = None
        if opening:
            row["opening"] = {k: opening[k] for k in ("amount","currency","source","notes","as_of")}
            if opening["as_of"] <= through.isoformat():
                row["balance_minor"] = str(totals.get("financial:" + row["id"], 0))
    return accounts


def record(db, ledger, hotel, account, details, units, previous):
    hotel_id, account_id = hotel["id"], account["id"]
    code = "financial:" + account_id
    liability = account["kind"] in ("Loan", "Credit card")
    ledger.register_in(db, hotel_id, code, "liability" if liability else "asset", account_id)
    ledger.register_in(db, hotel_id, "opening-equity", "equity")
    ref = f"opening:{account_id}:{account['version']}"
    metadata = dict(hotel_id=hotel_id, actor="local-owner", currency=hotel["currency"])
    if previous and previous["entry_id"]:
        # Offset at the original date so corrected history has no residual balance.
        ledger.reverse_in(db, hotel, previous["entry_id"], Posting(
            **metadata, source=ref + ":reverse", description="Correct opening balance",
            effective_date=date.fromisoformat(previous["as_of"])))
    entry_id = None
    if units:
        debit = (units > 0) != liability
        entry_id = ledger.post_in(db, hotel, Entry(
            **metadata, source=ref, description="Verified opening balance",
            effective_date=date.fromisoformat(details["as_of"]),
            lines=[Line(code=code, side="debit" if debit else "credit", units=abs(units)),
                   Line(code="opening-equity", side="credit" if debit else "debit", units=abs(units))]))
    # Zero is verified evidence but does not require a zero-value journal.
    db.execute("""INSERT INTO opening_revision
        (hotel_id,id,version,amount,as_of,source,notes,currency,entry_id)
        VALUES (:hotel_id,:id,:version,:amount,:as_of,:source,:notes,:currency,:entry_id)""",
        dict(account) | details | {"entry_id": entry_id})
