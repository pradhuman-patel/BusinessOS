"""Card returns, purchase links, and separate historical rewards."""
import re
from datetime import date
from uuid import uuid4
from fastapi import HTTPException
from pydantic import BaseModel, StrictBool
from ledger import Entry, Line, Posting
from openings import latest, today

SCHEMA = """
CREATE TABLE IF NOT EXISTS card_refund(
 id TEXT PRIMARY KEY,hotel TEXT NOT NULL REFERENCES hotel(id),
 batch TEXT NOT NULL,position INTEGER NOT NULL,category TEXT NOT NULL,
 merchant TEXT NOT NULL,mode TEXT NOT NULL,purchase TEXT,sale_row INTEGER,entry TEXT,
 recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(batch,position) REFERENCES bank_row(batch,position),
 FOREIGN KEY(purchase,sale_row) REFERENCES bank_row(batch,position),
 FOREIGN KEY(hotel,entry) REFERENCES journal(hotel_id,id)
);
CREATE TABLE IF NOT EXISTS refund_undo(
 refund TEXT PRIMARY KEY REFERENCES card_refund(id), reversal TEXT,
 recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE VIEW IF NOT EXISTS active_refund AS SELECT f.* FROM card_refund f
 LEFT JOIN refund_undo u ON u.refund=f.id WHERE u.refund IS NULL;
"""


class Decision(BaseModel):
    category: str
    historical: StrictBool
    revision: int
    purchase: str | None = None
    sale_row: int | None = None


def merchant(r):
    text = re.sub(r"\s*#\d+$", "", r["description"].upper().strip())
    name = re.sub(r"[^A-Z0-9]", "", text)
    return re.sub(r"^THE(?=HOMEDEPOT)", "", name.removesuffix("COM"))


def key(r):
    return r["batch"],r["position"]


def attach(db,hotel,rows):
    lookup = {key(r):r for r in rows}
    for f in db.execute("""SELECT f.*,u.refund FROM card_refund f LEFT JOIN refund_undo u
            ON u.refund=f.id WHERE f.hotel=?""",(hotel,)):
        r = lookup.get(key(f))
        if not r:
            continue
        r["refund_revision"] = r.get("refund_revision",0)+1
        if f["refund"]:
            continue
        r.update(status=f["mode"],decision=f["category"],refund_id=f["id"])
        sale=lookup.get((f["purchase"],f["sale_row"]))
        if sale:
            sale["refunded"]=str(int(sale.get("refunded",0))+int(r["amount"]))
            r["refund_for"]=sale["posted"]+" · "+sale["description"]


def options(db,profile,rows,target,testing):
    r=next((i for i in rows if key(i)==target),None)
    opening=latest(db,profile["id"]).get(r["account_id"]) if r else None
    if (not opening or r["source"]!="Credit card" or r["status"]!="Pending"
            or r["currency"]!=profile["currency"] or int(r["amount"])<=0
            or r["posted"]>today(profile).isoformat()):
        return []
    historical=r["posted"]<opening["as_of"]
    if historical and not testing:
        return []
    common=dict(historical=historical,revision=r.get("refund_revision",0))
    if historical and r["kind"].upper()=="ADJUSTMENT" and r["description"].upper()=="STATEMENT CREDIT":
        return [dict(common,category="Cashback",mode="Cashback")]
    if r["kind"].upper() not in ("RETURN","REFUND") or not merchant(r):
        return []
    amount=int(r["amount"])
    choices=[]
    available={}
    sales=[s for s in rows if s["account_id"]==r["account_id"] and s["currency"]==r["currency"]
           and s["source"]=="Credit card" and merchant(s)==merchant(r)]
    for s in sales:
        if (s.get("split") or s["status"]!=("Historical expense" if historical else "Posted")
                or s["posted"]>r["posted"] or int(s["amount"])>=0
                or s["decision"].startswith("FF&E") or s["decision"] in ("City Sales Tax","State Sales Tax")):
            continue
        category=s["decision"]
        remaining=-int(s["amount"])-int(s.get("refunded",0))
        available[category]=available.get(category,0)+remaining
        if remaining>=amount:
            choices.append(dict(common,category=category,purchase=s["batch"],sale_row=s["position"],
                mode="Full refund" if -int(s["amount"])==amount else "Partial refund",
                posted=s["posted"],description=s["description"],remaining=str(remaining)))
    # Unlinked credits must also count against the merchant's total refundable spend.
    for s in sales:
        if s["status"]=="Category refund" and s["decision"] in available:
            available[s["decision"]]-=int(s["amount"])
    choices=[c for c in choices if available[c["category"]]>=amount]
    choices.sort(key=lambda c:(c["mode"]!="Full refund",-date.fromisoformat(c["posted"]).toordinal()))
    if historical:
        choices.extend(dict(common,category=k,mode="Category refund") for k,v in available.items() if v>=amount)
    return choices


def save(db,ledger,profile,rows,target,request,testing):
    choice=next((o for o in options(db,profile,rows,target,testing)
                 if all(o.get(k)==v for k,v in request.model_dump().items())),None)
    if not choice:
        raise HTTPException(409,"Refund unavailable. Refresh and check the remaining purchase amount.")
    r=next(i for i in rows if key(i)==target)
    uid,hotel,entry=str(uuid4()),profile["id"],None
    if not request.historical:
        units=int(r["amount"])
        entry=ledger.post_in(db,profile,Entry(hotel_id=hotel,actor="local-owner",currency=r["currency"],
            effective_date=date.fromisoformat(r["posted"]),source="refund:"+uid,description=choice["mode"],
            lines=[Line(code="financial:"+r["account_id"],side="debit",units=units),
                   Line(code="expense:"+request.category,side="credit",units=units)]))
    db.execute("""INSERT INTO card_refund(id,hotel,batch,position,category,merchant,mode,purchase,sale_row,entry)
        VALUES (?,?,?,?,?,?,?,?,?,?)""",(uid,hotel,*target,request.category,merchant(r),choice["mode"],
        request.purchase,request.sale_row,entry))
    return {"id":uid}


def undo(db,ledger,hotel,uid,testing):
    f=db.execute("SELECT * FROM active_refund WHERE hotel=? AND id=?",(hotel,uid)).fetchone()
    if not f or (not f["entry"] and not testing):
        raise HTTPException(409,"Credit decision no longer available.")
    reversal=None
    if f["entry"]:
        profile=db.execute("SELECT * FROM hotel WHERE id=?",(hotel,)).fetchone()
        day=db.execute("SELECT effective_date FROM journal WHERE hotel_id=? AND id=?",(hotel,f["entry"])).fetchone()[0]
        reversal=ledger.reverse_in(db,profile,f["entry"],Posting(hotel_id=hotel,currency=profile["currency"],
            actor="local-owner",effective_date=date.fromisoformat(day),source="undo-refund:"+uid,description="Undo refund"))
    db.execute("INSERT INTO refund_undo(refund,reversal) VALUES (?,?)",(uid,reversal))
    return {"id":uid}


def guard(db,batch,position):
    import json
    row=db.execute("""SELECT b.account_id,r.data FROM bank_row r JOIN source_batch b ON b.id=r.batch
        WHERE r.batch=? AND r.position=?""",(batch,position)).fetchone()
    if not row:
        return
    data=json.loads(row["data"])
    if db.execute("""SELECT 1 FROM active_refund f JOIN source_batch b ON b.id=f.batch
        WHERE (f.batch=? AND f.position=?) OR (f.purchase=? AND f.sale_row=?)
        OR (b.account_id=? AND f.mode='Category refund' AND f.merchant=? AND ?<0)""",
        (batch,position,batch,position,row["account_id"],merchant(data),int(data["amount"]))).fetchone():
        raise HTTPException(409,"Undo the related refund in Review history first.")
