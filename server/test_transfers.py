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
