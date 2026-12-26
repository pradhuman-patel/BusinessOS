from test_banking import client,account
from test_transfers import imported
from test_settlements import report
from test_expenses import RESULT
from fastapi.testclient import TestClient
from backend import create_app

DESK="/api/desk"
DAY="2024-03-04"
HEADER="reference,processor,deposit_date,business_date,gross,fee\n"


def test_group_payout(client):
    c=client
    report(c,"01 Mar 2024")
    report(c,"02 Mar 2024")
    bank=account(c)
    imported(c,bank,"03/04/2024,Merchant Service MERCH DEP,195")
    imported(c,bank,"03/05/2024,American Express SETTLEMENT,100")
    source=dict(filename="test.csv",content=HEADER+
        "A,Merchant Service,2024-03-04,2024-03-01,150,5\n"+
        "A,Merchant Service,2024-03-04,2024-03-02,50,0\n"+
        "B,American Express,2024-03-05,2024-03-02,100,0\n"+
        "C,American Express,2024-03-07,2024-03-02,110,0")
    url=DESK+"/payouts"
    before=c.get(RESULT).json()
    preview=c.post(url,json=source).json()
    assert sum("issue" not in r for r in preview["items"])==2
    assert len(c.get("/api/banking").json())==2
    approve=dict(source,token=preview["token"])
    assert c.post(url,json=approve).json()==dict(saved=2)
    assert c.post(url,json=approve).status_code==409
    assert c.get(RESULT).json()==before
    assert c.post(url,json=dict(source,content="wrong")).status_code==422
    events=[e for e in c.get("/api/banking/history").json() if e.get("undo")=="settlement"]
    assert len(events)==2
    for e in events:
        c.post("/api/banking/settlements/"+e["settlement_id"]+"/undo").raise_for_status()
    assert c.post(url,json=approve).status_code==409


def test_cash_control(client):
    c=client
    drawer=account(c,"Cash")
    safe=account(c,"Petty cash")
    def info():
        r=c.get(DESK+"?day="+DAY)
        r.raise_for_status()
        return r.json()
    data=dict(day=DAY,account=drawer,note="Invoice 1",amount="20",expected="12345")
    expense=dict(data,confirmed=True,kind="Cash expense",
        splits=[dict(category="Payroll",amount="5"),dict(category="Supplies",amount="15")])
    assert c.post(DESK+"/cash",json=dict(expense,amount="21")).status_code==409
    saved=c.post(DESK+"/cash",json=expense)
    saved.raise_for_status()
    assert c.post(DESK+"/cash",json=expense).status_code==409
    assert c.get(RESULT+"&details=true").json()["expenses"]=="2000"
    item=dict(data,amount="103",expected="10345")
    c.post(DESK+"/check",json=item).raise_for_status()
    assert c.post(DESK+"/check",json=item).status_code==409
    assert next(a for a in info()["accounts"] if a["id"]==drawer)["difference"]=="-45"
    undo=DESK+"/undo/"+saved.json()["id"]
    c.post(undo,json=dict(reason="wrong receipt")).raise_for_status()
    assert c.post(undo,json=dict(reason="retry")).status_code==409
    assert c.get(RESULT).json()["expenses"] is None
    transfer=dict(data,kind="Cash transfer",destination=safe,confirmed=True)
    c.post(DESK+"/cash",json=transfer).raise_for_status()
    assert sorted(a["balance"] for a in info()["accounts"])==["10345","14345"]
    assert c.get(RESULT).json()["expenses"] is None
    assert c.post(DESK+"/lock",json=dict(month="2024-03",revision=0,reason="check",locked=True)).status_code==409


def test_testing_payouts_only(tmp_path):
    c=TestClient(create_app(tmp_path/"prod.db",production=True))
    assert c.post(DESK+"/payouts",json={}).status_code in (404,405)


def test_confirm_loan_payment(client):
    from test_loans import save_loan,CSV
    c=client
    lender=account(c,"Loan")
    bank=account(c)
    path=save_loan(c,lender,CSV.splitlines()[0]+b"\n03-03-2024,Payment,20,10,7,2,1,113.45")
    row=imported(c,bank,"03/04/2024,Loan payment,-20")
    match=c.get(DESK+"?day="+DAY).json()["payments"][0]
    payload=dict(match,confirmed=True)
    assert c.post(DESK+"/loan",json=dict(payload,confirmed=False)).status_code==409
    saved=c.post(DESK+"/loan",json=payload)
    saved.raise_for_status()
    assert c.post(DESK+"/loan",json=payload).status_code==409
    assert c.post(path+"/withdraw",json={"reason":"Correction"}).status_code==409
    assert c.post(row,json={"decision":"Supplies"}).status_code==409
    assert c.get(RESULT).json()["expenses"]=="800"
    assert c.get("/api/banking").json()[0]["status"]=="Loan posted"
    assert sorted(a["balance_minor"] for a in c.get("/api/accounts").json())==["10345","11345"]
    c.post(DESK+"/undo/"+saved.json()["id"],json={"reason":"Correction"}).raise_for_status()
    assert c.get(RESULT).json()["expenses"] is None
    assert c.get("/api/banking").json()[0]["status"]=="Loan matched"


def test_lock_reopen(client):
    from test_openings import OPEN
    from uuid import uuid4
    c=client
    cash=str(uuid4())
    c.put("/api/accounts/"+cash,json=dict(name="Safe",kind="Cash",opening=dict(OPEN,as_of="2024-02-29"))).raise_for_status()
    batch=report(c,"29 Feb 2024")
    check=dict(day="2024-02-29",account=cash,note="Safe",amount="123.45",expected="12345")
    collection=dict(batch=batch,confirmed=True,account=cash,amount="100")
    result=c.post(DESK+"/collect",json=collection)
    result.raise_for_status()
    assert c.post(DESK+"/collect",json=collection).status_code==409
    assert c.post("/api/imports/"+batch+"/withdraw",json=dict(reason="Correction")).status_code==409
    check.update(expected="12445",amount="124.45")
    c.post(DESK+"/check",json=check).raise_for_status()
    body=dict(month="2024-02",revision=0,reason="verified",locked=True)
    c.post(DESK+"/lock",json=body).raise_for_status()
    assert c.post(DESK+"/lock",json=body).status_code==409
    withdraw="/api/imports/"+batch+"/withdraw"
    assert c.post(withdraw,json=dict(reason="Correction")).status_code==409
    c.post(DESK+"/lock",json=dict(body,locked=False,revision=1)).raise_for_status()
    c.post(DESK+"/undo/"+result.json()["id"],json=dict(reason="Correction")).raise_for_status()
    c.post(withdraw,json=dict(reason="Correction")).raise_for_status()
    assert len(c.get(DESK+"?day=2024-02-29").json()["actions"])==2


def test_purchase_split_and_receipt(client):
    import base64
    from test_synxis import pdf
    c=client
    row=imported(c,account(c,"Credit card"),"03/01/2024,Hotel market,-40",True)
    raw=pdf()
    payload=dict(decision="Supplies",split=dict(category="Breakfast & food",amount="15"),
                 receipt="data:application/pdf;base64,"+base64.b64encode(raw).decode())
    assert c.post(row,json=dict(payload,receipt="wrong")).status_code==422
    assert c.post(row,json=dict(payload,split=dict(category="Payroll",amount="41"))).status_code==409
    c.post(row,json=payload).raise_for_status()
    assert c.post(row,json=payload).status_code==409
    assert c.get(row+"/receipt").content==raw
    info=c.get(RESULT+"&details=true").json()
    assert info["expenses"]=="4000"
    assert {i["category"]:i["minor"] for i in info["items"]}=={"Supplies":"2500","Breakfast & food":"1500"}
    c.post(row,json=dict(decision="Reverse")).raise_for_status()
    assert not c.get(RESULT+"&details=true").json()["items"]


def test_ambiguous_payouts_stay_open(client):
    c=client
    report(c,"01 Mar 2024")
    imported(c,account(c),"03/04/2024,Merchant Service MERCH DEP,195")
    source=dict(filename="test.csv",content=HEADER+
        "A,Merchant Service,2024-03-04,2024-03-01,195,0\n"+
        "B,Merchant Service,2024-03-04,2024-03-01,195,0")
    url=DESK+"/payouts"
    preview=c.post(url,json=source).json()
    assert all(i.get("issue") for i in preview["items"])
    assert c.post(url,json=dict(source,token=preview["token"])).status_code==409
