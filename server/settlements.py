"""Testing-only processor evidence. Links never post to the ledger."""
import json
import re
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field, StrictBool

SCHEMA = """
CREATE TABLE IF NOT EXISTS settlement(
 id TEXT PRIMARY KEY, hotel TEXT NOT NULL REFERENCES hotel(id),
 batch TEXT NOT NULL, position INTEGER NOT NULL, reference TEXT NOT NULL,
 fee INTEGER NOT NULL CHECK(fee>=0), recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(batch,position) REFERENCES bank_row(batch,position)
);
CREATE TABLE IF NOT EXISTS settlement_day(
 match TEXT REFERENCES settlement(id), report TEXT REFERENCES synxis_daily(batch),
 gross INTEGER NOT NULL CHECK(gross>0), PRIMARY KEY(match,report)
);
CREATE TABLE IF NOT EXISTS settlement_undo(
 match TEXT PRIMARY KEY REFERENCES settlement(id), recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE VIEW IF NOT EXISTS active_settlement AS SELECT s.* FROM settlement s
 LEFT JOIN settlement_undo u ON u.match=s.id WHERE u.match IS NULL;
"""


class Evidence(BaseModel):
    reference: str = Field(min_length=1, max_length=100)
    allocations: dict[str, str] = Field(min_length=1, max_length=60)
    fee: str
    confirmed: StrictBool
    revision: int


def enabled(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name='active_settlement'").fetchone()


def provider(r):
    if r["source"] != "Bank" or int(r["amount"]) <= 0:
        return None
    text = " ".join(r["description"].upper().split())
    if re.search(r"\bMERCHANT SERVICE\b.*\bMERCH DEP(?:SEC:|\b)", text):
        return "Merchant Service"
    if re.search(r"\bAMERICAN EXPRESS\b.*\bSETTLEMENT(?:SEC:|\b)", text):
        return "American Express"
    if re.search(r"^CORP LODG CON\b.*\bCR\b", text):
        return "CLC"


def links(db, hotel):
    return db.execute("""SELECT s.*,u.recorded_at undone,r.data,m.currency FROM settlement s
        JOIN bank_row r USING(batch,position) JOIN bank_run m USING(batch)
        LEFT JOIN settlement_undo u ON s.id=u.match WHERE s.hotel=? ORDER BY s.rowid""", (hotel,))


def details(db, uid):
    return [dict(r) for r in db.execute("""SELECT d.day,a.report,CAST(a.gross AS TEXT) gross,b.filename
        FROM settlement_day a JOIN synxis_daily d ON d.batch=a.report JOIN source_batch b ON b.id=d.batch
        WHERE a.match=? ORDER BY d.day""", (uid,))]


def attach(db, hotel, rows):
    if not enabled(db):
        return
    lookup = {(r["batch"],r["position"]):r for r in rows}
    for s in links(db, hotel):
        row = lookup.get((s["batch"],s["position"]))
        if row is None:
            continue
        row["settlement_revision"] = row.get("settlement_revision",0)+1
        if not s["undone"]:
            row.update(status="Reconciled", decision="Merchant settlement", settlement_id=s["id"],
                       processor=provider(row), payout=s["reference"], settlement_fee=str(s["fee"]),
                       allocations=details(db,s["id"]))


def reports(db, hotel, row):
    if row["status"] != "Pending" or provider(row) not in ("American Express","Merchant Service"):
        raise HTTPException(409,"Choose an unmatched card settlement.")
    return available_days(db,hotel,row["posted"],row["currency"])


def available_days(db,hotel,through,currency):
    # SynXis records received payments with a negative sign. Never use revenue or YTD.
    result = []
    for r in db.execute("""SELECT d.batch,d.day,d.report,b.filename,
        (SELECT coalesce(sum(a.gross),0) FROM settlement_day a JOIN active_settlement s ON s.id=a.match
         WHERE a.report=d.batch) used FROM synxis_daily d JOIN source_batch b ON b.id=d.batch
        LEFT JOIN source_withdrawal w ON w.batch_id=d.batch
        WHERE d.hotel_id=? AND w.batch_id IS NULL AND d.day<=? ORDER BY d.day DESC""",
        (hotel,through)):
        data = json.loads(r["report"])
        total = -int(data["daily"]["card"])
        remaining = total-r["used"]
        if data["currency"] == currency and remaining>0:
            result.append(dict(batch=r["batch"],day=r["day"],filename=r["filename"],
                               total=str(total),remaining=str(remaining)))
    return result


def save(db, hotel, row, evidence):
    available = {r["batch"]:int(r["remaining"]) for r in reports(db, hotel, row)}
    ref = " ".join(evidence.reference.split())
    if not ref or not evidence.confirmed or evidence.revision != row.get("settlement_revision",0):
        raise HTTPException(409,"Refresh and confirm the processor payout reference.")
    if db.execute("SELECT 1 FROM active_settlement WHERE hotel=? AND reference=? COLLATE NOCASE",
                  (hotel,ref)).fetchone():
        raise HTTPException(409,"This payout reference is already linked.")
    def units(value):
        if not re.fullmatch(r"[0-9]{1,18}",value):
            raise HTTPException(422,"Invalid settlement amount.")
        return int(value)
    fee = units(evidence.fee)
    amounts = {k:units(v) for k,v in evidence.allocations.items()}
    if any(not 0 < v <= available.get(k,0) for k,v in amounts.items()):
        raise HTTPException(409,"Check the business dates and remaining card payments.")
    if sum(amounts.values())-fee != int(row["amount"]):
        raise HTTPException(409,"Gross payments less withheld fees must equal the bank deposit.")
    uid = str(uuid4())
    db.execute("INSERT INTO settlement(id,hotel,batch,position,reference,fee) VALUES (?,?,?,?,?,?)",
               (uid,hotel,row["batch"],row["position"],ref,fee))
    db.executemany("INSERT INTO settlement_day VALUES (?,?,?)", [(uid,k,v) for k,v in amounts.items()])
    return {"id":uid}


def undo(db, hotel, uid):
    if not db.execute("SELECT 1 FROM active_settlement WHERE hotel=? AND id=?", (hotel,uid)).fetchone():
        raise HTTPException(409,"This settlement is no longer active.")
    db.execute("INSERT INTO settlement_undo(match) VALUES (?)",(uid,))
    return {"id":uid}


def guard(db, batch, position=None):
    if not enabled(db):
        return
    if db.execute("""SELECT 1 FROM active_settlement s JOIN settlement_day a ON a.match=s.id
        WHERE (s.batch=? AND (? IS NULL OR s.position=?)) OR (? IS NULL AND a.report=?)""",
        (batch,position,position,position,batch)).fetchone():
        raise HTTPException(409,"Undo the settlement in Review history first.")
