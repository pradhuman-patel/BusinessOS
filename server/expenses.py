"""Hotel operating expenses. Historical Testing labels never create journal lines."""
from collections import defaultdict
import re
import base64
from typing import Literal, get_args
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, StrictBool

from openings import latest, today
from transfers import kind

Category = Literal[
    "Payroll", "Employer payroll taxes & benefits", "Housekeeping supplies",
    "Linens & laundry", "Breakfast & food", "Repairs & maintenance", "Utilities",
    "Internet & technology", "Franchise fees", "OTA commissions", "CLC Commission & Fees", "Merchant processing", "Chargebacks",
    "Accounting & Professional Services", "Card finance charges", "Insurance", "Property taxes", "Professional services", "Office & administration",
    "Contract services", "Marketing", "Bank charges", "Miscellaneous",
    "Supplies", "Maintenance", "Fees", "Other expense",
]
CATEGORIES = get_args(Category)
SalesTax = Literal["City Sales Tax", "State Sales Tax"]
TAXES = get_args(SalesTax)
Equipment = Literal[
    "FF&E · Guest Room Appliances", "FF&E · Telephone Equipment", "FF&E · Televisions",
    "FF&E · Refrigerators", "FF&E · Furniture", "FF&E · HVAC Equipment",
    "FF&E · Laundry Equipment",
]
EQUIPMENT = get_args(Equipment)

SCHEMA = """
CREATE TABLE IF NOT EXISTS historical_expense(
 id TEXT PRIMARY KEY, batch TEXT NOT NULL, position INTEGER NOT NULL,
 category TEXT NOT NULL, recorded_at TEXT DEFAULT CURRENT_TIMESTAMP NOT NULL,
 FOREIGN KEY(batch,position) REFERENCES bank_row(batch,position)
);
CREATE TABLE IF NOT EXISTS expense_undo(
 label TEXT PRIMARY KEY REFERENCES historical_expense(id),
 recorded_at TEXT DEFAULT CURRENT_TIMESTAMP NOT NULL
);
CREATE VIEW IF NOT EXISTS active_expense AS
 SELECT e.* FROM historical_expense e LEFT JOIN expense_undo u ON u.label=e.id WHERE u.label IS NULL;
"""


def protected(row):
    text = row["kind"]+" "+row["description"]
    return row.get("possible_card_payment") or row["suggestion"] in ("Payment or transfer", "Card credit") or bool(re.search(
        r"\b(?:pmt|pymt|pymnt|autopay|auto pay|trnsfr|xfer|cc pay|credit crd|card payoff|"
        r"credit card pay|card pmt|epay|cardmember|owner draw|owner withdrawal)\b", text, re.I))


def attach(db, hotel, rows):
    # A generic bank debit can still be the other side of a card payment.
    credits = defaultdict(list)
    for r in rows:
        if r["source"]=="Credit card" and int(r["amount"])>0 and r["status"]=="Pending":
            credits[r["amount"]].append(r)
    for r in rows:
        if r["source"]=="Bank" and int(r["amount"])<0 and r["status"]=="Pending":
            if any(kind(r,c) for c in credits.get(str(-int(r["amount"])), ())):
                r["possible_card_payment"] = True
    by_key = {(r["batch"],r["position"]):r for r in rows}
    for item in db.execute("""SELECT e.*,u.label FROM historical_expense e
            JOIN source_batch b ON b.id=e.batch LEFT JOIN expense_undo u ON u.label=e.id
            WHERE b.hotel_id=?""",(hotel,)):
        r = by_key.get((item["batch"],item["position"]))
        if r:
            r["expense_revision"] = r.get("expense_revision",0)+1
            if not item["label"]:
                status = "Historical FF&E" if item["category"] in EQUIPMENT else "Historical tax" if item["category"] in TAXES else "Historical expense"
                r.update(status=status, decision=item["category"], expense_id=item["id"])


class Label(BaseModel):
    category: Category | Equipment | SalesTax | Literal["Inventory & merchandise", "Employee insurance", "Computer supplies", "Licenses & permits"]
    revision: int
    confirmed_insurance_sale: StrictBool = False


def eligible(r, opening, profile, *, confirmed_exception=False):
    return (opening and r["status"]=="Pending" and not r.get("loan_review")
            and r["posted"] < opening["as_of"] and r["posted"] <= today(profile).isoformat()
            and int(r["amount"]) < 0 and r["currency"]==profile["currency"] and (not protected(r) or confirmed_exception))


def label(db, profile, row, request):
    opening = latest(db,profile["id"]).get(row["account_id"])
    if request.category in TAXES and row["source"] != "Bank":
        raise HTTPException(409,"Select a bank withdrawal for a sales tax remittance.")
    # Only historical Testing labels can use this explicit card-sale confirmation.
    insurance_sale = (request.confirmed_insurance_sale and request.category == "Employee insurance"
                      and row["source"] == "Credit card" and row["kind"] == "Sale"
                      and row["suggestion"] == "Uncategorized"
                      and not row.get("possible_card_payment")
                      and re.fullmatch(r"CC PYMT [A-Z0-9]+", row["description"], re.I) is not None)
    # A processor discount debit is distinct from a payment to the card issuer.
    discount_fee = (request.category == "Merchant processing"
                    and row["source"] == "Bank" and row["kind"] == "ACH_DEBIT"
                    and row["suggestion"] == "Payment or transfer"
                    and not row.get("possible_card_payment")
                    and re.search(r"\bCO ENTRY DESCR:\s*AXP DISCNT\s*SEC:", row["description"], re.I) is not None)
    if (not eligible(row, opening, profile, confirmed_exception=insurance_sale or discount_fee)
            or request.revision != row.get("expense_revision", 0)):
        raise HTTPException(409,"This transaction is no longer available for historical classification.")
    uid = str(uuid4())
    db.execute("INSERT INTO historical_expense(id,batch,position,category) VALUES (?,?,?,?)",
               (uid,row["batch"],row["position"],request.category))
    return {"id":uid}


def undo(db, hotel, uid):
    from refunds import guard
    source=db.execute("SELECT batch,position FROM active_expense WHERE id=?",(uid,)).fetchone()
    if source:
        guard(db,*source)
    if not db.execute("""SELECT 1 FROM active_expense e JOIN source_batch b ON b.id=e.batch
            WHERE e.id=? AND b.hotel_id=?""",(uid,hotel)).fetchone():
        raise HTTPException(409,"This historical label is no longer active.")
    db.execute("INSERT INTO expense_undo(label) VALUES (?)",(uid,))
    return {"id":uid}


def period(db, hotel, through, yearly, daily, testing, *, details=False):
    start = through.replace(month=1 if yearly else through.month,day=1).isoformat()
    end = through.isoformat()
    posted, preview = defaultdict(int), defaultdict(int)
    cutoff = daily["latest"] if daily else end
    posted_rows, preview_rows = defaultdict(dict), defaultdict(dict)

    def add(values, rows, key, row, amount):
        values[key] += amount
        if details:
            # A reversal offsets its own bank row, never another identical purchase.
            uid = (row["batch"], row["position"])
            group = rows[key]
            amount += group[uid]["minor"] if uid in group else 0
            if amount:
                group[uid] = dict(date=row["day"], description=row["description"],
                                  account=row["account_name"], minor=amount)
            else:
                group.pop(uid, None)

    for r in db.execute("""SELECT b.source,l.code,l.units,l.side,j.effective_date day,
            a.batch,a.position,b.account_name,json_extract(r.data,'$.description') description
            FROM bank_action a JOIN source_batch b ON b.id=a.batch
            JOIN bank_row r ON r.batch=a.batch AND r.position=a.position
            JOIN journal j ON j.hotel_id=b.hotel_id AND j.id=a.entry
            JOIN journal_line l ON l.hotel_id=j.hotel_id AND l.entry_id=j.id
            WHERE b.hotel_id=? AND j.effective_date BETWEEN ? AND ? AND l.code LIKE 'expense:%'""",
            (hotel,start,end)):
        key = (r["source"], r["code"].removeprefix("expense:"))
        amount = r["units"] if r["side"]=="debit" else -r["units"]
        add(posted, posted_rows, key, r, amount)
        if testing and r["day"] <= cutoff:
            add(preview, preview_rows, key, r, amount)

    if db.execute("SELECT 1 FROM sqlite_master WHERE name='active_desk'").fetchone():
        for r in db.execute("""SELECT e.id batch,l.position,e.day,e.note description,e.kind,
                (SELECT name FROM account_revision WHERE hotel_id=e.hotel AND id=e.account
                 ORDER BY version DESC LIMIT 1) account_name,l.code,l.units
                FROM active_desk e JOIN journal_line l ON l.entry_id=e.entry AND l.hotel_id=e.hotel
                WHERE e.hotel=? AND e.day BETWEEN ? AND ? AND l.code LIKE 'expense:%'""",(hotel,start,end)):
            key=("Bank" if r["kind"]=="Loan payment" else "Cash",r["code"].removeprefix("expense:"))
            add(posted,posted_rows,key,r,r["units"])
            if testing and r["day"]<=cutoff:
                add(preview,preview_rows,key,r,r["units"])

    historical_returns=False
    for r in db.execute("""SELECT f.category,f.entry,f.batch,f.position,b.account_name,
            json_extract(r.data,'$.description') description,json_extract(r.data,'$.posted') day,
            json_extract(r.data,'$.amount') amount FROM active_refund f JOIN bank_row r USING(batch,position)
            JOIN source_batch b ON b.id=f.batch
            WHERE f.hotel=? AND f.mode!='Cashback' AND json_extract(r.data,'$.posted') BETWEEN ? AND ?""",
            (hotel,start,end)):
        key=("Credit card",r["category"])
        if r["entry"]:
            add(posted, posted_rows, key, r, -int(r["amount"]))
        if testing and r["day"]<=cutoff:
            add(preview, preview_rows, key, r, -int(r["amount"]))
            historical_returns |= not r["entry"]

    def result(values, rows, revenue):
        items = []
        for k, v in sorted(values.items()):
            if not v and not rows.get(k):
                continue
            item = dict(source=k[0], category=k[1], minor=str(v))
            if details:
                item["transactions"] = [dict(t, minor=str(t["minor"])) for t in rows[k].values()]
            items.append(item)
        total = sum(values.values())
        return dict(items=items, expenses=str(total) if values else None, revenue=revenue,
                    profit=str(int(revenue)-total) if revenue is not None and values else None)

    report = result(posted, posted_rows, daily["net"] if daily else None)
    report.update(days=daily["days"] if daily else 0, preview=None)
    if testing:
        labels = db.execute("""SELECT b.source,e.category,e.batch,e.position,b.account_name,
            json_extract(r.data,'$.posted') day,json_extract(r.data,'$.description') description,
            json_extract(r.data,'$.amount') amount
            FROM active_expense e JOIN bank_row r USING(batch,position)
            JOIN source_batch b ON b.id=e.batch
            WHERE b.hotel_id=? AND json_extract(r.data,'$.posted') BETWEEN ? AND ?""",
            (hotel,start,cutoff)).fetchall()
        labels = [r for r in labels if r["category"] not in TAXES + EQUIPMENT]
        if labels or historical_returns:
            for r in labels:
                add(preview, preview_rows, (r["source"],r["category"]), r, -int(r["amount"]))
            revenue = daily["ytd" if yearly else "mtd"]["net"] if daily else None
            report["preview"] = dict(result(preview,preview_rows,revenue),through=cutoff)
    return report

def receipt(data):
    try:
        prefix, encoded=data.split(",",1)
        mime=prefix.removeprefix("data:").removesuffix(";base64")
        raw=base64.b64decode(encoded,validate=True)
        if any(mime==m and raw.startswith(mark) for m,mark in
               [("image/png",b"\x89PNG"),("image/jpeg",b"\xff\xd8"),("application/pdf",b"%PDF-")]):
            return raw,mime
    except ValueError:
        pass
    raise HTTPException(422,"Choose a valid PDF, PNG or JPEG receipt.")
