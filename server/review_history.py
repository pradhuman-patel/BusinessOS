"""Read the original review records, even after a withdrawal or reversal."""
import json
import transfers
import settlements
from expenses import TAXES, EQUIPMENT


def history(db, hotel, active):
    batches = {}
    events = []
    for row in db.execute("""
        SELECT b.id, b.filename, b.account_name, b.source, b.actor, b.approved_at,
               b.source_date, b.counts, w.recorded_at AS withdrawn, w.reason,
               w.actor AS withdrawn_by, m.processed_at, m.actor AS processed_by
        FROM source_batch b LEFT JOIN source_withdrawal w ON w.batch_id=b.id
        LEFT JOIN bank_run m ON m.batch=b.id WHERE b.hotel_id=? ORDER BY b.rowid
    """, (hotel,)):
        batch = row["id"]
        common = dict(batch=batch, filename=row["filename"], account=row["account_name"],
                      description=row["source"], posted=row["source_date"])
        batches[batch] = common
        counts = json.loads(row["counts"])
        events.append(dict(common, kind="Import", title="Import approved",
                           at=row["approved_at"], actor=row["actor"], counts=counts,
                           state="Withdrawn" if row["withdrawn"] else "Saved"))
        if not row["withdrawn"]:
            events[-1]["undo"] = "withdraw"
        if row["processed_at"]:
            events.append(dict(common, kind="Import", title="Transactions processed",
                               at=row["processed_at"], actor=row["processed_by"],
                               state="Withdrawn" if row["withdrawn"] else "Processed"))
        if row["withdrawn"]:
            events.append(dict(common, kind="Import", title="Import withdrawn",
                               at=row["withdrawn"], actor=row["withdrawn_by"],
                               reason=row["reason"], state="Withdrawn"))

    current = {(r["batch"], r["position"]): r for r in active}
    for row in db.execute("""
        SELECT d.*, r.data, m.currency, orig.filename AS original_file,
               o.data AS original_data
        FROM duplicate_review d JOIN bank_row r USING(batch,position)
        JOIN bank_run m USING(batch) JOIN source_batch b ON b.id=d.batch
        JOIN source_batch orig ON orig.id=d.original_batch AND orig.hotel_id=b.hotel_id
        JOIN bank_row o ON o.batch=d.original_batch AND o.position=d.original_position
        WHERE b.hotel_id=? ORDER BY d.rowid
    """, (hotel,)):
        item = transaction(row, batches)
        original = json.loads(row["original_data"])
        item.update(kind="Duplicate review", actor=row["actor"], revision=row["revision"],
                    original_batch=row["original_batch"], original_position=row["original_position"],
                    original_file=row["original_file"], original_description=original["description"],
                    original_occurred=original["occurred"], choice=row["choice"])
        item["title"] = {"duplicate":"Marked duplicate", "separate":"Confirmed separate",
                         "reopen":"Decision reopened"}[row["choice"]]
        live = current.get((row["batch"], row["position"]))
        if not live:
            item["state"] = "Source withdrawn"
        elif live["status"] in ("Posted", "Reversed", "Matched", "Owner posted", "Owner labeled", "Historical expense", "Historical tax", "Historical FF&E"):
            item["state"] = live["status"]
        elif live.get("revision") != row["revision"]:
            item["state"] = "Superseded"
        elif row["choice"] == "reopen":
            item["state"] = "Reopened"
        elif live.get("resolution") == row["choice"]:
            item.update(state="Current", undo="reopen")
        else:
            item["state"] = "Match changed"
        events.append(item)

    for row in db.execute("""
        SELECT a.*, r.data, m.currency, j.actor, l.pending_id
        FROM bank_action a JOIN bank_row r USING(batch,position)
        JOIN bank_run m USING(batch) JOIN source_batch b ON b.id=a.batch
        JOIN journal j ON j.id=a.entry AND j.hotel_id=b.hotel_id
        LEFT JOIN merchant_link l ON l.batch=a.batch AND l.position=a.position
        WHERE b.hotel_id=? ORDER BY a.rowid
    """, (hotel,)):
        item = transaction(row, batches)
        reversal = row["decision"] == "Reverse"
        linked = bool(row["pending_id"])
        live = current.get((row["batch"], row["position"]))
        item.update(kind="FF&E" if row["decision"] in EQUIPMENT else "Sales tax" if row["decision"] in TAXES else "Posting", actor=row["actor"], entry=row["entry"], linked=linked)
        if reversal:
            item.update(title="Posting reversed", state="Reversed")
        else:
            item["title"] = "Merchant deposit matched" if linked else row["decision"] + " approved"
            if live and live["status"] == "Posted":
                item.update(state="Posted", undo="reverse")
            else:
                item["state"] = "Reversed"
        events.append(item)
    posted_batches = {e["batch"] for e in events if e.get("undo") == "reverse"}
    for row in db.execute("""SELECT d.*, r.data, m.currency, u.recorded_at undone, u.reversal
            FROM owner_decision d JOIN bank_row r USING(batch,position)
            JOIN bank_run m USING(batch) LEFT JOIN owner_undo u ON u.decision_id=d.id
            WHERE d.hotel=? ORDER BY d.rowid""", (hotel,)):
        item = transaction(row, batches)
        item.update(kind="Owner", actor="local-owner", owner_id=row["id"], historical=not row["entry"])
        title = ("" if row["entry"] else "Historical · ") + row["decision"]
        events.append(dict(item, title=title, entry=row["entry"],
                           state="Reversed" if row["undone"] else "Posted" if row["entry"] else "Labeled",
                           undo=None if row["undone"] else "owner"))
        if row["undone"]:
            events.append(dict(item, title=title+" undone", entry=row["reversal"],
                               at=row["undone"], state="Reversed"))
        else:
            posted_batches.add(row["batch"])
    for row in db.execute("""SELECT e.*,r.data,m.currency,u.recorded_at undone
            FROM historical_expense e JOIN bank_row r USING(batch,position)
            JOIN bank_run m USING(batch) JOIN source_batch b ON b.id=e.batch
            LEFT JOIN expense_undo u ON u.label=e.id WHERE b.hotel_id=? ORDER BY e.rowid""",(hotel,)):
        item = transaction(row,batches)
        item.update(kind="FF&E" if row["category"] in EQUIPMENT else "Sales tax" if row["category"] in TAXES else "Historical expense", actor="local-owner", expense_id=row["id"], historical=True)
        title = "Historical · "+row["category"]
        events.append(dict(item,title=title,state="Reversed" if row["undone"] else "Labeled",
                           undo=None if row["undone"] else "expense"))
        if row["undone"]:
            events.append(dict(item,title=title+" undone",at=row["undone"],state="Reversed"))
        else:
            posted_batches.add(row["batch"])
    for row in db.execute("""SELECT f.*,r.data,m.currency,u.recorded_at undone,u.reversal,s.data sale
        FROM card_refund f JOIN bank_row r USING(batch,position) JOIN bank_run m USING(batch)
        LEFT JOIN refund_undo u ON u.refund=f.id
        LEFT JOIN bank_row s ON s.batch=f.purchase AND s.position=f.sale_row
        WHERE f.hotel=? ORDER BY f.rowid""",(hotel,)):
        item=transaction(row,batches)
        item.update(kind="Card credit",actor="local-owner",refund_id=row["id"],historical=not row["entry"])
        title=row["mode"] if row["mode"]=="Cashback" else row["mode"]+" · "+row["category"]
        if row["sale"]:
            sale=json.loads(row["sale"])
            item.update(original_file=batches[row["purchase"]]["filename"],original_position=row["sale_row"],
                        original_description=sale["description"],original_occurred=sale["posted"])
        events.append(dict(item,title=title,state="Reversed" if row["undone"] else "Confirmed",
                           entry=row["entry"],undo=None if row["undone"] else "refund"))
        if row["undone"]:
            events.append(dict(item,title=title+" undone",state="Reversed",entry=row["reversal"],at=row["undone"]))
        else:
            posted_batches.add(row["batch"])
    if settlements.enabled(db):
        for row in settlements.links(db,hotel):
            days = settlements.details(db,row["id"])
            item = transaction(row,batches)
            item.update(kind="Merchant settlement",actor="local-owner",settlement_id=row["id"],
                        allocations=days,payout=row["reference"],settlement_fee=str(row["fee"]))
            events.append(dict(item,title="Merchant settlement",state="Undone" if row["undone"] else "Reconciled",
                               undo=None if row["undone"] else "settlement"))
            if row["undone"]:
                events.append(dict(item,title="Settlement undone",at=row["undone"],state="Undone"))
            else:
                posted_batches.add(row["batch"])
                posted_batches.update(d["report"] for d in days)
    posted_batches.update(transfers.history(db, hotel, batches, events))
    for event in events:
        if event["batch"] in posted_batches and event.get("undo") == "withdraw":
            event.pop("undo")
            event["state"] = "Reverse postings first"
    # SQLite stores second precision. Reverse insertion order for timestamp ties.
    return sorted(reversed(events), key=lambda event: event["at"], reverse=True)


def transaction(row, batches):
    data = json.loads(row["data"])
    return dict(batches[row["batch"]], position=row["position"], posted=data["posted"],
                occurred=data["occurred"], description=data["description"],
                currency=row["currency"], amount=data["amount"], at=row["recorded_at"])
