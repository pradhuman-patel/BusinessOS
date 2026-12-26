"""Owner-reviewed payout statements. No revenue or bank postings."""
from collections import Counter, defaultdict
import csv
from datetime import date
import hashlib
import io
import json

from babel.numbers import get_currency_precision
from fastapi import HTTPException
from pydantic import BaseModel, Field

import banking
import settlements
from openings import today

SCHEMA = """
CREATE TABLE IF NOT EXISTS processor_file(
 hotel TEXT REFERENCES hotel(id), digest TEXT, filename TEXT NOT NULL, content BLOB NOT NULL,
 saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(hotel,digest)
);
CREATE TABLE IF NOT EXISTS processor_link(
 settlement TEXT PRIMARY KEY REFERENCES settlement(id), hotel TEXT, digest TEXT,
 FOREIGN KEY(hotel,digest) REFERENCES processor_file(hotel,digest)
);
"""
FIELDS = ["reference","processor","deposit_date","business_date","gross","fee"]


class Statement(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1, max_length=1000000)
    token: str | None = None


def parse(content, precision):
    reader = csv.reader(io.StringIO(content.lstrip("\ufeff")), strict=True)
    groups = defaultdict(list)
    try:
        if [v.strip().lower() for v in next(reader)] != FIELDS:
            raise ValueError("Use the six columns in the payout template.")
        for line, fields in enumerate(reader,2):
            if not fields:
                continue
            if len(fields)!=6 or line>2001:
                raise ValueError("Expected six columns and at most 2,000 rows.")
            ref, processor, posted, day, gross, fee = [v.strip() for v in fields]
            ref = " ".join(ref.split())
            if not 1 <= len(ref) <= 100 or processor not in ("Merchant Service","American Express"):
                raise ValueError("Enter the payout reference and choose Merchant Service or American Express.")
            if date.fromisoformat(day)>date.fromisoformat(posted) or len(day)!=10 or len(posted)!=10:
                raise ValueError("Use YYYY-MM-DD and a business date on or before the bank date.")
            gross, fee = banking.minor(gross, precision), banking.minor(fee or "0", precision)
            if gross<=0 or fee<0:
                raise ValueError("Check gross payments and withheld fees.")
            groups[ref.casefold()].append((ref,processor,posted,day,gross,fee))
    except (ValueError,csv.Error,StopIteration) as exc:
        raise HTTPException(422,f"CSV line {reader.line_num}: {str(exc) or 'Choose a nonempty payout CSV.'}") from exc
    if not groups:
        raise HTTPException(422,"No payouts found.")
    return groups


def process(db, profile, request):
    hotel = profile["id"]
    digest = hashlib.sha256(request.content.encode()).hexdigest()
    groups = parse(request.content,get_currency_precision(profile["currency"]))
    deposits = defaultdict(list)
    active = {r[0] for r in db.execute("""SELECT id FROM account_revision a WHERE hotel_id=? AND archived=0
        AND kind IN ('Checking','Savings') AND version=(SELECT max(version) FROM account_revision
        WHERE hotel_id=a.hotel_id AND id=a.id)""",(hotel,))}
    cutoff = today(profile).isoformat()
    for row in banking.existing(db,hotel):
        provider = settlements.provider(row)
        if (provider and row["status"]=="Pending" and row["account_id"] in active and
                row["currency"]==profile["currency"] and row["posted"]<=cutoff):
            deposits[provider,row["posted"],int(row["amount"])].append(row)
    used = {r[0].casefold() for r in db.execute("SELECT reference FROM active_settlement WHERE hotel=?",(hotel,))}
    days = {r["day"]:r for r in settlements.available_days(db,hotel,cutoff,profile["currency"])}
    plans = []
    claims, allocated = Counter(), Counter()
    for key, lines in groups.items():
        ref,processor,posted = lines[0][:3]
        gross = sum(line[4] for line in lines)
        fee = sum(line[5] for line in lines)
        candidates = deposits[processor,posted,gross-fee]
        item = dict(reference=ref,processor=processor,posted=posted,net=str(gross-fee),
                    gross=str(gross),fee=str(fee),days=[line[3] for line in lines])
        if key in used:
            item["issue"]="Already linked"
        elif len({l[:3] for l in lines})!=1 or len(set(item["days"]))!=len(lines) or fee>=gross:
            item["issue"]="Check the reference, dates and fees"
        elif len(candidates)!=1:
            item["issue"]="Multiple bank credits" if candidates else "No matching bank credit"
        elif any(d not in days for d in item["days"]):
            item["issue"]="Missing or fully allocated SynXis day"
        else:
            r=candidates[0]
            item.update(batch=r["batch"],position=r["position"],account=r["account_name"],
                        revision=r.get("settlement_revision",0),
                        allocations={days[l[3]]["batch"]:str(l[4]) for l in lines})
            claims[r["batch"],r["position"]]+=1
            for l in lines:
                allocated[l[3]]+=l[4]
        plans.append(item)
    for item in plans:
        if "issue" in item:
            continue
        if claims[item["batch"],item["position"]]>1:
            item["issue"]="Competing claims on deposit"
        elif any(allocated[d]>int(days[d]["remaining"]) for d in item["days"]):
            item["issue"]="Above remaining SynXis payments"
    token=hashlib.sha256(json.dumps([hotel,digest,plans],sort_keys=True).encode()).hexdigest()
    if request.token is None:
        return dict(token=token,items=plans)
    ready=[p for p in plans if "issue" not in p]
    if token!=request.token or not ready:
        raise HTTPException(409,"Payouts changed or no matches are ready. Preview again.")
    db.execute("INSERT OR IGNORE INTO processor_file(hotel,digest,filename,content) VALUES (?,?,?,?)",
               (hotel,digest,request.filename,request.content.encode()))
    for item in ready:
        r=deposits[item["processor"],item["posted"],int(item["net"])][0]
        evidence=settlements.Evidence(**item,confirmed=True)
        uid=settlements.save(db,hotel,r,evidence)["id"]
        db.execute("INSERT INTO processor_link VALUES (?,?,?)",(uid,hotel,digest))
    return dict(saved=len(ready))
