import sqlite3
import pytest
from fastapi.testclient import TestClient
from backend import create_app

sample = dict(name="Test Inn", location="Example City", timezone="America/Chicago",
              currency="USD", rooms=30, start_date="2024-02-29")


def test_restart_retry_and_edit(tmp_path):
    path = tmp_path / "hotel.db"
    client = TestClient(create_app(path))
    assert client.get("/api/setup").json()["profile"] is None
    first = client.put("/api/profile", json=sample).json()
    assert first["id"]
    assert client.put("/api/profile", json=sample).json() == first
    client.put("/api/profile", json=dict(sample, rooms=32))
    reopened = TestClient(create_app(path)).get("/api/setup").json()["profile"]
    assert reopened == dict(first, rooms=32)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM hotel").fetchone() == (1,)


@pytest.mark.parametrize("change", [dict(name="  "), dict(location=""), dict(currency="ZZZ"),
    dict(timezone="Moon"), dict(start_date="2023-02-29"), dict(start_date=0),
    dict(rooms=0), dict(rooms=-1), dict(rooms=2.5), dict(rooms=True)])
def test_invalid(tmp_path, change):
    client = TestClient(create_app(tmp_path / "test.db"))
    assert client.put("/api/profile", json=sample | change).status_code == 422
    assert client.get("/api/setup").json()["profile"] is None


def test_rollback(tmp_path):
    path = tmp_path / "test.db"
    client = TestClient(create_app(path))
    first = client.put("/api/profile", json=sample).json()
    with sqlite3.connect(path) as db:
        db.execute("CREATE TRIGGER fail AFTER UPDATE ON hotel BEGIN SELECT RAISE(ABORT,'failure'); END")
    assert client.put("/api/profile", json=dict(sample, rooms=40)).status_code == 503
    assert client.get("/api/setup").json()["profile"] == first


def test_directory(tmp_path):
    from uuid import uuid4
    path = tmp_path / "accounts.db"
    client = TestClient(create_app(path))
    url = "/api/accounts"
    assert client.get(url).status_code == 409
    hotel = client.put("/api/profile", json=sample).json()
    for index, kind in enumerate(["Checking", "Checking", "Savings", "Loan", "Credit card", "Cash"]):
        endpoint = f"{url}/{uuid4()}"
        item = dict(name=f"Test {index}", kind=kind)
        saved = client.put(endpoint, json=item).json()
        assert saved["hotel_id"] == hotel["id"]
        assert client.put(endpoint, json=item).json() == saved
    assert client.put(f"{url}/{uuid4()}", json=item | dict(name=" TEST 5 ")).status_code == 409
    edited = dict(item, name="Desk", version=1)
    assert client.put(endpoint, json=edited).json()["id"] == saved["id"]
    assert client.put(endpoint, json=item).status_code == 409
    archived = dict(edited, version=2, archived=True)
    assert client.put(endpoint, json=archived).json()["archived"]
    client = TestClient(create_app(path))
    rows = client.get(url).json()
    assert len(rows) == 6 and sum(r["archived"] for r in rows) == 1
    assert client.put(endpoint, json=dict(edited, version=3)).json()["version"] == 4
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM account_revision WHERE id=?", (saved["id"],)).fetchone() == (4,)


@pytest.mark.parametrize("bad", [dict(name=" "), dict(kind="Invalid"), dict(last4="00001"),
                                  dict(balance=5), dict(archived=True)])
def test_invalid_account(tmp_path, bad):
    from uuid import uuid4
    client = TestClient(create_app(tmp_path / "test.db"))
    client.put("/api/profile", json=sample)
    assert client.put(f"/api/accounts/{uuid4()}", json=dict(name="Desk", kind="Cash") | bad).status_code == 422
    assert client.get("/api/accounts").json() == []
