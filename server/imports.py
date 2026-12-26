"""Local intake. Only confirmed SynXis reports post at import approval."""
import ledger
import synxis
import settlements
import desk
import payouts
import banking
import expenses
import loans
import csv
import hashlib
import hmac
import io
import json
import secrets
import sqlite3
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4
from zipfile import ZipFile

from fastapi import APIRouter, Form, HTTPException, UploadFile
from openpyxl import load_workbook
from pydantic import BaseModel, Field
from pypdf import PdfReader

MAX_BYTES = 5 * 1024 * 1024
PARSER = "structure-v2"
SCHEMA = """
CREATE TABLE IF NOT EXISTS source_batch (
    id TEXT PRIMARY KEY, hotel_id TEXT NOT NULL REFERENCES hotel(id),
    filename TEXT NOT NULL, checksum TEXT NOT NULL, original BLOB NOT NULL,
    source TEXT NOT NULL, source_date TEXT NOT NULL, account_id TEXT, account_name TEXT,
    parser TEXT NOT NULL, approved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actor TEXT NOT NULL, headers TEXT NOT NULL, counts TEXT NOT NULL, token TEXT UNIQUE NOT NULL
);
CREATE TABLE IF NOT EXISTS loan_report (
    batch TEXT PRIMARY KEY REFERENCES source_batch(id), report TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS batch_lookup ON source_batch(hotel_id,checksum);
CREATE TABLE IF NOT EXISTS source_item (
    batch_id TEXT REFERENCES source_batch(id), position INTEGER NOT NULL,
    fingerprint TEXT NOT NULL, content TEXT NOT NULL, status TEXT NOT NULL,
    PRIMARY KEY(batch_id,position)
);
CREATE INDEX IF NOT EXISTS item_lookup ON source_item(fingerprint);
CREATE TABLE IF NOT EXISTS source_withdrawal (
    batch_id TEXT PRIMARY KEY REFERENCES source_batch(id), actor TEXT NOT NULL,
    reason TEXT NOT NULL, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""
SUMMARY = """SELECT b.id,b.filename,b.checksum,b.source,b.source_date,b.account_id,b.account_name,
 EXISTS(SELECT 1 FROM synxis_daily d WHERE d.batch=b.id AND d.entry IS NOT NULL) AS pms_posted,
 EXISTS(SELECT 1 FROM bank_run m WHERE m.batch=b.id) AS processed,b.parser,b.approved_at,b.actor,b.counts,w.recorded_at AS withdrawn_at,w.reason
 FROM source_batch b LEFT JOIN source_withdrawal w ON w.batch_id=b.id WHERE b.hotel_id=?"""


class Withdrawal(BaseModel):
    reason: str = Field(min_length=1, max_length=250, pattern=r"\S")


def reject(message, status=422):
    raise HTTPException(status, message)


def read_sheet(raw):
    with ZipFile(io.BytesIO(raw)) as archive:
        if sum(f.file_size for f in archive.infolist()) > 25 * 1024 * 1024:
            reject("Workbook expands beyond the 25 MB limit.")
    book = load_workbook(io.BytesIO(raw), read_only=True, keep_links=False)
    try:
        if len(book.worksheets) != 1:
            reject("Export one sheet at a time.")
        sheet = book.worksheets[0]
        if (sheet.max_column or 0) > 64 or (sheet.max_row or 0) > 5001:
            reject("Use at most 5,000 rows and 64 columns.")
        sheet.reset_dimensions()
        for row in sheet.iter_rows():
            if any(cell.data_type in ("f", "e") for cell in row):
                reject("Export values only. Formulas and spreadsheet errors cannot be imported.")
            yield ["" if cell.value is None else str(cell.value) for cell in row]
    finally:
        book.close()


def parse(filename, raw):
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        if not raw.startswith(b"%PDF-"):
            reject("Invalid PDF file.")
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 100:
            reject("Use an unlocked PDF with 1–100 pages.")
        headers = ["Page text"]
        # No text alone is not evidence of a blank page. Preserve image-only
        # scans and unrecognized content as blocking review items.
        def pages():
            for page in reader.pages:
                content = page.get_contents()
                if not page.get("/Annots") and (content is None or not content.get_data().strip()):
                    yield []
                else:
                    yield [page.extract_text() or ""]
        rows = pages()
    elif suffix in (".csv", ".xlsx"):
        if suffix == ".csv":
            if b'\0' in raw:
                reject("Use a UTF-8 CSV file.")
            rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        else:
            rows = read_sheet(raw)
        for header_pos, row in enumerate(rows, 1):
            if header_pos > 5001:
                reject("Too many empty rows before the header.")
            if any(cell.strip() for cell in row):
                break
        else:
            reject("No data found. Include a header and at least one data row.")
        headers = [h.strip() for h in row]
        while headers and not headers[-1]:
            headers.pop()
        if not 2 <= len(headers) <= 64 or not all(headers) or len(set(headers)) != len(headers):
            reject("Include a header with 2–64 unique, nonempty column names.")
    else:
        reject("Choose a CSV, XLSX or text PDF.")
    items = []
    size = 0
    pdf = suffix == ".pdf"
    for pos, cells in enumerate(rows, 1 if pdf else header_pos + 1):
        if pos > 5001 or len(cells) > 64:
            reject("Use at most 5,000 rows and 64 columns.")
        cells = [cell.strip() for cell in cells]
        if (pdf and not cells) or (not pdf and not any(cells)):
            continue
        if not pdf:
            # Ignore surplus empty trailing cells only. Never shift a value.
            while len(cells) > len(headers) and not cells[-1]:
                cells.pop()
            if suffix == ".xlsx" and len(cells) < len(headers):
                # Excel omits trailing blank cells but retains cell coordinates.
                cells.extend([""] * (len(headers) - len(cells)))
        size += sum(map(len, cells))
        if size > MAX_BYTES:
            reject("Extracted content exceeds the preview limit.")
        valid = len(cells) == len(headers) and any(cells)
        digest = hashlib.sha256(json.dumps([headers, cells]).encode()).hexdigest()
        items.append(dict(position=pos, cells=cells, fingerprint=digest,
                          status="new" if valid else "invalid"))
    if not items:
        reject("No readable pages found." if pdf else "No data rows found after the column headers.")
    return headers, items


def summary(row):
    return dict(row) | {"counts": json.loads(row["counts"])}


def import_routes(path, profile_store, start=None):
    router = APIRouter(prefix="/api/imports")
    key = secrets.token_bytes(32)
    book = ledger.Ledger(path)

    @contextmanager
    def database(write=False):
        hotel = profile_store()
        if not hotel:
            reject("Create a hotel profile first.", 409)
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(SCHEMA + banking.SCHEMA + ledger.SCHEMA + synxis.SCHEMA + desk.SCHEMA + (settlements.SCHEMA + payouts.SCHEMA if start is None else ""))
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db, hotel["id"]

    @router.get("")
    def history():
        with database() as (db, hotel):
            return [summary(r) for r in db.execute(SUMMARY+" ORDER BY b.rowid DESC", (hotel,))]

    @router.get("/daily-summary")
    def daily_summary(through: date, yearly: bool = False):
        with database() as (db, hotel):
            return synxis.summary(db, hotel, through, yearly)

    @router.get("/operating-result")
    def operating_result(through: date, yearly: bool = False, details: bool = False):
        with database() as (db,hotel):
            daily = synxis.summary(db, hotel, through, yearly)
            return expenses.period(db, hotel, through, yearly, daily, start is None, details=details)

    @router.get("/{batch}")
    def detail(batch: str):
        with database() as (db, hotel):
            row = db.execute(SUMMARY+" AND b.id=?", (hotel, batch)).fetchone()
            if not row:
                reject("Import not found.", 404)
            headers = db.execute("SELECT headers FROM source_batch WHERE id=?", (batch,)).fetchone()[0]
            items = [dict(position=r["position"], cells=json.loads(r["content"]), status=r["status"])
                     for r in db.execute("SELECT * FROM source_item WHERE batch_id=? ORDER BY position", (batch,))]
            report = db.execute("SELECT report FROM loan_report WHERE batch=?", (batch,)).fetchone()
            loan = json.loads(report[0]) if report else None
            if loan and not row["withdrawn_at"] and row["filename"].lower().endswith(".csv"):
                activity = banking.existing(db, hotel)
                loans.match(db, hotel, activity)
                dates = {day for day, _, values in loans.events_for(json.loads(headers), items, loan["currency"])
                         if values["amount"]}
                loan["matched"] = sum(1 for r in activity if r.get("loan")
                    and r["loan"]["account"] == row["account_id"] and r["loan"]["date"] in dates
                    and r["currency"] == loan["currency"])
            daily = db.execute("SELECT report FROM synxis_daily WHERE batch=?", (batch,)).fetchone()
            return summary(row) | dict(synxis=json.loads(daily[0]) if daily else None, headers=json.loads(headers), items=items,
                                       loan=loan)

    @router.post("/{batch}/withdraw")
    def withdraw(batch: str, change: Withdrawal):
        with database(True) as (db, hotel):
            if not db.execute(SUMMARY+" AND b.id=?", (hotel, batch)).fetchone():
                reject("Import not found.", 404)
            if db.execute("""SELECT 1 FROM bank_action a WHERE a.batch=? AND a.decision!='Reverse'
                    AND NOT EXISTS (SELECT 1 FROM bank_action v WHERE v.batch=a.batch
                    AND v.position=a.position AND v.decision='Reverse')""",(batch,)).fetchone():
                reject("Reverse posted activity before withdrawing this source.",409)
            if db.execute("""SELECT 1 FROM desk_collection c JOIN active_desk e ON c.event=e.id
                              WHERE c.report=?""",(batch,)).fetchone():
                reject("Undo the cash collection in Hotel Desk first.",409)
            settlements.guard(db,batch)
            loans.guard(db,batch)
            if db.execute("SELECT 1 FROM active_refund WHERE batch=? OR purchase=?", (batch,batch)).fetchone():
                reject("Undo linked refunds or cashback first.",409)
            if db.execute("SELECT 1 FROM active_expense WHERE batch=?", (batch,)).fetchone():
                reject("Undo historical classifications in Review history first.",409)
            if db.execute("SELECT 1 FROM active_owner WHERE batch=?", (batch,)).fetchone():
                reject("Undo owner decisions in Review history first.",409)
            if db.execute("SELECT 1 FROM matched_rows WHERE hotel=? AND batch=?",
                          (hotel,batch)).fetchone():
                reject("Undo the transfer match in Review history before withdrawing.",409)
            synxis.reverse(db, book, hotel, batch)
            db.execute("INSERT OR IGNORE INTO source_withdrawal(batch_id,actor,reason) VALUES (?,?,?)",
                       (batch, "local-owner", change.reason.strip()))
            return summary(db.execute(SUMMARY+" AND b.id=?", (hotel, batch)).fetchone())

    @router.post("/{action}")
    def intake(action: Literal["preview", "approve"], file: UploadFile,
               source: Annotated[Literal["Bank", "Credit card", "Loan", "SynXis", "Other"], Form()],
               source_date: Annotated[date | None, Form()] = None,
               confirm_daily: Annotated[bool, Form()] = False, account_id: Annotated[str, Form()] = "",
               token: Annotated[str, Form()] = "", reviewed: Annotated[bool, Form()] = False):
        if start and source_date and source_date < start:
            reject(f"Choose a production document dated {start} or later.")
        approve = action == "approve"
        name = Path((file.filename or "").replace("\\", "/")).name
        raw = file.file.read(MAX_BYTES + 1)
        if not raw or len(raw) > MAX_BYTES or len(name) > 255:
            reject("Choose a nonempty file up to 5 MB with a shorter filename.")
        if source == "SynXis" and not name.lower().endswith(".pdf"):
            reject("Choose a PDF for SynXis.")
        try:
            headers, items = parse(name, raw)
        except HTTPException:
            raise
        except Exception:
            reject("Cannot read this file. Check the format or export a fresh copy.")
        daily = None
        if source == "SynXis":
            try:
                daily = synxis.extract(items)
            except ValueError as exc:
                if approve:
                    reject(str(exc))
                daily = {"issue": str(exc)}
            if "day" in daily:
                business_date = date.fromisoformat(daily["day"])
                if source_date and source_date != business_date:
                    reject(f"Use the PDF business date {business_date}.")
                source_date = business_date
                if start and business_date < start:
                    reject(f"Production starts {start}. Use Testing for historical reports.")
        if not source_date and source != "SynXis":
            reject("Choose the document date.")
        checksum = hashlib.sha256(raw).hexdigest()
        with database(approve) as (db, hotel):
            account_name = None
            if source in ("Bank", "Credit card", "Loan"):
                if not account_id or not db.execute("SELECT 1 FROM sqlite_master WHERE name='account_revision'").fetchone():
                    reject("Select a financial account.")
                account = db.execute("""SELECT * FROM account_revision WHERE hotel_id=? AND id=?
                    ORDER BY version DESC LIMIT 1""", (hotel, account_id)).fetchone()
                kinds = ("Checking", "Savings") if source == "Bank" else (source,)
                if not account or account["archived"] or account["kind"] not in kinds:
                    reject("Select an active account matching this source.")
                account_name = account["name"]
            elif account_id:
                reject("This source does not use an account.")
            meta = dict(filename=name, checksum=checksum, source=source, source_date=source_date.isoformat() if source_date else None,
                        account_id=account_id or None, account_name=account_name, parser=synxis.VERSION if daily else PARSER)
            if approve:
                saved = db.execute(SUMMARY+" AND b.token=?", (hotel, token)).fetchone()
                if saved:
                    if any(saved[k] != v for k,v in meta.items()):
                        reject("File or source changed. Preview again.", 409)
                    return summary(saved)
            duplicate = db.execute(SUMMARY+" AND b.checksum=? AND w.batch_id IS NULL",
                                   (hotel, checksum)).fetchone()
            if daily and "day" in daily:
                profile = db.execute("SELECT * FROM hotel WHERE id=?", (hotel,)).fetchone()
                daily["historical"] = daily["day"] < profile["start_date"]
                daily["issue"] = synxis.review(db, profile, daily)
                if approve and (daily["issue"] or not confirm_daily):
                    reject(daily["issue"] or "Confirm the property and daily amounts.", 409)
            loan = None
            if source == "Loan":
                currency = db.execute("SELECT currency FROM hotel WHERE id=?", (hotel,)).fetchone()[0]
                try:
                    loan = loans.calculate(headers, items, currency)
                    if start and loan["start"] < start.isoformat():
                        reject(f"Export loan activity from {start} onward for production.")
                except ValueError as exc:
                    reject(str(exc))
            seen = set()
            for item in items:
                fingerprint = item["fingerprint"]
                if duplicate:
                    item["status"] = "duplicate"
                elif item["status"] == "new":
                    prior = db.execute("""SELECT 1 FROM source_item i JOIN source_batch b ON i.batch_id=b.id
                        LEFT JOIN source_withdrawal w ON w.batch_id=b.id
                        WHERE i.fingerprint=? AND b.hotel_id=? AND b.source=? AND b.account_id IS ?
                        AND w.batch_id IS NULL LIMIT 1""", (fingerprint, hotel, source, account_id or None)).fetchone()
                    if prior or fingerprint in seen:
                        item["status"] = "ambiguous"
                    seen.add(fingerprint)
            counts = {s:sum(i["status"] == s for i in items) for s in ("new","duplicate","ambiguous","invalid")}
            generation = db.execute("SELECT count(*) FROM source_batch WHERE hotel_id=? AND checksum=?",
                                    (hotel, checksum)).fetchone()[0]
            signature = hmac.new(key, json.dumps([hotel, generation, meta, counts, loan, daily, [i["status"] for i in items]]).encode(),
                                 "sha256").hexdigest()
            if not approve:
                return meta | dict(headers=headers, items=items, loan=loan, synxis=daily, counts=counts, token=signature,
                                   duplicate_id=duplicate["id"] if duplicate else None)
            if duplicate or counts["invalid"] or not token.isascii() or not hmac.compare_digest(token, signature):
                reject("Invalid, duplicate or changed preview. Check the file and preview again.", 409)
            if counts["ambiguous"] and not reviewed:
                reject("Review matching rows before saving.")
            batch = str(uuid4())
            db.execute("""INSERT INTO source_batch(id,hotel_id,filename,checksum,original,source,source_date,
                account_id,account_name,parser,actor,headers,counts,token)
                VALUES (:id,:hotel,:filename,:checksum,:raw,:source,:source_date,:account_id,:account_name,
                :parser,'local-owner',:headers,:counts,:token)""",
                meta | dict(id=batch, hotel=hotel, raw=raw, headers=json.dumps(headers),
                            counts=json.dumps(counts), token=signature))
            if daily:
                synxis.record(db, book, profile, batch, daily)
            if loan:
                db.execute("INSERT INTO loan_report VALUES (?,?)", (batch, json.dumps(loan)))
            db.executemany("INSERT INTO source_item VALUES (?,?,?,?,?)",
                [(batch,i["position"],i["fingerprint"],json.dumps(i["cells"]),i["status"]) for i in items])
            return summary(db.execute(SUMMARY+" AND b.id=?", (hotel, batch)).fetchone())

    return router, banking.banking(database, path, start), desk.desk(database,book,start is None)
