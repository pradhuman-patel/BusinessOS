import pytest

from test_banking import account
from test_imports import URL, client, upload

CSV = b"""Date, Type, Amount, Principal, Interest, Escrow, Late Charge, Balance
01-31-2024,Payment,20,10,7,2,1,80
01-02-2024,Misc. Fee Assessment,-3,-3,0,0,0,90
12-31-2023,Payment,20,10,10,0,0,90"""


def test_loan_report(client):
    fields = dict(source="Loan", account_id=account(client, "Loan"))
    preview = upload(client, CSV, **fields).json()
    report = preview["loan"]
    assert report["starting"] == "10000" and report["balance"] == "8000"
    total, prior, current = report["periods"]
    assert total == {"period": "Total", "payments": "2", "amount": "4000",
                     "principal": "2000", "interest": "1700", "escrow": "200",
                     "late charge": "100", "assessed": "300"}
    assert prior["period"] == "2023" and current["assessed"] == "300"
    assert client.get(URL).json() == []
    saved = upload(client, CSV, token=preview["token"], **fields).json()
    path = URL + "/" + saved["id"]
    assert client.get(path).json()["loan"] == report | {"matched": 0}
    assert upload(client, CSV, **fields).json()["duplicate_id"] == saved["id"]
    assert upload(client, CSV, token=preview["token"], **fields).json()["id"] == saved["id"]
    assert len(client.get(URL).json()) == 1


@pytest.mark.parametrize("data", [
    CSV.replace(b"20,10,7", b"21,10,7"),
    CSV.replace(b",80", b",79"),
    CSV.replace(b"0,90\n", b"0,93\n"),
    CSV + b"\n" + CSV.splitlines()[-1],
    CSV.replace(b"Payment", b"Reversal"),
])
def test_invalid_loan(client, data):
    fields = dict(source="Loan", account_id=account(client, "Loan"))
    assert upload(client, data, **fields).status_code == 422
    assert upload(client, CSV, **fields).status_code == 200


def test_wrong_account(client):
    assert upload(client, CSV, source="Loan", account_id=account(client)).status_code == 422


def save_loan(client, uid, raw):
    fields = dict(source="Loan", account_id=uid)
    preview = upload(client, raw, **fields).json()
    saved = upload(client, raw, token=preview["token"], reviewed=True, **fields)
    saved.raise_for_status()
    return URL + "/" + saved.json()["id"]


def test_sync_and_match(client):
    from test_banking import batch, process

    uid = account(client, "Loan")
    bank = account(client)
    path = save_loan(client, uid, CSV.replace(b"01-31-2024", b"03-01-2024"))
    url = batch(client, bank, b"Date,Description,Amount\n03/04/2024,DESC DATE:030124 TRANSFER,-20")
    process(client, url)

    def loan(day):
        return next(a for a in client.get("/api/accounts?through=" + day).json() if a["id"] == uid)

    assert loan("2024-03-04")["bank_snapshot"]["minor"] == "8000"
    assert loan("2024-03-04")["balance_minor"] == "12345"
    assert client.get(path).json()["loan"]["matched"] == 1
    row = client.get("/api/banking").json()[0]
    assert row["status"] == "Loan matched" and row["loan"]["principal"] == "1000"
    assert client.post(url+"/row/2", json=dict(decision="Maintenance")).status_code == 409

    other = save_loan(client, uid, CSV.splitlines()[0] + b"\n03-01-2024,Payment,20,10,7,2,1,81")
    assert "issue" in loan("2024-03-04")["bank_snapshot"]
    assert client.get("/api/banking").json()[0]["loan_review"]
    client.post(other+"/withdraw", json=dict(reason="Incorrect balance")).raise_for_status()
    assert client.get(path).json()["loan"]["matched"] == 1

    process(client, batch(client, bank, b"Date,Description,Amount\n03/02/2024,Loan payment,-20"))
    assert all(r["loan_review"] for r in client.get("/api/banking").json())
    client.post(path+"/withdraw", json=dict(reason="Correction")).raise_for_status()
    assert loan("2024-03-04")["bank_snapshot"] is None
    assert all("loan" not in r for r in client.get("/api/banking").json())
