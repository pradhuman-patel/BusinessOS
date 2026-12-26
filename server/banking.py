"""Normalize approved exports without treating a bank deposit as a sale."""
import json
import re
from datetime import date, datetime
from typing import Literal

from babel.numbers import get_currency_precision
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

import bank_balances
import loans
import review_history
import transfers
import owners
import expenses
import refunds
import settlements
from ledger import Ledger, Line, Entry, Posting, MAX_UNITS
from openings import latest, today

SCHEMA = """
CREATE TABLE IF NOT EXISTS bank_run(
 batch TEXT PRIMARY KEY REFERENCES source_batch(id), currency TEXT NOT NULL,
 mapping TEXT NOT NULL, processed_at TEXT DEFAULT CURRENT_TIMESTAMP,
 actor TEXT DEFAULT 'local-owner', parser TEXT DEFAULT 'bank-v1'
);
CREATE TABLE IF NOT EXISTS bank_row(
 batch TEXT NOT NULL REFERENCES bank_run(batch), position INTEGER NOT NULL,
 data TEXT NOT NULL, PRIMARY KEY(batch,position),
 FOREIGN KEY(batch,position) REFERENCES source_item(batch_id,position)
);
CREATE TABLE IF NOT EXISTS duplicate_review(
 batch TEXT NOT NULL, position INTEGER NOT NULL, revision INTEGER NOT NULL,
 original_batch TEXT NOT NULL, original_position INTEGER NOT NULL,
 choice TEXT NOT NULL CHECK(choice IN ('duplicate','separate','reopen')),
 actor TEXT NOT NULL DEFAULT 'local-owner', recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(batch,position,revision),
 FOREIGN KEY(batch,position) REFERENCES bank_row(batch,position),
 FOREIGN KEY(original_batch,original_position) REFERENCES bank_row(batch,position)
);
CREATE TABLE IF NOT EXISTS purchase_detail(
 batch TEXT NOT NULL, position INTEGER NOT NULL, split TEXT, receipt BLOB, mime TEXT,
 PRIMARY KEY(batch,position), FOREIGN KEY(batch,position) REFERENCES bank_row(batch,position)
);
CREATE TABLE IF NOT EXISTS bank_action(
 batch TEXT NOT NULL, position INTEGER NOT NULL, decision TEXT NOT NULL,
 entry TEXT NOT NULL, recorded_at TEXT DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(batch,position,decision),
 FOREIGN KEY(batch,position) REFERENCES bank_row(batch,position)
);
"""


SCHEMA += bank_balances.SCHEMA + transfers.SCHEMA + owners.SCHEMA + expenses.SCHEMA + refunds.SCHEMA


class Mapping(BaseModel):
    model_config = ConfigDict(extra="forbid")
    posted: str = ""
    occurred: str = ""
    description: str = ""
    amount: str = ""
    balance: str = ""
    reference: str = ""
    identifier: str = ""
    kind: str = ""
    category: str = ""
    invert: bool = False
    day_first: bool = False


ALIASES = dict(posted=["posting date", "post date", "date", "transaction date"],
               occurred=["transaction date"], description=["description","merchant","payee","memo"],
               amount=["amount","transaction amount"], balance=["balance","running balance"],
               reference=["check or slip #","check number"], identifier=["transaction id","fitid"],
               kind=["type","transaction type"], category=["category"])


def suggest(headers):
    lookup = {h.casefold(): h for h in headers}
    mapping = {k: next((lookup[h] for h in names if h in lookup), "") for k,names in ALIASES.items()}
    if mapping["occurred"] == mapping["posted"]:
        mapping["occurred"] = ""
    return Mapping(**mapping)


def minor(text, precision):
    text = text.strip()
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    match = re.fullmatch(r"([+-]?)\$?([0-9]{1,19}|[0-9]{1,3}(?:,[0-9]{3}){1,6})(?:\.([0-9]+))?", text)
    if not match:
        raise ValueError("Invalid money format")
    sign, whole, fraction = match.groups()
    fraction = fraction or ""
    if len(fraction) > precision and fraction[precision:].strip("0"):
        raise ValueError("Too many decimal places")
    value = int(whole.replace(",", "") + fraction[:precision].ljust(precision, "0"))
    if value > MAX_UNITS:
        raise ValueError("Amount out of range")
    return -value if sign == "-" else value


def parse_date(text, day_first):
    local_format = "%d/%m/%Y" if day_first else "%m/%d/%Y"
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", local_format, local_format.replace("/", "-")):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError("Invalid date")


def suggestion(description, kind, card, units):
    text = (kind + " " + description).upper()
    if any(word in text for word in ("XFER","TRANSFER","PAYMENT","AUTOPAY","CARDMEMBER","LOAN","MORTGAGE")):
        return "Payment or transfer"
    if units > 0:
        return "Card credit" if card else "Deposit"
    if not card and units < 0 and re.fullmatch(
            r"CORP LODG CON (?:4 WEK DRF|5 MCES) DB", " ".join(description.upper().split())):
        return "CLC Commission & Fees"
    for category, terms in {"Fees": ("FEE", "SERVICE CHARGE"), "Utilities": ("ELECTRIC","WATER","ENERGY"),
                            "Supplies": ("SUPPLIES","OFFICE DEPOT","STAPLES"),
                            "Maintenance": ("REPAIR","PLUMBING","HARDWARE")}.items():
        if any(term in text for term in terms):
            return category
    return "Uncategorized"


def normalize(headers, inputs, mapping, currency, card):
    fields = mapping.model_dump(exclude={"day_first","invert"})
    names = [v for v in fields.values() if v]
    if not all((mapping.posted,mapping.description,mapping.amount)) or len(set(names)) != len(names) or not set(names)<=set(headers):
        raise HTTPException(422, "Choose distinct columns for posting date, description and signed amount.")
    chase_bank = {"Details","Posting Date","Check or Slip #","Balance","Amount"} <= set(headers)
    chase_card = {"Transaction Date","Post Date","Category","Type","Amount","Memo"} <= set(headers)
    if (chase_bank and card) or (chase_card and not card):
        raise HTTPException(422,"Account type does not match this export. Check the document source.")
    if (chase_bank or chase_card) and mapping.amount != "Amount":
        raise HTTPException(422,"Choose Amount for this export, not the running balance.")
    precision = get_currency_precision(currency)
    rows = []
    for pos, cells in inputs:
        raw = dict(zip(headers,cells))
        values = {k:raw.get(v, "") for k,v in fields.items()}
        try:
            if not values["description"]:
                raise ValueError("Missing description")
            if raw.get("Currency") and raw["Currency"].upper() != currency:
                raise ValueError("Currency mismatch")
            units = minor(values["amount"], precision) * (-1 if mapping.invert else 1)
            direction = raw.get("Details", "").upper()
            if chase_bank and direction in {"CREDIT","DEBIT","CHECK","DSLIP"}:
                if (direction in {"CREDIT","DSLIP"}) != (units > 0):
                    raise ValueError("Amount sign conflicts with bank direction")
            if chase_card and raw["Type"].upper() in {"SALE","PAYMENT","RETURN"}:
                if (raw["Type"].upper()=="SALE") != (units < 0):
                    raise ValueError("Amount sign conflicts with card activity")
            if not units:
                raise ValueError("Zero amount")
            values["posted"] = parse_date(values["posted"],mapping.day_first)
            if values["occurred"]:
                values["occurred"] = parse_date(values["occurred"],mapping.day_first)
            if values["balance"]:
                values["balance"] = str(minor(values["balance"], precision))
            values["amount"] = str(units)
            values["suggestion"] = suggestion(values["description"], values["kind"], card, units)
            rows.append(dict(values, source="Credit card" if card else "Bank", position=pos, status="Pending"))
        except ValueError as exc:
            rows.append(dict(position=pos, status="Invalid", issue=str(exc)))
    return rows


def check_running(rows, card):
    # Only compare adjacent rows in a consistent date order. Never use the
    # statement balance to overwrite a ledger balance.
    if any(r["status"]=="Invalid" for r in rows):
        return None
    dates = [r["posted"] for r in rows]
    candidates = []
    for ordered in (rows, rows[::-1]):
        if [r["posted"] for r in ordered] != sorted(dates):
            continue
        pairs = [(a,b) for a,b in zip(ordered,ordered[1:]) if a["balance"] and b["balance"]]
        if pairs:
            misses = [b["position"] for a,b in pairs if int(a["balance"]) +
                      (-1 if card else 1)*int(b["amount"]) != int(b["balance"])]
            candidates.append(dict(checked=len(pairs), differences=misses))
    return min(candidates, key=lambda x:len(x["differences"]),default=None)


def facts(r):
    return (r["posted"], " ".join(r["description"].casefold().split()), r["amount"])


def overlaps(rows, prior):
    seen = {}
    ids = {}
    for r in prior + rows:
        if r["status"] == "Invalid":
            continue
        key = facts(r)
        ident = r["identifier"]
        if ident and ident in ids:
            if ids[ident] != key:
                r.update(status="Invalid",issue="Same transaction ID has different details")
            else:
                r["status"]="Duplicate"
        elif key in seen and not (ident and all(seen[key])):
            r["status"]="Possible duplicate"
        if ident:
            ids[ident]=key
        seen.setdefault(key,[]).append(ident)


class DuplicateReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    original_batch: str
    original_position: int
    revision: int
    choice: Literal["duplicate","separate","reopen"]


def existing(db, hotel, account=None):
    rows = db.execute("""SELECT r.data,r.batch,b.filename,b.account_id,b.account_name,b.source,
        run.currency,a.decision,v.entry AS reversed
        FROM bank_row r JOIN bank_run run ON run.batch=r.batch
        JOIN source_batch b ON b.id=r.batch LEFT JOIN source_withdrawal w ON w.batch_id=b.id
        LEFT JOIN bank_action a ON a.batch=r.batch AND a.position=r.position AND a.decision!='Reverse'
        LEFT JOIN bank_action v ON v.batch=r.batch AND v.position=r.position AND v.decision='Reverse'
        WHERE b.hotel_id=? AND w.batch_id IS NULL AND (? IS NULL OR b.account_id=?)
        ORDER BY r.rowid""", (hotel,account,account))
    results=[]
    for row in rows:
        meta=dict(row)
        data=json.loads(meta.pop("data"))
        if meta["decision"]:
            data["status"]="Reversed" if meta.pop("reversed") else "Posted"
        results.append(meta | data)
    reviews = {(d["batch"], d["position"]): d for d in db.execute("""
        SELECT d.* FROM duplicate_review d JOIN source_batch b ON b.id=d.batch
        WHERE b.hotel_id=? AND d.revision=(SELECT max(revision) FROM duplicate_review
          WHERE batch=d.batch AND position=d.position)""", (hotel,))}
    originals = {}
    for row in results:
        key = (row["account_id"], facts(row))
        if row["status"] == "Possible duplicate" and key in originals:
            target = originals[key]
            row["original_batch"], row["original_position"] = target
            review = reviews.get((row["batch"], row["position"]))
            row["revision"] = review["revision"] if review else 0
            if review and target == (review["original_batch"], review["original_position"]):
                if review["choice"] != "reopen":
                    row["resolution"] = review["choice"]
                    row["reviewed_at"] = review["recorded_at"]
                    row["status"] = "Duplicate" if review["choice"] == "duplicate" else "Pending"
        if row["status"] not in ("Duplicate", "Reversed", "Possible duplicate"):
            originals.setdefault(key, (row["batch"], row["position"]))
    extra = {(r["batch"],r["position"]):r for r in db.execute("""SELECT d.batch,d.position,d.split,d.mime
        FROM purchase_detail d JOIN source_batch b ON d.batch=b.id WHERE b.hotel_id=?""",(hotel,))}
    for r in results:
        detail=extra.get((r["batch"],r["position"]))
        if detail:
            r.update(split=json.loads(detail["split"]) if detail["split"] else None, receipt=bool(detail["mime"]))
    transfers.attach(db, hotel, results)
    owners.attach(db, hotel, results)
    expenses.attach(db, hotel, results)
    refunds.attach(db,hotel,results)
    settlements.attach(db,hotel,results)
    loans.posted(db,hotel,results)
    # Refresh suggestions for older imports without changing their source data.
    for r in results:
        if r["status"]=="Pending" and r["suggestion"]=="Uncategorized":
            r["suggestion"]=suggestion(r["description"],r["kind"],r["source"]=="Credit card",int(r["amount"]))
    return results


def context(db, hotel, batch):
    source=db.execute("""SELECT b.* FROM source_batch b LEFT JOIN source_withdrawal w ON w.batch_id=b.id
        WHERE b.hotel_id=? AND b.id=? AND w.batch_id IS NULL AND b.source IN ('Bank','Credit card')""",
        (hotel,batch)).fetchone()
    if not source or not source["filename"].lower().endswith((".csv",".xlsx")):
        raise HTTPException(409,"Choose an active bank or card CSV/XLSX import.")
    account=db.execute("""SELECT * FROM account_revision WHERE hotel_id=? AND id=?
        ORDER BY version DESC LIMIT 1""",(hotel,source["account_id"])).fetchone()
    allowed=("Credit card",) if source["source"]=="Credit card" else ("Checking","Savings")
    if not account or account["archived"] or account["kind"] not in allowed:
        raise HTTPException(409,"Restore the original account and check its type.")
    return source,db.execute("SELECT * FROM hotel WHERE id=?",(hotel,)).fetchone()


def banking(database, path, start=None):
    router=APIRouter(prefix="/api/banking")
    ledger=Ledger(path)

    @router.get("")
    def activity():
        with database() as (db,hotel):
            rows=existing(db,hotel)
            if rows:
                loans.match(db, hotel, rows)
                profile=db.execute("SELECT * FROM hotel WHERE id=?", (hotel,)).fetchone()
                owners.options(db,profile,rows,start is None)
                if start is None:
                    transfers.flag_historical(db,profile,rows)
                openings=latest(db,hotel)
                for r in rows:
                    if start is None and r["status"]=="Pending" and settlements.provider(r):
                        r["processor"] = settlements.provider(r)
                    opening=openings.get(r["account_id"])
                    if start is None and expenses.eligible(r,opening,profile):
                        r["expense_label"] = True
                    if r["status"]=="Pending" and int(r["amount"])<0 and (expenses.protected(r) or r.get("loan_review")):
                        r["expense_blocked"] = True
                    if opening and r["posted"]<opening["as_of"] and r["status"]=="Pending" and not r.get("loan_review"):
                        r["status"]="Before opening"
            return rows

    @router.get("/{batch}/row/{position}/refunds")
    def refund_options(batch:str,position:int):
        with database() as (db,hotel):
            _,profile=context(db,hotel,batch)
            return refunds.options(db,profile,existing(db,hotel),(batch,position),start is None)

    @router.post("/{batch}/row/{position}/refunds")
    def refund(batch:str,position:int,request:refunds.Decision):
        with database(True) as (db,hotel):
            _,profile=context(db,hotel,batch)
            return refunds.save(db,ledger,profile,existing(db,hotel),(batch,position),request,start is None)

    @router.post("/refunds/{uid}/undo")
    def undo_refund(uid:str):
        with database(True) as (db,hotel):
            return refunds.undo(db,ledger,hotel,uid,start is None)

    @router.get("/equipment-categories")
    def equipment_categories():
        return expenses.EQUIPMENT

    @router.get("/sales-tax-categories")
    def sales_tax_categories():
        return expenses.TAXES

    @router.get("/expense-categories")
    def categories():
        return expenses.CATEGORIES

    if start is None:
        def settlement_row(db, hotel, batch, position):
            _, profile = context(db,hotel,batch)
            rows = existing(db,hotel)
            loans.match(db,hotel,rows)
            row = next((r for r in rows if (r["batch"],r["position"])==(batch,position)),None)
            if (not row or row["currency"]!=profile["currency"] or row.get("loan_review")
                    or row["posted"]>today(profile).isoformat()):
                raise HTTPException(409,"Deposit unavailable.")
            return row

        @router.get("/{batch}/row/{position}/settlement")
        def settlement_options(batch:str, position:int):
            with database() as (db,hotel):
                return settlements.reports(db,hotel,settlement_row(db,hotel,batch,position))

        @router.post("/{batch}/row/{position}/settlement")
        def reconcile(batch:str, position:int, evidence:settlements.Evidence):
            with database(True) as (db,hotel):
                return settlements.save(db,hotel,settlement_row(db,hotel,batch,position),evidence)

        @router.post("/settlements/{uid}/undo")
        def unlink(uid:str):
            with database(True) as (db,hotel):
                return settlements.undo(db,hotel,uid)

        @router.post("/{batch}/row/{position}/historical-expense")
        def expense_label(batch:str,position:int,request:expenses.Label):
            with database(True) as (db,hotel):
                _,profile=context(db,hotel,batch)
                rows=existing(db,hotel)
                loans.match(db,hotel,rows)
                row=next((r for r in rows if (r["batch"],r["position"])==(batch,position)),None)
                if not row:
                    raise HTTPException(404,"Transaction unavailable.")
                return expenses.label(db,profile,row,request)

        @router.post("/historical-expenses/{uid}/undo")
        def undo_expense(uid:str):
            with database(True) as (db,hotel):
                return expenses.undo(db,hotel,uid)

    @router.post("/{batch}/row/{position}/owner")
    def classify_owner(batch:str,position:int,request:owners.Confirmation):
        with database(True) as (db,hotel):
            _,profile=context(db,hotel,batch)
            rows=existing(db,hotel)
            loans.match(db,hotel,rows)
            return owners.confirm(db,ledger,profile,rows,batch,position,request,start is None)

    @router.post("/owners/{uid}/undo")
    def undo_owner(uid:str):
        with database(True) as (db,hotel):
            return owners.undo(db,ledger,hotel,uid,start is None)

    def match_options(db,hotel,batch,position,internal):
        _,profile=context(db,hotel,batch)
        rows=existing(db,hotel)
        loans.match(db,hotel,rows)
        return profile, transfers.candidates(db,profile,rows,(batch,position),testing=start is None,internal=internal)

    @router.get("/{batch}/row/{position}/matches")
    def matches(batch:str,position:int,internal:bool=False):
        with database() as (db,hotel):
            _,(_,options)=match_options(db,hotel,batch,position,internal)
            return options

    @router.post("/{batch}/row/{position}/match")
    def match(batch:str,position:int,partner:transfers.Partner):
        with database(True) as (db,hotel):
            profile,(selected,options)=match_options(db,hotel,batch,position,partner.internal)
            return transfers.post(db,ledger,profile,selected,options,partner)

    @router.post("/transfers/{uid}/undo")
    def unmatch(uid:str):
        with database(True) as (db,hotel):
            return transfers.undo(db,ledger,hotel,uid,testing=start is None)

    @router.post("/{batch}/row/{position}/duplicate")
    def resolve(batch: str, position: int, review: DuplicateReview):
        with database(True) as (db, hotel):
            source, _ = context(db, hotel, batch)
            rows = existing(db, hotel, source["account_id"])
            row = next((r for r in rows if r["batch"] == batch and r["position"] == position), None)
            if not row or (row.get("original_batch"), row.get("original_position")) != (
                    review.original_batch, review.original_position):
                raise HTTPException(409, "This pair is no longer available. Refresh activity.")
            refunds.guard(db,batch,position)
            settlements.guard(db,batch,position)
            loans.guard(db,batch,position)
            if row.get("expense_id"):
                raise HTTPException(409,"Undo the historical classification first.")
            if row.get("owner_id"):
                raise HTTPException(409,"Undo the owner decision first.")
            if row.get("partner"):
                raise HTTPException(409,"Undo the transfer match first.")
            if review.revision != row["revision"]:
                raise HTTPException(409, "This decision changed. Refresh activity.")
            if bool(row.get("resolution")) != (review.choice == "reopen"):
                raise HTTPException(409, "Reopen the existing decision before changing it.")
            db.execute("""INSERT INTO duplicate_review
                (batch, position, revision, original_batch, original_position, choice)
                VALUES (?, ?, ?, ?, ?, ?)""", (batch, position, review.revision + 1,
                review.original_batch, review.original_position, review.choice))
            return {"choice": review.choice}

    @router.get("/history")
    def decisions():
        with database() as (db, hotel):
            return review_history.history(db, hotel, existing(db, hotel))

    @router.get("/{batch}")
    def mapping(batch:str):
        with database() as (db,hotel):
            source,profile=context(db,hotel,batch)
            saved=db.execute("""SELECT m.mapping FROM bank_run m JOIN source_batch b ON m.batch=b.id
                WHERE b.hotel_id=? AND b.account_id=? AND b.headers=? ORDER BY m.rowid DESC LIMIT 1""",
                (hotel,source["account_id"],source["headers"])).fetchone()
            return dict(mapping=json.loads(saved[0]) if saved else suggest(json.loads(source["headers"])),
                        currency=profile["currency"],saved=bool(saved))

    @router.post("/{batch}/{action}")
    def process(batch:str, action:Literal["preview","process"], mapping:Mapping):
        with database(action=="process") as (db,hotel):
            source,profile=context(db,hotel,batch)
            if db.execute("SELECT 1 FROM bank_run WHERE batch=?",(batch,)).fetchone():
                raise HTTPException(409,"Already processed. Open Activity to review.")
            inputs=[(r["position"],json.loads(r["content"])) for r in db.execute(
                "SELECT * FROM source_item WHERE batch_id=? ORDER BY position",(batch,))]
            card=source["source"]=="Credit card"
            rows=normalize(json.loads(source["headers"]), inputs,mapping,profile["currency"],card)
            if start:
                for row in rows:
                    if row.get("posted") and row["posted"] < start.isoformat():
                        row.update(status="Invalid", issue=f"Export posted activity from {start} onward.")
            running=check_running(rows,card)
            overlaps(rows,existing(db,hotel,source["account_id"]))
            if action=="process":
                if any(r["status"]=="Invalid" for r in rows):
                    raise HTTPException(422,"Correct invalid rows before processing.")
                db.execute("INSERT INTO bank_run(batch,currency,mapping) VALUES(?,?,?)",
                           (batch,profile["currency"],mapping.model_dump_json()))
                db.executemany("INSERT INTO bank_row(batch,position,data) VALUES(?,?,?)",
                               [(batch,r["position"],json.dumps(r)) for r in rows])
            opening=latest(db,hotel).get(source["account_id"])
            earlier=sum(bool(r.get("posted")) and r["posted"]<opening["as_of"] for r in rows) if opening else 0
            return dict(rows=rows,running=running,currency=profile["currency"],historical=earlier)

    @router.get("/{batch}/row/{position}/receipt")
    def purchase_receipt(batch:str,position:int):
        with database() as (db,hotel):
            r=db.execute("""SELECT d.receipt,d.mime FROM purchase_detail d JOIN source_batch b ON b.id=d.batch
                WHERE b.hotel_id=? AND d.batch=? AND d.position=?""",(hotel,batch,position)).fetchone()
            if not r or not r["receipt"]:
                raise HTTPException(404,"Receipt unavailable.")
            return Response(r["receipt"],media_type=r["mime"],headers={
                "Content-Disposition":"attachment; filename=receipt."+r["mime"].split("/")[1],
                "X-Content-Type-Options":"nosniff","Cache-Control":"no-store"})

    @router.post("/{batch}/row/{position}")
    def review(batch:str, position:int, approval:Approval):
        with database(True) as (db,hotel):
            try:
                return post_review(db,ledger,hotel,batch,position,approval)
            except ValueError as exc:
                raise HTTPException(409,str(exc)) from exc

    return router


class Split(BaseModel):
    category: expenses.Category
    amount: str


class Approval(BaseModel):
    split: Split | None = None
    receipt: str | None = Field(default=None,max_length=4000000)
    decision: expenses.Category | expenses.Equipment | expenses.SalesTax | Literal["Deposit clearing","Reverse"]
    distinct: bool = False
    pending_id: str | None = None


def post_review(db, ledger, hotel, batch, position, request):
    source,profile=context(db,hotel,batch)
    loans.guard(db,batch,position)
    refunds.guard(db,batch,position)
    settlements.guard(db,batch,position)
    result=db.execute("""SELECT r.data,m.currency FROM bank_row r JOIN bank_run m ON m.batch=r.batch
        WHERE r.batch=? AND position=?""",(batch,position)).fetchone()
    if not result:
        raise HTTPException(404,"No processed transaction.")
    if db.execute("SELECT 1 FROM active_expense WHERE batch=? AND position=?", (batch,position)).fetchone():
        raise HTTPException(409,"Undo the historical classification first.")
    if db.execute("SELECT 1 FROM active_owner WHERE batch=? AND position=?", (batch,position)).fetchone():
        raise HTTPException(409,"Undo the owner decision first.")
    if db.execute("""SELECT 1 FROM matched_rows WHERE hotel=? AND batch=? AND position=?""",
            (hotel,batch,position)).fetchone():
        raise HTTPException(409,"Undo the transfer match first.")
    row=json.loads(result["data"])
    if row["status"] == "Possible duplicate":
        resolved = next(r for r in existing(db, hotel, source["account_id"])
                        if r["batch"] == batch and r["position"] == position)
        if resolved.get("resolution") == "duplicate":
            raise HTTPException(409, "This row was marked as a duplicate.")
        if resolved.get("resolution") == "separate":
            row["status"] = "Pending"
    actions=dict(db.execute("SELECT decision,entry FROM bank_action WHERE batch=? AND position=?",
                            (batch,position)))
    decision=request.decision
    if (request.split or request.receipt) and decision not in expenses.CATEGORIES:
        raise HTTPException(409,"Choose an operating expense for a purchase split or receipt.")
    if decision in actions:
        if request.split or request.receipt:
            raise HTTPException(409,"Purchase already recorded. Refresh to view details.")
        return actions[decision]
    account=source["account_id"]
    opening=latest(db,hotel).get(account)
    day=date.fromisoformat(row["posted"])
    if not opening or row["posted"]<opening["as_of"] or day>today(profile):
        raise HTTPException(409,"Verify an opening balance covering this posting date first.")
    meta=dict(hotel_id=hotel,currency=result["currency"],actor="local-owner",effective_date=day,
              source=f"bank:{batch}:{position}:{decision}",description=decision)
    if decision=="Reverse":
        if not actions:
            raise HTTPException(409,"No posted entry to reverse.")
        entry=ledger.reverse_in(db,profile,next(iter(actions.values())),Posting(**meta))
    else:
        if actions or row["status"]=="Duplicate":
            raise HTTPException(409,"Duplicate or previously reviewed transaction.")
        if row["status"]=="Possible duplicate" and not request.distinct:
            raise HTTPException(409,"Confirm this is a separate transaction.")
        activity = existing(db, hotel)
        loans.match(db, hotel, activity)
        if any((r.get("loan") or r.get("loan_review")) and r["batch"] == batch and r["position"] == position for r in activity):
            raise HTTPException(409, "Matched loan payments cannot be posted as expenses.")
        value=int(row["amount"])
        if any(r.get("possible_card_payment") and (r["batch"],r["position"])==(batch,position) for r in activity):
            raise HTTPException(409,"Review the possible credit card payment first.")
        if expenses.protected(row):
            raise HTTPException(409,"Requires payment, transfer or credit matching.")
        if (value>0)!=(decision=="Deposit clearing"):
            raise HTTPException(409,"Decision does not match amount.")
        if request.pending_id:
            waiting = bank_balances.pending(db,profile,today(profile)).get(account,[])
            if value<=0 or source["source"]!="Bank" or not any(
                    item["id"]==request.pending_id and item["minor"]==str(value)
                    and item["since"]<=row["posted"] for item in waiting):
                raise HTTPException(409,"Pending deposit does not match this bank credit.")
            db.execute("INSERT INTO merchant_link(pending_id,batch,position) VALUES(?,?,?)",
                       (request.pending_id,batch,position))
        if decision in expenses.EQUIPMENT:
            contra = "equipment:"+decision
            ledger.register_in(db,hotel,contra,"asset")
        elif decision in expenses.TAXES:
            if source["source"] != "Bank":
                raise HTTPException(409,"Select a bank withdrawal for a sales tax remittance.")
            # SynXis records collected tax in one shared payable. The decision identifies jurisdiction.
            contra = "pms:tax"
            ledger.register_in(db,hotel,contra,"liability")
        else:
            contra="deposit-clearing" if value>0 else "expense:"+decision
            ledger.register_in(db,hotel,contra,"liability" if value>0 else "expense")
        lines=[Line(code="financial:"+account,side="debit" if value>0 else "credit",units=abs(value))]
        remaining=abs(value)
        split=None
        if request.split:
            amount=minor(request.split.amount,get_currency_precision(profile["currency"]))
            if request.split.category==decision or not 0 < amount < remaining:
                raise ValueError("Choose another category and an amount smaller than the purchase.")
            remaining-=amount
            code="expense:"+request.split.category
            ledger.register_in(db,hotel,code,"expense")
            lines.append(Line(code=code,side="debit",units=amount))
            split=json.dumps({decision:str(remaining),request.split.category:str(amount)})
        if request.receipt or split:
            raw,mime=expenses.receipt(request.receipt) if request.receipt else (None,None)
            db.execute("INSERT INTO purchase_detail VALUES (?,?,?,?,?)",(batch,position,split,raw,mime))
        lines.append(Line(code=contra,side="credit" if value>0 else "debit",units=remaining))
        entry=ledger.post_in(db,profile,Entry(**meta,lines=lines))
    db.execute("INSERT INTO bank_action(batch,position,decision,entry) VALUES (?,?,?,?)",
               (batch,position,decision,entry))
    return entry
