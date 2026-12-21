"""Owner-confirmed movements between two imported accounts."""
from collections import defaultdict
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
CREATE TABLE IF NOT EXISTS historical_pair(
 id TEXT PRIMARY KEY, hotel TEXT NOT NULL REFERENCES hotel(id), kind TEXT NOT NULL,
 outgoing TEXT NOT NULL, debit_row INTEGER NOT NULL,
 incoming TEXT NOT NULL, credit_row INTEGER NOT NULL,
 recorded_at TEXT DEFAULT CURRENT_TIMESTAMP NOT NULL,
 FOREIGN KEY(outgoing,debit_row) REFERENCES bank_row(batch,position),
 FOREIGN KEY(incoming,credit_row) REFERENCES bank_row(batch,position)
);
CREATE TABLE IF NOT EXISTS historical_undo(
 pair TEXT PRIMARY KEY REFERENCES historical_pair(id),
 recorded_at TEXT DEFAULT CURRENT_TIMESTAMP NOT NULL
);
CREATE VIEW IF NOT EXISTS all_transfer_pairs AS
 SELECT *, 0 historical FROM transfer_pair UNION ALL
 SELECT id,hotel,kind,outgoing,debit_row,incoming,credit_row,NULL,NULL,recorded_at,1 FROM historical_pair;
CREATE VIEW IF NOT EXISTS all_transfer_undos AS
 SELECT * FROM transfer_undo UNION ALL SELECT pair,NULL,NULL,recorded_at FROM historical_undo;
CREATE VIEW IF NOT EXISTS current_matches AS
 SELECT p.* FROM all_transfer_pairs p LEFT JOIN all_transfer_undos u ON u.pair=p.id WHERE u.pair IS NULL;
CREATE TABLE IF NOT EXISTS transfer_second_check(
 pair TEXT PRIMARY KEY, batch TEXT NOT NULL, position INTEGER NOT NULL,
 FOREIGN KEY(batch,position) REFERENCES bank_row(batch,position)
);
CREATE VIEW IF NOT EXISTS matched_rows AS
 SELECT hotel,id,outgoing batch,debit_row position FROM current_matches UNION ALL
 SELECT hotel,id,incoming,credit_row FROM current_matches UNION ALL
 SELECT p.hotel,p.id,c.batch,c.position FROM current_matches p JOIN transfer_second_check c ON c.pair=p.id;
"""


class RowKey(BaseModel):
    batch: str
    position: int


class Partner(RowKey):
    historical: bool = False
    internal: bool = False
    second: RowKey | None = None


def attach(db, hotel, rows):
    lookup = {(r["batch"], r["position"]): r for r in rows}
    for pair in db.execute("""SELECT p.*, r.batch, r.position, a.account_name payer, b.account_name recipient
        FROM matched_rows r JOIN current_matches p ON r.id=p.id
        JOIN source_batch a ON a.id=p.outgoing JOIN source_batch b ON b.id=p.incoming
        WHERE r.hotel=?""", (hotel,)):
        row = lookup.get((pair["batch"], pair["position"]))
        if row:
            other = "payer" if pair["batch"] == pair["incoming"] else "recipient"
            row.update(status="Historical match" if pair["historical"] else "Matched",
                       decision=pair["kind"], partner=pair[other])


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


def pool_for(db, profile, rows, historical):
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
                and account in openings and r["posted"] <= cutoff
                and (r["posted"] < openings[account]["as_of"]) == historical)

    return {(r["batch"], r["position"]): r for r in rows if eligible(r)}


def flag_historical(db, profile, rows):
    pool = pool_for(db, profile, rows, True)
    credits = defaultdict(list)
    for row in pool.values():
        if int(row["amount"]) > 0:
            credits[int(row["amount"])].append(row)
    for debit in pool.values():
        for credit in credits.get(-int(debit["amount"]), ()):
            if kind(debit, credit):
                debit["status"] = credit["status"] = "Historical review"


def internal_options(selected, pool, historical):
    """Manual category selection permits checks without transfer wording."""
    if selected["source"] != "Bank" or int(selected["amount"]) >= 0:
        return []
    def numbered(r):
        return re.match(r"^\s*(?:CHECK|CK|CHK)\s*#?\s*\d+",r["description"],re.I)
    checks = defaultdict(list)
    if numbered(selected):
        for r in pool.values():
            if (r is not selected and r["account_id"] == selected["account_id"]
                    and r["posted"] == selected["posted"] and int(r["amount"]) < 0 and numbered(r)):
                checks[-int(r["amount"])].append(r)
    options = []
    for r in pool.values():
        if (r["source"] != "Bank" or r["account_id"] == selected["account_id"]
                or int(r["amount"]) <= 0 or abs((date.fromisoformat(r["posted"])
                    - date.fromisoformat(selected["posted"])).days) > 7):
            continue
        difference = int(r["amount"]) + int(selected["amount"])
        for extra in ([None] if difference == 0 else checks.get(difference, ())):
            options.append(dict(r, match_kind="Internal transfer", historical=historical, second=extra))
    return options


def candidates(db, profile, rows, key, *, testing=False, internal=False):
    pool = pool_for(db, profile, rows, False)
    historical = testing and key not in pool
    if historical:
        pool = pool_for(db, profile, rows, True)
    selected = pool.get(key)
    if not selected:
        return None, []
    if internal:
        return selected, internal_options(selected,pool,historical)
    return selected, [dict(r, match_kind=k, historical=historical) for r in pool.values() if (k := kind(selected, r))]


def post(db, ledger, profile, selected, options, partner):
    def second_key(r):
        extra = r.get("second")
        return RowKey(batch=extra["batch"],position=extra["position"]) if extra else None
    other = next((r for r in options if (r["batch"], r["position"]) == (partner.batch, partner.position)
                  and second_key(r) == partner.second), None)
    if not other or other["historical"] != partner.historical:
        raise HTTPException(409, "Match unavailable. Refresh and check both transactions.")
    a, b = (selected, other) if int(selected["amount"]) < 0 else (other, selected)
    uid, hotel, label = str(uuid4()), profile["id"], other["match_kind"]
    if partner.second:
        # Both checks share a posting date and account, so one combined debit-side
        # journal preserves the original dates. Retain both source rows for undo.
        db.execute("INSERT INTO transfer_second_check(pair,batch,position) VALUES (?,?,?)",
                   (uid,partner.second.batch,partner.second.position))
    if partner.historical:
        db.execute("""INSERT INTO historical_pair(id,hotel,kind,outgoing,debit_row,incoming,credit_row)
            VALUES (?,?,?,?,?,?,?)""", (uid,hotel,label,a["batch"],a["position"],b["batch"],b["position"]))
        return {"id":uid}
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


def undo(db, ledger, hotel, uid, *, testing=False):
    if testing and db.execute("""SELECT 1 FROM current_matches
            WHERE hotel=? AND id=? AND historical=1""", (hotel,uid)).fetchone():
        db.execute("INSERT INTO historical_undo(pair) VALUES (?)", (uid,))
        return {"id":uid}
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
    for p in db.execute("""SELECT p.*, a.data first_data,b.data second_data,c.data extra_data,c.batch extra_batch,
        u.recorded_at undone,u.sent reverse_sent,u.received reverse_received,m.currency
        FROM all_transfer_pairs p JOIN bank_row a ON a.batch=p.outgoing AND a.position=p.debit_row
        JOIN bank_row b ON b.batch=p.incoming AND b.position=p.credit_row
        JOIN bank_run m ON m.batch=p.outgoing LEFT JOIN all_transfer_undos u ON u.pair=p.id
        LEFT JOIN transfer_second_check t ON t.pair=p.id
        LEFT JOIN bank_row c ON c.batch=t.batch AND c.position=t.position
        WHERE p.hotel=? ORDER BY p.recorded_at""", (hotel,)):
        a,b = json.loads(p["first_data"]),json.loads(p["second_data"])
        first,second = batches[p["outgoing"]],batches[p["incoming"]]
        common = dict(first, account=first["account"]+" → "+second["account"], position=p["debit_row"],
            description=a["description"],posted=a["posted"],amount=a["amount"], currency=p["currency"],
            original_file=second["filename"],original_description=b["description"],
            original_position=p["credit_row"],original_occurred=b["posted"],pair=p["id"],
            actor="local-owner",kind="Transfer",historical=bool(p["historical"]))
        if p["extra_data"]:
            extra = json.loads(p["extra_data"])
            common.update(description=a["description"]+" + "+extra["description"],
                          amount=str(int(a["amount"])+int(extra["amount"])))
            if not p["undone"]:
                blocked.add(p["extra_batch"])
        label = ("Historical · " if p["historical"] else "") + p["kind"]
        events.append(dict(common,title=label,at=p["recorded_at"],entry=None if p["historical"] else p["sent"]+" / "+p["received"],
                           state="Reversed" if p["undone"] else "Matched",undo=None if p["undone"] else "unmatch"))
        if p["undone"]:
            events.append(dict(common,title=label+" undone",state="Reversed",at=p["undone"],
                               entry=None if p["historical"] else p["reverse_sent"]+" / "+p["reverse_received"]))
        else:
            blocked.update((p["outgoing"],p["incoming"]))
    return blocked
