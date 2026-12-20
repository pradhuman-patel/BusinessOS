"""Owner-confirmed movements between two imported accounts."""
from datetime import date
from uuid import uuid4
import json
import re

from fastapi import HTTPException
from pydantic import BaseModel

from ledger import Entry, Line, Posting
from openings import latest, today

SCHEMA = """
CREATE TABLE IF NOT EXISTS transfer_pair(
 id TEXT PRIMARY KEY, hotel TEXT NOT NULL REFERENCES hotel(id), kind TEXT NOT NULL,
 outgoing TEXT NOT NULL, debit_row INTEGER NOT NULL,
 incoming TEXT NOT NULL, credit_row INTEGER NOT NULL,
 sent TEXT NOT NULL, received TEXT NOT NULL,
 recorded_at TEXT DEFAULT CURRENT_TIMESTAMP NOT NULL,
 FOREIGN KEY(outgoing,debit_row) REFERENCES bank_row(batch,position),
 FOREIGN KEY(incoming,credit_row) REFERENCES bank_row(batch,position),
 FOREIGN KEY(hotel,sent) REFERENCES journal(hotel_id,id),
 FOREIGN KEY(hotel,received) REFERENCES journal(hotel_id,id)
);
CREATE TABLE IF NOT EXISTS transfer_undo(
 pair TEXT PRIMARY KEY REFERENCES transfer_pair(id), sent TEXT NOT NULL, received TEXT NOT NULL,
 recorded_at TEXT DEFAULT CURRENT_TIMESTAMP NOT NULL
);
CREATE VIEW IF NOT EXISTS active_transfer AS
 SELECT p.* FROM transfer_pair p LEFT JOIN transfer_undo u ON u.pair=p.id WHERE u.pair IS NULL;
"""


class Partner(BaseModel):
    batch: str
    position: int


def attach(db, hotel, rows):
    lookup = {(r["batch"], r["position"]): r for r in rows}
    for pair in db.execute("""SELECT p.*, a.account_name payer, b.account_name recipient
        FROM active_transfer p JOIN source_batch a ON a.id=p.outgoing
        JOIN source_batch b ON b.id=p.incoming WHERE p.hotel=?""", (hotel,)):
        for batch, pos, other in (("outgoing", "debit_row", "recipient"), ("incoming", "credit_row", "payer")):
            row = lookup.get((pair[batch], pair[pos]))
            if row:
                row.update(status="Matched", decision=pair["kind"], partner=pair[other])


def kind(a, b):
    if int(a["amount"]) > 0:
        a, b = b, a
    if (a["source"] != "Bank" or a["account_id"] == b["account_id"]
            or int(a["amount"]) != -int(b["amount"])
            or abs((date.fromisoformat(a["posted"]) - date.fromisoformat(b["posted"])).days) > 7):
        return None
    text = (b["kind"] + " " + b["description"]).upper()
    if b["source"] == "Credit card":
        if re.search(r"RETURN|REFUND|REVERSAL|CASHBACK|REWARD", text):
            return None
        if re.search(r"PAYMENT|AUTOPAY|\bPMT\b|\bPYMT\b", text):
            return "Credit card payment"
    elif re.search(r"TRANSFER|XFER|\bTRNSFR\b", text + " " + (a["description"] + " " + a["kind"]).upper()):
        return "Internal transfer"
    return None


def candidates(db, profile, rows, key):
    openings = latest(db, profile["id"])
    cutoff = today(profile).isoformat()
    accounts = {r["id"]: r["kind"] for r in db.execute("""SELECT * FROM account_revision a
        WHERE hotel_id=? AND archived=0 AND version=(SELECT max(version) FROM account_revision
        WHERE hotel_id=a.hotel_id AND id=a.id)""", (profile["id"],))}

    def eligible(r):
        account = r["account_id"]
        kinds = ("Checking", "Savings") if r["source"] == "Bank" else ("Credit card",)
        return (r["status"] == "Pending" and not r.get("loan_review")
                and accounts.get(account) in kinds and r["currency"] == profile["currency"]
                and account in openings and openings[account]["as_of"] <= r["posted"] <= cutoff)

    pool = {(r["batch"], r["position"]): r for r in rows if eligible(r)}
    selected = pool.get(key)
    if not selected:
        return None, []
    return selected, [dict(r, match_kind=k) for r in pool.values() if (k := kind(selected, r))]


def post(db, ledger, profile, selected, options, partner):
    other = next((r for r in options if (r["batch"], r["position"]) == (partner.batch, partner.position)), None)
    if not other:
        raise HTTPException(409, "Match unavailable. Refresh and check both transactions.")
    a, b = (selected, other) if int(selected["amount"]) < 0 else (other, selected)
    uid, hotel, label = str(uuid4()), profile["id"], other["match_kind"]
    units = int(b["amount"])
    clearing = "transfers-in-transit"
    ledger.register_in(db, hotel, clearing, "asset")
    entries = []
    for row, side, opposite in [(a,"credit","debit"), (b,"debit","credit")]:
        entry = Entry(hotel_id=hotel, actor="local-owner", currency=profile["currency"],
            source=f"transfer:{uid}:{side}", description=label, effective_date=date.fromisoformat(row["posted"]),
            lines=[Line(code="financial:"+row["account_id"], side=side, units=units),
                   Line(code=clearing, side=opposite, units=units)])
        entries.append(ledger.post_in(db, profile, entry))
    db.execute("""INSERT INTO transfer_pair(id,hotel,kind,outgoing,debit_row,incoming,credit_row,sent,received)
        VALUES (?,?,?,?,?,?,?,?,?)""", (uid,hotel,label,a["batch"],a["position"],b["batch"],b["position"],*entries))
    return {"id":uid}


def undo(db, ledger, hotel, uid):
    pair = db.execute("SELECT * FROM active_transfer WHERE hotel=? AND id=?", (hotel,uid)).fetchone()
    if not pair:
        raise HTTPException(409, "This match is no longer active.")
    profile = db.execute("SELECT * FROM hotel WHERE id=?", (hotel,)).fetchone()
    reversals = []
    for key in ("sent", "received"):
        day = db.execute("SELECT effective_date FROM journal WHERE hotel_id=? AND id=?", (hotel,pair[key])).fetchone()[0]
        reason = Posting(hotel_id=hotel, currency=profile["currency"], actor="local-owner",
            effective_date=date.fromisoformat(day), source=f"transfer:{uid}:undo:{key}", description="Undo "+pair["kind"])
        reversals.append(ledger.reverse_in(db, profile, pair[key], reason))
    db.execute("INSERT INTO transfer_undo(pair,sent,received) VALUES (?,?,?)", (uid,*reversals))
    return {"id":uid}


def history(db, hotel, batches, events):
    blocked = set()
    for p in db.execute("""SELECT p.*, a.data first_data,b.data second_data,
        u.recorded_at undone,u.sent reverse_sent,u.received reverse_received,m.currency
        FROM transfer_pair p JOIN bank_row a ON a.batch=p.outgoing AND a.position=p.debit_row
        JOIN bank_row b ON b.batch=p.incoming AND b.position=p.credit_row
        JOIN bank_run m ON m.batch=p.outgoing LEFT JOIN transfer_undo u ON u.pair=p.id
        WHERE p.hotel=? ORDER BY p.rowid""", (hotel,)):
        a,b = json.loads(p["first_data"]),json.loads(p["second_data"])
        first,second = batches[p["outgoing"]],batches[p["incoming"]]
        common = dict(first, account=first["account"]+" → "+second["account"], position=p["debit_row"],
            description=a["description"],posted=a["posted"],amount=a["amount"], currency=p["currency"],
            original_file=second["filename"],original_description=b["description"],
            original_position=p["credit_row"],original_occurred=b["posted"],pair=p["id"],
            actor="local-owner",kind="Transfer")
        events.append(dict(common,title=p["kind"],at=p["recorded_at"],entry=p["sent"]+" / "+p["received"],
                           state="Reversed" if p["undone"] else "Matched",undo=None if p["undone"] else "unmatch"))
        if p["undone"]:
            events.append(dict(common,title=p["kind"]+" undone",state="Reversed",at=p["undone"],
                               entry=p["reverse_sent"]+" / "+p["reverse_received"]))
        else:
            blocked.update((p["outgoing"],p["incoming"]))
    return blocked
