"""Read-only bank snapshots and off-ledger merchant deposit tracking."""
import json
import loans
from collections import defaultdict

SCHEMA = """
CREATE TABLE IF NOT EXISTS merchant_pending (
    id TEXT PRIMARY KEY, hotel_id TEXT NOT NULL, account_id TEXT NOT NULL,
    version INTEGER NOT NULL, units INTEGER NOT NULL CHECK(units>0),
    currency TEXT NOT NULL, expected_since TEXT NOT NULL, source TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(hotel_id,account_id,version) REFERENCES account_revision(hotel_id,id,version)
);
CREATE TABLE IF NOT EXISTS merchant_link (
    pending_id TEXT NOT NULL REFERENCES merchant_pending(id),
    batch TEXT NOT NULL, position INTEGER NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(batch,position),
    FOREIGN KEY(batch,position) REFERENCES bank_row(batch,position)
);
"""


def closing_row(rows):
    """Use posting date and running arithmetic, not file order alone."""
    if not rows:
        return None
    candidates = []
    for ordered in (rows, rows[::-1]):
        if all(a["posted"] <= b["posted"] and
               (not a["balance"] or not b["balance"] or
                int(a["balance"]) + int(b["amount"]) == int(b["balance"]))
               for a, b in zip(ordered, ordered[1:])):
            end = ordered[-1]
            if not end["balance"]:
                return None
            candidates.append(end)
    if len({r["balance"] for r in candidates}) != 1:
        return None
    return candidates[0]


def snapshots(db, hotel, through):
    groups = defaultdict(list)
    for r in db.execute("""SELECT b.account_id,b.id,r.data FROM bank_row r
        JOIN source_batch b ON b.id=r.batch JOIN bank_run m ON m.batch=b.id
        LEFT JOIN source_withdrawal w ON w.batch_id=b.id
        WHERE b.hotel_id=? AND b.source='Bank' AND lower(b.filename) LIKE '%.csv'
        AND w.batch_id IS NULL AND m.currency=? ORDER BY r.batch,r.position""",
        (hotel["id"], hotel["currency"])):
        data = json.loads(r["data"])
        if data["posted"] <= through.isoformat():
            groups[r["account_id"], r["id"]].append(data)
    candidates = defaultdict(list)
    for (account, batch), rows in groups.items():
        end = closing_row(rows)
        candidates[account].append((max(r["posted"] for r in rows), batch, end))
    result = {}
    for account, files in candidates.items():
        day = max(item[0] for item in files)
        latest = [(batch, row) for d, batch, row in files if d == day]
        if any(not row for _, row in latest) or len({row["balance"] for _, row in latest}) != 1:
            result[account] = {"date": day, "issue": "Missing, conflicting or inconsistent CSV balances"}
        else:
            batch, row = latest[0]
            result[account] = dict(date=day, batch=batch, position=row["position"], minor=row["balance"])
    return result


def pending(db, hotel, through):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='merchant_pending'").fetchone():
        return {}
    result = defaultdict(list)
    for r in db.execute("""SELECT p.* FROM merchant_pending p
            WHERE p.hotel_id=? AND p.currency=? AND p.expected_since<=?
            AND NOT EXISTS (
                SELECT 1 FROM merchant_link l JOIN bank_row r
                ON r.batch=l.batch AND r.position=l.position
                WHERE l.pending_id=p.id AND json_extract(r.data,'$.posted')<=?
                AND NOT EXISTS (SELECT 1 FROM bank_action a WHERE a.batch=l.batch
                    AND a.position=l.position AND a.decision='Reverse'))""",
            (hotel["id"],hotel["currency"],through.isoformat(),through.isoformat())):
        result[r["account_id"]].append(dict(id=r["id"], minor=str(r["units"]), since=r["expected_since"]))
    return result


def attach_balances(db, hotel, accounts, through):
    has_bank = db.execute("SELECT 1 FROM sqlite_master WHERE name='bank_run'").fetchone()
    balances = snapshots(db, hotel, through) if has_bank else {}
    lender = loans.snapshots(db, hotel, through)
    waiting = pending(db, hotel, through) if has_bank else {}
    for account in accounts:
        if account["kind"] == "Loan":
            account["bank_snapshot"] = lender.get(account["id"])
            continue
        if account["kind"] not in ("Checking", "Savings"):
            continue
        key = account["id"]
        account["pending_deposits"] = waiting.get(key, [])
        snapshot = balances.get(key)
        if snapshot and account["bank_through"] and snapshot["date"] < account["bank_through"]:
            snapshot["issue"] = "Newer activity needs a bank balance"
        account["bank_snapshot"] = snapshot
