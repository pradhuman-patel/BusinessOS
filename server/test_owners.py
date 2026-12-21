import pytest

from test_banking import account, client
from test_transfers import imported


def confirm(label="Owner withdrawal", historical=False, revision=0):
    return dict(confirmed=True, decision=label, historical=historical, revision=revision)


@pytest.mark.parametrize("credit", [False, True])
@pytest.mark.parametrize("historical", [False, True])
def test_owner_decision(client, credit, historical):
    uid = account(client)
    label = "Owner contribution" if credit else "Owner withdrawal"
    day = "02/28/2024" if historical else "03/02/2024"
    amount = 1200 if credit else -1200
    url = imported(client,uid,f"{day},{label},{amount//100}")
    payload = confirm(label, historical)
    def balances():
        return client.get("/api/accounts?through=2024-03-31").json()[0]
    before = balances()
    assert client.get("/api/banking").json()[0]["owner_suggested"]
    for invalid in [dict(confirmed=False), dict(historical=not historical),
                    dict(decision="Owner withdrawal" if credit else "Owner contribution")]:
        assert client.post(url+"/owner",json=payload | invalid).status_code == 409
    result = client.post(url+"/owner",json=payload)
    result.raise_for_status()
    assert client.post(url+"/owner",json=payload).status_code == 409
    assert client.post(url,json=dict(decision="Deposit clearing" if credit else "Supplies")).status_code == 409
    assert client.post(url.split("/row")[0].replace("banking","imports")+"/withdraw",json=dict(reason="test")).status_code==409
    after = balances()
    if historical:
        assert before == after
    else:
        assert after["expense_minor"] is None
        assert after["balance_minor"] == str(12345+amount)
        assert after["contributions_minor" if credit else "withdrawals_minor"] == "1200"
        assert client.get("/api/accounts?through=2024-04-30").json()[0]["withdrawals_minor" if not credit else "contributions_minor"] is None
    undo = "/api/banking/owners/"+result.json()["id"]+"/undo"
    client.post(undo).raise_for_status()
    assert client.post(undo).status_code == 409
    assert balances() == before
    assert client.post(url+"/owner",json=payload).status_code == 409
    events = [r for r in client.get("/api/banking/history").json() if r["kind"]=="Owner"]
    assert len(events)==2 and all(not e.get("undo") for e in events)
    client.post(url+"/owner",json=payload | dict(revision=1)).raise_for_status()


def test_recurring_suggestions_and_matches(client):
    uid = account(client)
    url = imported(client,uid,"03/02/2024,Transfer to personal checking,-50")
    imported(client,uid,"03/04/2024,Transfer to personal checking,-45")
    imported(client,uid,"03/05/2024,Transfer to personal checking,45")
    imported(client,account(client),"03/03/2024,Transfer to personal checking,-40")
    card = imported(client,account(client,"Credit card"),"03/05/2024,Owner draw,-10",True)
    assert client.post(card+"/owner",json=confirm()).status_code==409
    assert not any(r.get("owner_suggested") for r in client.get("/api/banking").json())
    response = client.post(url+"/owner",json=confirm())
    response.raise_for_status()
    assert [r["amount"] for r in client.get("/api/banking").json() if r.get("owner_suggested")]==["-4500"]
    client.post("/api/banking/owners/"+response.json()["id"]+"/undo").raise_for_status()
    assert not any(r.get("owner_suggested") for r in client.get("/api/banking").json())
    other = imported(client,account(client),"03/03/2024,Transfer received,50")
    client.post(url+"/match",json=dict(batch=other.split("/")[3],position=2)).raise_for_status()
    assert client.post(url+"/owner",json=confirm(revision=1)).status_code==409


def test_owner_historical_card_sale_only(client):
    from test_banking import batch, process
    card = account(client,"Credit card")
    url = batch(client,card,b"Date,Description,Amount,Type\n02/20/2024,Personal,-12,Sale\n02/21/2024,Return,12,Return",True)
    process(client,url)
    before = client.get("/api/accounts").json()
    assert client.post(url+"/row/3/owner",json=confirm(historical=True)).status_code==409
    assert client.post(url+"/row/2/owner",json=confirm()).status_code==409
    saved=client.post(url+"/row/2/owner",json=confirm(historical=True))
    saved.raise_for_status()
    assert client.get("/api/accounts").json()==before
    client.post("/api/banking/owners/"+saved.json()["id"]+"/undo").raise_for_status()
