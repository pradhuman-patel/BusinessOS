import io
import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject, DictionaryObject

from backend import create_app
from test_backend import sample

CSV = b"Day,Value\nMon,10\nTue,20"
URL = "/api/imports"


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "sample.db")
    c = TestClient(app)
    c.put("/api/profile", json=sample).raise_for_status()
    return c


def upload(c, raw=CSV, name="sample.csv", token=None, **fields):
    return c.post(URL + ("/preview" if token is None else "/approve"),
                  data=dict(source="Other",source_date="2024-03-01",token=token or "") | fields,
                  files={"file": (name, raw)})


def test_review_history_and_withdrawal(client):
    preview = upload(client).json()
    assert preview["counts"]["new"] == 2 and client.get(URL).json() == []
    token = preview["token"]
    assert upload(client, token="").status_code == 409
    assert upload(client, raw=CSV+b"0", token=token).status_code == 409
    assert upload(client, token=token, source_date="2025-01-01").status_code == 409
    saved = upload(client, token=token).json()
    assert upload(client, token=token).json() == saved
    assert upload(client, name="copy.csv").json()["counts"]["duplicate"] == 2
    assert client.get(URL).json() == [saved]
    path = URL+"/"+saved["id"]
    detail = client.get(path).json()
    assert detail["items"][0]["cells"] == ["Mon","10"]
    assert client.post(path+"/withdraw", json={"reason":"wrong source"}).is_success
    assert client.get(path).json()["reason"] == "wrong source"
    assert client.get(path).json()["items"] == detail["items"]
    new = upload(client).json()
    assert upload(client, token=new["token"]).json()["id"] != saved["id"]
    with sqlite3.connect(client.app.state.ledger.path) as db:
        assert db.execute("SELECT original FROM source_batch").fetchone()[0] == CSV


def test_ambiguity_and_atomicity(client):
    data = CSV + b"\nTue,20"
    review = upload(client, data).json()
    assert review["counts"]["ambiguous"] == 1
    assert upload(client, data, token=review["token"]).status_code == 422
    assert upload(client, data, token=review["token"], reviewed=True).is_success
    assert upload(client).json()["counts"]["ambiguous"] == 2
    malformed = CSV + b"\nextra"
    bad = upload(client, malformed).json()
    assert bad["counts"]["invalid"] == 1
    assert upload(client, malformed, token=bad["token"], reviewed=True).status_code == 409
    with sqlite3.connect(client.app.state.ledger.path) as db:
        db.execute("""CREATE TRIGGER fail BEFORE INSERT ON source_item WHEN NEW.position=3
            BEGIN SELECT RAISE(ABORT,'test'); END""")
    assert upload(client, token=upload(client).json()["token"], reviewed=True).status_code == 503
    assert len(client.get(URL).json()) == 1


def test_account_scope(client):
    uid = str(uuid4())
    account = dict(name="Synthetic", kind="Checking")
    settings = dict(source="Bank",account_id=uid)
    assert upload(client, **settings).status_code == 422
    client.put("/api/accounts/"+uid, json=account).raise_for_status()
    assert upload(client,source="Credit card",account_id=uid).status_code == 422
    token = upload(client, **settings).json()["token"]
    client.put("/api/accounts/"+uid,json=account|dict(archived=True,version=1)).raise_for_status()
    assert upload(client, token=token, **settings).status_code == 422
    assert not client.get(URL).json()


def test_formats(client):
    book = Workbook()
    book.active.append(["Day", "Value"])
    book.active.append(["Mon", 14])
    stream = io.BytesIO()
    book.save(stream)
    assert upload(client,stream.getvalue(),"sample.xlsx").json()["items"][0]["cells"] == ["Mon","14"]
    writer = PdfWriter()
    page = writer.add_blank_page(width=200,height=200)
    font = DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),
                             NameObject("/BaseFont"):NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):font})})
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 10 Tf 10 100 Td (Example hotel) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(content)
    stream = io.BytesIO()
    writer.write(stream)
    assert upload(client,stream.getvalue(),"sample.pdf",source="SynXis").json()["items"][0]["cells"] == ["Example hotel"]


@pytest.mark.parametrize("name,raw",[("bad.pdf",b"bad"),("bad.xlsx",CSV),("bad.csv",b""),("bad.csv",b"x,x\n1,2"),
                                     ("bad.png",CSV),("big.csv",b"1"*(5*1024*1024+1))])
def test_bad_files(client,name,raw):
    assert upload(client,raw,name).status_code == 422
    assert not client.get(URL).json()


def test_blank_records_and_surplus_delimiters(client):
    data = b'\nDay,Description,Value,\n,, ,\nMon,"Fee, service",10,,\nTue,,20\n'
    result = upload(client, data).json()
    assert result["headers"] == ["Day", "Description", "Value"]
    assert result["counts"]["new"] == 2 and not result["counts"]["invalid"]
    assert result["items"][0]["position"] == 4
    assert result["items"][0]["cells"] == ["Mon", "Fee, service", "10"]
    assert result["items"][1]["cells"] == ["Tue", "", "20"]
    assert upload(client, data, token=result["token"]).is_success


def test_never_discard_content(client):
    data = b"Day,Value\nMonday,20,extra,\nTuesday\n"
    result = upload(client, data).json()
    assert result["counts"]["invalid"] == 2
    assert result["items"][0]["cells"][-1] == "extra"
    assert upload(client, data, token=result["token"]).status_code == 409


def test_excel_missing_optional_cells(client):
    book = Workbook()
    book.active.append(["Date","Value","Note"])
    book.active.append(["Mon", 10])
    book.active.append([None,None,None])
    book.active.append(["Tue", 20, "Test"])
    stream = io.BytesIO()
    book.save(stream)
    result = upload(client, stream.getvalue(), "example.xlsx").json()
    assert result["counts"]["new"] == 2
    assert result["items"][0]["cells"] == ["Mon", "10", ""]
    assert result["items"][1]["position"] == 4


def test_blank_pdf_vs_page_without_text(client):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    page = writer.add_blank_page(width=100, height=100)
    stream = DecodedStreamObject()
    stream.set_data(b"10 10 20 20 re f")
    page[NameObject("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    result = upload(client, out.getvalue(), "scan.pdf").json()
    assert len(result["items"]) == 1
    assert result["items"][0]["position"] == 2
    assert result["counts"]["invalid"] == 1
