"""Confirmed owner equity movements and non-posting Testing labels."""
from datetime import date
import re
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, StrictBool

from ledger import Entry, Line, Posting
from openings import latest, today

SCHEMA = """
CREATE TABLE IF NOT EXISTS owner_decision(
 id TEXT PRIMARY KEY, hotel TEXT NOT NULL REFERENCES hotel(id),
 batch TEXT NOT NULL, position INTEGER NOT NULL, decision TEXT NOT NULL,
 entry TEXT, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(batch,position) REFERENCES bank_row(batch,position),
 FOREIGN KEY(hotel,entry) REFERENCES journal(hotel_id,id)
);
CREATE TABLE IF NOT EXISTS owner_undo(
 decision_id TEXT PRIMARY KEY REFERENCES owner_decision(id),
 reversal TEXT, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE VIEW IF NOT EXISTS active_owner AS
 SELECT d.* FROM owner_decision d LEFT JOIN owner_undo u ON d.id=u.decision_id
 WHERE u.decision_id IS NULL;
"""


class Confirmation(BaseModel):
    decision: Literal["Owner withdrawal", "Owner contribution"]
    historical: StrictBool
    confirmed: StrictBool
    revision: int


def signature(row):
    return (row["account_id"], int(row["amount"]) > 0,
            " ".join(row["description"].casefold().split()))


def attach(db, hotel, rows):
    by_key = {(r["batch"], r["position"]): r for r in rows}
    for d in db.execute("""SELECT d.*, u.decision_id FROM owner_decision d
            LEFT JOIN owner_undo u ON d.id=u.decision_id WHERE d.hotel=?""", (hotel,)):
        row = by_key.get((d["batch"], d["position"]))
        if row:
            row["owner_revision"] = row.get("owner_revision", 0) + 1
            if not d["decision_id"]:
                row.update(status="Owner posted" if d["entry"] else "Owner labeled",
                           decision=d["decision"], owner_id=d["id"])


def options(db, profile, rows, testing):
    openings = latest(db, profile["id"])
    learned = {signature(r) for r in rows if r.get("owner_id")}
    cutoff = today(profile).isoformat()
    active = {r["id"]:r["kind"] for r in db.execute("""SELECT * FROM account_revision a
        WHERE hotel_id=? AND archived=0 AND kind IN ('Checking','Savings','Credit card')
        AND version=(SELECT max(version) FROM account_revision
        WHERE hotel_id=a.hotel_id AND id=a.id)""", (profile["id"],))}
    for r in rows:
        account = r["account_id"]
        if (r["status"] != "Pending" or r.get("loan_review")
                or account not in openings or account not in active or r["posted"] > cutoff
                or r["currency"] != profile["currency"] or not int(r["amount"])):
            continue
        historical = r["posted"] < openings[account]["as_of"]
        if historical and not testing:
            continue
        if r["source"] == "Credit card":
            if (testing and historical and active[account]=="Credit card" and
                    r["kind"]=="Sale" and int(r["amount"])<0):
                r.update(owner_option="Owner withdrawal", owner_historical=True)
            continue
        if r["source"] != "Bank" or active[account]=="Credit card":
            continue
        credit = int(r["amount"]) > 0
        label = "Owner contribution" if credit else "Owner withdrawal"
        r.update(owner_option=label, owner_historical=historical)
        text = signature(r)[2]
        pattern = (r"\b(?:owner(?:'s)?|capital) (?:contribution|investment|injection)\b" if credit
                   else r"\b(?:owner(?:'s)? (?:draw|withdrawal|distribution)|personal withdrawal)\b")
        if (not r.get("owner_revision") and not re.search(
                r"\b(loan|mortgage|repayment|reimbursement|payroll|refund|reversal|autopay|card payment)\b", text)
                and (re.search(pattern, text) or (len(text) >= 8 and signature(r) in learned and text not in
                    {"transfer", "online transfer", "withdrawal", "cash withdrawal", "payment"}))):
            r["owner_suggested"] = True


def confirm(db, ledger, profile, rows, batch, position, request, testing):
    options(db, profile, rows, testing)
    r = next((r for r in rows if (r["batch"],r["position"]) == (batch,position)), None)
    if (not request.confirmed or not r or request.decision != r.get("owner_option")
            or request.historical != r.get("owner_historical")
            or request.revision != r.get("owner_revision", 0)):
        raise HTTPException(409, "Check the transaction, opening date and owner classification again.")
    uid, hotel = str(uuid4()), profile["id"]
    entry = None
    if not request.historical:
        value = int(r["amount"])
        code = "owner-contributions" if value > 0 else "owner-withdrawals"
        ledger.register_in(db, hotel, code, "equity")
        entry = ledger.post_in(db, profile, Entry(hotel_id=hotel, currency=r["currency"],
            effective_date=date.fromisoformat(r["posted"]), actor="local-owner",
            description=request.decision, source="owner:"+uid, lines=[
                Line(code="financial:"+r["account_id"], side="debit" if value>0 else "credit", units=abs(value)),
                Line(code=code, side="credit" if value>0 else "debit", units=abs(value))]))
    db.execute("""INSERT INTO owner_decision(id,hotel,batch,position,decision,entry)
        VALUES (?,?,?,?,?,?)""", (uid,hotel,batch,position,request.decision,entry))
    return {"id":uid}


def undo(db, ledger, hotel, uid, testing):
    d = db.execute("SELECT * FROM active_owner WHERE hotel=? AND id=?", (hotel,uid)).fetchone()
    if not d or (not d["entry"] and not testing):
        raise HTTPException(409, "Owner decision unavailable.")
    reversal = None
    if d["entry"]:
        profile = db.execute("SELECT * FROM hotel WHERE id=?", (hotel,)).fetchone()
        day = db.execute("SELECT effective_date FROM journal WHERE hotel_id=? AND id=?",
                         (hotel,d["entry"])).fetchone()[0]
        reversal = ledger.reverse_in(db, profile, d["entry"], Posting(hotel_id=hotel,
            actor="local-owner", currency=profile["currency"], effective_date=date.fromisoformat(day),
            source="owner:undo:"+uid, description="Undo "+d["decision"]))
    db.execute("INSERT INTO owner_undo(decision_id,reversal) VALUES (?,?)", (uid,reversal))
    return {"id":uid}
