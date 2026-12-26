"""Single-property hotel desk. Counts are observations, not automatic adjustments."""
import calendar
from datetime import date, timedelta
import json
from typing import Literal
from uuid import uuid4

from babel.numbers import get_currency_precision
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, StrictBool

import banking
import expenses
import loans
import openings
import payouts
import settlements
from ledger import Ledger, Line, Entry, Posting

SCHEMA = """
CREATE TABLE IF NOT EXISTS desk_event(
 id TEXT PRIMARY KEY, hotel TEXT NOT NULL REFERENCES hotel(id), day TEXT NOT NULL,
 kind TEXT NOT NULL, account TEXT, note TEXT NOT NULL, amount INTEGER, expected INTEGER,
 entry TEXT, receipt BLOB, mime TEXT, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(hotel,entry) REFERENCES journal(hotel_id,id)
);
CREATE TABLE IF NOT EXISTS desk_collection(
 event TEXT PRIMARY KEY REFERENCES desk_event(id), report TEXT REFERENCES synxis_daily(batch)
);
CREATE TABLE IF NOT EXISTS desk_loan(
 event TEXT PRIMARY KEY REFERENCES desk_event(id), bank TEXT, position INTEGER,
 lender TEXT REFERENCES source_batch(id), details TEXT NOT NULL,
 FOREIGN KEY(bank,position) REFERENCES bank_row(batch,position)
);
CREATE TABLE IF NOT EXISTS desk_undo(
 event TEXT PRIMARY KEY REFERENCES desk_event(id), reversal TEXT, reason TEXT NOT NULL,
 recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE VIEW IF NOT EXISTS active_desk AS
 SELECT e.* FROM desk_event e LEFT JOIN desk_undo u ON u.event=e.id WHERE u.event IS NULL;
CREATE TABLE IF NOT EXISTS month_action(
 hotel TEXT NOT NULL REFERENCES hotel(id), month TEXT NOT NULL, revision INTEGER NOT NULL,
 locked INTEGER NOT NULL, reason TEXT NOT NULL, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(hotel,month,revision)
);
CREATE TRIGGER IF NOT EXISTS locked_month BEFORE INSERT ON journal
 WHEN (SELECT locked FROM month_action WHERE hotel=NEW.hotel_id
 AND month=substr(NEW.effective_date,1,7) ORDER BY revision DESC LIMIT 1)=1
 BEGIN SELECT RAISE(ABORT,'Journal month locked'); END;
"""


class Check(BaseModel):
    account: str
    day: date
    amount: str
    note: str = Field(min_length=1,max_length=180)
    expected: str


class Cost(BaseModel):
    category: expenses.Category
    amount: str


class Cash(Check):
    kind: Literal["Cash expense","Cash transfer"]
    splits: list[Cost] = Field(default_factory=list,max_length=20)
    destination: str | None = None
    receipt: str | None = Field(default=None,max_length=4000000)
    confirmed: StrictBool


class Collection(BaseModel):
    account: str
    batch: str
    amount: str
    confirmed: StrictBool


class Payment(BaseModel):
    batch: str
    position: int
    loan: dict[str,str|int]
    confirmed: StrictBool


class Reason(BaseModel):
    reason: str = Field(min_length=1,max_length=200)


class Lock(Reason):
    month: str
    revision: int
    locked: StrictBool


def require(ok, message):
    if not ok:
        raise HTTPException(409,message)


def profile(db, hotel):
    return db.execute("SELECT * FROM hotel WHERE id=?",(hotel,)).fetchone()


def accounts(db, h, day):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='account_revision'").fetchone():
        return {}
    balances=Ledger.movement_in(db,h,day)["minor_units"]
    return {r["id"]:dict(id=r["id"],name=r["name"],kind=r["kind"],
              balance=str(balances.get("financial:"+r["id"],0))) for r in db.execute("""
        SELECT a.* FROM account_revision a JOIN opening_revision o USING(hotel_id,id)
        WHERE a.hotel_id=? AND a.archived=0 AND o.as_of<=? AND a.kind!='Other'
        AND a.version=(SELECT max(version) FROM account_revision WHERE hotel_id=a.hotel_id AND id=a.id)
        AND o.version=(SELECT max(version) FROM opening_revision WHERE hotel_id=a.hotel_id AND id=a.id)
        ORDER BY a.name""",(h["id"],day.isoformat()))}


def units(text,h):
    try:
        return banking.minor(text,get_currency_precision(h["currency"]))
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


def metadata(h,day,source,note):
    return dict(hotel_id=h["id"],actor="local-owner",effective_date=day,
                currency=h["currency"],source=source,description=note)


def is_locked(db,hotel,day):
    last=db.execute("SELECT locked FROM month_action WHERE hotel=? AND month=? ORDER BY revision DESC LIMIT 1",
                    (hotel,day[:7])).fetchone()
    return last and last[0]


def record(db,book,h,body):
    day,hotel=body.day,h["id"]
    require(h["start_date"]<=day.isoformat()<=openings.today(h).isoformat(),"Choose an open accounting date through today.")
    require(not is_locked(db,hotel,day.isoformat()),"Reopen this month before recording activity.")
    available=accounts(db,h,day)
    a=available.get(body.account)
    require(a and a["balance"]==body.expected,"Account changed. Refresh and check the ledger balance.")
    amount=units(body.amount,h)
    cash=a["kind"] in ("Cash","Petty cash")
    require(amount>=0 or a["kind"] in ("Checking","Savings"),"Enter a nonnegative amount.")
    uid=str(uuid4())
    note=body.note.strip()
    require(note,"Enter a reference.")
    entry=raw=mime=None
    if isinstance(body,Cash):
        require(cash and body.confirmed and 0<amount<=int(a["balance"]),"Confirm the payment and check available cash.")
        kind=body.kind
        lines=[Line(code="financial:"+body.account,side="credit",units=amount)]
        if kind=="Cash expense":
            require(body.splits and not body.destination,"Choose at least one expense category.")
            for part in body.splits:
                value=units(part.amount,h)
                require(value>0,"Each split must be positive.")
                code="expense:"+part.category
                book.register_in(db,hotel,code,"expense")
                lines.append(Line(code=code,side="debit",units=value))
            require(sum(l.units for l in lines[1:])==amount,"Category amounts must add up to the receipt total.")
        else:
            other=available.get(body.destination)
            require(other and other["id"]!=a["id"] and other["kind"] in ("Cash","Petty cash")
                    and not body.splits,"Choose a different cash drawer or safe.")
            lines.append(Line(code="financial:"+other["id"],side="debit",units=amount))
        if body.receipt:
            raw,mime=expenses.receipt(body.receipt)
        require(not db.execute("""SELECT 1 FROM active_desk WHERE hotel=? AND account=? AND day=?
              AND note=? COLLATE NOCASE AND kind=?""",(hotel,a["id"],day.isoformat(),note,kind)).fetchone(),
                "This reference has already been recorded today.")
        entry=book.post_in(db,h,Entry(**metadata(h,day,"desk:"+uid,note),lines=lines))
    else:
        kind="Cash count" if cash else "Statement check"
        require(not db.execute("""SELECT 1 FROM active_desk WHERE hotel=? AND account=? AND day=?
              AND kind=?""",(hotel,a["id"],day.isoformat(),kind)).fetchone(),
                "Already checked. Undo the previous check to replace it.")
    db.execute("""INSERT INTO desk_event(id,hotel,day,kind,account,note,amount,expected,entry,receipt,mime)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",(uid,hotel,day.isoformat(),kind,a["id"],note,amount,
                int(a["balance"]),entry,raw,mime))
    return {"id":uid}


def outstanding_cash(db,hotel,first,last):
    rows=db.execute("""SELECT d.batch,d.day,d.report FROM synxis_daily d
        LEFT JOIN source_withdrawal w ON w.batch_id=d.batch
        WHERE d.hotel_id=? AND d.day BETWEEN ? AND ? AND w.batch_id IS NULL
        AND NOT EXISTS (SELECT 1 FROM desk_collection c JOIN active_desk e ON c.event=e.id
                        WHERE c.report=d.batch) ORDER BY d.day""",(hotel,first,last))
    result=[]
    for r in rows:
        info=json.loads(r["report"])
        cash=-int(info["daily"]["cash"])
        if cash and not info["historical"]:
            result.append(dict(day=r["day"],batch=r["batch"],amount=str(cash)))
    return result


def review(db,h,day):
    hotel=h["id"]
    through=day.isoformat()
    month=through[:7]
    first=max(month+"-01",h["start_date"])
    dates={r["day"]:json.loads(r["report"])["daily"] for r in db.execute("""
        SELECT d.* FROM synxis_daily d LEFT JOIN source_withdrawal w ON w.batch_id=d.batch
        WHERE d.hotel_id=? AND w.batch_id IS NULL AND d.day BETWEEN ? AND ?""",(hotel,first,through))}
    missing=[(day-timedelta(days=n)).isoformat() for n in range(day.day)
             if (day-timedelta(days=n)).isoformat()>=first and (day-timedelta(days=n)).isoformat() not in dates]
    events=[dict(r) for r in db.execute("""SELECT e.id,e.kind,e.day,e.note,e.account,
        CAST(e.amount AS TEXT) amount,CAST(e.expected AS TEXT) expected,e.mime,u.reason,
        (SELECT name FROM account_revision WHERE hotel_id=e.hotel AND id=e.account
         ORDER BY version DESC LIMIT 1) name FROM desk_event e LEFT JOIN desk_undo u ON u.event=e.id
        WHERE e.hotel=? AND e.day BETWEEN ? AND ? ORDER BY e.day DESC,e.rowid DESC""",(hotel,month+"-01",through))]
    actions=[dict(r) for r in db.execute("""SELECT * FROM month_action WHERE hotel=? AND month=?
                ORDER BY revision DESC""",(hotel,month))]
    rows=banking.existing(db,hotel)
    loans.match(db,hotel,rows)
    current=[r for r in rows if first<=r["posted"]<=through]
    pending=sum(r["status"] in ("Pending","Possible duplicate","Loan matched") for r in current)
    available=accounts(db,h,day)
    for a in available.values():
        check=next((e for e in events if not e["reason"] and e["account"]==a["id"] and
                    e["day"]==through and e["kind"] in ("Cash count","Statement check")),None)
        a["actual"]=check["amount"] if check else None
        a["difference"]=str(int(check["amount"])-int(a["balance"])) if check else None
    tax=sum(int(d["tax"]) for d in dates.values())
    paid=sum(-int(r["amount"]) for r in current if r["decision"] in expenses.TAXES and r["status"]=="Posted")
    totals=Ledger.movement_in(db,h,day)["minor_units"]
    payments = [dict(batch=r["batch"],position=r["position"],bank=r["account_name"],posted=r["posted"],loan=r["loan"])
                for r in current if r["status"]=="Loan matched"]
    unconfigured=0
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='account_revision'").fetchone():
        unconfigured=sum(a["id"] not in available for a in db.execute("""SELECT id FROM account_revision a
            WHERE hotel_id=? AND archived=0 AND kind!='Other' AND version=(SELECT max(version)
            FROM account_revision WHERE hotel_id=a.hotel_id AND id=a.id)""",(hotel,)))
    return dict(unconfigured=unconfigured,collections=outstanding_cash(db,hotel,first,through),accounts=list(available.values()),events=events,actions=actions,missing=missing,payments=payments,
                pending=pending,days=len(dates),tax=str(tax),paid=str(paid),
                payable=str(totals.get("pms:tax",0)),categories=expenses.CATEGORIES,
                end=day.day==calendar.monthrange(day.year,day.month)[1],
                deposits=sum(bool(settlements.provider(r)) and r["status"]=="Pending" for r in current))


def desk(database,book,testing):
    router=APIRouter(prefix="/api/desk")

    @router.get("")
    def summary(day:date):
        with database() as (db,hotel):
            h=profile(db,hotel)
            require(day<=openings.today(h),"Choose today or earlier.")
            return dict(review(db,h,day),testing=testing)

    if testing:
        @router.post("/payouts")
        def payout(request:payouts.Statement):
            with database(True) as (db,hotel):
                return payouts.process(db,profile(db,hotel),request)

    @router.post("/check")
    def check(body:Check):
        with database(True) as (db,hotel):
            return record(db,book,profile(db,hotel),body)

    @router.post("/collect")
    def collect(body:Collection):
        with database(True) as (db,hotel):
            h=profile(db,hotel)
            row=db.execute("SELECT day FROM synxis_daily WHERE hotel_id=? AND batch=?",(hotel,body.batch)).fetchone()
            require(row and body.confirmed,"Confirm the SynXis cash total first.")
            day=date.fromisoformat(row["day"])
            source=next((r for r in outstanding_cash(db,hotel,row["day"],row["day"]) if r["batch"]==body.batch),None)
            require(source and body.amount==source["amount"] and day<=openings.today(h),
                    "This cash total is no longer available.")
            drawer=accounts(db,h,day).get(body.account)
            amount=int(body.amount)
            require(drawer and drawer["kind"] in ("Cash","Petty cash") and int(drawer["balance"])+amount>=0,
                    "Verify the drawer opening balance and date.")
            uid=str(uuid4())
            note="SynXis cash · "+row["day"]
            book.register_in(db,hotel,"pms:receivable","asset")
            lines=[Line(code="financial:"+body.account,side="debit" if amount>0 else "credit",units=abs(amount)),
                   Line(code="pms:receivable",side="credit" if amount>0 else "debit",units=abs(amount))]
            entry=book.post_in(db,h,Entry(**metadata(h,day,"desk:"+uid,note),lines=lines))
            db.execute("""INSERT INTO desk_event(id,hotel,day,kind,account,note,amount,expected,entry)
                          VALUES (?,?,?,'Cash collection',?,?,?,?,?)""",
                       (uid,hotel,row["day"],body.account,note,amount,drawer["balance"],entry))
            db.execute("INSERT INTO desk_collection VALUES (?,?)",(uid,body.batch))
            return {"id":uid}

    @router.post("/loan")
    def loan(body:Payment):
        with database(True) as (db,hotel):
            h=profile(db,hotel)
            rows=banking.existing(db,hotel)
            loans.match(db,hotel,rows)
            r=next((r for r in rows if (r["batch"],r["position"])==(body.batch,body.position)),None)
            require(body.confirmed and r and r["status"]=="Loan matched" and r["loan"]==body.loan,
                    "The loan match changed. Check the latest payment.")
            event=r["loan"]
            day=date.fromisoformat(r["posted"])
            require(max(day,date.fromisoformat(event["date"]))<=openings.today(h),
                    "Wait until the payment has cleared.")
            available=accounts(db,h,day)
            bank=available.get(r["account_id"])
            lender=available.get(event["account"])
            require(bank and lender and lender["kind"]=="Loan" and bank["kind"] in ("Checking","Savings")
                    and event["date"]>=openings.latest(db,hotel)[lender["id"]]["as_of"],
                    "Check both opening dates. Historical matches cannot post.")
            require(int(lender["balance"])-int(event["principal"])==int(event["balance"]),
                    "Post earlier payments first or check the opening principal against the lender statement.")
            require(not any(x["status"]=="Loan posted" and x["loan"]["account"]==lender["id"]
                            and x["loan"]["date"]>=event["date"] for x in rows),
                    "Review this payment in chronological order.")
            uid=str(uuid4())
            lines=[Line(code="financial:"+bank["id"],side="credit",units=int(event["amount"]))]
            for part,code in [("principal","financial:"+lender["id"]),("interest","expense:Loan interest"),
                              ("escrow","loan-escrow:"+lender["id"]),("late charge","expense:Loan late fees")]:
                if int(event[part]):
                    if part!="principal":
                        book.register_in(db,hotel,code,"asset" if part=="escrow" else "expense")
                    lines.append(Line(code=code,side="debit",units=int(event[part])))
            note="Loan payment · "+lender["name"]
            entry=book.post_in(db,h,Entry(**metadata(h,day,"desk:"+uid,note),lines=lines))
            db.execute("""INSERT INTO desk_event(id,hotel,day,kind,account,note,amount,expected,entry)
                VALUES (?,?,?,'Loan payment',?,?,?,?,?)""",
                       (uid,hotel,r["posted"],bank["id"],note,event["amount"],bank["balance"],entry))
            db.execute("INSERT INTO desk_loan VALUES (?,?,?,?,?)",
                       (uid,r["batch"],r["position"],event["batch"],json.dumps(event)))
            return {"id":uid}

    @router.post("/cash")
    def cash(body:Cash):
        with database(True) as (db,hotel):
            return record(db,book,profile(db,hotel),body)

    @router.get("/receipt/{uid}")
    def receipt(uid:str):
        with database() as (db,hotel):
            r=db.execute("SELECT receipt,mime FROM desk_event WHERE hotel=? AND id=?",(hotel,uid)).fetchone()
            if not r or not r["receipt"]:
                raise HTTPException(404,"Receipt unavailable.")
            return Response(r["receipt"],media_type=r["mime"],headers={
                "Content-Disposition":"attachment; filename=receipt."+r["mime"].split("/")[1],
                "X-Content-Type-Options":"nosniff","Cache-Control":"no-store"})

    @router.post("/undo/{uid}")
    def undo(uid:str,body:Reason):
        with database(True) as (db,hotel):
            e=db.execute("SELECT * FROM active_desk WHERE hotel=? AND id=?",(hotel,uid)).fetchone()
            require(e and body.reason.strip(),"Select an active record and give a reason.")
            require(not is_locked(db,hotel,e["day"]),"Reopen the month first.")
            if e["kind"]=="Loan payment":
                require(not db.execute("""SELECT 1 FROM desk_loan a JOIN desk_loan b
                    ON json_extract(a.details,'$.account')=json_extract(b.details,'$.account')
                    JOIN active_desk c ON c.id=b.event WHERE a.event=?
                    AND json_extract(a.details,'$.date')<json_extract(b.details,'$.date')""",(uid,)).fetchone(),
                    "Undo later loan payments first.")
            reversal=None
            if e["entry"]:
                h=profile(db,hotel)
                reversal=book.reverse_in(db,h,e["entry"],Posting(**metadata(h,date.fromisoformat(e["day"]),
                                              "desk-undo:"+uid,body.reason)))
            db.execute("INSERT INTO desk_undo VALUES (?,?,?,CURRENT_TIMESTAMP)",(uid,reversal,body.reason))
            return {"id":uid}

    @router.post("/lock")
    def lock(body:Lock):
        with database(True) as (db,hotel):
            try:
                first=date.fromisoformat(body.month+"-01")
                last=first.replace(day=calendar.monthrange(first.year,first.month)[1])
            except ValueError as exc:
                raise HTTPException(422,"Choose a valid month.") from exc
            h=profile(db,hotel)
            require(first.isoformat()[:7]==body.month and last<openings.today(h) and
                    last.isoformat()>=h["start_date"] and body.reason.strip(),"Choose a completed accounting month and give a reason.")
            report=review(db,h,last)
            actions=report["actions"]
            require(len(actions)==body.revision and bool(actions and actions[0]["locked"])!=body.locked,
                    "Month status changed. Refresh first.")
            if body.locked:
                require(not report["missing"] and not report["pending"] and report["accounts"] and
                        not report["unconfigured"] and not report["collections"] and
                        all(a["difference"]=="0" for a in report["accounts"]),
                        "Resolve missing reports, pending activity and month-end balance checks first.")
            db.execute("INSERT INTO month_action VALUES (?,?,?,?,?,CURRENT_TIMESTAMP)",
                       (hotel,body.month,body.revision+1,body.locked,body.reason.strip()))
            return {"locked":body.locked}
    return router
