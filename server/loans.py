"""Reconcile lender statements independently of bank activity and ledger postings."""
from babel.numbers import get_currency_precision

import json
import re
from collections import defaultdict
from datetime import date

PARTS = ("principal", "interest", "escrow", "late charge")
FIELDS = ("amount", *PARTS, "balance")


def events_for(headers, items, currency):
    from banking import minor, parse_date

    keys = [h.strip().lower() for h in headers]
    for key in ("date", "type", *FIELDS):
        if keys.count(key) != 1:
            raise ValueError(f"Expected one {key.title()} column in the loan export.")
    precision = get_currency_precision(currency)
    events = []
    dates = set()
    for item in items:
        try:
            row = dict(zip(keys, item["cells"], strict=True))
            day = parse_date(row["date"], False)
            if day in dates:
                raise ValueError("Multiple entries on this date. Verify their order and check for duplicates.")
            dates.add(day)
            values = {k: minor(row[k], precision) for k in FIELDS}
            kind = row["type"].lower()
            if values["balance"] < 0:
                raise ValueError("Negative principal balance")
            if kind == "payment":
                if values["amount"] <= 0 or any(values[k] < 0 for k in PARTS):
                    raise ValueError("Expected a positive payment and nonnegative components")
                if sum(values[k] for k in PARTS) != values["amount"]:
                    raise ValueError("Principal, interest, escrow and late charges must equal the payment")
                values["assessed"] = 0
            elif kind == "misc. fee assessment":
                amount = values["amount"]
                if amount >= 0 or values["principal"] not in (0, amount) or any(values[k] for k in PARTS[1:]):
                    raise ValueError("Unrecognized fee split")
                values.update(amount=0, principal=0, assessed=-amount)
            else:
                raise ValueError("Unsupported loan entry type")
            events.append((day, item["position"], values))
        except ValueError as exc:
            raise ValueError(f"Row {item['position']} · {exc}") from exc

    return sorted(events)


def calculate(headers, items, currency):
    events = events_for(headers, items, currency)
    first = events[0][2]
    if first["assessed"]:
        raise ValueError("Include the payment before the first fee to verify its balance.")
    starting = balance = first["balance"] + first["principal"]
    periods = {}
    for day, position, values in events:
        balance -= values["principal"]
        if balance != values["balance"]:
            raise ValueError(f"Row {position} · Principal does not reconcile with the previous balance. Check for missing or repeated rows.")
        for period in ("Total", day[:4]):
            totals = periods.setdefault(period, dict.fromkeys(("payments", *FIELDS[:-1], "assessed"), 0))
            totals["payments"] += int(values["amount"] > 0)
            for key in (*FIELDS[:-1], "assessed"):
                totals[key] += values[key]
    return dict(currency=currency, start=events[0][0], end=events[-1][0],
                starting=str(starting), balance=str(balance),
                periods=[dict(period=p, **{k: str(v) for k, v in totals.items()})
                         for p, totals in periods.items()])


def statements(db, hotel, currency):
    """Rebuild from approved evidence, including imports predating synchronization."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='loan_report'").fetchone():
        return
    for batch, account, name, filename, headers in db.execute("""
        SELECT b.id,b.account_id,b.account_name,b.filename,b.headers
        FROM loan_report l JOIN source_batch b ON b.id=l.batch
        LEFT JOIN source_withdrawal w ON w.batch_id=b.id
        WHERE b.hotel_id=? AND json_extract(l.report,'$.currency')=?
        AND w.batch_id IS NULL AND lower(b.filename) LIKE '%.csv'
        ORDER BY b.rowid DESC""", (hotel, currency)):
        items = (dict(position=i, cells=json.loads(content)) for i, content in db.execute(
            "SELECT position,content FROM source_item WHERE batch_id=?", (batch,)))
        for day, position, values in events_for(json.loads(headers), items, currency):
            yield dict(account=account, name=name, batch=batch, filename=filename,
                       date=day, position=position, **{k: str(v) for k, v in values.items()})


def snapshots(db, hotel, through):
    latest = {}
    for event in statements(db, hotel["id"], hotel["currency"]):
        key, day = event["account"], event["date"]
        prior = latest.get(key)
        if day > through.isoformat() or prior and day < prior["date"]:
            continue
        if prior and day == prior["date"]:
            if prior["minor"] != event["balance"]:
                prior["issue"] = "Conflicting loan CSV balances"
            continue
        latest[key] = dict(date=day, batch=event["batch"], position=event["position"],
                           minor=event["balance"])
    return latest


def match(db, hotel, rows):
    """Require unique evidence on both sides. Never post or mutate the source."""
    currency = db.execute("SELECT currency FROM hotel WHERE id=?", (hotel,)).fetchone()[0]
    payments = {}
    by_amount = defaultdict(set)
    for event in statements(db, hotel, currency):
        key = event["account"], event["date"]
        if key in payments:
            prior = payments[key]
            if prior and any(prior[k] != event[k] for k in (*FIELDS, "assessed")):
                payments[key] = None
        else:
            payments[key] = event
        if int(event["amount"]):
            by_amount[event["amount"]].add(key)

    candidates = defaultdict(list)
    for row in rows:
        if (row["source"] != "Bank" or row["currency"] != currency
                or row["status"] in ("Duplicate", "Reversed") or int(row["amount"]) >= 0):
            continue
        posted = date.fromisoformat(row["posted"])
        description = row["description"].upper()
        ach = re.search(r"\bDESC DATE:\s*(\d{6})\b", description)
        keys = [k for k in by_amount.get(str(-int(row["amount"])), ())
                if abs((posted - date.fromisoformat(k[1])).days) <= 5]
        for key in keys:
            candidates[key].append((row, len(keys), ach, description))

    for key, options in candidates.items():
        event = payments[key]
        for row, count, ach, description in options:
            if row["status"] != "Pending":
                continue
            day = date.fromisoformat(key[1])
            evidence = (ach.group(1) == day.strftime("%m%d%y") and
                        re.search(r"\b(TRANSFER|LOAN|MORTGAGE|PAYMENT)\b", description)
                        if ach else re.search(r"\b(LOAN|MORTGAGE)\b", description))
            if event and count == len(options) == 1 and evidence:
                row.update(loan=event, status="Loan matched", suggestion="Loan payment")
            else:
                row["loan_review"] = True


def posted(db, hotel, rows):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='desk_loan'").fetchone():
        return
    index = {(r["batch"],r["position"]):r for r in rows}
    for link in db.execute("""SELECT l.* FROM desk_loan l JOIN active_desk e ON e.id=l.event
                              WHERE e.hotel=?""",(hotel,)):
        row=index.get((link["bank"],link["position"]))
        if row:
            row.update(status="Loan posted",decision="Loan payment",loan=json.loads(link["details"]))


def guard(db, batch, position=None):
    from fastapi import HTTPException
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='desk_loan'").fetchone():
        return
    if db.execute("""SELECT 1 FROM desk_loan l JOIN active_desk e ON e.id=l.event
            WHERE (l.bank=? AND (? IS NULL OR l.position=?)) OR (? IS NULL AND l.lender=?)""",
            (batch,position,position,position,batch)).fetchone():
        raise HTTPException(409,"Undo the payment in Hotel Desk history first.")
