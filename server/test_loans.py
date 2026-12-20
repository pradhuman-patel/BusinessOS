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
    assert client.get(path).json()["loan"] == report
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
