from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend import create_app
from test_backend import sample
from test_imports import upload
from test_openings import OPEN

BANK = b"""Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #
CREDIT,03/03/2024,Settlement,10.01,ACH_CREDIT,128.46,,
CHECK,03/02/2024,Repairs,-5.00,CHECK_PAID,118.45,43,
"""
CARD = b"""Transaction Date,Post Date,Description,Category,Type,Amount,Memo
03/01/2024,03/02/2024,Example,Office,Sale,-10.01,
03/02/2024,03/03/2024,Payment,,Payment,10.01,
"""


@pytest.fixture
def client(tmp_path):
    c=TestClient(create_app(tmp_path/"test.db"))
    c.put("/api/profile",json=sample).raise_for_status()
    return c


def account(c,kind="Checking"):
    key=str(uuid4())
    c.put("/api/accounts/"+key,json=dict(kind=kind,name=key,opening=OPEN)).raise_for_status()
    return key


def batch(c,uid,data=BANK,card=False):
    fields=dict(account_id=uid,source="Credit card" if card else "Bank")
    preview=upload(c,data,**fields).json()
    saved=upload(c,data,token=preview["token"],reviewed=True,**fields)
    saved.raise_for_status()
    return "/api/banking/"+saved.json()["id"]


def process(c,url):
    mapping=c.get(url).json()["mapping"]
    preview=c.post(url+"/preview",json=mapping)
    preview.raise_for_status()
    result=c.post(url+"/process",json=mapping)
    result.raise_for_status()
    assert result.json()==preview.json()
    return result.json()


def test_chase_and_corrections(client):
    uid=account(client)
    url=batch(client,uid)
    r=process(client,url)
    assert r["running"]==dict(checked=1,differences=[])
    assert r["rows"][1]["reference"]=="43"
    assert r["rows"][0]["amount"]=="1001"
    assert client.post(url+"/process",json={}).status_code==409
    assert len(client.get("/api/banking").json())==2

    def snapshot():
        return client.get("/api/accounts?through=2024-03-31").json()[0]
    assert snapshot()["balance_minor"]=="12345"
    expense=url+"/row/3"
    saved=client.post(expense,json=dict(decision="Maintenance"))
    saved.raise_for_status()
    assert client.post(expense,json=dict(decision="Maintenance")).json()==saved.json()
    assert snapshot()["balance_minor"]=="11845"
    assert snapshot()["expense_minor"]=="500"
    assert client.get("/api/accounts?through=2024-04-30").json()[0]["expense_minor"] is None
    yearly = client.get("/api/accounts?through=2024-04-30&yearly=true").json()[0]
    assert yearly["expense_minor"] == "500" and yearly["balance_minor"] == "11845"
    deposit=url+"/row/2"
    assert client.post(deposit,json=dict(decision="Utilities")).status_code==409
    client.post(deposit,json=dict(decision="Deposit clearing")).raise_for_status()
    assert snapshot()["balance_minor"]=="12846"
    assert snapshot()["expense_minor"]=="500"
    doc=url.replace("banking","imports")+"/withdraw"
    assert client.post(doc,json=dict(reason="wrong batch")).status_code==409
    for route in (expense,deposit):
        client.post(route,json=dict(decision="Reverse")).raise_for_status()
    assert snapshot()["balance_minor"]=="12345"
    assert snapshot()["expense_minor"]=="0"
    client.post(doc,json=dict(reason="withdrawn")).raise_for_status()
    assert client.get("/api/banking").json()==[]


def test_card(client):
    url=batch(client,account(client,"Credit card"),CARD,True)
    rows=process(client,url)["rows"]
    assert rows[0]["occurred"]=="2024-03-01" and rows[0]["posted"]=="2024-03-02"
    client.post(url+"/row/2",json=dict(decision="Supplies")).raise_for_status()
    assert client.post(url+"/row/3",json=dict(decision="Deposit clearing")).status_code==409
    assert client.get("/api/accounts").json()[0]["balance_minor"]=="13346"


def test_overlaps(client):
    uid=account(client)
    process(client,batch(client,uid))
    url=batch(client,uid,BANK+b"DEBIT,03/01/2024,Example,-1,DEBIT,0,,\n")
    assert client.get(url).json()["saved"]
    result=process(client,url)
    assert result["running"]["differences"]
    assert result["rows"][1]["status"]=="Possible duplicate"
    assert client.post(url+"/row/3",json=dict(decision="Supplies")).status_code==409


def test_ids(client):
    uid=account(client)
    data=b"Transaction ID,Date,Description,Amount\n1,2024-03-01,A,-1\n2,2024-03-01,A,-1\n1,2024-03-01,A,-1"
    url=batch(client,uid,data)
    assert [r["status"] for r in process(client,url)["rows"]]==["Pending","Pending","Duplicate"]
    assert client.post(url+"/row/4",json=dict(decision="Fees")).status_code==409


def test_invalid_and_historical(client):
    uid=account(client)
    url=batch(client,uid,BANK.replace(b"10.01",b"10.001"))
    mapping=client.get(url).json()["mapping"]
    assert client.post(url+"/process",json=mapping).status_code==422
    assert client.get("/api/banking").json()==[]
    earlier=batch(client,uid,BANK.replace(b"03/02/2024",b"02/28/2024"))
    process(client,earlier)
    assert client.post(earlier+"/row/3",json=dict(decision="Fees")).status_code==409


def test_sign_guard(client):
    url=batch(client,account(client))
    mapping=client.get(url).json()["mapping"]
    assert client.post(url+"/process",json=mapping|dict(invert=True)).status_code==422
    assert client.get("/api/banking").json()==[]


def test_transaction_history_before_opening(client):
    data=BANK.replace(b"03/02/2024",b"02/28/2024")
    url=batch(client,account(client),data)
    assert process(client,url)["historical"]==1
    assert client.get("/api/banking").json()[1]["status"]=="Before opening"


@pytest.mark.parametrize("day_first,raw,expected", [
    (False, "12-19-2026", "2026-12-19"),
    (True, "19-12-2026", "2026-12-19"),
    (False, "03-04-2026", "2026-03-04"),
    (True, "03-04-2026", "2026-04-03"),
    (True, "2026-03-04", "2026-03-04"),
    (False, "02-29-2025", None),
    (True, "12-19-2026", None),
])
def test_hyphenated_export_dates(client, day_first, raw, expected):
    data = f"Date,Type,Description,Category,Amount,Balance,Note\n{raw},Debit,Test,Fees,-1,99,"
    url = batch(client, account(client), data.encode())
    mapping = client.get(url).json()["mapping"]
    mapping["day_first"] = day_first
    row = client.post(url+"/preview", json=mapping).json()["rows"][0]
    if expected:
        assert row["posted"] == expected
    else:
        assert row["issue"] == "Invalid date"


def test_snapshot_is_separate_from_book_activity(client):
    uid = account(client)
    url = batch(client, uid)
    process(client, url)
    def snapshot():
        return client.get("/api/accounts").json()[0]
    assert snapshot()["balance_minor"] == "12345"
    assert snapshot()["bank_snapshot"]["minor"] == "12846"
    assert client.get("/api/accounts?through=2024-03-02").json()[0]["bank_snapshot"]["minor"] == "11845"
    process(client, batch(client, uid, b"Date,Description,Amount,Balance\n03/01/2024,Older,2,123.45"))
    assert snapshot()["bank_snapshot"]["minor"] == "12846"
    newer = batch(client, uid, b"Date,Description,Amount,Balance\n03/04/2024,One,2,130.46\n03/04/2024,Two,1,131.46")
    process(client, newer)
    assert snapshot()["bank_snapshot"]["minor"] == "13146"
    assert snapshot()["balance_minor"] == "12345"
    client.post(newer.replace("banking","imports")+"/withdraw",json=dict(reason="Test")).raise_for_status()
    assert snapshot()["bank_snapshot"]["minor"] == "12846"
    process(client,batch(client,uid,b"Date,Description,Amount,Balance\n03/03/2024,Conflict,1,100"))
    assert "issue" in snapshot()["bank_snapshot"]


def test_pending_separate_and_matching(client):
    import sqlite3
    uid=account(client)
    url=batch(client,uid)
    process(client,url)
    with sqlite3.connect(client.app.state.ledger.path) as db:
        db.execute("""INSERT INTO merchant_pending
            (id,hotel_id,account_id,version,units,currency,expected_since,source)
            SELECT 'test',id,?,1,1001,'USD','2024-03-01','Test' FROM hotel""",(uid,))
    def snapshot():
        return client.get("/api/accounts").json()[0]
    assert snapshot()["pending_deposits"][0]["minor"] == "1001"
    assert snapshot()["balance_minor"]=="12345"
    approval=dict(decision="Deposit clearing",pending_id="test")
    assert client.post(url+"/row/2",json=approval|dict(pending_id="wrong")).status_code==409
    client.post(url+"/row/2",json=approval).raise_for_status()
    client.post(url+"/row/2",json=approval).raise_for_status()
    assert snapshot()["pending_deposits"]==[]
    assert snapshot()["balance_minor"]=="13346"
    assert snapshot()["bank_snapshot"]["minor"]=="12846"
    client.post(url+"/row/2",json=dict(decision="Reverse")).raise_for_status()
    assert snapshot()["pending_deposits"][0]["minor"]=="1001"
    assert snapshot()["balance_minor"]=="12345"


def test_bad_running_balance_and_missing(client):
    uid=account(client)
    process(client, batch(client,uid,BANK.replace(b"118.45",b"118.55")))
    assert "issue" in client.get("/api/accounts").json()[0]["bank_snapshot"]
    process(client, batch(client,uid,b"Date,Description,Amount\n03/15/2024,Test,2"))
    assert "issue" in client.get("/api/accounts").json()[0]["bank_snapshot"]


@pytest.mark.parametrize("choice", ["duplicate", "separate"])
def test_review_historical_pair_without_posting(client, choice):
    uid = account(client,"Credit card")
    sale = b"02/26/2024,02/27/2024,Example,Travel,Sale,-10.01,\n"
    url = batch(client,uid,CARD.splitlines(keepends=True)[0]+sale+sale,True)
    process(client,url)
    endpoint = url+"/row/3/duplicate"
    review = dict(original_batch=url.split("/")[-1],original_position=2,revision=0,choice=choice)
    before = client.get("/api/accounts").json()
    assert client.post(endpoint,json=review|dict(original_position=3)).status_code==409
    client.post(endpoint,json=review).raise_for_status()
    assert client.post(endpoint,json=review).status_code==409
    rows = client.get("/api/banking").json()
    assert [r["status"] for r in rows] == ["Before opening",
        "Duplicate" if choice=="duplicate" else "Before opening"]
    assert rows[1]["resolution"]==choice
    assert client.get("/api/accounts").json()==before
    client.post(endpoint,json=review|dict(choice="reopen",revision=1)).raise_for_status()
    assert client.get("/api/banking").json()[1]["status"]=="Possible duplicate"


def test_cannot_post_excluded_charge(client):
    uid=account(client)
    url=batch(client,uid,BANK+BANK.splitlines(keepends=True)[-1])
    process(client,url)
    client.post(url+"/row/4/duplicate",json=dict(original_batch=url.split("/")[-1],
                original_position=3,revision=0,choice="duplicate")).raise_for_status()
    assert client.post(url+"/row/4",json=dict(decision="Fees",distinct=True)).status_code==409


def test_full_review_history(client):
    uid = account(client, "Credit card")
    sale = CARD.splitlines(keepends=True)[1]
    url = batch(client, uid, CARD.splitlines(keepends=True)[0]+sale+sale, True)
    process(client, url)
    endpoint = url + "/row/3/duplicate"
    history = "/api/banking/history"
    decision = dict(original_batch=url.split("/")[-1], original_position=2, revision=0, choice="duplicate")
    client.post(endpoint, json=decision).raise_for_status()
    first = client.get(history).json()[0]
    assert first["undo"] == "reopen" and first["amount"] == "-1001"
    client.post(endpoint, json=decision | dict(revision=1, choice="reopen")).raise_for_status()
    client.post(endpoint, json=decision | dict(revision=2, choice="separate")).raise_for_status()
    events = client.get(history).json()
    assert [r["choice"] for r in events[:3]] == ["separate","reopen","duplicate"]
    assert [r.get("undo") for r in events[:3]] == ["reopen",None,None]
    client.post(url+"/row/3",json=dict(decision="Supplies")).raise_for_status()
    assert [r["undo"] for r in client.get(history).json() if "undo" in r] == ["reverse"]
    client.post(url+"/row/3",json=dict(decision="Reverse")).raise_for_status()
    client.post(url.replace("banking","imports")+"/withdraw", json=dict(reason="wrong batch")).raise_for_status()
    events = client.get(history).json()
    assert len(events)==8 and not any("undo" in e for e in events)
    assert any(e.get("reason")=="wrong batch" for e in events)
