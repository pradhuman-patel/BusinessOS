from datetime import date
import pytest

from test_banking import client, account, batch, process


def imported(c, uid, line, card=False):
    url=batch(c,uid,("Date,Description,Amount\n"+line).encode(),card)
    process(c,url)
    return url+"/row/2"


@pytest.mark.parametrize("card",[False,True])
def test_pair_and_undo(client,card):
    payer=account(client)
    recipient=account(client,"Credit card" if card else "Savings")
    left=imported(client,payer,"03/04/2024,Transfer out,-25.00")
    assert client.get(left+"/matches").json()==[]
    right=imported(client,recipient,"03/06/2024,Payment received,25.00",card)
    options=client.get(right+"/matches").json()
    assert len(options)==1 and options[0]["account_id"]==payer
    partner=dict(batch=options[0]["batch"],position=2)
    response=client.post(right+"/match",json=partner)
    response.raise_for_status()
    uid=response.json()["id"]
    assert client.post(right+"/match",json=partner).status_code==409
    assert client.post(left,json=dict(decision="Maintenance")).status_code==409
    assert all(r["status"]=="Matched" for r in client.get("/api/banking").json())
    for url in (left,right):
        assert client.post(url.split("/row")[0].replace("banking","imports")+"/withdraw",json=dict(reason="test")).status_code==409
    def totals(day):
        hotel=client.get("/api/setup").json()["profile"]["id"]
        return client.app.state.ledger.movement(hotel,date(2024,3,day))["minor_units"]
    assert totals(5)["transfers-in-transit"]==2500
    values=totals(7)
    assert values["financial:"+payer]==9845
    assert values["financial:"+recipient]==(9845 if card else 14845)
    assert values["transfers-in-transit"]==0
    assert not any(k.startswith(("expense:","income:")) for k in values)
    def history():
        return [e for e in client.get("/api/banking/history").json() if e["kind"]=="Transfer"]
    assert len(history())==1 and history()[0]["undo"]=="unmatch"
    undo="/api/banking/transfers/"+uid+"/undo"
    client.post(undo).raise_for_status()
    assert client.post(undo).status_code==409
    assert len(history())==2 and not any(e.get("undo") for e in history())
    assert totals(7)["financial:"+payer]==totals(7)["financial:"+recipient]==12345
    assert len(client.get(left+"/matches").json())==1
    client.post(right+"/match",json=partner).raise_for_status()


def test_reject_mismatches(client):
    a,b,card=account(client),account(client),account(client,"Credit card")
    left=imported(client,a,"03/04/2024,Transfer out,-25")
    for uid,line in [(a,"03/04/2024,Transfer same account,25"),(b,"03/04/2024,Transfer in,26"),
                     (b,"03/15/2024,Transfer in,25"),(card,"03/04/2024,Refund,25"),
                     (b,"03/04/2024,Transfer sent,-25"),(b,"02/29/2024,Transfer in,25")]:
        right=imported(client,uid,line,card==uid)
        assert client.post(left+"/match",json=dict(batch=right.split("/")[3],position=2)).status_code==409
    assert not client.get(left+"/matches").json()
    imported(client,b,"03/04/2024,Transfer in,25")
    imported(client,b,"03/05/2024,Transfer in,25")
    assert len(client.get(left+"/matches").json())==2


def test_purchase_then_payment_counts_one_expense(client):
    bank, card = account(client), account(client, "Credit card")
    purchase = imported(client, card, "03/02/2024,Office supplies,-25", True)
    client.post(purchase, json={"decision":"Supplies"}).raise_for_status()
    left = imported(client, bank, "03/03/2024,Card payment,-25")
    right = imported(client, card, "03/04/2024,Payment received,25", True)
    client.post(left+"/match", json={"batch":right.split("/")[3],"position":2}).raise_for_status()
    accounts = {r["id"]:r for r in client.get("/api/accounts?through=2024-03-31").json()}
    assert accounts[card]["expense_minor"] == "2500"
    assert accounts[bank]["expense_minor"] is None
    assert accounts[card]["balance_minor"] == "12345"
    assert accounts[bank]["balance_minor"] == "9845"


@pytest.mark.parametrize("card", [False, True])
def test_historical_link_never_posts(client, card):
    a, b = account(client), account(client, "Credit card" if card else "Savings")
    left = imported(client, a, "02/28/2024,Transfer out,-25")
    right = imported(client, b, "02/29/2024,Payment received,25", card)
    def snapshot():
        hotel = client.get("/api/setup").json()["profile"]["id"]
        return (client.get("/api/accounts").json(),
                client.app.state.ledger.movement(hotel, date(2024, 4, 1))["minor_units"])
    before = snapshot()
    assert all(r["status"] == "Historical review" for r in client.get("/api/banking").json())
    assert client.get(left+"/matches").json()[0]["historical"]
    partner = dict(batch=right.split("/")[3], position=2)
    assert client.post(left+"/match", json=partner).status_code == 409
    partner["historical"] = True
    result = client.post(left+"/match", json=partner)
    result.raise_for_status()
    assert client.post(left+"/match", json=partner).status_code == 409
    assert all(r["status"] == "Historical match" for r in client.get("/api/banking").json())
    assert snapshot() == before
    undo = "/api/banking/transfers/"+result.json()["id"]+"/undo"
    client.post(undo).raise_for_status()
    assert client.post(undo).status_code == 409
    assert snapshot() == before
    events = [e for e in client.get("/api/banking/history").json() if e["kind"] == "Transfer"]
    assert len(events) == 2 and all(e["historical"] and not e["entry"] for e in events)
    assert len(client.get(right+"/matches").json()) == 1


def test_production_rejects_historical_matches(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import create_app
    from test_backend import sample
    from test_imports import upload
    from test_openings import OPEN
    from uuid import uuid4

    for module in ("openings", "transfers", "banking"):
        monkeypatch.setattr(module + ".today", lambda _: date(2027, 3, 1))
    c = TestClient(create_app(tmp_path/"official.db", production=True))
    c.put("/api/profile", json=sample | dict(start_date="2027-01-01")).raise_for_status()
    ids = []
    for amount in (-25, 25):
        key = str(uuid4())
        c.put("/api/accounts/"+key, json=dict(kind="Checking", name=key,
              opening=OPEN | dict(as_of="2027-02-01"))).raise_for_status()
        fields = dict(account_id=key, source="Bank", source_date="2027-01-10")
        raw = f"Date,Description,Amount\n01/10/2027,Transfer,{amount}".encode()
        token = upload(c, raw, **fields).json()["token"]
        uid = upload(c, raw, token=token, reviewed=True, **fields).json()["id"]
        process(c, "/api/banking/"+uid)
        ids.append(uid)
    left = "/api/banking/"+ids[0]+"/row/2"
    assert all(r["status"] == "Before opening" for r in c.get("/api/banking").json())
    assert c.get(left+"/matches").json() == []
    assert all("owner_option" not in r for r in c.get("/api/banking").json())
    assert c.post(left+"/owner",json=dict(decision="Owner withdrawal",historical=True,
                  confirmed=True,revision=0)).status_code == 409
    assert c.post(left+"/match", json=dict(batch=ids[1], position=2, historical=True)).status_code == 409


@pytest.mark.parametrize("historical", [False,True])
@pytest.mark.parametrize("combined", [False,True])
def test_internal_category_for_checks(client,historical,combined):
    bank,other = account(client),account(client,"Savings")
    day = "02/20/2024" if historical else "03/20/2024"
    earlier = "02/17/2024" if historical else "03/17/2024"
    left = imported(client,bank,day+",CK # 5001,-50")
    right = imported(client,other,earlier+",Deposit,"+("100" if combined else "50"))
    payload = dict(internal=True,historical=historical,batch=right.split("/")[3],position=2)
    if combined:
        second = imported(client,bank,day+",Check 5002,-50")
        assert client.post(left+"/match",json=payload).status_code==409
        payload["second"]=dict(batch=second.split("/")[3],position=2)
    assert not client.get(left+"/matches").json()
    options = client.get(left+"/matches?internal=true").json()
    assert len(options)==1 and options[0]["match_kind"]=="Internal transfer"
    assert client.post(left+"/match",json=payload|dict(internal=False)).status_code==409
    before = client.get("/api/accounts").json()
    result = client.post(left+"/match",json=payload)
    result.raise_for_status()
    assert client.post(left+"/match",json=payload).status_code==409
    rows=client.get("/api/banking").json()
    assert all(r.get("decision")=="Internal transfer" for r in rows)
    if combined:
        assert client.post(second,json=dict(decision="Payroll")).status_code==409
        withdraw=second.split("/row")[0].replace("banking","imports")+"/withdraw"
        assert client.post(withdraw,json=dict(reason="Test")).status_code==409
    after = client.get("/api/accounts").json()
    if historical:
        assert after==before
    else:
        amount=10000 if combined else 5000
        assert {r["id"]:int(r["balance_minor"]) for r in after}=={bank:12345-amount,other:12345+amount}
    assert all(r["expense_minor"] is None for r in after)
    event, = [e for e in client.get("/api/banking/history").json() if e["kind"]=="Transfer"]
    assert int(event["amount"])==(-10000 if combined else -5000)
    client.post("/api/banking/transfers/"+result.json()["id"]+"/undo").raise_for_status()
    assert client.get("/api/accounts").json()==before
    assert len(client.get(left+"/matches?internal=true").json())==1
