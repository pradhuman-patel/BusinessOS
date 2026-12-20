"""One-page SynXis statistics reports. Monetary values are signed minor-unit strings."""
from datetime import date, datetime
import json
import re

from babel.numbers import get_currency_precision

from banking import minor
from ledger import Entry, Line, Posting, MAX_UNITS
from openings import today

VERSION = "synxis-statistics-v1"
SCHEMA = """
CREATE TABLE IF NOT EXISTS synxis_daily (
    batch TEXT PRIMARY KEY REFERENCES source_batch(id), hotel_id TEXT NOT NULL REFERENCES hotel(id),
    day TEXT NOT NULL, report TEXT NOT NULL, entry TEXT,
    FOREIGN KEY(hotel_id, entry) REFERENCES journal(hotel_id,id)
);
CREATE INDEX IF NOT EXISTS synxis_days ON synxis_daily(hotel_id, day);
"""
LABELS = {
    "rooms": "Rooms", "available": "Available Rooms", "occupied": "Rooms Occupied",
    "sold": "Revenue Rooms", "adr": "ADR without Comps",
    "revpar": "Room Revenue Per Available Room",
    "room": "Total Room Revenue", "tax": "Total Tax Revenue",
    "food": "Total F&B Revenue", "other": "Total Other Revenue",
    "gross": "Total Hotel Revenue (Incl. Tax)", "cash": "Total Cash Payments",
    "card": "Total Card Payments", "payments": "Total Payments",
    "direct": "Total Direct Bill Transfers", "transfer": "Total Bank Transfer Payments",
}
COUNTS = ("rooms", "available", "occupied", "sold")
COMPONENTS = ("room", "food", "other", "tax")


def extract(items):
    if len(items) != 1 or items[0]["status"] == "invalid":
        raise ValueError("Choose a searchable single-day Statistics Report PDF.")
    lines = [" ".join(line.split()) for line in items[0]["cells"][0].splitlines() if line.strip()]

    def one(pattern, label):
        hits = [m for line in lines if (m := re.fullmatch(pattern, line, re.I))]
        if len(hits) != 1:
            raise ValueError(f"Expected one {label}. Check the SynXis Statistics Report layout.")
        return hits[0]

    stamp = one(r"Statistics Report for\s*:\s*(?:Yesterday|Today)?\s*\(?(\d{1,2} [A-Za-z]{3} \d{4})\)? Page 1 of 1",
                "business date")[1]
    day = datetime.strptime(stamp, "%d %b %Y").date()
    header = one(r"Hotel:\s*(.+?)\s*\((\d+)\) .+ Currency\s*:\s*([A-Z]{3})", "hotel and currency")
    currency = header[3].upper()
    precision = get_currency_precision(currency)
    one("Current Year Last Year", "current and prior year header")
    for section in ("Room Statistics", "Revenue"):
        one(section + " Today MTD YTD Today MTD YTD", section + " column header")
    columns = [{}, {}, {}]
    for key, label in LABELS.items():
        match = one(re.escape(label) + r" ((?:[-0-9.,]+ ){5}[-0-9.,]+)", label + " row")
        for col, raw in zip(columns, match[1].split()[:3]):
            value = minor(raw, 0 if key in COUNTS else precision)
            if key in COUNTS and value < 0:
                raise ValueError("Negative room counts require review.")
            col[key] = str(value)
    for col in columns:
        col["net"] = str(sum(int(col[k]) for k in ("room", "food", "other")))
    daily = columns[0]
    if int(daily["net"]) + int(daily["tax"]) != int(daily["gross"]):
        raise ValueError("Daily revenue plus tax does not equal the reported hotel total.")
    if sum(abs(int(daily[k])) for k in COMPONENTS) > MAX_UNITS:
        raise ValueError("Daily amounts exceed the ledger limit.")
    if not (0 <= int(daily["sold"]) <= int(daily["occupied"]) <= int(daily["available"]) <= int(daily["rooms"])):
        raise ValueError("Check the daily occupied, available and revenue room counts.")
    return dict(day=day.isoformat(), property=header[1], code=header[2], currency=currency,
                daily=daily, mtd=columns[1], ytd=columns[2])


def review(db, profile, report):
    if profile["currency"] != report["currency"]:
        return "The report currency differs from the hotel currency."
    if int(report["daily"]["rooms"]) != profile["rooms"]:
        return "Room count differs from the hotel profile. Verify the property."
    if report["day"] > today(profile).isoformat():
        return "This business date is in the future."
    prior = db.execute("""SELECT d.day, d.report FROM synxis_daily d
        LEFT JOIN source_withdrawal w ON w.batch_id=d.batch
        WHERE d.hotel_id=? AND w.batch_id IS NULL""", (profile["id"],))
    for row in prior:
        previous = json.loads(row["report"])
        if previous["code"] != report["code"]:
            return "The hotel code differs from previous SynXis reports."
        if row["day"] == report["day"]:
            if previous["daily"] == report["daily"]:
                return "This business day is already saved. Check Import history."
            return "Conflicting daily figures. Review and withdraw the original before approving a correction."
    return None


def record(db, ledger, profile, batch, report):
    entry = None
    if not report["historical"]:
        daily = report["daily"]
        lines = []
        for key in (*COMPONENTS, "gross"):
            units = int(daily[key])
            if not units:
                continue
            code = "pms:receivable" if key == "gross" else "pms:" + key
            classification = {"gross": "asset", "tax": "liability"}.get(key, "income")
            ledger.register_in(db, profile["id"], code, classification)
            debit = (key == "gross") == (units > 0)
            lines.append(Line(code=code, side="debit" if debit else "credit", units=abs(units)))
        if lines:
            entry = ledger.post_in(db, profile, Entry(hotel_id=profile["id"], actor="local-owner",
                source="synxis:" + batch, description="Daily hotel charges and tax",
                currency=profile["currency"], effective_date=date.fromisoformat(report["day"]), lines=lines))
    db.execute("INSERT INTO synxis_daily VALUES (?,?,?,?,?)",
               (batch, profile["id"], report["day"], json.dumps(report), entry))


def reverse(db, ledger, hotel, batch):
    row = db.execute("""SELECT d.* FROM synxis_daily d LEFT JOIN source_withdrawal w ON w.batch_id=d.batch
        WHERE d.batch=? AND d.hotel_id=? AND w.batch_id IS NULL""", (batch, hotel)).fetchone()
    if row and row["entry"]:
        profile = db.execute("SELECT * FROM hotel WHERE id=?", (hotel,)).fetchone()
        ledger.reverse_in(db, profile, row["entry"], Posting(hotel_id=hotel, actor="local-owner",
            source="synxis:reverse:" + batch, description="Withdraw daily hotel charges and tax",
            currency=profile["currency"], effective_date=date.fromisoformat(row["day"])))


def summary(db, hotel, through, yearly=False):
    rows = db.execute("""SELECT d.report FROM synxis_daily d
        LEFT JOIN source_withdrawal w ON w.batch_id=d.batch
        WHERE d.hotel_id=? AND d.day BETWEEN ? AND ? AND w.batch_id IS NULL
        ORDER BY d.day""", (hotel, through.replace(month=1 if yearly else through.month, day=1).isoformat(), through.isoformat()))
    reports = [json.loads(row[0]) for row in rows]
    active = [r for r in reports if not r["historical"]]
    if not active:
        return None
    # Cumulative columns are a snapshot from the last report, never added to postings.
    return dict(days=len(active), latest=active[-1]["day"], ytd=active[-1]["ytd"] if yearly else None,
                mtd=None if yearly else active[-1]["mtd"], daily=active[-1]["daily"],
                **{k: str(sum(int(r["daily"][k]) for r in active))
                   for k in ("net", "tax", "room", "available", "occupied", "sold")})
