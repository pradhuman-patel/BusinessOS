from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend import create_app
from test_backend import sample
from test_imports import upload
from test_loans import CSV

START = "2027-01-01"


def test_environment_isolation(tmp_path):
    original = tmp_path / "hotel.sqlite3"
    official = tmp_path / "production.sqlite3"
    testing = TestClient(create_app(original))
    previous = testing.put("/api/profile", json=sample).json()
    assert testing.get("/api/setup").json()["environment"] == "Testing"
    before = original.read_bytes()
    production = TestClient(create_app(official, production=True))
    setup = production.get("/api/setup").json()
    assert setup["profile"] is None and setup["official_start"] == START
    assert setup["environment"] == "Production"
    assert production.put("/api/profile", json=sample).status_code == 422
    hotel = production.put("/api/profile", json=sample | dict(start_date=START)).json()
    assert hotel["id"] != previous["id"]
    assert production.put("/api/profile", json=sample | dict(start_date="2027-01-02")).status_code == 422
    assert TestClient(create_app(official, production=True)).get("/api/setup").json()["profile"] == hotel
    with pytest.raises(RuntimeError):
        create_app(original, production=True)
    with pytest.raises(RuntimeError):
        create_app(official)
    assert original.read_bytes() == before


def test_production_activity_boundary(tmp_path):
    c = TestClient(create_app(tmp_path / "official.db", production=True))
    c.put("/api/profile", json=sample | dict(start_date=START)).raise_for_status()
    assert upload(c, source_date="2026-12-31").status_code == 422
    loan, bank = str(uuid4()), str(uuid4())
    for uid, kind in [(loan, "Loan"), (bank, "Checking")]:
        c.put("/api/accounts/" + uid, json=dict(name=kind, kind=kind)).raise_for_status()
    assert upload(c, CSV, source="Loan", account_id=loan, source_date=START).status_code == 422
    raw = b"Date,Description,Amount\n12/31/2026,Old,-1\n01/01/2027,New,2"
    fields = dict(source="Bank", account_id=bank, source_date=START)
    preview = upload(c, raw, **fields).json()
    saved = upload(c, raw, token=preview["token"], **fields).json()
    url = "/api/banking/" + saved["id"]
    mapping = c.get(url).json()["mapping"]
    rows = c.post(url + "/preview", json=mapping).json()["rows"]
    assert [r["status"] for r in rows] == ["Invalid", "Pending"]
    assert c.post(url + "/process", json=mapping).status_code == 422
    assert c.get("/api/banking").json() == []
