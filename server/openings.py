"""Verified opening snapshots. Use the same transaction as the account revision."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from babel.numbers import get_currency_precision
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from bank_balances import attach_balances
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


def attach(db, hotel, accounts, through, yearly=False):
    openings = latest(db, hotel["id"])
    totals = Ledger.movement_in(db, hotel, through)["minor_units"]
    expenses, dates = {}, {}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='bank_action'").fetchone():
        activity = db.execute("""SELECT b.account_id,json_extract(r.data,'$.posted') day
            FROM bank_row r JOIN source_batch b ON b.id=r.batch
            LEFT JOIN source_withdrawal w ON w.batch_id=b.id
            WHERE w.batch_id IS NULL AND b.hotel_id=?""",(hotel["id"],))
        for item in activity:
            key=item["account_id"]
            if item["day"]<=through.isoformat():
                dates[key]=max(dates.get(key,""),item["day"])
        posted = db.execute("""SELECT b.account_id,l.side,l.units FROM bank_action a
            JOIN source_batch b ON a.batch=b.id
            JOIN journal j ON j.hotel_id=b.hotel_id AND j.id=a.entry
            JOIN journal_line l ON l.hotel_id=j.hotel_id AND l.entry_id=j.id
            JOIN ledger_account c ON c.hotel_id=l.hotel_id AND c.code=l.code
            WHERE c.class='expense' AND b.hotel_id=? AND j.effective_date BETWEEN ? AND ?""",
            (hotel["id"],through.replace(month=1 if yearly else through.month, day=1).isoformat(),through.isoformat()))
        for item in posted:
            key=item["account_id"]
            expenses[key]=expenses.get(key,0)+item["units"]*(1 if item["side"]=="debit" else -1)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='active_refund'").fetchone():
        for item in db.execute("""SELECT b.account_id,json_extract(r.data,'$.amount') amount
                FROM active_refund f JOIN bank_row r USING(batch,position) JOIN source_batch b ON b.id=f.batch
                WHERE f.hotel=? AND f.entry IS NOT NULL AND json_extract(r.data,'$.posted') BETWEEN ? AND ?""",
                (hotel["id"],through.replace(month=1 if yearly else through.month,day=1).isoformat(),through.isoformat())):
            key=item["account_id"]
            expenses[key]=expenses.get(key,0)-int(item["amount"])
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='active_desk'").fetchone():
        for item in db.execute("""SELECT e.account,l.units FROM active_desk e
                JOIN journal_line l ON l.hotel_id=e.hotel AND l.entry_id=e.entry
                WHERE e.hotel=? AND e.day BETWEEN ? AND ? AND l.code LIKE 'expense:%'""",
                (hotel["id"],through.replace(month=1 if yearly else through.month,day=1).isoformat(),through.isoformat())):
            key=item["account"]
            expenses[key]=expenses.get(key,0)+item["units"]
    owner_totals = {}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='active_owner'").fetchone():
        for item in db.execute("""SELECT b.account_id, l.side, l.units FROM active_owner d
                JOIN source_batch b ON b.id=d.batch
                JOIN journal j ON j.hotel_id=d.hotel AND j.id=d.entry
                JOIN journal_line l ON l.hotel_id=j.hotel_id AND l.entry_id=j.id
                WHERE d.hotel=? AND l.code IN ('owner-contributions','owner-withdrawals')
                AND j.effective_date BETWEEN ? AND ?""", (hotel["id"],
                through.replace(month=1 if yearly else through.month,day=1).isoformat(),through.isoformat())):
            key = (item["account_id"],item["side"])
            owner_totals[key] = owner_totals.get(key,0) + item["units"]
    for row in accounts:
        for field,side in (("withdrawals_minor","debit"),("contributions_minor","credit")):
            value = owner_totals.get((row["id"],side))
            row[field] = str(value) if value else None
        row["bank_through"]=dates.get(row["id"])
        row["expense_minor"]=str(expenses[row["id"]]) if row["id"] in expenses else None
        opening = openings.get(row["id"])
        row["opening"] = None
        row["balance_minor"] = None
        if opening:
            row["opening"] = {k: opening[k] for k in ("amount","currency","source","notes","as_of")}
            if opening["as_of"] <= through.isoformat():
                row["balance_minor"] = str(totals.get("financial:" + row["id"], 0))
    attach_balances(db, hotel, accounts, through)
    return accounts


def record(db, ledger, hotel, account, details, units, previous):
    hotel_id, account_id = hotel["id"], account["id"]
    code = "financial:" + account_id
    if previous and db.execute("""SELECT 1 FROM journal_line l JOIN journal j
            ON j.hotel_id=l.hotel_id AND j.id=l.entry_id
            WHERE l.hotel_id=? AND l.code=? AND j.source NOT LIKE 'opening:%'
            AND j.effective_date<? LIMIT 1""",(hotel_id,code,details["as_of"])).fetchone():
        raise ValueError("Opening date cannot follow posted account activity.")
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
