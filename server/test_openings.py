import sqlite3
from datetime import date
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend import create_app
from test_backend import sample
from ledger import Entry, Line

OPEN = dict(amount="123.45", as_of="2024-03-01", source="Synthetic statement",
            currency="USD", notes="Test", verified=True)
ACCOUNT = dict(kind="Checking", name="Test account", opening=OPEN)


@pytest.fixture
def setup(tmp_path):
    path = tmp_path / "test.db"
    app = create_app(path)
    client = TestClient(app)
    hotel = client.put("/api/profile", json=sample).json()["id"]
    return client, app.state.ledger, hotel, f"/api/accounts/{uuid4()}"


@pytest.mark.parametrize("kind,side", [("Loan", "credit"), ("Credit card", "credit"),
    ("Cash", "debit"), ("Petty cash", "debit"), ("Savings", "debit"), ("Checking", "debit")])
def test_verified_and_retried(setup, kind, side):
    client, ledger, hotel, url = setup
    payload = dict(ACCOUNT, kind=kind)
    first = client.put(url, json=payload).json()
    assert first["balance_minor"] == "12345"
    assert client.put(url, json=payload).json() == first
    assert client.get("/api/accounts?through=2024-02-29").json()[0]["balance_minor"] is None
    history = ledger.history(hotel)
    assert len(history) == 1
    assert history[0]["lines"][0].side == side
    assert history[0]["lines"][1].code == "opening-equity"
    assert TestClient(create_app(ledger.path)).get("/api/accounts").json() == [first]


def test_later_entry_correction_and_archive(setup):
    client, ledger, hotel, url = setup
    bare = dict(kind="Checking", name="Test")
    first = client.put(url, json=bare).json()
    assert first["balance_minor"] is None
    client.put(url, json=dict(bare, version=1, opening=OPEN)).raise_for_status()
    ledger.register(hotel, "expense", "expense")
    ledger.post(Entry(hotel_id=hotel, currency="USD", effective_date=date(2024, 4, 1),
                      source="example", description="Test", actor="reviewer",
                      lines=[Line(code="expense", units=55, side="debit"),
                             Line(code="financial:"+first["id"], units=55, side="credit")]))
    change = dict(bare, version=2, opening=dict(OPEN, amount="130", as_of="2024-03-02"))
    assert client.put(url, json=change).json()["balance_minor"] == "12945"
    assert client.put(url, json=change).json()["version"] == 3
    assert client.put(url, json=dict(change, opening=OPEN)).status_code == 409
    assert client.get("/api/accounts?through=2024-03-01").json()[0]["balance_minor"] is None
    assert client.get("/api/accounts?through=2024-03-02").json()[0]["balance_minor"] == "13000"
    assert client.put(url, json=dict(bare, version=3, archived=True)).json()["archived"]
    assert client.put(url, json=dict(bare, version=4)).json()["balance_minor"] == "12945"
    entries = ledger.history(hotel)
    assert len(entries) == 4 and entries[2]["reversal_of"] == entries[0]["id"]


@pytest.mark.parametrize("change", [dict(amount=1.1),dict(amount="1.001"),dict(verified=False),
    dict(verified=1),dict(source="  "),dict(as_of="2024-02-30"),dict(as_of="2024-02-01"),
    dict(as_of="2999-01-01"),dict(currency="CAD"),dict(amount="1e3"),dict(amount="9"*19)])
def test_invalid(setup, change):
    client, ledger, hotel, url = setup
    assert client.put(url, json=dict(ACCOUNT, opening=OPEN | change)).status_code == 422
    assert client.get("/api/accounts").json() == []
    assert ledger.history(hotel) == []


@pytest.mark.parametrize("currency,amount,expected", [("JPY","0","0"), ("KWD","1.007","1007"),
    ("USD","-4.25","-425"), ("USD","90071992547409.93","9007199254740993")])
def test_precision(setup, currency, amount, expected):
    client, ledger, hotel, url = setup
    client.put("/api/profile", json=dict(sample, currency=currency)).raise_for_status()
    data = dict(ACCOUNT, opening=dict(OPEN, amount=amount, currency=currency))
    assert client.put(url, json=data).json()["balance_minor"] == expected
    if amount == "0":
        assert not ledger.history(hotel)
    assert client.put("/api/profile", json=dict(sample, currency="EUR")).status_code == 409


def test_failed_correction_rolls_back(setup):
    client, ledger, hotel, url = setup
    original = client.put(url, json=ACCOUNT).json()
    with sqlite3.connect(ledger.path) as db:
        db.execute("""CREATE TRIGGER fail BEFORE INSERT ON opening_revision
                      BEGIN SELECT RAISE(ABORT,'test failure'); END""")
    change = dict(ACCOUNT, version=1, opening=dict(OPEN, amount="20"))
    assert client.put(url, json=change).status_code == 503
    assert client.get("/api/accounts").json() == [original]
    assert len(ledger.history(hotel)) == 1
