import io
import sqlite3

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject, DictionaryObject

from backend import create_app
from test_backend import sample
from test_imports import client, URL


def pdf(stamp="01 Mar 2024", rooms=30, amount=100, gross=None, code=100, currency="USD"):
    lines = [
        f"Statistics Report for : Yesterday ({stamp}) Page 1 of 1",
        f"Hotel: Example Inn ({code}) 02 Mar 2024 12:00 UTC Currency : {currency}",
        "Current Year Last Year", "Room Statistics Today MTD YTD Today MTD YTD",
    ]
    for label, n in [("Rooms", rooms), ("Available Rooms", 20), ("Revenue Rooms", 2),
                     ("Rooms Occupied", 3), ("ADR without Comps", 50),
                     ("Room Revenue Per Available Room", 5)]:
        lines.append(f"{label} {n} 200 300 1 2 3")
    lines.append("Revenue Today MTD YTD Today MTD YTD")
    for label, n in [("Room Revenue", amount), ("Tax Revenue", 10), ("F&B Revenue", 5),
                     ("Other Revenue", 2), ("Hotel Revenue (Incl. Tax)", amount+17 if gross is None else gross),
                     ("Cash Payments", -1), ("Card Payments", -200), ("Payments", -201),
                     ("Direct Bill Transfers", -70), ("Bank Transfer Payments", 0)]:
        lines.append(f"Total {label} {n}.00 230.00 1,100.00 0.00 4.00 6.00")
    writer = PdfWriter()
    page = writer.add_blank_page(width=600, height=800)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    content = DecodedStreamObject()
    commands = ["BT /F1 10 Tf 20 770 Td 16 TL"]
    for line in lines:
        commands.append(f"<{line.encode().hex()}> Tj T*")
    content.set_data((" ".join(commands) + " ET").encode())
    page[NameObject("/Contents")] = writer._add_object(content)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def send(c, raw, token=None, confirm=True):
    return c.post(URL + ("/approve" if token else "/preview"),
        data=dict(source="SynXis", token=token or "", confirm_daily=confirm),
        files={"file": ("sphStatistics.pdf", raw)})


def test_daily_lifecycle(client):
    raw = pdf()
    summary = URL + "/daily-summary?through=2024-03-31"
    preview = send(client, raw).json()
    assert preview["synxis"]["daily"]["net"] == "10700"
    assert preview["synxis"]["mtd"]["room"] == "23000"
    assert client.get(summary).json() is None
    assert send(client, raw, preview["token"], False).status_code == 409
    saved = send(client, raw, preview["token"]).json()
    assert saved["pms_posted"]
    assert send(client, raw, preview["token"]).json()["id"] == saved["id"]
    assert client.get(summary).json()["net"] == "10700"
    assert client.get(URL + "/daily-summary?through=2024-04-01").json() is None
    path = URL + "/" + saved["id"]
    assert client.get(path).json()["synxis"]["daily"]["card"] == "-20000"
    assert send(client, raw).json()["duplicate_id"] == saved["id"]
    changed = pdf(amount=120)
    conflict = send(client, changed).json()
    assert "Conflicting" in conflict["synxis"]["issue"]
    assert send(client, changed, conflict["token"]).status_code == 409
    assert "code" in send(client, pdf(code=101)).json()["synxis"]["issue"]
    with sqlite3.connect(client.app.state.ledger.path) as db:
        assert dict(db.execute("SELECT code, units FROM journal_line")) == {
            "pms:room":10000, "pms:food":500, "pms:other":200, "pms:tax":1000, "pms:receivable":11700}
        assert db.execute("SELECT side FROM journal_line WHERE code='pms:receivable'").fetchone()[0]=="debit"
    for _ in range(2):
        client.post(path+"/withdraw", json={"reason":"Correction"}).raise_for_status()
    assert client.get(summary).json() is None
    with sqlite3.connect(client.app.state.ledger.path) as db:
        assert db.execute("SELECT count(*) FROM journal WHERE reversal_of IS NOT NULL").fetchone()[0] == 1
    send(client, changed, send(client, changed).json()["token"]).raise_for_status()
    assert client.get(summary).json()["net"] == "12700"


@pytest.mark.parametrize("args", [dict(gross=500),dict(currency="EUR"),dict(rooms=99),dict(stamp="01 Jan 2099")])
def test_block_invalid(client,args):
    raw=pdf(**args)
    preview=send(client,raw).json()
    assert preview["synxis"]["issue"]
    assert send(client,raw,preview["token"]).status_code in (409,422)
    assert client.get(URL).json()==[]


def test_history_and_production_cutoff(client,tmp_path):
    raw=pdf(stamp="01 Jan 2024")
    preview=send(client,raw).json()
    assert preview["synxis"]["historical"]
    assert not send(client,raw,preview["token"]).json()["pms_posted"]
    assert client.get(URL+"/daily-summary?through=2024-01-31").json() is None
    prod=TestClient(create_app(tmp_path/"prod.db",production=True))
    prod.put("/api/profile",json=sample | dict(start_date="2027-01-01")).raise_for_status()
    assert send(prod,raw).status_code==422


def test_yearly_summary(client):
    for stamp in ("01 Mar 2024", "03 Dec 2024", "02 Jan 2025"):
        raw = pdf(stamp=stamp)
        batch = send(client, raw, send(client, raw).json()["token"]).json()["id"]
    url = URL + "/daily-summary?through="
    assert client.get(url+"2024-12-31").json()["net"] == "10700"
    year = client.get(url+"2024-12-31&yearly=true").json()
    assert year["net"] == "21400" and year["days"] == 2
    assert year["ytd"]["room"] == "110000"
    assert year["daily"]["net"] == "10700" and year["ytd"]["net"] == "330000"
    assert client.get(url+"2024-12-31").json()["mtd"]["net"] == "69000"
    assert client.get(url+"2025-01-01&yearly=true").json() is None
    assert client.get(url+"2025-01-02&yearly=true").json()["days"] == 1
    client.post(URL+"/"+batch+"/withdraw", json={"reason":"Correction"}).raise_for_status()
    assert client.get(url+"2025-12-31&yearly=true").json() is None
