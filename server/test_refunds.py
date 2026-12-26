from test_banking import client, account, batch, process
from test_expenses import RESULT


def setup(c, month="03"):
    data = "Date,Description,Amount,Type\n" + "".join(
        f"{month}/0{i}/2024,{line}\n" for i,line in enumerate([
            "Store,-25,Sale","Store,10,Return","Store,15,Return","Store,25,Return",
            "STATEMENT CREDIT,4,Adjustment","Other,10,Return"],1))
    url=batch(c,account(c,"Credit card"),data.encode(),True)
    process(c,url)
    return [url+"/row/"+str(i) for i in range(2,8)]


def test_partial_and_full(client):
    c=client
    sale,a,b,full,_,other=setup(c)
    c.post(sale,json=dict(decision="Supplies")).raise_for_status()
    assert not c.get(other+"/refunds").json()
    def apply(row,mode):
        url=row+"/refunds"
        option=c.get(url).json()[0]
        assert option["mode"]==mode
        saved=c.post(url,json=option)
        saved.raise_for_status()
        assert c.post(url,json=option).status_code==409
        return "/api/banking/refunds/"+saved.json()["id"]+"/undo"
    first=apply(a,"Partial refund")
    assert c.get(RESULT).json()["expenses"]=="1500"
    assert not c.get(full+"/refunds").json()
    assert c.post(sale,json=dict(decision="Reverse")).status_code==409
    second=apply(b,"Partial refund")
    assert c.get(RESULT).json()["expenses"]=="0"
    net = c.get(RESULT+"&details=true").json()["items"][0]
    assert net["minor"]=="0"
    assert sorted(int(t["minor"]) for t in net["transactions"])==[-1500,-1000,2500]
    for url in (first,second):
        c.post(url,json={}).raise_for_status()
        assert c.post(url,json={}).status_code==409
    assert c.get(RESULT).json()["expenses"]=="2500"
    apply(full,"Full refund")
    assert len([e for e in c.get("/api/banking/history").json() if e.get("refund_id")])==5


def test_historical(client):
    c=client
    sale,a,_,_,cash,_=setup(c,"02")
    initial=c.get("/api/accounts").json()
    c.post(sale+"/historical-expense",json=dict(category="Supplies",revision=0)).raise_for_status()
    for row,mode in [(a,"Category refund"),(cash,"Cashback")]:
        url=row+"/refunds"
        choice=c.get(url).json()[-1]
        assert choice["mode"]==mode
        c.post(url,json=choice).raise_for_status()
    assert initial==c.get("/api/accounts").json()
    assert c.get(RESULT+"&yearly=true").json()["preview"]["expenses"]=="1500"
    preview = c.get(RESULT+"&yearly=true&details=true").json()["preview"]
    assert sorted(int(t["minor"]) for i in preview["items"] for t in i["transactions"])==[-1000,2500]
