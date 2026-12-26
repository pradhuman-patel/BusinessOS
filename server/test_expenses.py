import pytest
from test_banking import client, account
from test_transfers import imported
from test_synxis import pdf, send

RESULT = "/api/imports/operating-result?through=2024-03-31"


def test_profit_excludes_payments_and_tax(client):
    bank, card = account(client),account(client,"Credit card")
    def result():
        response = client.get(RESULT)
        response.raise_for_status()
        return response.json()
    assert result()["profit"] is None
    raw = pdf()
    send(client,raw,send(client,raw).json()["token"]).raise_for_status()
    assert result()["profit"] is None
    purchase = imported(client,card,"03/01/2024,Hotel groceries,-25",True)
    check = imported(client,bank,"03/01/2024,Check 15,-30")
    for url,category in [(purchase,"Breakfast & food"), (check,"Payroll")]:
        for _ in range(2):
            client.post(url,json=dict(decision=category)).raise_for_status()
    left = imported(client,bank,"03/03/2024,Card payment,-25")
    right = imported(client,card,"03/04/2024,Payment received,25",True)
    assert result()["profit"]=="5200"
    assert result()["expenses"]=="5500"
    assert len(result()["items"])==2
    for row in [left,right]:
        assert client.post(row,json=dict(decision="Payroll")).status_code==409
    client.post(left+"/match",json=dict(batch=right.split("/")[3],position=2)).raise_for_status()
    assert result()["profit"]=="5200"
    assert client.get(RESULT.replace("03-31","04-30")).json()["profit"] is None
    assert client.get(RESULT.replace("03-31","04-30")+"&yearly=true").json()["profit"]=="5200"
    client.post(check,json=dict(decision="Reverse")).raise_for_status()
    assert result()["profit"]=="8200"


def test_testing_preview_and_undo(client):
    bank = account(client)
    raw = pdf()
    send(client,raw,send(client,raw).json()["token"]).raise_for_status()
    row = imported(client,bank,"02/27/2024,Check 44,-30")
    balances = client.get("/api/accounts").json()
    payload = dict(category="Linens & laundry",revision=0)
    url = row+"/historical-expense"
    saved = client.post(url,json=payload)
    saved.raise_for_status()
    assert client.post(url,json=payload).status_code==409
    assert client.post(row+"/owner",json=dict(decision="Owner withdrawal",revision=0,historical=True,confirmed=True)).status_code==409
    report = client.get(RESULT+"&yearly=true").json()
    assert report["profit"] is None and report["preview"]["profit"]=="327000"
    assert client.get("/api/accounts").json()==balances
    assert client.get(RESULT).json()["preview"] is None
    undo = "/api/banking/historical-expenses/"+saved.json()["id"]+"/undo"
    client.post(undo).raise_for_status()
    assert client.post(undo).status_code==409
    assert client.get(RESULT+"&yearly=true").json()["preview"] is None
    assert client.get("/api/accounts").json()==balances
    assert len([r for r in client.get("/api/banking/history").json() if r["kind"]=="Historical expense"])==2


@pytest.mark.parametrize("description",["Credit CRD","Card PMT","AUTOPAY","Owner draw","XFER"])
def test_exclusions(client,description):
    bank = account(client)
    url = imported(client,bank,"03/01/2024,"+description+",-10")
    assert client.post(url,json=dict(decision="Insurance")).status_code==409
    old = imported(client,bank,"02/25/2024,"+description+",-10")
    assert client.post(old+"/historical-expense",json=dict(category="Insurance",revision=0)).status_code==409


def test_generic_debit_with_card_payment_is_not_a_second_expense(client):
    bank,card = account(client),account(client,"Credit card")
    left = imported(client,bank,"03/04/2024,ACH debit,-75")
    imported(client,card,"03/05/2024,Payment received,75",True)
    assert client.post(left,json={"decision":"Payroll"}).status_code==409
    assert client.get(RESULT).json()["expenses"] is None


@pytest.mark.parametrize("tax", ["City Sales Tax", "State Sales Tax"])
def test_sales_tax_not_expense(client,tax):
    from datetime import date
    bank = account(client)
    raw = pdf()
    send(client,raw,send(client,raw).json()["token"]).raise_for_status()
    old = imported(client,bank,"02/20/2024,Check 222,-5")
    current = imported(client,bank,"03/02/2024,Check 223,-5")
    wages = imported(client,bank,"02/18/2024,Check 224,-30")
    client.post(wages+"/historical-expense",json=dict(category="Payroll", revision=0)).raise_for_status()
    assert tax in client.get("/api/banking/sales-tax-categories").json()
    assert tax not in client.get("/api/banking/expense-categories").json()
    def snapshot():
        return (client.get(RESULT+"&yearly=true").json(),client.get("/api/accounts").json())
    before = snapshot()
    body = dict(category=tax, revision=0)
    response = client.post(old+"/historical-expense",json=body)
    response.raise_for_status()
    assert client.post(old+"/historical-expense",json=body).status_code==409
    assert before == snapshot()
    event = next(e for e in client.get("/api/banking/history").json() if e["kind"]=="Sales tax")
    assert event["title"]=="Historical · "+tax and event["undo"]=="expense"
    undo="/api/banking/historical-expenses/"+response.json()["id"]+"/undo"
    client.post(undo).raise_for_status()
    assert client.post(undo).status_code==409
    assert before == snapshot()
    for _ in range(2):
        client.post(current,json=dict(decision=tax)).raise_for_status()
    hotel=client.get("/api/setup").json()["profile"]["id"]
    movement=client.app.state.ledger.movement(hotel,date(2024,3,31))["minor_units"]
    assert movement["pms:tax"]==500 and movement["financial:"+bank]==11845
    assert snapshot()[0]==before[0] and snapshot()[1][0]["expense_minor"] is None
    client.post(current,json=dict(decision="Reverse")).raise_for_status()
    assert snapshot()==before
    card=imported(client,account(client,"Credit card"),"03/02/2024,Store,-50",True)
    assert client.post(card,json=dict(decision=tax)).status_code==409


@pytest.mark.parametrize("text", ["CORP LODG CON 4 WEK DRF DB", "corp lodg con 5  mces db"])
def test_clc_suggestion_and_historical_review(client, text):
    from banking import suggestion
    category = "CLC Commission & Fees"
    assert category in client.get("/api/banking/expense-categories").json()
    assert suggestion(text,"",False,100) == "Deposit"
    assert suggestion(text,"",True,-100) != category
    assert suggestion(text+" REVERSAL","",False,-100) != category
    assert suggestion(text,"TRANSFER",False,-100) != category
    url = imported(client,account(client),"02/20/2024,"+text+",-12.50")
    row, = client.get("/api/banking").json()
    assert row["suggestion"]==category and not row["decision"]
    balances = client.get("/api/accounts").json()
    body = dict(category=category,revision=0)
    result=client.post(url+"/historical-expense",json=body)
    result.raise_for_status()
    assert client.post(url+"/historical-expense",json=body).status_code==409
    assert client.get("/api/accounts").json()==balances
    assert client.get(RESULT+"&yearly=true").json()["preview"]["expenses"]=="1250"
    client.post("/api/banking/historical-expenses/"+result.json()["id"]+"/undo").raise_for_status()
    assert client.get(RESULT+"&yearly=true").json()["preview"] is None


def test_historical_insurance_sale_requires_confirmation(client):
    from test_banking import batch, process
    card = account(client, "Credit card")
    url = batch(client,card,b"Date,Description,Amount,Type\n02/20/2024,CC PYMT DEMO,-12,Sale\n02/21/2024,CC PYMT DEMO,12,Payment",True)
    process(client,url)
    body = dict(category="Employee insurance",revision=0)
    sale = url+"/row/2/historical-expense"
    assert client.post(sale,json=body).status_code==409
    body["confirmed_insurance_sale"]=True
    assert client.post(sale,json=body|dict(category="Inventory & merchandise")).status_code==409
    assert client.post(url+"/row/3/historical-expense",json=body).status_code==409
    client.post(sale,json=body).raise_for_status()
    assert client.post(sale,json=body).status_code==409


@pytest.mark.parametrize("category", ["FF&E · Telephone Equipment", "FF&E · Guest Room Appliances"])
def test_equipment_excludes_operating_cost(client, category):
    from datetime import date
    card = account(client,"Credit card")
    old = imported(client,card,"02/20/2024,Equipment,-25",True)
    new = imported(client,card,"03/02/2024,Equipment,-25",True)
    options = client.get("/api/banking/equipment-categories").json()
    assert category in options and len(set(options))==7
    def report():
        return client.get(RESULT+"&yearly=true").json()
    before = report()
    balances = client.get("/api/accounts").json()
    url = old+"/historical-expense"
    body = dict(category=category,revision=0)
    saved = client.post(url,json=body)
    saved.raise_for_status()
    assert client.post(url,json=body).status_code==409
    assert client.get("/api/accounts").json()==balances and report()==before
    event, = [e for e in client.get("/api/banking/history").json() if e["kind"]=="FF&E"]
    assert event["undo"]=="expense" and event["title"]=="Historical · "+category
    client.post("/api/banking/historical-expenses/"+saved.json()["id"]+"/undo").raise_for_status()
    assert report()==before
    client.post(new,json=dict(decision=category)).raise_for_status()
    hotel=client.get("/api/setup").json()["profile"]["id"]
    movement=client.app.state.ledger.movement(hotel,date(2024,3,31))["minor_units"]
    assert movement["equipment:"+category]==2500 and movement["financial:"+card]==14845
    assert report()==before
    client.post(new,json=dict(decision="Reverse")).raise_for_status()
    assert client.get("/api/accounts").json()==balances


def test_historical_processor_discount(client):
    from test_banking import batch, process
    bank = account(client)
    data = "Date,Description,Amount,Type\n" + "".join(
        f"02/0{i}/2024,Card payment CO ENTRY DESCR:{code}SEC:CCD,-{i},ACH_DEBIT\n"
        for i, code in enumerate(["AXP DISCNT", "COLLECTION", "CHGBCK/ADJ", "PAYMENT"], 1))
    url = batch(client, bank, data.encode())
    process(client, url)
    payload = dict(category="Merchant processing", revision=0)
    fee = url + "/row/2/historical-expense"
    assert client.post(fee, json=dict(payload, category="Utilities")).status_code == 409
    saved = client.post(fee, json=payload)
    saved.raise_for_status()
    assert client.post(fee, json=payload).status_code == 409
    for pos in (3, 4, 5):
        assert client.post(f"{url}/row/{pos}/historical-expense", json=payload).status_code == 409
    client.post("/api/banking/historical-expenses/" + saved.json()["id"] + "/undo", json={}).raise_for_status()


def test_historical_chargeback_category(client):
    assert "Chargebacks" in client.get("/api/banking/expense-categories").json()
    bank = account(client)
    row = imported(client, bank, "02/12/2024,Merchant service MERCH CHBK,-25")
    url = row + "/historical-expense"
    payload = dict(category="Chargebacks", revision=0)
    saved = client.post(url, json=payload)
    saved.raise_for_status()
    assert client.post(url, json=payload).status_code == 409
    report = RESULT + "&yearly=true"
    assert client.get(report).json()["preview"]["items"] == [
        dict(source="Bank", category="Chargebacks", minor="2500")]
    client.post("/api/banking/historical-expenses/" + saved.json()["id"] + "/undo", json={}).raise_for_status()
    assert client.get(report).json()["preview"] is None


def test_expense_transaction_breakdown(client):
    c = client
    bank, card = account(c), account(c, "Credit card")
    check = imported(c, bank, "03/02/2024,Vendor check,-15")
    sale = imported(c, card, "03/03/2024,Shop,-20", True)
    old = imported(c, bank, "02/20/2024,Prior vendor,-10")
    for url in (check, sale):
        c.post(url, json={"decision":"Supplies"}).raise_for_status()
    c.post(old+"/historical-expense",json=dict(category="Supplies",revision=0)).raise_for_status()
    assert all("transactions" not in i for i in c.get(RESULT).json()["items"])
    detailed = RESULT+"&details=true"
    monthly = c.get(detailed).json()
    assert monthly["preview"] is None
    assert monthly["items"][0]["transactions"] == [
        dict(date="2024-03-02", description="Vendor check", account=bank, minor="1500")]
    annual = c.get(detailed+"&yearly=true").json()
    assert annual["preview"]["expenses"]=="4500"
    assert annual["expenses"]=="3500"
    assert sum(len(i["transactions"]) for i in annual["preview"]["items"])==3
    c.post(check,json={"decision":"Reverse"}).raise_for_status()
    assert c.get(detailed).json()["items"] == [monthly["items"][1]]


def test_breakdown_respects_testing_report_cutoff(client):
    c = client
    raw = pdf()
    send(c,raw,send(c,raw).json()["token"]).raise_for_status()
    bank = account(c)
    old = imported(c,bank,"02/27/2024,Old check,-10")
    c.post(old+"/historical-expense",json=dict(category="Payroll", revision=0)).raise_for_status()
    later = imported(c,bank,"03/04/2024,New check,-45")
    c.post(later,json=dict(decision="Payroll")).raise_for_status()
    report = c.get(RESULT+"&yearly=true&details=true").json()
    assert report["items"][0]["transactions"][0]["description"]=="New check"
    assert report["preview"]["items"][0]["transactions"]==[
        dict(date="2024-02-27",description="Old check",account=bank,minor="1000")]
    for basis in (report, report["preview"]):
        assert sum(int(t["minor"]) for i in basis["items"] for t in i["transactions"])==int(basis["expenses"])
