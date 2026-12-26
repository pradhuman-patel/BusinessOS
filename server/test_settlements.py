import sqlite3
from fastapi.testclient import TestClient
from backend import create_app
from test_banking import account, client
from test_transfers import imported
from test_synxis import send, pdf


def report(c, day):
    raw = pdf(stamp=day)
    return send(c,raw,send(c,raw).json()["token"]).json()["id"]


def test_split_and_group(client):
    c = client
    bank = account(c)
    first = report(c,"01 Mar 2024")
    second = report(c,"02 Mar 2024")
    a = imported(c,bank,"03/04/2024,Merchant Service MERCH DEP,150")+"/settlement"
    b = imported(c,bank,"03/05/2024,American Express SETTLEMENT,245")+"/settlement"
    urls = ["/api/accounts","/api/imports/operating-result?through=2024-03-31",
            "/api/imports/daily-summary?through=2024-03-31"]
    with sqlite3.connect(c.app.state.ledger.path) as db:
        journals = db.execute("SELECT count(*) FROM journal").fetchone()[0]
    before = [c.get(u).json() for u in urls]
    assert c.get(a).json()[0]["total"]=="20000"
    data = dict(reference="Deposit A",fee="0",allocations={first:"15000"},confirmed=True,revision=0)
    for change in [dict(confirmed=False),dict(reference=" "),dict(fee="1"),dict(allocations={"unknown":"15000"})]:
        assert c.post(a,json=data | change).status_code==409
    saved = c.post(a,json=data)
    saved.raise_for_status()
    uid = saved.json()["id"]
    assert c.post(a,json=data).status_code==409
    assert c.post(a.removesuffix("/settlement"),json={"decision":"Deposit clearing"}).status_code==409
    assert c.get(b).json()[1]["remaining"]=="5000"
    group = dict(data,fee="500",allocations={first:"5000",second:"20000"})
    assert c.post(b,json=group).status_code==409
    group["reference"]="Deposit B"
    assert c.post(b,json=dict(group,allocations={first:"5001",second:"19999"})).status_code==409
    c.post(b,json=group).raise_for_status()
    for batch in [first,a.split("/")[3]]:
        assert c.post("/api/imports/"+batch+"/withdraw",json={"reason":"Correct import"}).status_code==409
    assert [c.get(u).json() for u in urls]==before
    events = c.get("/api/banking/history").json()
    assert sum(e.get("undo")=="settlement" for e in events)==2
    undo = "/api/banking/settlements/"+uid+"/undo"
    c.post(undo,json={}).raise_for_status()
    assert c.post(undo,json={}).status_code==409
    assert c.post(a,json=data).status_code==409
    assert c.get(a).json()[0]["remaining"]=="15000"
    c.post(a,json=dict(data,revision=1)).raise_for_status()
    assert [c.get(u).json() for u in urls]==before
    with sqlite3.connect(c.app.state.ledger.path) as db:
        assert db.execute("SELECT count(*) FROM journal").fetchone()[0]==journals


def test_no_evidence(client,tmp_path):
    c = client
    bank = account(c)
    a = imported(c,bank,"02/29/2024,Merchant Service MERCH DEP,200")+"/settlement"
    day = report(c,"01 Mar 2024")
    assert c.get(a).json()==[]
    assert c.post(a,json=dict(reference="A",fee="0",allocations={day:"20000"},confirmed=True,revision=0)).status_code==409
    for desc in ["Deposit","CORP LODG CON 3 DLY QPY CR","American Express COLLECTION"]:
        url=imported(c,bank,"03/04/2024,"+desc+",200")+"/settlement"
        assert c.get(url).status_code==409
    production = TestClient(create_app(tmp_path/"official.db",production=True))
    assert production.get(a).status_code==404
    assert production.post("/api/banking/settlements/a/undo",json={}).status_code in (404,405)
